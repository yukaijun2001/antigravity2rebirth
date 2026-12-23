from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

from curl_cffi import requests as curl_requests

from app.config import get_settings
from app.models import AppealState, OfficialState

APPEAL_URL = "https://antigravity.google.com/appeal"
BATCHEXECUTE_URL = "https://antigravity.google.com/_/GoogleAntigravity/data/batchexecute"
RPC_CHECK_STATUS = "x1XYxc"
RPC_SUBMIT_APPEAL = "UA1Goc"


class SessionExpiredError(RuntimeError):
    """Raised when stored cookies redirect to accounts.google.com or lack WIZ tokens."""


class ProtocolError(RuntimeError):
    """Raised when Antigravity RPC returns an unexpected payload."""


@dataclass
class WizContext:
    at: str
    f_sid: str
    bl: str
    final_url: str


@dataclass
class StatusCheckResult:
    official_state: OfficialState
    rpc_state_raw: int | None
    http_status: int
    raw_payload: Any
    wiz: WizContext
    egress_ip: str | None = None


@dataclass
class AppealSubmitResult:
    outcome_raw: int | None
    outcome_ui: str
    appeal_state: AppealState
    http_status: int
    raw_payload: Any


def decode_batchexecute_response(text: str) -> dict[str, Any]:
    """Parse Google's )]}' batchexecute chunked response into {rpc_id: parsed_json}."""
    out: dict[str, Any] = {}
    if not text:
        return out
    cleaned = text.lstrip()
    if cleaned.startswith(")]}'"):
        cleaned = cleaned[4:]
    for line in cleaned.splitlines():
        line = line.strip()
        if not line or line.isdigit() or not line.startswith("["):
            continue
        try:
            frames = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(frames, list):
            continue
        for frame in frames:
            if isinstance(frame, list) and len(frame) >= 3 and frame[0] == "wrb.fr":
                rpc_id = frame[1]
                raw_inner = frame[2]
                if isinstance(raw_inner, str) and raw_inner:
                    try:
                        out[rpc_id] = json.loads(raw_inner)
                    except json.JSONDecodeError:
                        out[rpc_id] = raw_inner
                else:
                    out[rpc_id] = raw_inner
    return out


def map_official_state(rpc_payload: Any) -> tuple[OfficialState, int | None]:
    """
    Matches /tmp/agwebjs/151f988062b3.js getState():
      1 -> notBanned (ACTIVE)
      3 -> familyManagerRestricted (FAMILY_MANAGER_RESTRICTED)
      2 / default -> appealForm (APPEALABLE_SUSPENDED)
    """
    state_num: int | None = None
    if isinstance(rpc_payload, list) and len(rpc_payload) >= 1 and isinstance(rpc_payload[0], int):
        state_num = rpc_payload[0]
    elif isinstance(rpc_payload, int):
        state_num = rpc_payload

    if state_num == 1:
        return OfficialState.ACTIVE, 1
    if state_num == 3:
        return OfficialState.FAMILY_MANAGER_RESTRICTED, 3
    if state_num is not None:
        return OfficialState.APPEALABLE_SUSPENDED, state_num
    raise ProtocolError(f"Unable to parse x1XYxc state payload: {rpc_payload!r}")


def map_appeal_outcome(rpc_payload: Any) -> tuple[int | None, str, AppealState]:
    """
    Matches /tmp/agwebjs/151f988062b3.js getOutcome():
      2 -> notBanned
      3 -> approved
      1 / default -> submitted
    """
    outcome_num: int | None = None
    if isinstance(rpc_payload, list) and len(rpc_payload) >= 1 and isinstance(rpc_payload[0], int):
        outcome_num = rpc_payload[0]
    elif isinstance(rpc_payload, int):
        outcome_num = rpc_payload

    if outcome_num == 2:
        return 2, "notBanned", AppealState.ALREADY_ACTIVE_ACKNOWLEDGED
    if outcome_num == 3:
        return 3, "approved", AppealState.APPROVED_ACKNOWLEDGED
    if outcome_num == 1:
        return 1, "submitted", AppealState.ACCEPTED_PENDING_REVIEW
    if outcome_num is not None:
        return outcome_num, "submitted", AppealState.ACCEPTED_PENDING_REVIEW
    raise ProtocolError(f"Unable to parse UA1Goc outcome payload: {rpc_payload!r}")


def extract_wiz_global_data(html: str, final_url: str) -> WizContext:
    match = re.search(r"window\.WIZ_global_data\s*=\s*", html)
    if not match:
        raise SessionExpiredError("Missing WIZ_global_data on /appeal page")
    wiz, _ = json.JSONDecoder().raw_decode(html[match.end() :])
    at = wiz.get("SNlM0e")
    f_sid = wiz.get("FdrFJe")
    bl = wiz.get("cfb2h")
    if not at or not f_sid or not bl:
        # Unauthenticated /appeal page often omits SNlM0e (XSRF token)
        raise SessionExpiredError("WIZ_global_data missing authenticated SNlM0e/FdrFJe/cfb2h")
    return WizContext(at=str(at), f_sid=str(f_sid), bl=str(bl), final_url=final_url)


