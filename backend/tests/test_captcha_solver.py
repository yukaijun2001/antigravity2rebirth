from __future__ import annotations

import json

import httpx
import pytest


def test_nocaptcha_client_uses_documented_request_and_parses_solution():
    from app.services.captcha_solver import (
        CaptchaSolverConfig,
        NoCaptchaClient,
        RecaptchaChallenge,
    )

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["token"] = request.headers.get("User-Token")
        captured["content_type"] = request.headers.get("Content-Type")
        captured["body"] = json.loads(request.read())
        return httpx.Response(
            200,
            json={
                "status": 1,
                "msg": "验证成功",
                "id": "request-abc",
                "cost": "1380.01ms",
                "data": {
                    "token": "recaptcha-token",
                    "user_agent": "Mozilla/5.0 Test",
                    "sec_ch_ua": '"Test Browser";v="1"',
                },
            },
        )

    config = CaptchaSolverConfig(enabled=True, api_key="user-token-xyz", timeout_seconds=45)
    challenge = RecaptchaChallenge(
        sitekey="site-key-123",
        referer="https://accounts.google.com/v3/signin/challenge/recaptcha",
        title="Sign in - Google Accounts",
        size="normal",
        action="",
        enterprise=False,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        solution = NoCaptchaClient(config, http_client=http_client).solve(
            challenge,
            proxy_url="http://proxy-user:proxy-pass@127.0.0.1:7890",
        )

    assert captured["url"] == "https://api.nocaptcha.io/api/wanda/recaptcha/universal"
    assert captured["token"] == "user-token-xyz"
    assert captured["content_type"] == "application/json"
    assert captured["body"] == {
        "sitekey": "site-key-123",
        "referer": "https://accounts.google.com/v3/signin/challenge/recaptcha",
        "size": "normal",
        "title": "Sign in - Google Accounts",
        "ubd": False,
        "internal": False,
        "proxy": "proxy-user:proxy-pass@127.0.0.1:7890",
    }
    assert solution.token == "recaptcha-token"
    assert solution.user_agent == "Mozilla/5.0 Test"
    assert solution.sec_ch_ua == '"Test Browser";v="1"'
    assert solution.request_id == "request-abc"
    assert solution.cost == "1380.01ms"


def test_nocaptcha_client_supports_enterprise_v3_and_socks_proxy():
    from app.services.captcha_solver import (
        CaptchaSolverConfig,
        NoCaptchaClient,
        RecaptchaChallenge,
    )

    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.read())
        return httpx.Response(
            200,
            json={
                "status": 1,
                "id": "request-v3",
                "data": {"token": "recaptcha-v3-token", "user_agent": "UA", "sec_ch_ua": "CH"},
            },
        )

    challenge = RecaptchaChallenge(
        sitekey="site-key-v3",
        referer="https://example.test/login",
        title="Login",
        size="invisible",
        action="login",
        enterprise=True,
        sa="test-sa-value",
        s="test-s-data",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        NoCaptchaClient(
            CaptchaSolverConfig(api_key="token"),
            http_client=http_client,
        ).solve(
            challenge,
            proxy_url="socks5://sock-user:sock-pass@10.0.0.5:1080",
        )

    assert seen["url"] == "https://api.nocaptcha.io/api/wanda/recaptcha/enterprise"
    assert seen["body"] == {
        "sitekey": "site-key-v3",
        "referer": "https://example.test/login",
        "size": "invisible",
        "title": "Login",
        "ubd": False,
        "internal": False,
        "action": "login",
        "sa": "test-sa-value",
        "s": "test-s-data",
        "proxy": "socks5://sock-user:sock-pass@10.0.0.5:1080",
    }


def test_nocaptcha_error_uses_json_status_instead_of_http_status():
    from app.services.captcha_solver import (
        CaptchaSolverConfig,
        CaptchaSolverError,
        NoCaptchaClient,
        RecaptchaChallenge,
    )

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"status": -2, "msg": "user-token 错误或余额不足"},
        )

    challenge = RecaptchaChallenge(sitekey="site-key", referer="https://example.test", title="Test")
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        with pytest.raises(CaptchaSolverError) as error:
            NoCaptchaClient(
                CaptchaSolverConfig(enabled=True, api_key="bad"),
                http_client=http_client,
            ).solve(challenge)

    assert error.value.code == "SOLVER_REJECTED"
    assert "余额不足" in str(error.value)
    assert "status=-2" in str(error.value)


