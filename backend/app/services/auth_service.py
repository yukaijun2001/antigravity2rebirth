from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AdminUser

SESSION_COOKIE = "ag_admin_session"
PBKDF2_ALGORITHM = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 310_000
MAX_PBKDF2_ITERATIONS = 1_000_000
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_FAILURES = 8
LOGIN_LOCK_SECONDS = 300

_attempt_lock = threading.Lock()
_login_failures: dict[str, list[float]] = {}
_DUMMY_PASSWORD_HASH: str | None = None


class AuthConfigurationError(RuntimeError):
    """Raised when the local session-signing key cannot be read or created."""


class AuthRateLimitError(RuntimeError):
    """Raised when repeated login failures temporarily lock an address."""


class AdminAlreadyExistsError(RuntimeError):
    """Raised when setup is attempted after the administrator was created."""


def _session_secret() -> bytes:
    settings = get_settings()
    configured = settings.session_secret.strip()
    if configured:
        return configured.encode("utf-8")

    key_path = Path(settings.session_secret_file)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if key_path.exists():
            existing = key_path.read_text(encoding="utf-8").strip()
            if existing:
                return existing.encode("utf-8")
        generated = secrets.token_urlsafe(48)
        key_path.write_text(generated, encoding="utf-8")
        try:
            key_path.chmod(0o600)
        except OSError:
            pass
        return generated.encode("utf-8")
    except OSError as exc:
        raise AuthConfigurationError("无法读取或创建会话签名密钥") from exc


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(f"{value}{padding}".encode("ascii"))


def _sign(payload: bytes) -> str:
    return _b64encode(hmac.new(_session_secret(), payload, hashlib.sha256).digest())


def normalize_admin_username(username: str) -> str:
    return username.strip()


def validate_new_admin_credentials(username: str, password: str) -> str | None:
    normalized = normalize_admin_username(username)
    if len(normalized) < 3 or len(normalized) > 64:
        return "管理员账号长度需为 3–64 个字符"
    if any(char.isspace() or ord(char) < 32 for char in normalized):
        return "管理员账号不能包含空格或控制字符"
    if len(password) < 8 or len(password) > 512:
        return "管理员密码长度需为 8–512 个字符"
    if not password.strip():
        return "管理员密码不能全部为空白字符"
    return None


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return (
        f"{PBKDF2_ALGORITHM}${PBKDF2_ITERATIONS}"
        f"${_b64encode(salt)}${_b64encode(digest)}"
    )