class AntigravityHttpClient:
    """Pure-HTTP protocol client for Antigravity status query (x1XYxc) and appeal submission (UA1Goc)."""

    def __init__(self, cookies: list[dict[str, Any]], proxy_url: str | None = None, timeout: int = 30) -> None:
        settings = get_settings()
        self.timeout = timeout
        self.proxy_url = proxy_url
        self.proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else None
        self.session = curl_requests.Session(impersonate=settings.chrome_impersonate)
        self._req_counter = 70383
        self._load_cookies(cookies)

    def _load_cookies(self, cookies: list[dict[str, Any]]) -> None:
        for c in cookies:
            name = c.get("name")
            value = c.get("value")
            if not name or value is None:
                continue
            domain = c.get("domain") or ".google.com"
            path = c.get("path") or "/"
            try:
                self.session.cookies.set(name, value, domain=domain, path=path)
            except Exception:
                try:
                    self.session.cookies.set(name, value)
                except Exception:
                    continue

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def _next_reqid(self) -> str:
        self._req_counter += 100000
        return str(self._req_counter)

    def fetch_wiz_context(self) -> WizContext:
        resp = self.session.get(
            APPEAL_URL,
            proxies=self.proxies,
            timeout=self.timeout,
            allow_redirects=True,
        )
        final_url = str(resp.url)
        if "accounts.google.com" in final_url or "ServiceLogin" in final_url:
            raise SessionExpiredError(f"Redirected to Google login: {final_url}")
        if resp.status_code != 200:
            raise ProtocolError(f"GET /appeal returned HTTP {resp.status_code}")
        # Also detect signed-out landing page (Sign in prompt without authenticated session)
        html = resp.text
        if "SNlM0e" not in html:
            raise SessionExpiredError("Authenticated SNlM0e token absent on /appeal page")
        return extract_wiz_global_data(html, final_url)

    def _post_rpc(self, wiz: WizContext, rpc_id: str, inner_payload: Any) -> tuple[int, dict[str, Any], str]:
        query = urllib.parse.urlencode(
            {
                "rpcids": rpc_id,
                "source-path": "/appeal",
                "bl": wiz.bl,
                "f.sid": wiz.f_sid,
                "hl": "en",
                "_reqid": self._next_reqid(),
                "rt": "c",
            }
        )
        url = f"{BATCHEXECUTE_URL}?{query}"
        outer = [[[rpc_id, json.dumps(inner_payload, separators=(",", ":")), None, "generic"]]]
        resp = self.session.post(
            url,
            data={
                "f.req": json.dumps(outer, separators=(",", ":")),
                "at": wiz.at,
            },
            headers={
                "x-same-domain": "1",
                "content-type": "application/x-www-form-urlencoded;charset=utf-8",
                "referer": APPEAL_URL,
                "origin": "https://antigravity.google.com",
            },
            proxies=self.proxies,
            timeout=self.timeout,
        )
        if resp.status_code in (401, 403):
            raise SessionExpiredError(f"RPC {rpc_id} returned HTTP {resp.status_code}")
        parsed = decode_batchexecute_response(resp.text)
        if rpc_id not in parsed:
            # Sometimes expired XSRF/cookie returns empty wrb.fr or error frame
            if "ServiceLogin" in resp.text or "accounts.google.com" in str(resp.url):
                raise SessionExpiredError(f"RPC {rpc_id} redirected to login")
            raise ProtocolError(f"RPC {rpc_id} missing wrb.fr payload (HTTP {resp.status_code}): {resp.text[:300]}")
        return resp.status_code, parsed, resp.text

    def check_status(self, wiz: WizContext | None = None) -> StatusCheckResult:
        ctx = wiz or self.fetch_wiz_context()
        http_status, parsed, _ = self._post_rpc(ctx, RPC_CHECK_STATUS, [])
        payload = parsed[RPC_CHECK_STATUS]
        official_state, raw_state = map_official_state(payload)
        return StatusCheckResult(
            official_state=official_state,
            rpc_state_raw=raw_state,
            http_status=http_status,
            raw_payload=payload,
            wiz=ctx,
        )

    def submit_appeal(self, wiz: WizContext | None = None) -> AppealSubmitResult:
        ctx = wiz or self.fetch_wiz_context()
        http_status, parsed, _ = self._post_rpc(ctx, RPC_SUBMIT_APPEAL, [1])
        payload = parsed[RPC_SUBMIT_APPEAL]
        outcome_raw, outcome_ui, appeal_state = map_appeal_outcome(payload)
        return AppealSubmitResult(
            outcome_raw=outcome_raw,
            outcome_ui=outcome_ui,
            appeal_state=appeal_state,
            http_status=http_status,
            raw_payload=payload,
        )

    def export_cookies(self) -> list[dict[str, Any]]:
        exported: list[dict[str, Any]] = []
        jar = getattr(self.session.cookies, "jar", None)
        if jar is not None:
            for c in jar:
                exported.append(
                    {
                        "name": c.name,
                        "value": c.value,
                        "domain": c.domain,
                        "path": c.path,
                        "secure": bool(c.secure),
                    }
                )
        return exported
