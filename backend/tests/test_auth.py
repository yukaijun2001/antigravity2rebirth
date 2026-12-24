from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


TEST_PASSWORD = "Correct-Horse-Battery-42"
TEST_TOKEN = "test-internal-api-token-0123456789"


@pytest.fixture()
def auth_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "auth.db"
    key_path = tmp_path / "fernet.key"
    session_key_path = tmp_path / "session.key"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("SECRET_KEY", "")
    monkeypatch.setenv("SECRET_KEY_FILE", str(key_path))
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-with-sufficient-entropy")
    monkeypatch.setenv("SESSION_SECRET_FILE", str(session_key_path))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SCREENSHOTS_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setenv("PROFILES_DIR", str(tmp_path / "profiles"))
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("INTERNAL_API_TOKEN", TEST_TOKEN)

    from app import config, crypto, database
    from app.services.auth_service import reset_login_attempts

    config.get_settings.cache_clear()
    crypto._vault = None
    database.reset_engine()
    reset_login_attempts()

    from app import main as main_mod

    importlib.reload(main_mod)
    application = main_mod.create_app()
    with TestClient(application) as client:
        yield client

    reset_login_attempts()
    database.reset_engine()
    config.get_settings.cache_clear()


def _setup_admin(client: TestClient, username: str = "opsadmin", remember: bool = True):
    return client.post(
        "/api/auth/setup",
        json={
            "username": username,
            "password": TEST_PASSWORD,
            "remember": remember,
        },
    )


def test_first_run_setup_creates_hashed_admin_and_session(auth_client: TestClient):
    from app.database import get_session_factory
    from app.models import AdminUser
    from app.services.auth_service import verify_password_hash

    me = auth_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "required": True,
        "setup_required": True,
        "authenticated": False,
        "username": None,
    }

    assert auth_client.get("/api/settings").status_code == 401

    too_short = auth_client.post(
        "/api/auth/setup",
        json={"username": "ab", "password": "short", "remember": True},
    )
    assert too_short.status_code == 422

    setup = _setup_admin(auth_client)
    assert setup.status_code == 200
    body = setup.json()
    assert body["required"] is True
    assert body["setup_required"] is False
    assert body["authenticated"] is True
    assert body["username"] == "opsadmin"
    set_cookie = setup.headers.get("set-cookie", "")
    assert "ag_admin_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie

    with get_session_factory()() as db:
        admins = db.query(AdminUser).all()
        assert len(admins) == 1
        admin = admins[0]
        assert admin.username == "opsadmin"
        assert admin.password_hash != TEST_PASSWORD
        assert TEST_PASSWORD not in admin.password_hash
        assert admin.password_hash.startswith("pbkdf2_sha256$310000$")
        assert verify_password_hash(TEST_PASSWORD, admin.password_hash)
        assert not verify_password_hash("wrong-password", admin.password_hash)

    assert auth_client.get("/api/auth/me").json()["authenticated"] is True
    assert auth_client.get("/api/settings").status_code == 200

    duplicate = _setup_admin(auth_client, username="secondadmin")
    assert duplicate.status_code == 409
    assert "已初始化" in duplicate.json()["detail"]


def test_login_failure_success_logout_and_guard(auth_client: TestClient):
    assert _setup_admin(auth_client, remember=False).status_code == 200

    logout = auth_client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert logout.json()["authenticated"] is False
    assert auth_client.get("/api/auth/me").json()["authenticated"] is False
    assert auth_client.get("/api/settings").status_code == 401

    wrong_user = auth_client.post(
        "/api/auth/login",
        json={"username": "nobody", "password": TEST_PASSWORD, "remember": True},
    )
    assert wrong_user.status_code == 401
    assert wrong_user.json()["detail"] == "账号或密码错误"

    wrong_password = auth_client.post(
        "/api/auth/login",
        json={"username": "opsadmin", "password": "definitely-wrong", "remember": True},
    )
    assert wrong_password.status_code == 401

    login = auth_client.post(
        "/api/auth/login",
        json={"username": "opsadmin", "password": TEST_PASSWORD, "remember": True},
    )
    assert login.status_code == 200
    assert login.json()["authenticated"] is True
    assert login.json()["username"] == "opsadmin"
    assert auth_client.get("/api/dashboard/summary").status_code == 200


def test_tampered_and_expired_session_tokens_are_rejected(auth_client: TestClient):
    from app.services.auth_service import (
        SESSION_COOKIE,
        create_session_token,
        verify_session_token,
    )

    assert _setup_admin(auth_client).status_code == 200
    token = auth_client.cookies.get(SESSION_COOKIE)
    assert token
    assert verify_session_token(token) is not None
    assert verify_session_token(f"{token}tampered") is None

    expired, _ttl = create_session_token(1, "opsadmin", remember=False, now=1_000)
    assert verify_session_token(expired, now=1_000 + (72 * 3600) + 1) is None

    auth_client.cookies.clear()
    assert auth_client.get("/api/settings").status_code == 401
    auth_client.cookies.set(SESSION_COOKIE, f"{token}tampered")
    assert auth_client.get("/api/settings").status_code == 401


def test_internal_token_allows_service_api_without_browser_cookie(auth_client: TestClient):
    assert auth_client.get("/api/health").status_code == 200
    assert _setup_admin(auth_client).status_code == 200
    assert auth_client.post("/api/auth/logout").status_code == 200

    assert auth_client.get("/api/dashboard/summary").status_code == 401
    assert (
        auth_client.get(
            "/api/dashboard/summary",
            headers={"X-Internal-Token": "wrong-token"},
        ).status_code
        == 401
    )
    summary = auth_client.get(
        "/api/dashboard/summary",
        headers={"X-Internal-Token": TEST_TOKEN},
    )
    assert summary.status_code == 200
    resources = auth_client.get(
        "/api/resources/activity",
        headers={"X-Internal-Token": TEST_TOKEN},
    )
    assert resources.status_code == 200
