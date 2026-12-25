from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any

from playwright.sync_api import BrowserContext, Page

from app.services.captcha_solver import (
    CaptchaSolution,
    CaptchaSolverConfig,
    CaptchaSolverError,
    NoCaptchaClient,
    RecaptchaChallenge,
)


_RECAPTCHA_PROBE_JS = """
() => {
  const info = {
    sitekey: "",
    size: "normal",
    enterprise: false,
    action: "",
    sa: "",
    s: "",
    hl: "",
    title: document.title || ""
  };
  const frames = Array.from(document.querySelectorAll("iframe"));
  const anchorFrames = frames.filter((frame) => {
    try {
      const url = new URL(frame.src || frame.getAttribute("src") || "", location.href);
      const inRecaptchaPath = /\\/recaptcha\\/(?:api2\\/|enterprise\\/)?anchor/i.test(url.pathname);
      return inRecaptchaPath && Boolean(url.searchParams.get("k"));
    } catch (_) {
      return false;
    }
  });
  anchorFrames.sort((a, b) => {
    const ar = a.getBoundingClientRect();
    const br = b.getBoundingClientRect();
    const av = ar.width > 0 && ar.height > 0 ? 0 : 1;
    const bv = br.width > 0 && br.height > 0 ? 0 : 1;
    return av - bv;
  });
  if (anchorFrames.length) {
    const frame = anchorFrames[0];
    const url = new URL(frame.src || frame.getAttribute("src") || "", location.href);
    info.sitekey = url.searchParams.get("k") || "";
    info.size = url.searchParams.get("size") || "normal";
    info.enterprise = /\\/recaptcha\\/enterprise\\//i.test(url.pathname);
    info.sa = url.searchParams.get("sa") || "";
    info.s = url.searchParams.get("s") || "";
    info.hl = url.searchParams.get("hl") || document.documentElement.lang || "";
  } else {
    const widget = document.querySelector("[data-sitekey]");
    if (widget) {
      info.sitekey = widget.getAttribute("data-sitekey") || "";
      info.size = widget.getAttribute("data-size") || "normal";
    }
  }
  if (!info.sitekey) {
    const html = document.documentElement ? document.documentElement.innerHTML : "";
    const inline = html.match(/["']sitekey["']\\s*[:=]\\s*["']([A-Za-z0-9_-]{10,})["']/i);
    if (inline) info.sitekey = inline[1];
  }
  if (info.sitekey) {
    const scripts = Array.from(document.scripts)
      .map((script) => script.textContent || "")
      .join("\\n");
    const actionMatch = scripts.match(
      /grecaptcha(?:\\.enterprise)?\\.execute\\s*\\([\\s\\S]{0,500}?action\\s*:\\s*["']([^"']+)["']/i
    );
    if (actionMatch) info.action = actionMatch[1];
  }
  return info;
}
"""


