from __future__ import annotations

import os
import platform
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from app.config import get_settings
from app.crypto import generate_totp_code
from app.models import AppealState
from app.services.antigravity_http import (
    APPEAL_URL,
    RPC_SUBMIT_APPEAL,
    decode_batchexecute_response,
    map_appeal_outcome,
)
from app.services.captcha_solver import CaptchaSolverConfig
from app.services.novnc_manager import DisplaySlot, get_novnc_manager
from app.services.recaptcha_browser import solve_recaptcha_with_nocaptcha
from app.services.socks5_bridge import Socks5Bridge


class BrowserAuthError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _url_hosts(url: str) -> tuple[str, str]:
    """返回 (hostname, path)，用于精确判断当前登录页所在站点。

    注意：不能直接用 ``"antigravity.google.com" in page.url`` 判断，
    因为 Google 登录页的 ``continue=https%3A%2F%2Fantigravity.google.com...``
    查询参数里同样包含该域名，会导致误判为“已回到 /appeal”。
    """
    try:
        parsed = urlparse(url)
        return parsed.hostname or "", parsed.path or ""
    except Exception:
        return "", ""


def _is_antigravity_appeal(url: str) -> bool:
    host, path = _url_hosts(url)
    return host == "antigravity.google.com" and path.startswith("/appeal")


def _is_google_accounts(url: str) -> bool:
    host, _ = _url_hosts(url)
    return host == "accounts.google.com"


@dataclass
class BrowserAppealOutcome:
    outcome_raw: int | None
    outcome_ui: str
    appeal_state: AppealState
    http_status: int | None
    raw_excerpt: str | None
    screenshot_path: str | None
    page_url: str
    cookies: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class BrowserLoginResult:
    cookies: list[dict[str, Any]]
    final_url: str
    screenshot_path: str | None = None
    captcha_triggered: bool = False
    page_text_excerpt: str = ""


TakeoverCallback = Callable[[str, str, DisplaySlot, str | None], str]
# Callback signature: (reason, current_url, display_slot, screenshot_path) -> "resume" | "cancel" | "timeout"


def detect_chrome_executable() -> str | None:
    settings = get_settings()
    if settings.chrome_executable_path and Path(settings.chrome_executable_path).exists():
        return settings.chrome_executable_path

    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    for name in ("google-chrome-stable", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _playwright_proxy_session(
    proxy_url: str | None,
) -> tuple[dict[str, str] | None, Socks5Bridge | None]:
    """生成 Playwright 的 proxy 配置；带认证的 SOCKS5 走本地 HTTP 桥。

    Chromium 不支持带用户名/密码的 SOCKS5 代理，直接传入会抛
    ``BrowserType.launch: Browser does not support socks5 proxy authentication``。
    这类代理改为启动只监听 127.0.0.1 的 HTTP→SOCKS5 桥，Chromium 连本地桥即可。
    """
    if not proxy_url:
        return None, None
    parsed = urlparse(proxy_url)
    if not parsed.hostname or not parsed.port:
        return None, None
    scheme = (parsed.scheme or "http").lower()
    username = unquote(parsed.username) if parsed.username is not None else None
    password = unquote(parsed.password) if parsed.password is not None else None
    if scheme in ("socks5", "socks5h") and (username is not None or password is not None):
        bridge = Socks5Bridge(parsed.hostname, parsed.port, username, password).start()
        return {"server": bridge.server_url}, bridge
    cfg: dict[str, str] = {"server": f"{scheme}://{parsed.hostname}:{parsed.port}"}
    if username is not None:
        cfg["username"] = username
    if password is not None:
        cfg["password"] = password
    return cfg, None


class _BrowserHandle:
    """绑定浏览器与本地 SOCKS5 桥：close() 时一并释放桥接端口。"""

    def __init__(self, browser: Browser, bridge: Socks5Bridge | None) -> None:
        self._browser = browser
        self._bridge = bridge

    def close(self) -> None:
        try:
            self._browser.close()
        finally:
            if self._bridge is not None:
                self._bridge.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._browser, name)


def _save_screenshot(page: Page, account_id: int, event_type: str) -> str:
    settings = get_settings()
    ts = int(time.time() * 1000)
    filename = f"acc_{account_id}_{event_type}_{ts}.png"
    target = Path(settings.screenshots_dir) / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(target), full_page=True)
    return str(target)


def _body_text(page: Page) -> str:
    try:
        return page.locator("body").inner_text(timeout=4000)
    except Exception:
        return ""


