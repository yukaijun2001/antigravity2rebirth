from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


class SecretVault:
    def __init__(self) -> None:
        self._fernet = self._build_fernet()

    @staticmethod
    def _build_fernet() -> Fernet:
        settings = get_settings()
        raw_key = settings.secret_key.strip()
        if raw_key:
            try:
                return Fernet(raw_key.encode("utf-8"))
            except Exception:
                derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
                return Fernet(derived)

        key_path = Path(settings.secret_key_file)
        key_path.parent.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            key_bytes = key_path.read_text(encoding="utf-8").strip().encode("utf-8")
            return Fernet(key_bytes)

        key_bytes = Fernet.generate_key()
        key_path.write_text(key_bytes.decode("utf-8"), encoding="utf-8")
        try:
            key_path.chmod(0o600)
        except OSError:
            pass
        return Fernet(key_bytes)

    def encrypt(self, plaintext: str | None) -> str | None:
        if plaintext is None or plaintext == "":
            return None
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str | None) -> str | None:
        if ciphertext is None or ciphertext == "":
            return None
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return None

    def encrypt_json(self, obj: Any) -> str | None:
        if obj is None:
            return None
        return self.encrypt(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

    def decrypt_json(self, ciphertext: str | None) -> Any:
        raw = self.decrypt(ciphertext)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None


_vault: SecretVault | None = None


def get_vault() -> SecretVault:
    global _vault
    if _vault is None:
        _vault = SecretVault()
    return _vault


def normalize_totp_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    cleaned = re.sub(r"[\s\-]+", "", secret.strip()).upper()
    return cleaned or None


def validate_totp_secret(secret: str) -> tuple[bool, str | None]:
    normalized = normalize_totp_secret(secret)
    if not normalized:
        return False, "Empty TOTP secret"
    try:
        code = pyotp.TOTP(normalized).now()
        if len(code) != 6 or not code.isdigit():
            return False, "Invalid TOTP output"
        return True, normalized
    except Exception as exc:
        return False, f"Invalid Base32 TOTP secret: {exc}"


def generate_totp_code(secret: str) -> dict[str, Any]:
    normalized = normalize_totp_secret(secret)
    if not normalized:
        raise ValueError("Missing TOTP secret")
    totp = pyotp.TOTP(normalized)
    now = int(time.time())
    remaining = totp.interval - (now % totp.interval)
    return {
        "code": totp.now(),
        "remaining_seconds": remaining,
        "interval": totp.interval,
    }


def mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    if len(secret) <= 6:
        return "*" * len(secret)
    return f"{secret[:3]}***{secret[-3:]}"