_INJECT_RESPONSE_JS = """
(token) => {
  const setValue = (element, value) => {
    const prototype = element instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
    if (setter) setter.call(element, value);
    else element.value = value;
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  };

  let fields = Array.from(
    document.querySelectorAll(
      'textarea[name="g-recaptcha-response"], input[name="g-recaptcha-response"]'
    )
  );
  if (!fields.length) {
    const field = document.createElement("textarea");
    field.name = "g-recaptcha-response";
    field.style.display = "none";
    (document.body || document.documentElement).appendChild(field);
    fields = [field];
  }
  fields.forEach((field) => setValue(field, token));

  const overrideGetResponse = (api) => {
    if (!api) return;
    try {
      if (typeof api.getResponse === "function") {
        api.getResponse = () => token;
      }
      if (typeof api.execute === "function") {
        api.execute = () => Promise.resolve(token);
      }
    } catch (_) {}
  };
  overrideGetResponse(window.grecaptcha);
  overrideGetResponse(window.grecaptcha?.enterprise);

  const callbacks = [];
  const callbackKeys = [];
  const callbackPaths = [];
  const addCallback = (callback, path, receiver) => {
    if (typeof callback !== "function" || callbacks.some((item) => item.callback === callback)) return;
    callbacks.push({ callback, receiver, path });
    callbackPaths.push(path);
  };
  document.querySelectorAll("[data-callback]").forEach((element) => {
    const name = element.getAttribute("data-callback") || "";
    try {
      if (name && typeof window[name] === "function") {
        addCallback(window[name], `window.${name}`, window);
      }
    } catch (_) {}
  });

  const seen = new WeakSet();
  let visited = 0;
  const walk = (object, depth, path) => {
    if (!object || typeof object !== "object" || seen.has(object) || depth > 5) return;
    seen.add(object);
    let keys = [];
    try {
      keys = Object.keys(object);
    } catch (_) {
      return;
    }
    for (const key of keys) {
      if (++visited > 5000) return;
      let value;
      try {
        value = object[key];
      } catch (_) {
        continue;
      }
      if (typeof value === "function") {
        if (/callback|success/i.test(key) && !callbackKeys.includes(`${path}.${key}`)) {
          callbackKeys.push(`${path}.${key}`);
        }
        if (key === "callback" || key === "callback_") {
          addCallback(value, `${path}.${key}`, object);
        }
      } else if (value && typeof value === "object") {
        walk(value, depth + 1, `${path}.${key}`);
      }
    }
  };
  if (window.___grecaptcha_cfg) walk(window.___grecaptcha_cfg, 0, "___grecaptcha_cfg");

  let callbacksCalled = 0;
  const callbackErrors = [];
  const callbackDetails = [];
  callbacks.forEach(({ callback, receiver, path }) => {
    callbackDetails.push({
      path,
      arity: callback.length,
      source: Function.prototype.toString.call(callback).slice(0, 180)
    });
    try {
      callback.call(receiver, token);
      callbacksCalled += 1;
    } catch (error) {
      callbackErrors.push(String(error));
    }
  });
  return {
    responseFields: fields.length,
    callbacksCalled,
    callbackPaths,
    callbackErrors,
    callbackDetails,
    callbackKeys
  };
}
"""


@dataclass(frozen=True)
class RecaptchaInjectionResult:
    response_fields: int
    callbacks_called: int
    callback_paths: tuple[str, ...] = ()
    callback_errors: tuple[str, ...] = ()
    callback_details: tuple[str, ...] = ()
    callback_keys: tuple[str, ...] = ()


def challenge_from_probe(info: Any, current_url: str) -> RecaptchaChallenge | None:
    """Normalize the browser-side probe result and reject incomplete data."""
    if not isinstance(info, dict):
        return None
    sitekey = str(info.get("sitekey") or "").strip()
    if not sitekey:
        return None
    size = "invisible" if str(info.get("size") or "").strip().lower() == "invisible" else "normal"
    return RecaptchaChallenge(
        sitekey=sitekey,
        referer=current_url,
        title=str(info.get("title") or "").strip(),
        size=size,
        action=str(info.get("action") or "").strip(),
        enterprise=bool(info.get("enterprise", False)),
        sa=str(info.get("sa") or "").strip(),
        hl=str(info.get("hl") or "").strip(),
        s=str(info.get("s") or "").strip(),
    )


def _context_digest(value: str) -> str:
    if not value:
        return "-"
    return f"{len(value)}c:{hashlib.sha1(value.encode('utf-8')).hexdigest()[:10]}"


def detect_recaptcha_challenge(
    page: Page,
    *,
    wait_seconds: float = 0.0,
) -> RecaptchaChallenge | None:
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        info = page.evaluate(_RECAPTCHA_PROBE_JS)
        challenge = challenge_from_probe(info, page.url)
        if challenge is not None:
            return challenge
        if time.monotonic() >= deadline:
            return None
        page.wait_for_timeout(400)


_FRAME_TEXT_JS = """
() => {
  const text = document.body ? (document.body.innerText || "") : "";
  const params = Array.from(new URLSearchParams(location.search).keys());
  return {
    text: text.replace(/\\s+/g, " ").trim().slice(0, 160),
    params: params.slice(0, 24),
  };
}
"""