def test_nocaptcha_requires_api_key_before_network_call():
    from app.services.captcha_solver import (
        CaptchaSolverConfig,
        CaptchaSolverError,
        NoCaptchaClient,
        RecaptchaChallenge,
    )

    with pytest.raises(CaptchaSolverError) as error:
        NoCaptchaClient(CaptchaSolverConfig(enabled=True)).solve(
            RecaptchaChallenge(sitekey="site-key", referer="https://example.test", title="Test")
        )

    assert error.value.code == "SOLVER_NOT_CONFIGURED"


def test_browser_probe_normalizes_recaptcha_challenge():
    from app.services.recaptcha_browser import challenge_from_probe

    challenge = challenge_from_probe(
        {
            "sitekey": " 6Lc-site-key ",
            "size": "invisible",
            "enterprise": True,
            "action": "signIn",
            "sa": "test-sa",
            "s": "test-s-data",
            "hl": "en",
            "title": "Sign in - Google Accounts",
        },
        "https://accounts.google.com/v3/signin/challenge/recaptcha",
    )

    assert challenge is not None
    assert challenge.sitekey == "6Lc-site-key"
    assert challenge.size == "invisible"
    assert challenge.action == "signIn"
    assert challenge.title == "Sign in - Google Accounts"
    assert challenge.enterprise is True
    assert challenge.sa == "test-sa"
    assert challenge.s == "test-s-data"
    assert challenge.hl == "en"
    assert challenge.referer == "https://accounts.google.com/v3/signin/challenge/recaptcha"
    assert challenge_from_probe({"sitekey": ""}, "https://example.test") is None
    assert challenge_from_probe(None, "https://example.test") is None


def test_browser_probe_failure_falls_back_instead_of_raising():
    from app.services.captcha_solver import CaptchaSolverConfig
    from app.services.recaptcha_browser import solve_recaptcha_with_nocaptcha

    class NavigationInProgressPage:
        url = "https://accounts.google.com/v3/signin/challenge/recaptcha"

        def evaluate(self, *_args):
            raise RuntimeError("Execution context was destroyed during navigation")

    logs: list[str] = []
    solved = solve_recaptcha_with_nocaptcha(
        NavigationInProgressPage(),
        object(),
        CaptchaSolverConfig(enabled=True, api_key="token"),
        proxy_url=None,
        log=logs,
    )

    assert solved is False
    assert "falling back to noVNC manual takeover" in logs[-1]


def test_solver_fingerprint_applies_complete_client_hints():
    from app.services.captcha_solver import CaptchaSolution
    from app.services.recaptcha_browser import apply_solver_fingerprint

    captured: dict[str, object] = {}

    class FakeSession:
        def send(self, method, params):
            captured["method"] = method
            captured["params"] = params

    class FakeContext:
        def set_extra_http_headers(self, headers):
            captured["headers"] = headers

        def new_cdp_session(self, page):
            captured["page"] = page
            return FakeSession()

    solution = CaptchaSolution(
        token="token",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
        ),
        sec_ch_ua='"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        request_id="request-id",
        cost="1000ms",
        raw={},
    )
    page = object()
    apply_solver_fingerprint(FakeContext(), page, solution)

    assert captured["page"] is page
    assert captured["headers"] == {
        "User-Agent": solution.user_agent,
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua": solution.sec_ch_ua,
        "sec-ch-ua-platform": '"Windows"',
    }
    assert captured["method"] == "Emulation.setUserAgentOverride"
    params = captured["params"]
    assert params["userAgent"] == solution.user_agent
    assert params["userAgentMetadata"]["platform"] == "Windows"
    assert params["userAgentMetadata"]["brands"][0] == {
        "brand": "Google Chrome",
        "version": "131",
    }