def verify_password_hash(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_raw, salt_raw, digest_raw = encoded.split("$", 3)
        iterations = int(iterations_raw)
        salt = _b64decode(salt_raw)
        expected = _b64decode(digest_raw)
    except (ValueError, TypeError):
        return False
    if algorithm != PBKDF2_ALGORITHM:
        return False
    if iterations < 100_000 or iterations > MAX_PBKDF2_ITERATIONS:
        return False
    if len(salt) < 16 or len(expected) != hashlib.sha256().digest_size:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def _dummy_password_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("invalid-placeholder-credential")
    return _DUMMY_PASSWORD_HASH


def get_admin(db: Session) -> AdminUser | None:
    return db.query(AdminUser).order_by(AdminUser.id.asc()).first()


def admin_exists(db: Session) -> bool:
    return get_admin(db) is not None


def create_admin(db: Session, username: str, password: str) -> AdminUser:
    normalized = normalize_admin_username(username)
    if get_admin(db) is not None:
        raise AdminAlreadyExistsError("管理员已初始化")
    admin = AdminUser(
        id=1,
        username=normalized,
        password_hash=hash_password(password),
    )
    db.add(admin)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AdminAlreadyExistsError("管理员已初始化") from exc
    db.refresh(admin)
    return admin


def verify_admin_credentials(
    db: Session,
    username: str,
    password: str,
) -> tuple[bool, AdminUser | None, str | None]:
    normalized = normalize_admin_username(username)
    admin = db.query(AdminUser).filter(AdminUser.username == normalized).first()
    if admin is None:
        verify_password_hash(password, _dummy_password_hash())
        return False, None, "账号或密码错误"
    valid = verify_password_hash(password, admin.password_hash)
    if not valid:
        return False, None, "账号或密码错误"
    return True, admin, None


def create_session_token(
    admin_id: int,
    username: str,
    *,
    remember: bool = False,
    now: int | None = None,
) -> tuple[str, int]:
    settings = get_settings()
    issued_at = int(time.time() if now is None else now)
    ttl_seconds = (
        max(1, settings.admin_remember_ttl_days) * 86400
        if remember
        else max(1, settings.admin_session_ttl_hours) * 3600
    )
    payload = {
        "uid": admin_id,
        "sub": username,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "nonce": secrets.token_urlsafe(12),
    }
    encoded = _b64encode(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    return f"{encoded}.{_sign(encoded.encode('ascii'))}", ttl_seconds


def verify_session_token(
    token: str | None,
    *,
    now: int | None = None,
) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    encoded, signature = token.rsplit(".", 1)
    if not encoded or not signature:
        return None
    try:
        expected = _sign(encoded.encode("ascii"))
    except (AuthConfigurationError, UnicodeEncodeError):
        return None
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_b64decode(encoded).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    admin_id = payload.get("uid")
    subject = payload.get("sub")
    expires_at = payload.get("exp")
    issued_at = payload.get("iat")
    current = int(time.time() if now is None else now)
    if not isinstance(admin_id, int) or admin_id <= 0:
        return None
    if not isinstance(subject, str) or not subject.strip():
        return None
    if not isinstance(expires_at, int) or expires_at <= current:
        return None
    if not isinstance(issued_at, int) or issued_at > current + 60:
        return None
    return payload


def session_payload_from_request(request: Request) -> dict[str, Any] | None:
    return verify_session_token(request.cookies.get(SESSION_COOKIE))


def session_admin_from_request(request: Request, db: Session) -> AdminUser | None:
    payload = session_payload_from_request(request)
    if payload is None:
        return None
    admin = db.get(AdminUser, payload["uid"])
    if admin is None:
        return None
    if not hmac.compare_digest(
        admin.username.encode("utf-8"),
        str(payload["sub"]).encode("utf-8"),
    ):
        return None
    return admin


def authenticated_admin_from_request(request: Request) -> AdminUser | None:
    payload = session_payload_from_request(request)
    if payload is None:
        return None
    from app.database import get_session_factory

    with get_session_factory()() as db:
        admin = db.get(AdminUser, payload["uid"])
        if admin is None:
            return None
        if not hmac.compare_digest(
            admin.username.encode("utf-8"),
            str(payload["sub"]).encode("utf-8"),
        ):
            return None
        return admin


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def check_login_rate_limit(request: Request) -> None:
    key = _client_key(request)
    now = time.monotonic()
    with _attempt_lock:
        failures = [
            stamp
            for stamp in _login_failures.get(key, [])
            if now - stamp < LOGIN_WINDOW_SECONDS
        ]
        if failures:
            _login_failures[key] = failures
        else:
            _login_failures.pop(key, None)
        if len(failures) >= LOGIN_MAX_FAILURES:
            latest = failures[-1]
            if now - latest < LOGIN_LOCK_SECONDS:
                raise AuthRateLimitError("登录尝试次数过多，请稍后再试")
            _login_failures.pop(key, None)


def record_login_failure(request: Request) -> None:
    key = _client_key(request)
    now = time.monotonic()
    with _attempt_lock:
        failures = [
            stamp
            for stamp in _login_failures.get(key, [])
            if now - stamp < LOGIN_WINDOW_SECONDS
        ]
        failures.append(now)
        _login_failures[key] = failures[-LOGIN_MAX_FAILURES * 2 :]


def clear_login_failures(request: Request) -> None:
    with _attempt_lock:
        _login_failures.pop(_client_key(request), None)


def reset_login_attempts() -> None:
    with _attempt_lock:
        _login_failures.clear()


def verify_internal_api_token(token: str | None) -> bool:
    configured = get_settings().internal_api_token
    if not configured or not token:
        return False
    return hmac.compare_digest(token, configured)