def summarize_recaptcha_frames(page: Page) -> str:
    """Describe the visible state of every reCAPTCHA frame for diagnostics."""
    parts: list[str] = []
    try:
        frames = list(page.frames)
    except Exception:
        return "frame-list-failed"
    for frame in frames:
        try:
            url = str(frame.url or "")
        except Exception:
            continue
        if "recaptcha" not in url and "/sorry/" not in url:
            continue
        path = url.split("?", 1)[0][-80:]
        try:
            info = frame.evaluate(_FRAME_TEXT_JS) or {}
            text = str(info.get("text") or "-")
            params = ",".join(str(p) for p in (info.get("params") or []))
        except Exception as exc:
            text = f"<eval-failed:{type(exc).__name__}>"
            params = ""
        parts.append(f"{path} [params={params or '-'}] :: {text}")
    joined = " || ".join(parts)
    return joined[:900] if joined else "-"


def apply_solver_fingerprint(
    context: BrowserContext,
    page: Page,
    solution: CaptchaSolution,
) -> None:
    headers: dict[str, str] = {}
    user_agent = solution.user_agent
    mobile = "Mobile" in user_agent
    platform = ""
    if "Android" in user_agent:
        platform = "Android"
    elif "Windows NT" in user_agent:
        platform = "Windows"
    elif "Macintosh" in user_agent or "Mac OS X" in user_agent:
        platform = "macOS"
    elif "CrOS" in user_agent:
        platform = "Chrome OS"
    elif "Linux" in user_agent:
        platform = "Linux"

    if solution.user_agent:
        headers["User-Agent"] = user_agent
        headers["sec-ch-ua-mobile"] = "?1" if mobile else "?0"
    if solution.sec_ch_ua:
        headers["sec-ch-ua"] = solution.sec_ch_ua
    if platform:
        headers["sec-ch-ua-platform"] = f'"{platform}"'
    if headers:
        try:
            context.set_extra_http_headers(headers)
        except Exception:
            pass

    if solution.user_agent:
        try:
            session = context.new_cdp_session(page)
            brands = [
                {"brand": brand, "version": version}
                for brand, version in re.findall(
                    r'"([^"]+)"\s*;\s*v="([^"]+)"',
                    solution.sec_ch_ua,
                )
            ]
            metadata: dict[str, Any] = {
                "platform": platform,
                "platformVersion": "",
                "architecture": "",
                "model": "",
                "mobile": mobile,
            }
            if brands:
                metadata["brands"] = brands
                metadata["fullVersionList"] = brands
            session.send(
                "Emulation.setUserAgentOverride",
                {
                    "userAgent": solution.user_agent,
                    "userAgentMetadata": metadata,
                },
            )
        except Exception:
            # set_extra_http_headers above still applies the token's headers.
            pass


def inject_recaptcha_token(page: Page, token: str) -> RecaptchaInjectionResult:
    result = page.evaluate(_INJECT_RESPONSE_JS, token)
    result = result if isinstance(result, dict) else {}
    callback_paths = result.get("callbackPaths")
    callback_errors = result.get("callbackErrors")
    callback_details = result.get("callbackDetails")
    callback_keys = result.get("callbackKeys")
    return RecaptchaInjectionResult(
        response_fields=int(result.get("responseFields") or 0),
        callbacks_called=int(result.get("callbacksCalled") or 0),
        callback_paths=tuple(
            str(path)
            for path in callback_paths[:5]
        )
        if isinstance(callback_paths, list)
        else (),
        callback_errors=tuple(
            str(error)
            for error in callback_errors[:5]
        )
        if isinstance(callback_errors, list)
        else (),
        callback_details=tuple(
            f"{item.get('path')}:arity={item.get('arity')}:{item.get('source')}"
            for item in callback_details[:5]
            if isinstance(item, dict)
        )
        if isinstance(callback_details, list)
        else (),
        callback_keys=tuple(str(key) for key in callback_keys[:20])
        if isinstance(callback_keys, list)
        else (),
    )


def _click_continue(page: Page) -> bool:
    pattern = r"^(next|continue|submit|verify|下一步|继续|提交|验证)$"
    try:
        button = page.get_by_role("button", name=re.compile(pattern, re.I))
        if button.count() > 0 and button.first.is_visible():
            button.first.click(timeout=4000)
            return True
    except Exception:
        pass
    return False


def wait_for_recaptcha_transition(
    page: Page,
    previous_url: str,
    *,
    timeout_seconds: float = 12.0,
) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if page.url != previous_url:
            return True
        try:
            if detect_recaptcha_challenge(page) is None:
                return True
        except Exception:
            # A navigation can temporarily destroy the JS execution context.
            pass
        page.wait_for_timeout(300)
    return False


