#!/usr/bin/env python3
"""Host-side resource autoscaling agent for Antigravity.

The backend writes ``${DATA_DIR}/resource-policy.json`` and reads
``${DATA_DIR}/resource-status.json``.  This agent is intentionally dependency
free so it can run directly from a systemd oneshot unit on the host.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1
MIB = 1024 * 1024
GIB = 1024 * MIB
EVENT_LIMIT = 30
DOCKER_MEMORY_STEP_TOLERANCE_MB = 16
DOCKER_DATA_PATH = Path("/var/lib/docker")
SERVICES = ("backend", "postgres", "redis")
SERVICE_MIN_MB = {"backend": 1024, "postgres": 512, "redis": 256}
SERVICE_SHARE = {"backend": 0.70, "postgres": 0.20, "redis": 0.10}
MIN_TOTAL_MEMORY_MB = sum(SERVICE_MIN_MB.values())

POLICY_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "check_interval_seconds": 60,
    "memory_base_mb": 3072,
    "memory_per_1000_accounts_mb": 2048,
    "browser_memory_mb": 512,
    "max_host_memory_percent": 70,
    "disk_high_watermark_percent": 80,
    "disk_target_percent": 65,
    "disk_expand_step_gb": 10,
    "browser_concurrency": 3,
    "http_concurrency": 20,
}

POLICY_INT_BOUNDS: dict[str, tuple[float, float]] = {
    "check_interval_seconds": (1, 86400),
    "memory_base_mb": (0, 10_000_000),
    "memory_per_1000_accounts_mb": (0, 10_000_000),
    "browser_memory_mb": (0, 10_000_000),
    "max_host_memory_percent": (1, 100),
    "disk_high_watermark_percent": (0, 100),
    "disk_target_percent": (1, 100),
    "disk_expand_step_gb": (1, 1_000_000),
    "browser_concurrency": (0, 10_000),
    "http_concurrency": (1, 100_000),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def one_line(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def display_number(value: float | int) -> int | float:
    number = float(value)
    if abs(number - round(number)) < 1e-6:
        return int(round(number))
    return round(number, 2)


def mib_from_bytes(value: int | float) -> int | float:
    return display_number(float(value) / MIB)


def readable_bytes(value: int | float) -> str:
    size = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TiB"


def _bool_value(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    return default


def _bounded_number_value(
    value: Any,
    default: float | int,
    bounds: tuple[float, float],
) -> int | float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    low, high = bounds
    if number < low or number > high:
        return default
    if number.is_integer():
        return int(number)
    return round(number, 4)


def _as_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer() and value >= 0:
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def read_env_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return values

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = raw_value.strip()
        if len(value) >= 2 and value[0] in {"'", '"'} and value[-1] == value[0]:
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = value.replace(r"\"", '"').replace(r"\\", "\\")
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        values[key] = value
    return values


def _atomic_write_text(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def set_env_key(path: Path, key: str, value: str | None) -> None:
    """Atomically set (or remove when value is None) a key in a dotenv file."""

    try:
        old_text = path.read_text(encoding="utf-8")
        old_mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        old_text = ""
        old_mode = 0o600
    except OSError:
        old_text = ""
        old_mode = 0o600

    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(key)}\s*=")
    output: list[str] = []
    replaced = False
    for line in old_text.splitlines():
        if pattern.match(line):
            if not replaced and value is not None:
                output.append(f"{key}={value}")
            replaced = True
            continue
        output.append(line)
    if value is not None and not replaced:
        output.append(f"{key}={value}")

    content = "\n".join(output)
    if output:
        content += "\n"
    _atomic_write_text(path, content, mode=old_mode)


def resolve_data_dir(root: Path) -> Path:
    raw = os.environ.get("DATA_DIR", "").strip()
    if raw:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = root / path
        if path == Path("/app/data") and root != Path("/"):
            path = root / "data"
        return path.resolve(strict=False)
    return (root / "data").resolve(strict=False)


def load_previous_status(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def normalize_events(raw_events: Any) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    if not isinstance(raw_events, list):
        return events
    for item in raw_events[-EVENT_LIMIT:]:
        if not isinstance(item, dict):
            continue
        level = str(item.get("level") or "info").strip().lower()
        if level == "warn":
            level = "warning"
        if level not in {"info", "warning", "error"}:
            level = "info"
        events.append(
            {
                "time": str(item.get("time") or ""),
                "level": level,
                "message": one_line(item.get("message"), 360),
            }
        )
    return events


def append_event(events: list[dict[str, str]], level: str, message: str, when: str) -> None:
    text = one_line(message, 360)
    if events and events[-1].get("level") == level and events[-1].get("message") == text:
        return
    events.append({"time": when, "level": level, "message": text})
    if len(events) > EVENT_LIMIT:
        del events[:-EVENT_LIMIT]


def emit_run_events(
    events: list[dict[str, str]],
    previous: dict[str, Any],
    ctx: ReconcileContext,
    *,
    state: str,
    message: str,
    when: str,
) -> None:
    previous_state = str(previous.get("state") or "")
    if previous_state != state:
        append_event(
            events,
            "info",
            f"状态变化：{previous_state or 'unknown'} -> {state}（{message}）",
            when,
        )

    # Avoid re-emitting the same persistent errors/warnings on every cycle.
    # Every event written by one run shares that run's generated_at timestamp.
    previous_generated_at = previous.get("generated_at")
    previous_run_keys: set[tuple[str, str]] = set()
    if isinstance(previous_generated_at, str):
        for event in normalize_events(previous.get("events")):
            if event["time"] == previous_generated_at:
                previous_run_keys.add((event["level"], event["message"]))

    current_run_keys: set[tuple[str, str]] = set()
    for level, event_message in ctx.pending_events:
        text = one_line(event_message, 360)
        key = (level, text)
        if key in previous_run_keys or key in current_run_keys:
            continue
        current_run_keys.add(key)
        append_event(events, level, text, when)


def load_policy(path: Path) -> tuple[dict[str, Any], list[str]]:
    policy = dict(POLICY_DEFAULTS)
    errors: list[str] = []
    if not path.is_file():
        return policy, errors
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"策略文件无法读取或解析，已使用默认值：{one_line(exc, 120)}")
        return policy, errors
    if not isinstance(raw, dict):
        errors.append("策略文件格式无效，已使用默认值")
        return policy, errors

    policy["enabled"] = _bool_value(raw.get("enabled"), True)
    for key, bounds in POLICY_INT_BOUNDS.items():
        if key in raw:
            policy[key] = _bounded_number_value(raw[key], POLICY_DEFAULTS[key], bounds)
    return policy, errors


def is_rate_limited(previous: dict[str, Any], policy: dict[str, Any], now: datetime) -> bool:
    generated_at = parse_iso_utc(previous.get("generated_at"))
    if generated_at is None:
        return False
    elapsed = (now - generated_at).total_seconds()
    if elapsed < 0:
        return False
    interval = float(policy["check_interval_seconds"])
    return elapsed < interval


@contextlib.contextmanager
def instance_lock(data_dir: Path) -> Iterator[bool]:
    lock_path = data_dir / ".resource-agent.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        yield True
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _run_command(
    args: list[str],
    *,
    timeout: float = 30.0,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> "CommandResult":
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            args=args,
            returncode=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
        )
    except FileNotFoundError:
        return CommandResult(args, 127, "", f"未找到命令：{args[0]}")
    except subprocess.TimeoutExpired:
        return CommandResult(args, 124, "", f"命令超时（{timeout:g}s）：{args[0]}")
    except OSError as exc:
        return CommandResult(args, 126, "", one_line(exc))


class CommandResult:
    def __init__(
        self,
        args: list[str],
        returncode: int,
        stdout: str,
        stderr: str,
    ) -> None:
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def detail(self) -> str:
        combined = self.stderr.strip() or self.stdout.strip()
        if not combined:
            combined = f"退出码 {self.returncode}"
        return one_line(combined, 200)


def read_host_memory() -> tuple[int, int]:
    total = 0
    available = 0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        values: dict[str, int] = {}
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if ":" not in line:
                    continue
                key, rest = line.split(":", 1)
                parts = rest.strip().split()
                if parts and parts[0].isdigit():
                    values[key.strip()] = int(parts[0]) * 1024
        except OSError:
            values = {}
        total = values.get("MemTotal", 0)
        if "MemAvailable" in values:
            available = values["MemAvailable"]
        elif total:
            reclaimable = values.get("SReclaimable", 0)
            available = (
                values.get("MemFree", 0)
                + values.get("Buffers", 0)
                + values.get("Cached", 0)
                + reclaimable
                - values.get("Shmem", 0)
            )

    if total <= 0:
        try:
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            total_pages = int(os.sysconf("SC_PHYS_PAGES"))
            total = max(0, page_size * total_pages)
        except (AttributeError, OSError, ValueError):
            total = 0
        if total <= 0:
            try:
                result = _run_command(["sysctl", "-n", "hw.memsize"], timeout=3)
                if result.ok and result.stdout.strip().isdigit():
                    total = int(result.stdout.strip())
            except Exception:
                total = 0

    if available <= 0 and total > 0:
        try:
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            available_pages = int(os.sysconf("SC_AVPHYS_PAGES"))
            available = max(0, page_size * available_pages)
        except (AttributeError, OSError, ValueError):
            pass
        if available <= 0 and sys.platform == "darwin":
            available = _read_darwin_available_memory()

    available = max(0, min(available, total)) if total > 0 else 0
    return total, available


def _read_darwin_available_memory() -> int:
    result = _run_command(["vm_stat"], timeout=3)
    if not result.ok:
        return 0
    page_size = 4096
    pages = 0
    wanted = {
        "Pages free": 0,
        "Pages inactive": 0,
        "Pages speculative": 0,
        "Pages purgeable": 0,
    }
    for line in result.stdout.splitlines():
        if "page size of" in line:
            match = re.search(r"page size of (\d+) bytes", line)
            if match:
                page_size = int(match.group(1))
            continue
        for key in wanted:
            if line.startswith(key):
                match = re.search(r":\s*(\d+)", line)
                if match:
                    wanted[key] = int(match.group(1))
                break
    pages = sum(wanted.values())
    return max(0, pages * page_size)


def discover_api_base(root: Path) -> str:
    override = os.environ.get("RESOURCE_API_BASE_URL", "").strip()
    if override:
        base = override.rstrip("/")
        if "://" not in base:
            base = "http://" + base
        return base

    env = read_env_values(root / ".env")
    bind_host = env.get("BIND_HOST", "").strip() or "127.0.0.1"
    port_raw = env.get("WEB_PORT", "").strip()
    if port_raw.isdigit() and 1 <= int(port_raw) <= 65535:
        port = int(port_raw)
    else:
        port = 10006
    if bind_host in {"0.0.0.0", "::", "[::]", "*", ""}:
        bind_host = "127.0.0.1"
    if bind_host.startswith("[") and bind_host.endswith("]"):
        host = bind_host
    elif ":" in bind_host:
        host = f"[{bind_host}]"
    else:
        host = bind_host
    return f"http://{host}:{port}"


def resolve_internal_api_token(root: Path) -> str:
    """Resolve the token sent as X-Internal-Token on protected API calls.

    Environment variables take precedence (useful for systemd or manual
    overrides); otherwise fall back to INTERNAL_API_TOKEN in the project .env.
    """

    token = os.environ.get("INTERNAL_API_TOKEN", "").strip()
    if token:
        if len(token) >= 2 and token[0] in {"'", '"'} and token[-1] == token[0]:
            token = token[1:-1].strip()
        if token:
            return token
    env = read_env_values(root / ".env")
    return env.get("INTERNAL_API_TOKEN", "").strip()


class ApiClient:
    def __init__(self, base: str, timeout: float = 3.0, token: str = "") -> None:
        self.base = base
        self.timeout = timeout
        self.token = token.strip()

    def endpoint(self, path: str) -> str:
        base = self.base.rstrip("/")
        clean_path = path.lstrip("/")
        if base.endswith("/api"):
            return f"{base}/{clean_path}"
        return f"{base}/api/{clean_path}"

    def _headers(self, *, auth: bool) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "antigravity-resource-agent/1",
        }
        if auth and self.token:
            headers["X-Internal-Token"] = self.token
        return headers

    def _open(self, url: str, timeout: float, *, auth: bool = False) -> Any:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(
            url,
            headers=self._headers(auth=auth),
            method="GET",
        )
        return opener.open(request, timeout=timeout)

    def get_json(self, path: str) -> tuple[dict[str, Any] | None, str | None]:
        url = self.endpoint(path)
        try:
            with self._open(url, self.timeout, auth=True) as response:
                status = int(getattr(response, "status", 200))
                body = response.read(2 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            return None, f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                return None, "请求超时"
            return None, f"连接失败：{one_line(reason, 120)}"
        except (TimeoutError, socket.timeout):
            return None, "请求超时"
        except (OSError, ValueError) as exc:
            return None, f"连接失败：{one_line(exc, 120)}"
        if status < 200 or status >= 300:
            return None, f"HTTP {status}"
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            return None, f"响应不是有效 JSON：{one_line(exc, 100)}"
        if not isinstance(data, dict):
            return None, "响应 JSON 不是对象"
        return data, None

    def health_ok(self, timeout: float = 2.0) -> bool:
        url = self.endpoint("health")
        try:
            with self._open(url, timeout, auth=False) as response:
                status = int(getattr(response, "status", 200))
                response.read(4096)
                return 200 <= status < 300
        except Exception:
            return False

    def wait_health(self, *, timeout: float, poll: float) -> bool:
        deadline = time.monotonic() + max(0.1, timeout)
        while True:
            remaining = deadline - time.monotonic()
            probe_timeout = min(2.5, max(0.2, remaining))
            if self.health_ok(timeout=probe_timeout):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(max(0.05, min(poll, remaining)))


def parse_shm_gb(raw: str | None, default: float = 4.0) -> int | float:
    if raw is None or not str(raw).strip():
        return display_number(default)
    match = re.fullmatch(
        r"\s*([0-9]+(?:\.[0-9]+)?)\s*([kmgt]?i?b?)?\s*",
        str(raw),
        flags=re.IGNORECASE,
    )
    if not match:
        return display_number(default)
    number = float(match.group(1))
    unit = (match.group(2) or "b").lower()
    factors = {
        "b": 1,
        "k": 1024,
        "kb": 1024,
        "kib": 1024,
        "m": 1024**2,
        "mb": 1024**2,
        "mib": 1024**2,
        "g": 1024**3,
        "gb": 1024**3,
        "gib": 1024**3,
        "t": 1024**4,
        "tb": 1024**4,
        "tib": 1024**4,
    }
    factor = factors.get(unit)
    if factor is None:
        return display_number(default)
    return display_number(number * factor / GIB)


def docker_compose_args(root: Path, *args: str) -> list[str]:
    return [
        "docker",
        "compose",
        "--project-directory",
        str(root),
        "-f",
        str(root / "docker-compose.yml"),
        *args,
    ]


def find_service_container(root: Path, service: str) -> tuple[str | None, str | None]:
    result = _run_command(docker_compose_args(root, "ps", "-q", service), timeout=20)
    if not result.ok:
        return None, f"docker compose ps 失败：{result.detail}"
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        return None, f"未找到 {service} 容器"
    return lines[0], None


def _host_config_memory_from_json(text: str) -> int | None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    item: Any = data[0] if isinstance(data, list) and data else data
    if not isinstance(item, dict):
        return None
    host_config = item.get("HostConfig")
    if not isinstance(host_config, dict):
        return None
    value = host_config.get("Memory")
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return None


def inspect_container_memory(container_id: str) -> tuple[int | None, str | None]:
    result = _run_command(
        ["docker", "inspect", "--format", "{{.HostConfig.Memory}}", container_id],
        timeout=20,
    )
    if result.ok:
        text = result.stdout.strip()
        if text.startswith("[") or text.startswith("{"):
            parsed = _host_config_memory_from_json(text)
            if parsed is not None:
                return parsed, None
        else:
            try:
                return max(0, int(float(text))), None
            except ValueError:
                pass

    fallback = _run_command(["docker", "inspect", container_id], timeout=20)
    if fallback.ok:
        parsed = _host_config_memory_from_json(fallback.stdout)
        if parsed is not None:
            return parsed, None
    detail = result.detail if not result.ok else fallback.detail
    return None, f"docker inspect 失败：{detail}"


def update_container_memory(container_id: str, target_mb: int) -> CommandResult:
    return _run_command(
        ["docker", "update", "--memory", f"{int(target_mb)}m", container_id],
        timeout=30,
    )


def compute_memory_targets(
    policy: dict[str, Any],
    account_count: int,
    host_total_bytes: int,
) -> dict[str, Any]:
    raw_target = (
        int(float(policy["memory_base_mb"]))
        + ((max(0, account_count) + 999) // 1000)
        * int(float(policy["memory_per_1000_accounts_mb"]))
        + int(float(policy["browser_concurrency"]))
        * int(float(policy["browser_memory_mb"]))
    )
    if host_total_bytes > 0:
        budget_mb = int(
            math.floor(
                float(host_total_bytes)
                * float(policy["max_host_memory_percent"])
                / 100.0
                / MIB
            )
        )
    else:
        budget_mb = 0
    budget_mb = max(0, budget_mb)
    target_total = min(raw_target, budget_mb)
    return {
        "raw_target_total_mb": int(raw_target),
        "target_total_mb": int(target_total),
        "budget_mb": int(budget_mb),
        "budget_capped": bool(raw_target > budget_mb),
        "allocations": allocate_service_memory(target_total),
    }


def allocate_service_memory(target_total_mb: int) -> dict[str, int]:
    total = max(0, int(target_total_mb))
    if total == 0:
        return {service: 0 for service in SERVICES}
    if total < MIN_TOTAL_MEMORY_MB:
        backend = int(total * SERVICE_SHARE["backend"])
        postgres = int(total * SERVICE_SHARE["postgres"])
        redis = max(0, total - backend - postgres)
        return {"backend": backend, "postgres": postgres, "redis": redis}

    backend = int(total * SERVICE_SHARE["backend"])
    postgres = int(total * SERVICE_SHARE["postgres"])
    redis = max(0, total - backend - postgres)
    backend = max(SERVICE_MIN_MB["backend"], backend)
    postgres = max(SERVICE_MIN_MB["postgres"], postgres)
    redis = max(SERVICE_MIN_MB["redis"], redis)

    overflow = backend + postgres + redis - total
    if overflow > 0:
        reducible_backend = max(0, backend - SERVICE_MIN_MB["backend"])
        take_backend = min(overflow, reducible_backend)
        backend -= take_backend
        overflow -= take_backend
    if overflow > 0:
        reducible_postgres = max(0, postgres - SERVICE_MIN_MB["postgres"])
        take_postgres = min(overflow, reducible_postgres)
        postgres -= take_postgres
        overflow -= take_postgres
    if overflow > 0:
        reducible_redis = max(0, redis - SERVICE_MIN_MB["redis"])
        take_redis = min(overflow, reducible_redis)
        redis -= take_redis
        overflow -= take_redis
    remainder = total - (backend + postgres + redis)
    if remainder > 0:
        backend += remainder
    return {"backend": backend, "postgres": postgres, "redis": redis}


class ReconcileContext:
    def __init__(
        self,
        root: Path,
        data_dir: Path,
        policy: dict[str, Any],
        previous: dict[str, Any],
        dry_run: bool,
    ) -> None:
        self.root = root
        self.data_dir = data_dir
        self.policy = policy
        self.previous = previous
        self.dry_run = dry_run
        self.actions: list[str] = []
        self.pending_events: list[tuple[str, str]] = []
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.memory_expanded = False
        self.shm_recreated = False
        self.storage_expanded = False
        self.deferred = False
        self.storage_degraded = False

    def add_error(self, message: str, event_message: str | None = None) -> None:
        clean = one_line(message, 240)
        if clean not in self.errors:
            self.errors.append(clean)
        self.pending_events.append(("error", event_message or clean))

    def add_warning(self, message: str, event_message: str | None = None) -> None:
        clean = one_line(message, 240)
        if clean not in self.warnings:
            self.warnings.append(clean)
        self.pending_events.append(("warning", event_message or clean))


def _restore_event_env(root: Path, key: str, value: str | None) -> None:
    set_env_key(root / ".env", key, value)


def reconcile_shm(
    ctx: ReconcileContext,
    api: ApiClient,
    *,
    activity_ok: bool,
    safe_to_recreate: bool,
    activity: dict[str, Any] | None,
) -> tuple[dict[str, Any], bool, bool]:
    env_path = ctx.root / ".env"
    env_values = read_env_values(env_path)
    raw_current = env_values.get("BACKEND_SHM_SIZE")
    current_gb = parse_shm_gb(raw_current, 4.0)
    desired_gb = max(2, int(float(ctx.policy["browser_concurrency"])) + 1)
    status: dict[str, Any] = {
        "current_gb": current_gb,
        "desired_gb": desired_gb,
        "state": "stable",
        "message": "",
    }

    if float(desired_gb) <= float(current_gb) + 1e-9:
        status["message"] = (
            f"Chrome 共享内存当前 {current_gb} GB，已满足目标 {desired_gb} GB"
        )
        return status, False, True

    deploy_lock = os.path.lexists(str(ctx.root / ".deploy.lock"))
    activity_detail = _activity_detail(activity)

    if ctx.dry_run:
        if deploy_lock:
            status["state"] = "recreate_pending"
            status["message"] = (
                f"演练：检测到 .deploy.lock，共享内存扩容 pending（{current_gb} GB -> {desired_gb} GB）"
            )
        elif not activity_ok:
            status["state"] = "recreate_pending"
            status["message"] = "演练：无法确认活动任务状态，共享内存扩容 pending"
        elif not safe_to_recreate:
            status["state"] = "recreate_pending"
            status["message"] = (
                f"演练：{activity_detail or '存在活动任务'}，共享内存扩容 pending，"
                f"等待空闲后重建 backend（{current_gb} GB -> {desired_gb} GB）"
            )
        else:
            status["state"] = "planned"
            status["message"] = (
                f"演练：将把 BACKEND_SHM_SIZE 从 {current_gb} GB 调整为 {desired_gb} GB，"
                "并在空闲窗口重建 backend"
            )
            ctx.actions.append(
                f"[dry-run] BACKEND_SHM_SIZE={desired_gb}g，"
                "docker compose up -d --no-deps --force-recreate backend"
            )
            ctx.pending_events.append(
                (
                    "info",
                    f"演练计划：Chrome 共享内存 {current_gb} GB -> {desired_gb} GB",
                )
            )
        return status, False, True

    if deploy_lock:
        ctx.deferred = True
        status["state"] = "recreate_pending"
        status["message"] = (
            f"检测到 .deploy.lock，共享内存扩容 pending，等待部署完成后重建 backend"
            f"（{current_gb} GB -> {desired_gb} GB）"
        )
        ctx.pending_events.append(
            ("warning", f"共享内存扩容 pending：检测到 .deploy.lock（{desired_gb} GB）")
        )
        return status, False, True

    if not activity_ok:
        ctx.deferred = True
        status["state"] = "recreate_pending"
        status["message"] = (
            "无法确认活动任务状态，共享内存扩容 pending，暂不重建 backend"
            f"（{current_gb} GB -> {desired_gb} GB）"
        )
        ctx.pending_events.append(
            ("warning", "共享内存扩容 pending：活动状态 API 不可用")
        )
        return status, False, True

    if not safe_to_recreate:
        ctx.deferred = True
        status["state"] = "recreate_pending"
        status["message"] = (
            f"{activity_detail or '存在活动任务'}，共享内存扩容 pending，"
            f"等待任务空闲后重建 backend（{current_gb} GB -> {desired_gb} GB）"
        )
        ctx.pending_events.append(
            ("warning", f"共享内存扩容 pending：{activity_detail or '存在活动任务'}")
        )
        return status, False, True

    try:
        set_env_key(env_path, "BACKEND_SHM_SIZE", f"{desired_gb}g")
    except OSError as exc:
        message = f"写入 .env BACKEND_SHM_SIZE 失败：{one_line(exc, 160)}"
        status["state"] = "failed"
        status["message"] = message
        ctx.add_error(message)
        return status, False, True

    compose_cmd = docker_compose_args(
        ctx.root,
        "up",
        "-d",
        "--no-deps",
        "--force-recreate",
        "backend",
    )
    ctx.actions.append(
        f"BACKEND_SHM_SIZE={desired_gb}g: {shlex.join(compose_cmd)}"
    )
    child_env = os.environ.copy()
    child_env.pop("BACKEND_SHM_SIZE", None)
    compose_result = _run_command(
        compose_cmd,
        timeout=120,
        env=child_env,
        cwd=ctx.root,
    )
    if not compose_result.ok:
        rollback_note = ""
        try:
            _restore_event_env(ctx.root, "BACKEND_SHM_SIZE", raw_current)
        except OSError as exc:
            rollback_note = f"；回滚 .env 失败：{one_line(exc, 80)}"
        message = (
            f"重建 backend 以应用共享内存失败：{compose_result.detail}{rollback_note}"
        )
        status["state"] = "failed"
        status["message"] = message
        ctx.add_error(message)
        return status, True, False

    health_timeout = _env_float("RESOURCE_HEALTH_TIMEOUT_SECONDS", 60.0, 0.05)
    health_poll = _env_float("RESOURCE_HEALTH_POLL_SECONDS", 2.0, 0.05)
    if not api.wait_health(timeout=health_timeout, poll=health_poll):
        status["current_gb"] = desired_gb
        status["state"] = "failed"
        status["message"] = (
            f"backend 已按 {desired_gb} GB 共享内存重建，但 /api/health 在 "
            f"{health_timeout:g} 秒内未恢复"
        )
        ctx.add_error(status["message"])
        return status, True, False

    status["current_gb"] = desired_gb
    status["state"] = "recreated"
    status["message"] = (
        f"已将 BACKEND_SHM_SIZE 调整为 {desired_gb} GB，重建 backend 且健康检查通过"
    )
    ctx.shm_recreated = True
    ctx.pending_events.append(
        (
            "info",
            f"Chrome 共享内存已扩容至 {desired_gb} GB，并重建 backend",
        )
    )
    return status, True, True


def _env_float(name: str, default: float, minimum: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value < minimum:
        return default
    return value


def _activity_detail(activity: dict[str, Any] | None) -> str:
    if not isinstance(activity, dict):
        return ""
    parts: list[str] = []
    labels = (
        ("active_task_count", "活动任务"),
        ("queued_count", "排队"),
        ("running_count", "运行中"),
        ("waiting_captcha_count", "等待验证码"),
        ("active_takeover_count", "人工接管"),
    )
    for key, label in labels:
        value = _as_non_negative_int(activity.get(key))
        if value:
            parts.append(f"{label} {value}")
    return "、".join(parts)


def reconcile_memory(
    ctx: ReconcileContext,
    *,
    account_count: int | None,
    host_total_bytes: int,
    allow_updates: bool,
) -> dict[str, Any]:
    targets = compute_memory_targets(ctx.policy, account_count or 0, host_total_bytes)
    raw_target = targets["raw_target_total_mb"]
    target_total = targets["target_total_mb"]
    budget_mb = targets["budget_mb"]
    budget_capped = targets["budget_capped"]
    allocations = targets["allocations"]

    if account_count is None:
        return {
            "raw_target_total_mb": 0,
            "target_total_mb": 0,
            "applied_total_mb": 0,
            "budget_capped": False,
            "state": "degraded",
            "message": "账号数未知，已跳过容器内存调整并保留上次状态",
            "containers": [],
        }

    containers: list[dict[str, Any]] = []
    for service in SERVICES:
        target_mb = int(allocations[service])
        entry: dict[str, Any] = {
            "service": service,
            "container_id": None,
            "current_mb": 0,
            "target_mb": target_mb,
            "target_applied_mb": 0,
            "state": "missing",
            "message": "",
        }
        container_id, lookup_error = find_service_container(ctx.root, service)
        if container_id is None:
            entry["message"] = lookup_error or f"未找到 {service} 容器"
            containers.append(entry)
            ctx.add_error(
                f"未找到 {service} 容器：{entry['message']}",
            )
            continue

        entry["container_id"] = container_id
        current_bytes, inspect_error = inspect_container_memory(container_id)
        if current_bytes is None:
            entry["state"] = "failed"
            entry["message"] = inspect_error or "无法读取容器内存限制"
            containers.append(entry)
            ctx.add_error(f"读取 {service} 内存限制失败：{entry['message']}")
            continue

        current_mb = mib_from_bytes(current_bytes)
        entry["current_mb"] = current_mb
        entry["target_applied_mb"] = current_mb

        if current_bytes == 0:
            entry["state"] = "unmanaged"
            entry["message"] = (
                "容器未设置内存上限（0 表示无限制），保持 unmanaged 状态，不新增限制"
            )
            containers.append(entry)
            continue

        if target_mb <= float(current_mb):
            entry["state"] = "ok"
            if target_mb < float(current_mb):
                entry["message"] = (
                    f"当前上限 {current_mb} MiB 高于目标 {target_mb} MiB，只增不减"
                )
            else:
                entry["message"] = f"当前上限 {current_mb} MiB 已满足目标"
            containers.append(entry)
            continue

        if target_mb <= float(current_mb) + DOCKER_MEMORY_STEP_TOLERANCE_MB:
            entry["state"] = "ok"
            entry["message"] = (
                f"与目标 {target_mb} MiB 的差值不超过 "
                f"{DOCKER_MEMORY_STEP_TOLERANCE_MB} MiB，保持现状"
            )
            containers.append(entry)
            continue

        if not allow_updates:
            entry["state"] = "planned"
            entry["message"] = (
                f"等待 backend 健康恢复后，再提升至 {target_mb} MiB"
            )
            containers.append(entry)
            continue

        if ctx.dry_run:
            entry["state"] = "planned"
            entry["message"] = (
                f"演练：将执行 docker update --memory {target_mb}m（当前 {current_mb} MiB）"
            )
            ctx.actions.append(
                f"[dry-run] docker update --memory {target_mb}m {container_id}"
            )
            ctx.pending_events.append(
                (
                    "info",
                    f"演练计划：{service} 内存 {current_mb} MiB -> {target_mb} MiB",
                )
            )
            containers.append(entry)
            continue

        result = update_container_memory(container_id, target_mb)
        if result.ok:
            entry["state"] = "expanded"
            entry["target_applied_mb"] = target_mb
            entry["message"] = (
                f"已通过 docker update 从 {current_mb} MiB 提升至 {target_mb} MiB"
            )
            ctx.memory_expanded = True
            ctx.actions.append(
                f"docker update --memory {target_mb}m {container_id}"
            )
            ctx.pending_events.append(
                (
                    "info",
                    f"{service} 容器内存已提升：{current_mb} MiB -> {target_mb} MiB",
                )
            )
        else:
            entry["state"] = "failed"
            entry["message"] = f"docker update 失败：{result.detail}"
            ctx.add_error(
                f"{service} 内存提升失败：{result.detail}",
            )
        containers.append(entry)

    applied_total = display_number(
        sum(float(item["target_applied_mb"]) for item in containers)
    )
    states = {item["state"] for item in containers}
    any_failed = bool(states & {"failed", "missing"})
    any_planned = "planned" in states
    any_expanded = "expanded" in states
    if host_total_bytes <= 0:
        memory_state = "degraded"
    elif any_failed:
        memory_state = "degraded"
    elif not allow_updates:
        memory_state = "deferred"
    elif ctx.dry_run and any_planned:
        memory_state = "planned"
    elif any_expanded:
        memory_state = "scaled"
    else:
        memory_state = "ok"

    message = (
        f"目标合计 {target_total} MiB（原始需求 {raw_target} MiB），"
        f"已应用 {applied_total} MiB"
    )
    if budget_capped:
        message += f"；受宿主机预算 {budget_mb} MiB 限制"
    if target_total < MIN_TOTAL_MEMORY_MB:
        message += "；目标低于最小限制之和，已按预算压缩"
    if memory_state == "deferred":
        message = "backend 尚未恢复健康，暂缓应用内存目标；" + message
    elif memory_state == "planned":
        message = "演练模式，未执行内存调整；" + message
    elif memory_state == "degraded":
        message = "部分容器内存目标未能应用；" + message

    return {
        "raw_target_total_mb": raw_target,
        "target_total_mb": target_total,
        "applied_total_mb": applied_total,
        "budget_capped": budget_capped,
        "state": memory_state,
        "message": message,
        "containers": containers,
    }


def _decode_mount_path(value: str) -> str:
    return re.sub(
        r"\\([0-7]{3})",
        lambda match: chr(int(match.group(1), 8)),
        value,
    )


def _path_within_mount(path: str, mountpoint: str) -> bool:
    if mountpoint == "/":
        return path.startswith("/")
    normalized = mountpoint.rstrip("/")
    return path == normalized or path.startswith(normalized + "/")


def read_mount_info(target: Path) -> tuple[str, str, str]:
    target_str = str(target.resolve(strict=False))
    mounts: list[tuple[str, str, str]] = []
    proc_mounts = Path("/proc/mounts")
    if proc_mounts.is_file():
        try:
            for line in proc_mounts.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                parts = line.split()
                if len(parts) < 3:
                    continue
                mounts.append(
                    (
                        _decode_mount_path(parts[0]),
                        _decode_mount_path(parts[1]),
                        parts[2],
                    )
                )
        except OSError:
            mounts = []

    if mounts:
        matches = [
            item
            for item in mounts
            if _path_within_mount(target_str, item[1])
        ]
        if matches:
            source, mountpoint, fs_type = max(
                matches, key=lambda item: len(item[1])
            )
            return mountpoint, source, fs_type

    df_result = _run_command(["df", "-Pk", target_str], timeout=5)
    fallback_source = ""
    fallback_mountpoint = target_str
    if df_result.ok:
        lines = [line for line in df_result.stdout.splitlines() if line.strip()]
        if len(lines) >= 2:
            match = re.match(
                r"^(\S+)\s+\d+\s+\d+\s+\d+\s+\d+%\s+(.*)$",
                lines[-1],
            )
            if match:
                fallback_source = match.group(1)
                fallback_mountpoint = match.group(2).strip()

    fallback_fs = ""
    mount_result = _run_command(["mount"], timeout=5)
    if mount_result.ok:
        candidates: list[tuple[int, str, str, str]] = []
        for line in mount_result.stdout.splitlines():
            if " on " not in line:
                continue
            source, rest = line.split(" on ", 1)
            if " type " in rest:
                mountpoint, after_type = rest.split(" type ", 1)
                fs_type = after_type.split(None, 1)[0]
            else:
                before_options = rest.rsplit(" (", 1)
                mountpoint = before_options[0]
                options = before_options[1].rstrip(")") if len(before_options) > 1 else ""
                fs_type = options.split(",", 1)[0].strip()
            mountpoint = mountpoint.strip()
            if _path_within_mount(target_str, mountpoint):
                candidates.append((len(mountpoint), mountpoint, source.strip(), fs_type))
        if candidates:
            _, mounted_at, mount_source, fallback_fs = max(
                candidates, key=lambda x: x[0]
            )
            if not fallback_source:
                fallback_source = mount_source
            if fallback_mountpoint == target_str:
                fallback_mountpoint = mounted_at
    return fallback_mountpoint, fallback_source, fallback_fs


def _filesystem_entry_template(name: str, path: str) -> dict[str, Any]:
    return {
        "name": name,
        "path": path,
        "mountpoint": "",
        "source": "",
        "fs_type": "",
        "total_bytes": 0,
        "used_bytes": 0,
        "free_bytes": 0,
        "used_percent": 0.0,
        "status": "unknown",
        "expanded": False,
        "added_bytes": 0,
        "message": "",
    }


def probe_filesystem(name: str, path: Path) -> dict[str, Any]:
    entry = _filesystem_entry_template(name, str(path))
    if not path.exists():
        entry["status"] = "missing"
        entry["message"] = "路径不存在"
        return entry

    resolved = path.resolve(strict=False)
    try:
        usage = shutil.disk_usage(str(resolved))
    except OSError as exc:
        entry["status"] = "failed"
        entry["message"] = f"无法读取磁盘容量：{one_line(exc, 120)}"
        return entry

    total = max(0, int(usage.total))
    used = max(0, int(usage.used))
    free = max(0, int(usage.free))
    percent = round((used / total) * 100.0, 2) if total > 0 else 0.0
    mountpoint, source, fs_type = read_mount_info(resolved)
    entry.update(
        {
            "mountpoint": mountpoint,
            "source": source,
            "fs_type": fs_type,
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
            "used_percent": percent,
            "status": "ok",
            "message": "使用率低于扩容水位",
        }
    )
    return entry


class ExpansionPlan:
    def __init__(
        self,
        strategy: str,
        commands: list[list[str]],
        description: str,
        estimated_added_bytes: int = 0,
    ) -> None:
        self.strategy = strategy
        self.commands = commands
        self.description = description
        self.estimated_added_bytes = estimated_added_bytes


def _is_lvm_source(source: str) -> bool:
    if source.startswith("/dev/mapper/"):
        return True
    if source.startswith(("/dev/disk/", "/dev/md/", "/dev/mapper/")):
        return False
    return re.match(r"^/dev/[^/]+/[^/]+$", source) is not None


def _split_partition_device(source: str) -> tuple[str, str] | None:
    patterns = (
        r"^(/dev/(?:nvme\d+n\d+|mmcblk\d+|loop\d+))p(\d+)$",
        r"^(/dev/(?:sd|vd|xvd|hd)[a-z]+)(\d+)$",
        r"^(/dev/cciss/c\d+d\d+)p(\d+)$",
    )
    for pattern in patterns:
        match = re.match(pattern, source)
        if match:
            return match.group(1), match.group(2)
    return None


def _expansion_steps(
    total_bytes: int,
    used_bytes: int,
    target_percent: float,
    step_gb: int,
) -> int:
    if target_percent <= 0 or total_bytes <= 0:
        return 1
    target_total = float(used_bytes) * 100.0 / float(target_percent)
    needed = max(0.0, target_total - float(total_bytes))
    step_bytes = max(1, int(step_gb)) * GIB
    return max(1, int(math.ceil(needed / float(step_bytes))))


def build_expansion_plan(
    entry: dict[str, Any],
    policy: dict[str, Any],
) -> tuple[ExpansionPlan | None, str | None]:
    source = str(entry.get("source") or "").strip()
    fs_type = str(entry.get("fs_type") or "").strip().lower()
    mountpoint = str(entry.get("mountpoint") or entry.get("path") or "/").strip()
    step_gb = max(1, int(float(policy["disk_expand_step_gb"])))
    steps = _expansion_steps(
        int(entry.get("total_bytes") or 0),
        int(entry.get("used_bytes") or 0),
        float(policy["disk_target_percent"]),
        step_gb,
    )

    if _is_lvm_source(source):
        if fs_type and fs_type not in {"ext2", "ext3", "ext4", "xfs"}:
            return None, f"LVM 文件系统 {fs_type} 不在 --resizefs 支持范围内"
        if shutil.which("lvextend") is None:
            return None, f"检测到 LVM 卷 {source}，但系统缺少 lvextend"
        extend_gb = steps * step_gb
        command = [
            "lvextend",
            "-L",
            f"+{extend_gb}G",
            "--resizefs",
            source,
        ]
        return (
            ExpansionPlan(
                strategy="lvm",
                commands=[command],
                description=(
                    f"LVM 在线扩容 {source}：+{extend_gb}G，自动扩展文件系统"
                ),
                estimated_added_bytes=extend_gb * GIB,
            ),
            None,
        )

    partition = _split_partition_device(source)
    if partition is None:
        if not source:
            reason = "无法识别挂载源设备"
        else:
            reason = f"挂载源 {source} 不是受支持的 LVM 卷或分区设备"
        return None, reason

    disk, part_number = partition
    if fs_type in {"ext2", "ext3", "ext4"}:
        fs_tool = "resize2fs"
        fs_command = ["resize2fs", source]
    elif fs_type == "xfs":
        fs_tool = "xfs_growfs"
        fs_command = ["xfs_growfs", mountpoint]
    else:
        return None, f"文件系统 {fs_type or '未知'} 不支持 growpart 自动扩容"

    missing = [tool for tool in ("growpart", fs_tool) if shutil.which(tool) is None]
    if missing:
        return None, f"缺少扩容工具：{', '.join(missing)}"

    return (
        ExpansionPlan(
            strategy="partition",
            commands=[
                ["growpart", disk, part_number],
                fs_command,
            ],
            description=(
                f"分区 {source} 扩容（目标至少 +{steps * step_gb}G；"
                "需底层云盘/磁盘已有可用空间）并扩展文件系统"
            ),
            estimated_added_bytes=steps * step_gb * GIB,
        ),
        None,
    )


def execute_expansion_plan(
    plan: ExpansionPlan,
) -> tuple[bool, bool, list[str], str]:
    timeout = _env_float("RESOURCE_STORAGE_COMMAND_TIMEOUT_SECONDS", 300.0, 1.0)
    executed: list[str] = []
    saw_nochange = False
    for command in plan.commands:
        result = _run_command(command, timeout=timeout)
        command_text = shlex.join(command)
        if result.ok:
            executed.append(command_text)
            continue
        combined = f"{result.stdout}\n{result.stderr}".lower()
        if command[0] == "growpart" and result.returncode == 1 and "nochange" in combined:
            saw_nochange = True
            executed.append(command_text)
            continue
        return (
            False,
            saw_nochange,
            executed,
            f"{command_text} 失败：{result.detail}",
        )
    return True, saw_nochange, executed, ""


def reconcile_storage(ctx: ReconcileContext) -> dict[str, Any]:
    policy = ctx.policy
    high = float(policy["disk_high_watermark_percent"])
    target = float(policy["disk_target_percent"])
    step_gb = float(policy["disk_expand_step_gb"])
    entries = [
        probe_filesystem("data", ctx.data_dir),
        probe_filesystem("docker", DOCKER_DATA_PATH),
    ]

    status_by_mount: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for entry in entries:
        if entry["status"] == "missing":
            continue
        mountpoint = entry["mountpoint"] or entry["path"]
        previous_mount_result = status_by_mount.get(mountpoint)
        if previous_mount_result is not None:
            first_entry, first_result = previous_mount_result
            entry["status"] = first_result["status"]
            entry["expanded"] = bool(first_result.get("expanded"))
            entry["added_bytes"] = 0
            entry["message"] = (
                f"与 {first_entry['name']} 位于同一挂载点 {mountpoint}，"
                f"本轮已由其处理：{first_result.get('message', '')}"
            )
            continue

        if entry["status"] != "ok":
            ctx.add_error(
                f"{entry['name']} 文件系统状态异常：{entry['message']}",
            )
            status_by_mount[mountpoint] = (entry, entry)
            continue

        if entry["used_percent"] < high:
            entry["status"] = "ok"
            entry["message"] = (
                f"使用率 {entry['used_percent']}% 低于高水位 {display_number(high)}%"
            )
            status_by_mount[mountpoint] = (entry, entry)
            continue

        if target >= high:
            entry["status"] = "failed"
            entry["message"] = (
                f"策略无效：目标水位 {display_number(target)}% 必须低于扩容水位 "
                f"{display_number(high)}%，已拒绝扩容"
            )
            ctx.storage_degraded = True
            ctx.add_error(entry["message"])
            status_by_mount[mountpoint] = (entry, entry)
            continue

        plan, unsupported_reason = build_expansion_plan(entry, policy)
        if plan is None:
            entry["status"] = "unsupported"
            entry["message"] = (
                f"使用率 {entry['used_percent']}% 达到高水位 {display_number(high)}%，"
                f"但无法自动扩容：{unsupported_reason}"
            )
            ctx.add_warning(
                f"{entry['name']} 文件系统不支持自动扩容：{unsupported_reason}",
                entry["message"],
            )
            if not ctx.dry_run:
                ctx.storage_degraded = True
            status_by_mount[mountpoint] = (entry, entry)
            continue

        command_texts = [shlex.join(command) for command in plan.commands]
        if ctx.dry_run:
            entry["status"] = "planned"
            entry["message"] = f"演练：{plan.description}；命令：{' ; '.join(command_texts)}"
            for text_command in command_texts:
                ctx.actions.append(f"[dry-run] {text_command}")
            ctx.pending_events.append(
                (
                    "info",
                    f"演练计划：{entry['name']} 文件系统扩容（{plan.strategy}）",
                )
            )
            status_by_mount[mountpoint] = (entry, entry)
            continue

        old_total = int(entry["total_bytes"])
        old_used = int(entry["used_bytes"])
        ok, saw_nochange, executed, error = execute_expansion_plan(plan)
        for text_command in executed:
            ctx.actions.append(text_command)
        if not ok:
            entry["status"] = "failed"
            entry["message"] = error
            ctx.add_error(
                f"{entry['name']} 文件系统扩容失败：{error}",
            )
            status_by_mount[mountpoint] = (entry, entry)
            continue

        refreshed = probe_filesystem(entry["name"], Path(entry["path"]))
        new_total = old_total
        if refreshed["status"] == "ok":
            new_total = int(refreshed["total_bytes"])
            entry["total_bytes"] = refreshed["total_bytes"]
            entry["used_bytes"] = refreshed["used_bytes"]
            entry["free_bytes"] = refreshed["free_bytes"]
            entry["used_percent"] = refreshed["used_percent"]
        added = max(0, new_total - old_total)
        if added == 0 and saw_nochange:
            entry["status"] = "failed"
            entry["expanded"] = False
            entry["added_bytes"] = 0
            entry["message"] = (
                "growpart 返回 NOCHANGE，分区没有可扩展空间；请先扩容底层云盘/磁盘"
            )
            ctx.add_error(
                f"{entry['name']} 文件系统未扩容：{entry['message']}",
            )
            status_by_mount[mountpoint] = (entry, entry)
            continue

        entry["status"] = "expanded"
        entry["expanded"] = True
        entry["added_bytes"] = added
        entry["message"] = f"{plan.description}；扩容命令已执行"
        if added > 0:
            entry["message"] += f"，实测容量增加 {readable_bytes(added)}"
        elif saw_nochange:
            entry["message"] += "（growpart 返回 NOCHANGE，请检查底层磁盘容量）"
        else:
            entry["message"] += "（容量变化将在下一轮巡检刷新）"
        ctx.storage_expanded = True
        ctx.pending_events.append(
            (
                "info",
                f"{entry['name']} 文件系统已执行扩容：{plan.description}",
            )
        )
        status_by_mount[mountpoint] = (entry, entry)

    statuses = [entry["status"] for entry in entries]
    expanded_count = sum(1 for item in entries if item["expanded"])
    planned_count = statuses.count("planned")
    failed_count = statuses.count("failed")
    unsupported_count = statuses.count("unsupported")
    missing_count = statuses.count("missing")

    if failed_count:
        state = "failed"
        message = f"{failed_count} 个文件系统扩容失败"
    elif unsupported_count:
        state = "unsupported"
        message = f"{unsupported_count} 个文件系统达到水位但当前不支持自动扩容"
    elif expanded_count:
        state = "expanded"
        message = f"已扩容 {expanded_count} 个文件系统"
    elif planned_count:
        state = "planned"
        message = f"演练：计划扩容 {planned_count} 个文件系统"
    else:
        state = "ok"
        if missing_count == len(entries):
            message = "未找到可采集的文件系统路径"
        elif missing_count:
            message = (
                f"已检查 {len(entries) - missing_count} 个文件系统，"
                "使用率均低于扩容水位"
            )
        else:
            message = "磁盘使用率均低于扩容水位"

    if expanded_count and (failed_count or unsupported_count):
        message += f"（另有 {failed_count + unsupported_count} 个需要关注）"
    return {
        "state": state,
        "message": message,
        "high_watermark_percent": display_number(high),
        "target_percent": display_number(target),
        "expand_step_gb": display_number(step_gb),
        "filesystems": entries,
    }


def _empty_storage(policy: dict[str, Any], state: str, message: str) -> dict[str, Any]:
    return {
        "state": state,
        "message": message,
        "high_watermark_percent": display_number(
            float(policy["disk_high_watermark_percent"])
        ),
        "target_percent": display_number(float(policy["disk_target_percent"])),
        "expand_step_gb": display_number(float(policy["disk_expand_step_gb"])),
        "filesystems": [],
    }


def _host_status(
    total_bytes: int,
    available_bytes: int,
    policy: dict[str, Any],
    host_memory_error: str | None,
) -> dict[str, Any]:
    used_percent = 0.0
    if total_bytes > 0:
        used_percent = round(
            ((total_bytes - available_bytes) / total_bytes) * 100.0, 2
        )
    budget_mb = 0
    if total_bytes > 0:
        budget_mb = int(
            math.floor(
                float(total_bytes)
                * float(policy["max_host_memory_percent"])
                / 100.0
                / MIB
            )
        )
    return {
        "total_bytes": int(total_bytes),
        "available_bytes": int(available_bytes),
        "used_percent": used_percent,
        "memory_budget_bytes": int(budget_mb * MIB),
        "memory_percent_limit": display_number(
            float(policy["max_host_memory_percent"])
        ),
    }


def _empty_memory(message: str, state: str = "standby") -> dict[str, Any]:
    return {
        "raw_target_total_mb": 0,
        "target_total_mb": 0,
        "applied_total_mb": 0,
        "budget_capped": False,
        "state": state,
        "message": message,
        "containers": [],
    }


def _empty_shm(policy: dict[str, Any], root: Path, state: str, message: str) -> dict[str, Any]:
    env_values = read_env_values(root / ".env")
    current_gb = parse_shm_gb(env_values.get("BACKEND_SHM_SIZE"), 4.0)
    desired_gb = max(2, int(float(policy["browser_concurrency"])) + 1)
    return {
        "current_gb": current_gb,
        "desired_gb": desired_gb,
        "state": state,
        "message": message,
    }


def _global_message(
    state: str,
    ctx: ReconcileContext,
    shm: dict[str, Any],
    *,
    account_count: int | None,
) -> str:
    if state == "standby":
        return "资源策略已禁用，宿主机代理待命"
    if state == "degraded":
        parts = list(ctx.errors)
        if ctx.storage_degraded and ctx.warnings:
            parts.extend(ctx.warnings)
        if not parts:
            parts = list(ctx.warnings)
        if not parts:
            return "部分资源状态异常，需要检查"
        return one_line("；".join(parts[:3]), 480)
    if state == "dry_run":
        planned = sum(1 for action in ctx.actions if action.startswith("[dry-run]"))
        if planned:
            return f"演练完成：计划执行 {planned} 项操作，未修改容器、磁盘或 .env"
        if shm.get("state") == "recreate_pending":
            return f"演练完成，未执行变更；{shm.get('message', '')}"
        return "演练完成，未执行任何变更"
    if state == "expanded":
        parts = ["已自动扩容宿主机文件系统"]
        if ctx.memory_expanded:
            parts.append("并提升容器内存上限")
        if ctx.shm_recreated:
            parts.append("并重建 backend 应用共享内存")
        if shm.get("state") == "recreate_pending":
            parts.append("；共享内存扩容 pending，等待空闲窗口")
        return "，".join(parts)
    if state == "scaled":
        parts = []
        if ctx.memory_expanded:
            parts.append("已提升容器内存上限")
        if ctx.shm_recreated:
            parts.append("已重建 backend 并应用新的共享内存容量")
        if shm.get("state") == "recreate_pending":
            parts.append("共享内存扩容 pending，等待空闲窗口")
        return "，".join(parts) or "容器资源已调整"
    if state == "deferred":
        return shm.get("message") or "等待活动任务结束或部署完成后再扩容"
    if account_count is None:
        return "资源巡检完成，但未能读取账号数"
    return "资源容量充足，无需调整"


def _determine_state(ctx: ReconcileContext) -> str:
    if not bool(ctx.policy["enabled"]):
        return "standby"
    if ctx.errors or (ctx.storage_degraded and not ctx.dry_run):
        return "degraded"
    if ctx.dry_run:
        return "dry_run"
    if ctx.storage_expanded:
        return "expanded"
    if ctx.memory_expanded or ctx.shm_recreated:
        return "scaled"
    if ctx.deferred:
        return "deferred"
    return "healthy"


def reconcile(root: Path, data_dir: Path, *, dry_run: bool, mode: str, previous: dict[str, Any]) -> dict[str, Any]:
    policy, policy_errors = load_policy(data_dir / "resource-policy.json")
    ctx = ReconcileContext(
        root=root,
        data_dir=data_dir,
        policy=policy,
        previous=previous,
        dry_run=dry_run,
    )
    for error in policy_errors:
        ctx.add_error(error)

    host_total, host_available = read_host_memory()
    host_memory_error = "无法读取宿主机总内存" if host_total <= 0 else None
    if host_memory_error:
        ctx.add_error(host_memory_error)
    host = _host_status(host_total, host_available, policy, host_memory_error)

    previous_accounts = _as_non_negative_int(previous.get("account_count"))
    account_count: int | None = previous_accounts

    if not bool(policy["enabled"]):
        memory = _empty_memory("资源策略已禁用")
        shm = _empty_shm(policy, root, "disabled", "资源策略已禁用")
        storage = _empty_storage(policy, "disabled", "资源策略已禁用")
        events = normalize_events(previous.get("events"))
        state = "standby"
        message = _global_message(state, ctx, shm, account_count=account_count)
        now = utc_now()
        when = to_iso_utc(now)
        emit_run_events(
            events,
            previous,
            ctx,
            state=state,
            message=message,
            when=when,
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "mode": mode,
            "state": state,
            "message": message,
            "hostname": socket.gethostname(),
            "generated_at": when,
            "next_check_at": to_iso_utc(
                now + timedelta(seconds=float(policy["check_interval_seconds"]))
            ),
            "account_count": account_count,
            "dry_run": bool(dry_run),
            "host": host,
            "memory": memory,
            "shm": shm,
            "storage": storage,
            "actions": [],
            "events": events,
        }

    api_base = discover_api_base(root)
    api = ApiClient(api_base, token=resolve_internal_api_token(root))

    summary, summary_error = api.get_json("dashboard/summary")
    if summary is not None:
        parsed_accounts = _as_non_negative_int(summary.get("total_accounts"))
        if parsed_accounts is not None:
            account_count = parsed_accounts
        else:
            summary_error = "dashboard/summary 缺少 total_accounts"

    activity, activity_error = api.get_json("resources/activity")
    activity_ok = activity is not None
    safe_to_recreate = bool(
        activity_ok and activity.get("safe_to_recreate") is True
    )

    if summary_error:
        suffix = (
            f"，沿用上次账号数 {account_count}"
            if account_count is not None
            else "，账号数未知"
        )
        ctx.add_error(
            f"Dashboard API 不可用（{api.endpoint('dashboard/summary')}）：{summary_error}{suffix}"
        )
    if activity_error:
        ctx.add_error(
            f"活动状态 API 不可用（{api.endpoint('resources/activity')}）：{activity_error}"
        )

    shm, shm_attempted, shm_ok = reconcile_shm(
        ctx,
        api,
        activity_ok=activity_ok,
        safe_to_recreate=safe_to_recreate,
        activity=activity,
    )
    memory = reconcile_memory(
        ctx,
        account_count=account_count,
        host_total_bytes=host_total,
        allow_updates=not shm_attempted or shm_ok,
    )
    storage = reconcile_storage(ctx)

    state = _determine_state(ctx)
    message = _global_message(state, ctx, shm, account_count=account_count)
    now = utc_now()
    when = to_iso_utc(now)
    events = normalize_events(previous.get("events"))
    emit_run_events(
        events,
        previous,
        ctx,
        state=state,
        message=message,
        when=when,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "state": state,
        "message": message,
        "hostname": socket.gethostname(),
        "generated_at": when,
        "next_check_at": to_iso_utc(
            now + timedelta(seconds=float(policy["check_interval_seconds"]))
        ),
        "account_count": account_count,
        "dry_run": bool(dry_run),
        "host": host,
        "memory": memory,
        "shm": shm,
        "storage": storage,
        "actions": ctx.actions,
        "events": events,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Antigravity host resource autoscaling agent"
    )
    parser.add_argument(
        "--root",
        default=str(default_root),
        help="Repository root containing docker-compose.yml and .env",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only report planned changes; never mutate .env, containers, or disks",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore the policy check interval and reconcile immediately",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one reconciliation and exit (the default)",
    )
    return parser.parse_args(argv)


def _agent_mode(dry_run: bool) -> str:
    if dry_run:
        return "dry_run"
    if os.environ.get("INVOCATION_ID") or os.environ.get("JOURNAL_STREAM"):
        return "systemd"
    return "manual"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"[resource-agent] 仓库目录不存在：{root}", file=sys.stderr)
        return 1

    data_dir = resolve_data_dir(root)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[resource-agent] 无法创建数据目录 {data_dir}：{exc}", file=sys.stderr)
        return 1

    status_path = data_dir / "resource-status.json"
    trigger_path = data_dir / "resource-reconcile.trigger"
    policy_path = data_dir / "resource-policy.json"
    mode = _agent_mode(bool(args.dry_run))
    now = utc_now()

    try:
        with instance_lock(data_dir) as acquired:
            if not acquired:
                print("[resource-agent] 已有另一个资源代理实例在运行，跳过本轮")
                return 0

            policy, _ = load_policy(policy_path)
            previous = load_previous_status(status_path)
            trigger_present = trigger_path.is_file()
            if (
                not args.force
                and not trigger_present
                and is_rate_limited(previous, policy, now)
            ):
                interval = int(float(policy["check_interval_seconds"]))
                print(
                    f"[resource-agent] 距上次巡检不足 {interval} 秒，跳过本轮"
                )
                return 0

            status = reconcile(
                root,
                data_dir,
                dry_run=bool(args.dry_run),
                mode=mode,
                previous=previous,
            )
            _atomic_write_text(
                status_path,
                json.dumps(status, ensure_ascii=False, indent=2) + "\n",
                mode=0o644,
            )
            if trigger_present:
                with contextlib.suppress(OSError):
                    trigger_path.unlink()
    except Exception as exc:
        print(f"[resource-agent] 执行失败：{one_line(exc, 240)}", file=sys.stderr)
        return 1

    print(
        f"[resource-agent] state={status['state']} mode={status['mode']} "
        f"actions={len(status['actions'])} status={status_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