def _detect_manual_gate(page: Page) -> str | None:
    url = page.url.lower()
    host, path = _url_hosts(url)
    text = _body_text(page).lower()

    if "signin/rejected" in path or "rrk=" in url:
        return "Google rejected automated sign-in (risk check / rrk); manual verification needed"
    if "challenge/recaptcha" in path or "captcha" in host or "captcha" in path:
        return "Google CAPTCHA challenge detected"
    if "type the text you hear or see" in text or "verify you're not a robot" in text or "i'm not a robot" in text:
        return "Google CAPTCHA challenge detected"
    if "couldn't sign you in" in text or "browser or app may not be secure" in text:
        return "Google security interstitial detected"
    if "verify it's you" in text and "authenticator" not in text and "try another way" not in text:
        return "Google identity verification challenge detected"
    return None


def _detect_credential_error(page: Page) -> tuple[str, str] | None:
    text = _body_text(page).lower()
    if "couldn't find your google account" in text or "couldn’t find your google account" in text:
        return "ACCOUNT_NOT_FOUND", "Google account email not found"
    if "wrong password" in text:
        return "WRONG_PASSWORD", "Google rejected account password"
    if "your account has been disabled" in text or "account has been deleted" in text:
        return "GOOGLE_ACCOUNT_DISABLED", "Google account itself is disabled or deleted"
    return None


def _try_skip_interstitials(page: Page) -> None:
    """Skip optional post-login Google prompts (Passkey / recovery / Not now) when present."""
    patterns = [
        re.compile(r"^not now$", re.I),
        re.compile(r"^skip$", re.I),
        re.compile(r"^confirm$", re.I),
        re.compile(r"^cancel$", re.I),
        re.compile(r"以后再说|跳过", re.I),
    ]
    for pat in patterns:
        try:
            btn = page.get_by_role("button", name=pat)
            if btn.count() > 0 and btn.first.is_visible():
                btn.first.click(timeout=3000)
                page.wait_for_timeout(1500)
                return
        except Exception:
            continue


def _launch_headed_context(
    pw: Any,
    slot: DisplaySlot,
    proxy_url: str | None,
    cookies: list[dict[str, Any]] | None = None,
) -> tuple[Any, BrowserContext, Page]:
    settings = get_settings()
    chrome_path = detect_chrome_executable()
    launch_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-infobars",
        "--window-size=1365,900",
        "--window-position=0,0",
    ]
    if platform.system().lower() == "linux":
        launch_args.extend(["--no-sandbox", "--disable-dev-shm-usage"])

    env = os.environ.copy()
    if slot.display_env:
        env["DISPLAY"] = slot.display_env

    launch_kwargs: dict[str, Any] = {
        "headless": settings.chrome_headless,
        "args": launch_args,
        "env": env,
    }
    if chrome_path:
        launch_kwargs["executable_path"] = chrome_path
    proxy_cfg, bridge = _playwright_proxy_session(proxy_url)
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg

    browser: Browser | None = None
    try:
        browser = pw.chromium.launch(**launch_kwargs)
        context = browser.new_context(
            locale="en-US",
            viewport={"width": 1365, "height": 900},
        )
        if cookies:
            clean_cookies = []
            for c in cookies:
                if not c.get("name") or c.get("value") is None or not c.get("domain"):
                    continue
                item: dict[str, Any] = {
                    "name": str(c["name"]),
                    "value": str(c["value"]),
                    "domain": str(c["domain"]),
                    "path": str(c.get("path") or "/"),
                    "secure": bool(c.get("secure", True)),
                }
                if c.get("httpOnly") is not None:
                    item["httpOnly"] = bool(c["httpOnly"])
                if c.get("expires") is not None:
                    try:
                        item["expires"] = float(c["expires"])
                    except (TypeError, ValueError):
                        pass
                clean_cookies.append(item)
            if clean_cookies:
                try:
                    context.add_cookies(clean_cookies)
                except Exception:
                    pass
        page = context.new_page()
    except BaseException:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        if bridge is not None:
            bridge.close()
        raise
    return _BrowserHandle(browser, bridge), context, page


def _handle_manual_takeover(
    page: Page,
    account_id: int,
    reason: str,
    slot: DisplaySlot,
    takeover_cb: TakeoverCallback | None,
    log: list[str],
) -> None:
    shot_path = None
    try:
        shot_path = _save_screenshot(page, account_id, "captcha_gate")
    except Exception:
        pass
    log.append(f"[TAKEOVER] Triggered manual intervention: {reason} (url={page.url})")
    if takeover_cb is None:
        raise BrowserAuthError("CAPTCHA_REQUIRED", reason)
    decision = takeover_cb(reason, page.url, slot, shot_path)
    if decision != "resume":
        raise BrowserAuthError("TAKEOVER_ABORTED", f"Manual takeover ended with status: {decision}")
    log.append(f"[TAKEOVER] Operator resumed session (url={page.url})")
    page.wait_for_timeout(1500)