def advance_after_token(page: Page, previous_url: str) -> bool:
    if wait_for_recaptcha_transition(page, previous_url, timeout_seconds=5.0):
        return True
    _click_continue(page)
    return wait_for_recaptcha_transition(page, previous_url)


def solve_recaptcha_with_nocaptcha(
    page: Page,
    context: BrowserContext,
    config: CaptchaSolverConfig,
    *,
    proxy_url: str | None,
    log: list[str],
    max_attempts: int = 3,
) -> bool:
    try:
        challenge = detect_recaptcha_challenge(page, wait_seconds=6.0)
    except Exception as exc:
        log.append(
            f"[CAPTCHA] Could not inspect the reCAPTCHA widget ({exc}); "
            "falling back to noVNC manual takeover"
        )
        return False
    if challenge is None:
        log.append(
            "[CAPTCHA] Solver is enabled, but no reCAPTCHA sitekey was detected; "
            "falling back to noVNC manual takeover"
        )
        return False

    token_holder: dict[str, str] = {"token": ""}
    network_events: list[str] = []

    def _event_text(value: str, limit: int = 260) -> str:
        text = re.sub(r"[A-Za-z0-9_-]{80,}", "<redacted-long-value>", value)
        text = re.sub(
            r"(g-recaptcha-response(?:%3D|=))[^&\"'\\s]+",
            r"\1<redacted>",
            text,
            flags=re.I,
        )
        return text.replace("\n", " ").replace("\r", " ")[:limit]

    def _record_google_response(response: Any) -> None:
        try:
            url = str(response.url)
            if "google.com" not in url:
                return
            if "recaptcha" not in url and "signin" not in url:
                return
            status = int(response.status)
            method = str(getattr(getattr(response, "request", None), "method", "") or "")
            interesting = status >= 300 or method.upper() == "POST" or "recaptcha" in url
            if interesting:
                body = ""
                try:
                    body = _event_text(response.text(), 900)
                except Exception:
                    pass
                network_events.append(
                    f"{method or '?'} {status} {_event_text(url, 180)} "
                    f"body={body or '-'}"
                )
                del network_events[:-18]
        except Exception:
            return

    def _record_google_request(request: Any) -> None:
        try:
            method = str(request.method or "")
            url = str(request.url)
            if method.upper() == "GET" or "google.com" not in url:
                return
            post_data = str(request.post_data or "")
            token = token_holder["token"]
            network_events.append(
                f"REQ {method} {_event_text(url, 180)} "
                f"bytes={len(post_data)} "
                f"has_recaptcha_field={'g-recaptcha-response' in post_data} "
                f"has_solver_token={bool(token) and token[:24] in post_data}"
            )
            del network_events[:-18]
        except Exception:
            return

    for event_name, handler in (
        ("request", _record_google_request),
        ("response", _record_google_response),
    ):
        if hasattr(page, "on"):
            try:
                page.on(event_name, handler)
            except Exception:
                pass

    attempts = max(1, int(max_attempts))
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            log.append(
                f"[CAPTCHA] Retrying with a fresh challenge (attempt {attempt}/{attempts})"
            )
        kind = "enterprise" if challenge.enterprise else "universal"
        log.append(
            f"[CAPTCHA] Sending reCAPTCHA to nocaptcha.io "
            f"(kind={kind}, sitekey={challenge.sitekey}, size={challenge.size}, "
            f"action={challenge.action or '-'}, sa={'present' if challenge.sa else '-'}, "
            f"s={'present' if challenge.s else '-'})"
        )
        log.append(
            "[CAPTCHA] Anchor context before solve: "
            f"s={_context_digest(challenge.s)}, sa={_context_digest(challenge.sa)}"
        )
        log.append(f"[CAPTCHA] Frames before solve: {summarize_recaptcha_frames(page)}")
        previous_url = page.url
        try:
            solution = NoCaptchaClient(config).solve(challenge, proxy_url=proxy_url)
        except CaptchaSolverError as exc:
            log.append(
                f"[CAPTCHA] Auto-solve failed ({exc.code}): {exc}; "
                "falling back to noVNC manual takeover"
            )
            return False

        token_holder["token"] = solution.token
        log.append(
            f"[CAPTCHA] Token received from nocaptcha.io "
            f"(attempt {attempt}/{attempts}, id={solution.request_id or '-'}, "
            f"cost={solution.cost or '-'}, "
            f"ua={'present' if solution.user_agent else '-'}, "
            f"client_hints={'present' if solution.sec_ch_ua else '-'})"
        )

        try:
            apply_solver_fingerprint(context, page, solution)
            # Re-create the Google challenge under the exact User-Agent supplied by
            # the solver before attaching the token. Changing navigator.userAgent
            # after reCAPTCHA has bootstrapped can leave its iframe bound to the
            # previous fingerprint, which Google rejects as "Something went wrong".
            try:
                page.reload(wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1200)
                refreshed = detect_recaptcha_challenge(page, wait_seconds=6.0)
                if refreshed is None:
                    raise RuntimeError("reCAPTCHA disappeared after fingerprint reload")
                if refreshed.sitekey != challenge.sitekey:
                    raise RuntimeError(
                        f"sitekey changed after reload ({challenge.sitekey} -> {refreshed.sitekey})"
                    )
                log.append(f"[CAPTCHA] Frames after fingerprint reload: {summarize_recaptcha_frames(page)}")
                context_changed = refreshed.s != challenge.s or refreshed.sa != challenge.sa
                log.append(
                    "[CAPTCHA] Anchor context after reload: "
                    f"s={_context_digest(refreshed.s)}, sa={_context_digest(refreshed.sa)}, "
                    f"changed={str(context_changed).lower()}"
                )
                previous_url = page.url
                if context_changed:
                    try:
                        solution = NoCaptchaClient(config).solve(refreshed, proxy_url=proxy_url)
                        token_holder["token"] = solution.token
                        log.append(
                            "[CAPTCHA] Re-solved with refreshed anchor context "
                            f"(id={solution.request_id or '-'}, cost={solution.cost or '-'}, "
                            f"ua={'present' if solution.user_agent else '-'})"
                        )
                    except CaptchaSolverError as exc:
                        log.append(
                            f"[CAPTCHA] Re-solve with refreshed anchor context failed ({exc.code}): {exc}; "
                            "keeping the first token"
                        )
            except Exception as exc:
                log.append(
                    f"[CAPTCHA] Fingerprint-aligned page reload failed ({exc}); "
                    "trying token injection on the existing page"
                )
            injected = inject_recaptcha_token(page, solution.token)
            log.append(
                f"[CAPTCHA] Injected token into {injected.response_fields} response field(s); "
                f"invoked {injected.callbacks_called} callback(s), "
                f"paths={list(injected.callback_paths) or '-'}, "
                f"callback_errors={list(injected.callback_errors) or '-'}, "
                f"callback_details={list(injected.callback_details) or '-'}, "
                f"callback_keys={list(injected.callback_keys) or '-'}"
            )
            if advance_after_token(page, previous_url):
                log.append("[CAPTCHA] reCAPTCHA passed automatically; login flow resumed")
                return True
            log.append(f"[CAPTCHA] Frames after token injection: {summarize_recaptcha_frames(page)}")
        except Exception as exc:
            log.append(f"[CAPTCHA] Browser token injection failed ({exc})")

        if attempt >= attempts:
            break
        log.append(
            f"[CAPTCHA] Attempt {attempt}/{attempts} did not pass "
            "(Google kept the challenge); reloading for a fresh attempt"
        )
        try:
            page.reload(wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            refreshed_challenge = detect_recaptcha_challenge(page, wait_seconds=8.0)
        except Exception as exc:
            log.append(
                f"[CAPTCHA] Reload for retry failed ({exc}); "
                "falling back to noVNC manual takeover"
            )
            return False
        if refreshed_challenge is None:
            log.append(
                "[CAPTCHA] reCAPTCHA widget missing after retry reload; "
                "falling back to noVNC manual takeover"
            )
            return False
        challenge = refreshed_challenge

    if network_events:
        log.append(
            "[CAPTCHA] Google network trace: "
            + " | ".join(network_events[-5:])
        )
    log.append(
        f"[CAPTCHA] Token was injected but the page did not advance after {attempts} attempt(s); "
        "falling back to noVNC manual takeover"
    )
    return False