def test_solver_retries_with_fresh_challenge_after_google_rejects_token(monkeypatch):
    from app.services import recaptcha_browser as rb
    from app.services.captcha_solver import CaptchaSolverConfig, CaptchaSolution, RecaptchaChallenge

    counts = {"solve": 0, "inject": 0}

    class FakePage:
        url = "https://accounts.google.com/v3/signin/challenge/recaptcha?TL=abc"

        def on(self, *_args, **_kwargs):
            pass

        def reload(self, **_kwargs):
            pass

        def wait_for_timeout(self, _ms):
            pass

    class FakeClient:
        def __init__(self, _config):
            pass

        def solve(self, _challenge, proxy_url=None):
            counts["solve"] += 1
            return CaptchaSolution(
                token=f"token-{counts['solve']}",
                user_agent="Mozilla/5.0 Test",
                sec_ch_ua='"Chrome";v="1"',
                request_id="rid",
                cost="1ms",
                raw={},
            )

    challenge = RecaptchaChallenge(
        sitekey="6Lc-signin",
        referer=FakePage.url,
        title="Verify it's you",
        size="normal",
        enterprise=True,
        sa="sa-value",
        s="s-value",
    )

    def fake_inject(_page, _token):
        counts["inject"] += 1
        return rb.RecaptchaInjectionResult(response_fields=1, callbacks_called=1)

    decisions = iter([False, True])

    monkeypatch.setattr(
        rb, "detect_recaptcha_challenge", lambda *_a, **_k: challenge
    )
    monkeypatch.setattr(rb, "apply_solver_fingerprint", lambda *_a, **_k: None)
    monkeypatch.setattr(rb, "inject_recaptcha_token", fake_inject)
    monkeypatch.setattr(rb, "advance_after_token", lambda *_a, **_k: next(decisions))
    monkeypatch.setattr(rb, "summarize_recaptcha_frames", lambda _page: "-")
    monkeypatch.setattr(rb, "NoCaptchaClient", FakeClient)

    logs: list[str] = []
    solved = rb.solve_recaptcha_with_nocaptcha(
        FakePage(),
        object(),
        CaptchaSolverConfig(enabled=True, api_key="token"),
        proxy_url=None,
        log=logs,
        max_attempts=3,
    )

    assert solved is True
    assert counts == {"solve": 2, "inject": 2}
    assert any("Retrying with a fresh challenge (attempt 2/3)" in line for line in logs)
    assert logs[-1] == "[CAPTCHA] reCAPTCHA passed automatically; login flow resumed"


def test_solver_gives_up_after_configured_attempts(monkeypatch):
    from app.services import recaptcha_browser as rb
    from app.services.captcha_solver import CaptchaSolverConfig, CaptchaSolution, RecaptchaChallenge

    solves = {"count": 0}

    class FakePage:
        url = "https://accounts.google.com/v3/signin/challenge/recaptcha?TL=abc"

        def on(self, *_args, **_kwargs):
            pass

        def reload(self, **_kwargs):
            pass

        def wait_for_timeout(self, _ms):
            pass

    class FakeClient:
        def __init__(self, _config):
            pass

        def solve(self, _challenge, proxy_url=None):
            solves["count"] += 1
            return CaptchaSolution(
                token="token", user_agent="UA", sec_ch_ua="", request_id="rid", cost="1ms", raw={}
            )

    challenge = RecaptchaChallenge(
        sitekey="6Lc-signin", referer=FakePage.url, title="Verify it's you", enterprise=True, s="s-value"
    )

    monkeypatch.setattr(rb, "detect_recaptcha_challenge", lambda *_a, **_k: challenge)
    monkeypatch.setattr(rb, "apply_solver_fingerprint", lambda *_a, **_k: None)
    monkeypatch.setattr(
        rb,
        "inject_recaptcha_token",
        lambda *_a, **_k: rb.RecaptchaInjectionResult(response_fields=1, callbacks_called=1),
    )
    monkeypatch.setattr(rb, "advance_after_token", lambda *_a, **_k: False)
    monkeypatch.setattr(rb, "summarize_recaptcha_frames", lambda _page: "-")
    monkeypatch.setattr(rb, "NoCaptchaClient", FakeClient)

    logs: list[str] = []
    solved = rb.solve_recaptcha_with_nocaptcha(
        FakePage(),
        object(),
        CaptchaSolverConfig(enabled=True, api_key="token"),
        proxy_url=None,
        log=logs,
        max_attempts=2,
    )

    assert solved is False
    assert solves["count"] == 2
    assert "after 2 attempt(s)" in logs[-1]
    assert "falling back to noVNC manual takeover" in logs[-1]
