from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests as curl_requests
from sqlalchemy.orm import Session

from app.crypto import get_vault
from app.models import Account, ProxyEndpoint, ProxyStatus, utcnow


def parse_proxy_url(raw_url: str) -> dict[str, Any]:
    cleaned = raw_url.strip()
    if "://" not in cleaned:
        # Support host:port:user:pass or host:port shorthand
        parts = cleaned.split(":")
        if len(parts) == 2 and parts[1].isdigit():
            cleaned = f"http://{parts[0]}:{parts[1]}"
        elif len(parts) == 4 and parts[1].isdigit():
            cleaned = f"http://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
        else:
            cleaned = f"http://{cleaned}"

    parsed = urlparse(cleaned)
    if not parsed.hostname or not parsed.port:
        raise ValueError(f"Invalid proxy URL: {raw_url}")

    protocol = (parsed.scheme or "http").lower()
    if protocol not in ("http", "https", "socks5", "socks5h", "socks4"):
        raise ValueError(f"Unsupported proxy scheme: {protocol}")

    masked_auth = f"{parsed.username}:***@" if parsed.username else ""
    masked = f"{protocol}://{masked_auth}{parsed.hostname}:{parsed.port}"
    return {
        "normalized": cleaned,
        "masked": masked,
        "protocol": protocol,
        "host": parsed.hostname,
        "port": parsed.port,
        "username": parsed.username,
        "password": parsed.password,
    }


def resolve_account_proxy(account: Account, global_cfg: dict[str, Any]) -> tuple[str | None, str, int | None]:
    """
    Return (proxy_url, proxy_masked_label, proxy_id).
    Sticky priority: account custom_proxy -> account bound ProxyEndpoint -> global default_proxy_url -> server direct egress.
    """
    vault = get_vault()
    if account.custom_proxy_encrypted:
        decrypted = vault.decrypt(account.custom_proxy_encrypted)
        if decrypted:
            return decrypted, account.custom_proxy_masked or "custom-proxy", None

    if account.proxy and account.proxy.enabled:
        decrypted = vault.decrypt(account.proxy.proxy_url_encrypted)
        if decrypted:
            return decrypted, account.proxy.proxy_url_masked, account.proxy.id

    default_proxy = (global_cfg.get("default_proxy_url") or "").strip()
    if default_proxy:
        parsed = parse_proxy_url(default_proxy)
        return parsed["normalized"], f"default:{parsed['masked']}", None

    return None, "direct (server egress)", None


def assign_least_loaded_proxy(db: Session) -> ProxyEndpoint | None:
    proxies = (
        db.query(ProxyEndpoint)
        .filter(ProxyEndpoint.enabled.is_(True))
        .order_by(ProxyEndpoint.id.asc())
        .all()
    )
    candidates: list[tuple[int, ProxyEndpoint]] = []
    for proxy in proxies:
        bound_count = db.query(Account).filter(Account.proxy_id == proxy.id).count()
        if bound_count < proxy.max_accounts:
            candidates.append((bound_count, proxy))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1].id))
    return candidates[0][1]


def check_proxy_health(proxy_url: str | None, timeout_seconds: int = 12) -> dict[str, Any]:
    proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None
    started = time.perf_counter()
    endpoints = [
        "https://api.ipify.org?format=json",
        "https://ifconfig.me/ip",
    ]
    last_err = None
    for url in endpoints:
        try:
            resp = curl_requests.get(
                url,
                proxies=proxies,
                timeout=timeout_seconds,
                impersonate="chrome",
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code == 200:
                text = resp.text.strip()
                if text.startswith("{"):
                    ip = resp.json().get("ip")
                else:
                    ip = text.splitlines()[0].strip()
                return {
                    "ok": True,
                    "egress_ip": ip,
                    "latency_ms": latency_ms,
                    "error": None,
                }
            last_err = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_err = str(exc)
    return {
        "ok": False,
        "egress_ip": None,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "error": last_err or "Proxy probe failed",
    }


def probe_and_update_proxy(db: Session, proxy: ProxyEndpoint) -> dict[str, Any]:
    vault = get_vault()
    raw_url = vault.decrypt(proxy.proxy_url_encrypted)
    result = check_proxy_health(raw_url)
    proxy.last_checked_at = utcnow()
    proxy.last_latency_ms = result["latency_ms"]
    if result["ok"]:
        proxy.status = ProxyStatus.HEALTHY.value
        proxy.last_egress_ip = result["egress_ip"]
        proxy.last_error = None
    else:
        proxy.status = ProxyStatus.DEAD.value
        proxy.last_error = result["error"]
    db.commit()
    db.refresh(proxy)
    return result