def _handle_captcha_gate(
    page: Page,
    context: BrowserContext,
    account_id: int,
    reason: str,
    slot: DisplaySlot,
    takeover_cb: TakeoverCallback | None,
    log: list[str],
    *,
    captcha_solver: CaptchaSolverConfig | None,
    proxy_url: str | None,
) -> None:
    if (
        captcha_solver is not None
        and captcha_solver.enabled
        and solve_recaptcha_with_nocaptcha(
            page,
            context,
            captcha_solver,
            proxy_url=proxy_url,
            log=log,
        )
    ):
        return
    _handle_manual_takeover(page, account_id, reason, slot, takeover_cb, log)


def login_google_headed(
    account_id: int,
    email: str,
    password: str,
    totp_secret: str | None,
    proxy_url: str | None,
    capture_screenshot: bool = True,
    takeover_cb: TakeoverCallback | None = None,
    log: list[str] | None = None,
    public_novnc_base_url: str | None = None,
    captcha_solver: CaptchaSolverConfig | None = None,
) -> BrowserLoginResult:
    """
    Execute real headed Google Chrome login for https://antigravity.google.com/appeal:
      Email -> Password -> Authenticator TOTP (direct select or 'Try another way' -> Authenticator)
    Handles CAPTCHA by exposing the exact live browser + proxy + cookie session via noVNC.
    """
    logs = log if log is not None else []
    novnc = get_novnc_manager()
    slot = novnc.acquire_display_slot(public_base_url=public_novnc_base_url)
    captcha_triggered = False

    try:
        with sync_playwright() as pw:
            browser, context, page = _launch_headed_context(pw, slot, proxy_url)
            try:
                logs.append(f"[BROWSER] Launching headed Chrome -> {APPEAL_URL}")
                page.goto(APPEAL_URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(1500)

                # Click "Sign in" button on antigravity.google.com/appeal if not auto-redirected
                if _is_antigravity_appeal(page.url) or _url_hosts(page.url)[0] == "antigravity.google.com":
                    sign_in_btn = page.get_by_role("button", name=re.compile(r"sign in", re.I))
                    if sign_in_btn.count() > 0:
                        sign_in_btn.first.click()
                        page.wait_for_load_state("domcontentloaded", timeout=30000)
                        page.wait_for_timeout(1200)

                # Step 1: Email
                if _is_google_accounts(page.url):
                    email_input = page.locator('#identifierId, input[type="email"]').first
                    email_input.wait_for(timeout=25000)
                    email_input.fill(email)
                    page.locator("#identifierNext").click()
                    page.wait_for_timeout(2500)

                    cred_err = _detect_credential_error(page)
                    if cred_err:
                        raise BrowserAuthError(*cred_err)

                    gate = _detect_manual_gate(page)
                    if gate:
                        captcha_triggered = True
                        _handle_captcha_gate(
                            page,
                            context,
                            account_id,
                            gate,
                            slot,
                            takeover_cb,
                            logs,
                            captcha_solver=captcha_solver,
                            proxy_url=proxy_url,
                        )

                # Step 2: Password
                if _is_google_accounts(page.url):
                    pwd_input = page.locator('input[type="password"]').first
                    if pwd_input.count() == 0:
                        try:
                            pwd_input.wait_for(timeout=15000)
                        except Exception:
                            gate = _detect_manual_gate(page)
                            if gate:
                                captcha_triggered = True
                                _handle_captcha_gate(
                                    page,
                                    context,
                                    account_id,
                                    gate,
                                    slot,
                                    takeover_cb,
                                    logs,
                                    captcha_solver=captcha_solver,
                                    proxy_url=proxy_url,
                                )
                    if _is_google_accounts(page.url) and page.locator('input[type="password"]').count() > 0:
                        pwd_input.wait_for(timeout=15000)
                        pwd_input.fill(password)
                        page.locator("#passwordNext").click()
                        page.wait_for_timeout(3000)

                        cred_err = _detect_credential_error(page)
                        if cred_err:
                            raise BrowserAuthError(*cred_err)

                        gate = _detect_manual_gate(page)
                        if gate:
                            captcha_triggered = True
                            _handle_captcha_gate(
                                page,
                                context,
                                account_id,
                                gate,
                                slot,
                                takeover_cb,
                                logs,
                                captcha_solver=captcha_solver,
                                proxy_url=proxy_url,
                            )

                # Step 3: 2FA (Authenticator / TOTP; fallback to "Try another way")
                if _is_google_accounts(page.url):
                    totp_field = page.locator('input[type="tel"], input[inputmode="numeric"], input[name="totpPin"]').first
                    if totp_field.count() == 0 or not totp_field.is_visible():
                        # Try clicking Authenticator option directly if visible on selection screen
                        direct_opt = page.get_by_text(
                            re.compile(r"verification code from the google authenticator|google authenticator|authenticator app", re.I)
                        )
                        if direct_opt.count() > 0 and direct_opt.first.is_visible():
                            logs.append("[BROWSER] Selecting Google Authenticator directly")
                            direct_opt.first.click()
                            page.wait_for_timeout(2000)
                        else:
                            try_another = page.get_by_text(re.compile(r"try another way|尝试其他方式", re.I))
                            if try_another.count() > 0 and try_another.first.is_visible():
                                logs.append("[BROWSER] Clicking 'Try another way' to switch to Authenticator")
                                try_another.first.click()
                                page.wait_for_timeout(2200)
                                auth_opt = page.get_by_text(re.compile(r"google authenticator|authenticator|身份验证器", re.I))
                                if auth_opt.count() > 0:
                                    auth_opt.first.click()
                                    page.wait_for_timeout(2000)

                    totp_field = page.locator('input[type="tel"], input[inputmode="numeric"], input[name="totpPin"]').first
                    if totp_field.count() > 0 and totp_field.is_visible():
                        if not totp_secret:
                            captcha_triggered = True
                            _handle_manual_takeover(
                                page,
                                account_id,
                                "2FA TOTP requested but account has no TOTP Secret configured",
                                slot,
                                takeover_cb,
                                logs,
                            )
                        else:
                            totp_info = generate_totp_code(totp_secret)
                            # Avoid submitting right at 0-2s boundary of 30s window
                            if totp_info["remaining_seconds"] <= 2:
                                page.wait_for_timeout(3000)
                                totp_info = generate_totp_code(totp_secret)
                            logs.append("[BROWSER] Submitting 6-digit TOTP code")
                            totp_field.fill(totp_info["code"])
                            next_btn = page.locator("#totpNext")
                            if next_btn.count() > 0 and next_btn.first.is_visible():
                                next_btn.first.click()
                            else:
                                page.get_by_role("button", name=re.compile(r"next|下一步", re.I)).first.click()
                            page.wait_for_timeout(3500)

                # Step 4: Wait for redirect back to antigravity.google.com/appeal (handle interstitials / fallback takeover)
                for _ in range(3):
                    if _is_antigravity_appeal(page.url):
                        break
                    _try_skip_interstitials(page)
                    try:
                        page.wait_for_url(re.compile(r"antigravity\.google\.com/appeal"), timeout=8000)
                        break
                    except Exception:
                        pass

                if not _is_antigravity_appeal(page.url):
                    gate = _detect_manual_gate(page) or f"Sign-in did not land on /appeal (current: {page.url})"
                    captcha_triggered = True
                    _handle_captcha_gate(
                        page,
                        context,
                        account_id,
                        gate,
                        slot,
                        takeover_cb,
                        logs,
                        captcha_solver=captcha_solver,
                        proxy_url=proxy_url,
                    )
                    if not _is_antigravity_appeal(page.url):
                        page.goto(APPEAL_URL, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(2000)

                if not _is_antigravity_appeal(page.url):
                    raise BrowserAuthError("LOGIN_INCOMPLETE", f"Unable to reach /appeal, ended at {page.url}")

                page.wait_for_timeout(2500)
                shot_path = _save_screenshot(page, account_id, "login_appeal_page") if capture_screenshot else None
                cookies = context.cookies()
                excerpt = _body_text(page)[:400].replace("\n", " | ")
                logs.append(f"[BROWSER] Login succeeded -> exported {len(cookies)} cookies")
                return BrowserLoginResult(
                    cookies=cookies,
                    final_url=page.url,
                    screenshot_path=shot_path,
                    captcha_triggered=captcha_triggered,
                    page_text_excerpt=excerpt,
                )
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    finally:
        novnc.release_display_slot(slot)


def capture_status_screenshot_browser(
    account_id: int,
    cookies: list[dict[str, Any]],
    proxy_url: str | None,
    event_type: str = "scheduled_check",
) -> tuple[str | None, str]:
    """Open /appeal with existing cookies in headed Chrome and capture real page screenshot."""
    novnc = get_novnc_manager()
    slot = novnc.acquire_display_slot()
    try:
        with sync_playwright() as pw:
            browser, context, page = _launch_headed_context(pw, slot, proxy_url, cookies=cookies)
            try:
                page.goto(APPEAL_URL, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)
                if _is_google_accounts(page.url):
                    return None, page.url
                shot_path = _save_screenshot(page, account_id, event_type)
                return shot_path, page.url
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    finally:
        novnc.release_display_slot(slot)


def submit_appeal_in_headed_browser(
    account_id: int,
    cookies: list[dict[str, Any]],
    proxy_url: str | None,
    log: list[str] | None = None,
) -> BrowserAppealOutcome:
    """
    Hybrid appeal submission in headed Chrome:
      - Loads /appeal with the account's authenticated cookie jar & sticky proxy
      - Checks confirmation checkbox & clicks 'Submit Appeal'
      - Captures authoritative UA1Goc RPC response frame
      - Immediately captures real 'Your appeal is under review...' screenshot BEFORE any reload
    """
    logs = log if log is not None else []
    novnc = get_novnc_manager()
    slot = novnc.acquire_display_slot()
    captured: dict[str, Any] = {}

    try:
        with sync_playwright() as pw:
            browser, context, page = _launch_headed_context(pw, slot, proxy_url, cookies=cookies)
            try:
                def on_response(resp: Any) -> None:
                    if "GoogleAntigravity/data/batchexecute" in resp.url and RPC_SUBMIT_APPEAL in resp.url:
                        try:
                            body = resp.text()
                        except Exception:
                            body = ""
                        captured["http_status"] = resp.status
                        captured["raw_text"] = body
                        parsed = decode_batchexecute_response(body)
                        if RPC_SUBMIT_APPEAL in parsed:
                            captured["payload"] = parsed[RPC_SUBMIT_APPEAL]

                page.on("response", on_response)
                page.goto(APPEAL_URL, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(3000)

                if _is_google_accounts(page.url):
                    raise BrowserAuthError("SESSION_EXPIRED", "Cookies expired before browser appeal submission")

                text_before = _body_text(page)
                if "your antigravity access is active" in text_before.lower():
                    shot = _save_screenshot(page, account_id, "already_active")
                    return BrowserAppealOutcome(
                        outcome_raw=2,
                        outcome_ui="notBanned",
                        appeal_state=AppealState.ALREADY_ACTIVE_ACKNOWLEDGED,
                        http_status=200,
                        raw_excerpt="Page already displays active access",
                        screenshot_path=shot,
                        page_url=page.url,
                        cookies=context.cookies(),
                    )

                checkbox = page.get_by_role("checkbox").first
                checkbox.wait_for(timeout=15000)
                if not checkbox.is_checked():
                    checkbox.check()
                page.wait_for_timeout(600)

                submit_btn = page.get_by_role("button", name=re.compile(r"submit appeal", re.I)).first
                submit_btn.wait_for(timeout=10000)
                logs.append("[BROWSER] Clicking 'Submit Appeal' and awaiting UA1Goc receipt")
                submit_btn.click()

                # Wait for UA1Goc RPC + Angular's 2000ms APPEAL_EVALUATING_DELAY_MS
                deadline = time.time() + 15
                while time.time() < deadline:
                    if "payload" in captured:
                        page.wait_for_timeout(2800)
                        break
                    page.wait_for_timeout(300)

                shot = _save_screenshot(page, account_id, "appeal_submitted")
                updated_cookies = context.cookies()

                if "payload" in captured:
                    outcome_raw, outcome_ui, appeal_state = map_appeal_outcome(captured["payload"])
                    return BrowserAppealOutcome(
                        outcome_raw=outcome_raw,
                        outcome_ui=outcome_ui,
                        appeal_state=appeal_state,
                        http_status=captured.get("http_status"),
                        raw_excerpt=(captured.get("raw_text") or "")[:600],
                        screenshot_path=shot,
                        page_url=page.url,
                        cookies=updated_cookies,
                    )

                # Fallback check if UI visibly transitioned to under review
                text_after = _body_text(page).lower()
                if "under review" in text_after:
                    return BrowserAppealOutcome(
                        outcome_raw=1,
                        outcome_ui="submitted",
                        appeal_state=AppealState.ACCEPTED_PENDING_REVIEW,
                        http_status=captured.get("http_status", 200),
                        raw_excerpt="UI confirmed under review",
                        screenshot_path=shot,
                        page_url=page.url,
                        cookies=updated_cookies,
                    )

                raise BrowserAuthError(
                    "APPEAL_NO_RECEIPT",
                    "Clicked Submit Appeal but did not observe UA1Goc receipt or under-review state",
                )
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    finally:
        novnc.release_display_slot(slot)
