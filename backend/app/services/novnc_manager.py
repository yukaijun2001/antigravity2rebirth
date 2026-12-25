from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse

from app.config import get_settings


def build_novnc_url(public_base_url: str, ws_port: int) -> str:
    """
    Build the browser URL for a noVNC display slot.

    Two deployment layouts are supported:
    - Direct websockify port (e.g. http://server:6080): ws_port matches the URL port.
    - Single-port reverse proxy (e.g. http://server:10006): noVNC is proxied by the
      frontend Nginx under /novnc/<ws_port>/ so only the console port must be opened.

    The reverse-proxy mode deliberately returns a root-relative URL. The browser then
    resolves it against the origin that actually served the console, so a server
    configured as 127.0.0.1 still works when operators open it through a LAN IP,
    public IP or domain name.
    """
    parsed = urlparse(public_base_url.strip().rstrip("/"))
    scheme = parsed.scheme or "http"
    netloc = parsed.netloc or parsed.hostname or "127.0.0.1"
    base_path = parsed.path.rstrip("/")

    if parsed.port == ws_port:
        return (
            f"{scheme}://{netloc}{base_path}/vnc.html"
            f"?autoconnect=1&resize=scale&reconnect=1"
        )

    prefix = f"{base_path}/novnc/{ws_port}"
    # noVNC 前端会拼接 "'/' + path"，因此 query 中的 path 不能以 "/" 开头。
    ws_path = quote(f"{prefix}/websockify".lstrip("/"), safe="/")
    return (
        f"{prefix}/vnc.html"
        f"?autoconnect=1&resize=scale&reconnect=1&path={ws_path}"
    )


def _wait_for_tcp_port(port: int, timeout_seconds: float = 5.0) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.1)
    return False


@dataclass
class DisplaySlot:
    slot_index: int
    display_num: int
    vnc_port: int
    ws_port: int
    novnc_url: str | None = None
    xvfb_proc: subprocess.Popen | None = None
    x11vnc_proc: subprocess.Popen | None = None
    websockify_proc: subprocess.Popen | None = None
    uses_virtual_display: bool = False

    @property
    def display_env(self) -> str | None:
        if self.uses_virtual_display:
            return f":{self.display_num}"
        return os.environ.get("DISPLAY")


@dataclass
class ActiveTakeoverHandle:
    takeover_id: int
    account_id: int
    event: threading.Event = field(default_factory=threading.Event)
    decision: str = "waiting"  # waiting | resume | cancel


class NoVncManager:
    """
    Manages Linux Xvfb + x11vnc + websockify/noVNC display slots for Docker production
    and tracks live manual takeover handles so operators can solve CAPTCHA in the exact
    same Chrome session, proxy, and cookie jar, then resume execution from React.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used_slots: set[int] = set()
        self._takeovers: dict[int, ActiveTakeoverHandle] = {}

    def _has_linux_vnc_stack(self) -> bool:
        return (
            platform.system().lower() == "linux"
            and shutil.which("Xvfb") is not None
        )

    def acquire_display_slot(self, public_base_url: str | None = None) -> DisplaySlot:
        settings = get_settings()
        base_url = (public_base_url or settings.novnc_public_base_url).rstrip("/")
        with self._lock:
            slot_index = None
            for idx in range(settings.novnc_max_slots):
                if idx not in self._used_slots:
                    slot_index = idx
                    self._used_slots.add(idx)
                    break
            if slot_index is None:
                raise RuntimeError("No available Xvfb/noVNC display slots")

        display_num = settings.novnc_display_start + slot_index
        vnc_port = settings.novnc_vnc_port_start + slot_index
        ws_port = settings.novnc_ws_port_start + slot_index

        slot = DisplaySlot(
            slot_index=slot_index,
            display_num=display_num,
            vnc_port=vnc_port,
            ws_port=ws_port,
        )

        if self._has_linux_vnc_stack():
            try:
                slot.xvfb_proc = subprocess.Popen(
                    [
                        "Xvfb",
                        f":{display_num}",
                        "-screen",
                        "0",
                        "1365x900x24",
                        "-ac",
                        "+extension",
                        "RANDR",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(0.4)
                slot.uses_virtual_display = True
                # Start x11vnc + websockify immediately or lazily; starting lazily saves CPU when no CAPTCHA occurs.
            except Exception:
                self.release_display_slot(slot)
                raise
        else:
            # macOS / local desktop development: headed Chrome opens on host desktop directly.
            slot.novnc_url = None

        return slot

    def expose_novnc(self, slot: DisplaySlot, public_base_url: str | None = None) -> str | None:
        """Attach x11vnc + websockify/noVNC to an active Xvfb display when manual takeover is needed."""
        settings = get_settings()
        base_url = (public_base_url or settings.novnc_public_base_url).rstrip("/")

        if not slot.uses_virtual_display:
            # Local desktop mode: Chrome window is already visible on host display.
            slot.novnc_url = None
            return None

        if slot.x11vnc_proc is None and shutil.which("x11vnc"):
            slot.x11vnc_proc = subprocess.Popen(
                [
                    "x11vnc",
                    "-display",
                    f":{slot.display_num}",
                    "-rfbport",
                    str(slot.vnc_port),
                    "-forever",
                    "-shared",
                    "-nopw",
                    "-quiet",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _wait_for_tcp_port(slot.vnc_port, timeout_seconds=5.0)

        novnc_web_dir = "/usr/share/novnc"
        websockify_bin = shutil.which("websockify")
        if slot.websockify_proc is None and websockify_bin and os.path.isdir(novnc_web_dir):
            slot.websockify_proc = subprocess.Popen(
                [
                    websockify_bin,
                    "--web",
                    novnc_web_dir,
                    f"0.0.0.0:{slot.ws_port}",
                    f"127.0.0.1:{slot.vnc_port}",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _wait_for_tcp_port(slot.ws_port, timeout_seconds=5.0)

        slot.novnc_url = build_novnc_url(base_url, slot.ws_port)
        return slot.novnc_url

    def release_display_slot(self, slot: DisplaySlot) -> None:
        for proc in (slot.websockify_proc, slot.x11vnc_proc, slot.xvfb_proc):
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        with self._lock:
            self._used_slots.discard(slot.slot_index)

    def register_takeover(self, takeover_id: int, account_id: int) -> ActiveTakeoverHandle:
        handle = ActiveTakeoverHandle(takeover_id=takeover_id, account_id=account_id)
        with self._lock:
            self._takeovers[takeover_id] = handle
        return handle

    def resolve_takeover(self, takeover_id: int, decision: str) -> bool:
        with self._lock:
            handle = self._takeovers.get(takeover_id)
        if handle is None:
            return False
        handle.decision = decision
        handle.event.set()
        return True

    def unregister_takeover(self, takeover_id: int) -> None:
        with self._lock:
            self._takeovers.pop(takeover_id, None)


_novnc_manager: NoVncManager | None = None


def get_novnc_manager() -> NoVncManager:
    global _novnc_manager
    if _novnc_manager is None:
        _novnc_manager = NoVncManager()
    return _novnc_manager
