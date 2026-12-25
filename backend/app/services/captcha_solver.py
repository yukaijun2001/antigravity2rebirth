from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlparse

import httpx

from app.config import get_settings


DEFAULT_ENDPOINT_BASE = "https://api.nocaptcha.io/api/wanda/recaptcha"


class CaptchaSolverError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        request_id: str | None = None,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id
        self.status = status

    def __str__(self) -> str:
        suffix = []
        if self.status is not None:
            suffix.append(f"status={self.status}")
        if self.request_id:
            suffix.append(f"id={self.request_id}")
        detail = f" ({', '.join(suffix)})" if suffix else ""
        return f"{self.message}{detail}"


@dataclass(frozen=True)
class CaptchaSolverConfig:
    enabled: bool = False
    api_key: str = ""
    timeout_seconds: int = 180
    endpoint_base: str = DEFAULT_ENDPOINT_BASE

    @classmethod
    def from_runtime_settings(cls, runtime_cfg: dict[str, Any]) -> "CaptchaSolverConfig":
        return cls(
            enabled=bool(runtime_cfg.get("captcha_solver_enabled", False)),
            api_key=str(runtime_cfg.get("captcha_solver_api_key") or "").strip(),
            timeout_seconds=max(
                1,
                int(runtime_cfg.get("captcha_solver_timeout_seconds") or 180),
            ),
            endpoint_base=get_settings().captcha_solver_endpoint_base,
        )


@dataclass(frozen=True)
class RecaptchaChallenge:
    sitekey: str
    referer: str
    title: str
    size: str = "normal"
    action: str = ""
    enterprise: bool = False
    sa: str = ""
    hl: str = ""
    # reCAPTCHA Enterprise "s data": a per-load, time-sensitive blob taken from
    # the anchor iframe URL. Google marks tokens invalid when it is missing.
    s: str = ""


@dataclass(frozen=True)
class CaptchaSolution:
    token: str
    user_agent: str
    sec_ch_ua: str
    request_id: str
    cost: str
    raw: dict[str, Any]


def normalize_proxy_for_nocaptcha(proxy_url: str | None) -> str | None:
    """Convert the console's proxy URL to the format accepted by nocaptcha.io."""
    raw = (proxy_url or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    try:
        port = parsed.port
    except ValueError:
        return None
    if not parsed.hostname or not port:
        return None

    scheme = (parsed.scheme or "http").lower()
    credentials = ""
    if parsed.username:
        username = unquote(parsed.username)
        password_value = unquote(parsed.password or "")
        credentials = f"{username}:{password_value}@"

    if scheme.startswith("socks"):
        return f"{scheme}://{credentials}{parsed.hostname}:{port}"
    if credentials:
        return f"{credentials}{parsed.hostname}:{port}"
    return f"{scheme}://{parsed.hostname}:{port}"


def build_nocaptcha_payload(
    challenge: RecaptchaChallenge,
    proxy_url: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "sitekey": challenge.sitekey,
        "referer": challenge.referer,
        "size": "invisible" if challenge.size == "invisible" else "normal",
        "title": challenge.title,
    }
    if challenge.action:
        payload["action"] = challenge.action
    if challenge.sa:
        payload["sa"] = challenge.sa
    if challenge.hl:
        payload["hl"] = challenge.hl
    if challenge.s:
        payload["s"] = challenge.s
    # Match nocaptcha.io's current official SDK defaults. Foreign sites such as
    # accounts.google.com must not be routed through the domestic proxy path.
    payload["ubd"] = False
    payload["internal"] = False
    proxy = normalize_proxy_for_nocaptcha(proxy_url)
    if proxy:
        payload["proxy"] = proxy
    return payload


def parse_nocaptcha_response(payload: dict[str, Any]) -> CaptchaSolution:
    request_id = str(payload.get("id") or "")
    status = payload.get("status")
    if status != 1:
        message = str(payload.get("msg") or "nocaptcha.io returned an unsuccessful response")
        raise CaptchaSolverError(
            "SOLVER_REJECTED",
            message,
            request_id=request_id or None,
            status=int(status) if isinstance(status, int) else None,
        )

    data = payload.get("data")
    if not isinstance(data, dict):
        raise CaptchaSolverError(
            "SOLVER_BAD_RESPONSE",
            "nocaptcha.io response is missing the data object",
            request_id=request_id or None,
            status=status,
        )
    token = str(data.get("token") or "").strip()
    if not token:
        raise CaptchaSolverError(
            "SOLVER_BAD_RESPONSE",
            "nocaptcha.io response is missing data.token",
            request_id=request_id or None,
            status=status,
        )

    return CaptchaSolution(
        token=token,
        user_agent=str(data.get("user_agent") or ""),
        sec_ch_ua=str(data.get("sec_ch_ua") or ""),
        request_id=request_id,
        cost=str(payload.get("cost") or ""),
        raw=payload,
    )


class NoCaptchaClient:
    def __init__(
        self,
        config: CaptchaSolverConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._provided_client = http_client

    def _endpoint(self, challenge: RecaptchaChallenge) -> str:
        kind = "enterprise" if challenge.enterprise else "universal"
        return f"{self.config.endpoint_base.rstrip('/')}/{kind}"

    def solve(
        self,
        challenge: RecaptchaChallenge,
        *,
        proxy_url: str | None = None,
    ) -> CaptchaSolution:
        api_key = self.config.api_key.strip()
        if not api_key:
            raise CaptchaSolverError(
                "SOLVER_NOT_CONFIGURED",
                "nocaptcha.io User-Token is not configured",
            )

        request_kwargs = {
            "headers": {
                "User-Token": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            "json": build_nocaptcha_payload(challenge, proxy_url),
        }
        try:
            if self._provided_client is not None:
                response = self._provided_client.post(self._endpoint(challenge), **request_kwargs)
            else:
                timeout = httpx.Timeout(float(self.config.timeout_seconds))
                with httpx.Client(
                    timeout=timeout,
                    follow_redirects=True,
                ) as client:
                    response = client.post(self._endpoint(challenge), **request_kwargs)
        except httpx.TimeoutException as exc:
            raise CaptchaSolverError(
                "SOLVER_TIMEOUT",
                f"nocaptcha.io request timed out after {self.config.timeout_seconds}s",
            ) from exc
        except httpx.HTTPError as exc:
            raise CaptchaSolverError(
                "SOLVER_NETWORK",
                f"nocaptcha.io request failed: {exc}",
            ) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            body_excerpt = response.text.strip().replace("\n", " ")[:180]
            raise CaptchaSolverError(
                "SOLVER_BAD_RESPONSE",
                f"nocaptcha.io returned non-JSON content (HTTP {response.status_code}): {body_excerpt}",
                request_id=None,
            ) from exc
        if not isinstance(payload, dict):
            raise CaptchaSolverError(
                "SOLVER_BAD_RESPONSE",
                f"nocaptcha.io returned an unexpected JSON type (HTTP {response.status_code})",
            )
        return parse_nocaptcha_response(payload)
