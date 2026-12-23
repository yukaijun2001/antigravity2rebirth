from __future__ import annotations

import csv
import io
import json
from typing import Any

from sqlalchemy.orm import Session

from app.crypto import get_vault, mask_secret, normalize_totp_secret, validate_totp_secret
from app.models import Account
from app.services.proxy_service import assign_least_loaded_proxy, parse_proxy_url


def parse_import_records(raw_text: str, delimiter: str = "----") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Parse single or batch import payloads supporting:
      1. JSON array of objects
      2. Delimited lines: email----password or email----password----totp_secret[----proxy_url]
      3. CSV with header (email,password,totp_secret,proxy_url,notes)
    """
    stripped = raw_text.strip()
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    if not stripped:
        return records, errors

    # JSON format
    if stripped.startswith("["):
        try:
            data = json.loads(stripped)
            if isinstance(data, list):
                for idx, item in enumerate(data, start=1):
                    if not isinstance(item, dict):
                        errors.append({"line": idx, "error": "JSON item must be an object"})
                        continue
                    email = str(item.get("email") or "").strip().lower()
                    password = str(item.get("password") or "").strip()
                    totp_secret = item.get("totp_secret") or item.get("totp") or item.get("2fa")
                    proxy_url = item.get("proxy_url") or item.get("proxy")
                    notes = item.get("notes")
                    if not email or "@" not in email or not password:
                        errors.append({"line": idx, "error": "Missing valid email or password"})
                        continue
                    records.append(
                        {
                            "line": idx,
                            "email": email,
                            "password": password,
                            "totp_secret": str(totp_secret).strip() if totp_secret else None,
                            "proxy_url": str(proxy_url).strip() if proxy_url else None,
                            "notes": str(notes).strip() if notes else None,
                        }
                    )
                return records, errors
        except json.JSONDecodeError as exc:
            errors.append({"line": 1, "error": f"Invalid JSON: {exc}"})
            return records, errors

    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return records, errors

    # CSV format detection (header contains email and password, and no custom delimiter)
    first_lower = lines[0].lower()
    if delimiter not in lines[0] and "," in lines[0] and "email" in first_lower and "password" in first_lower:
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        for idx, row in enumerate(reader, start=2):
            normalized_row = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k}
            email = normalized_row.get("email", "").lower()
            password = normalized_row.get("password", "")
            totp_secret = (
                normalized_row.get("totp_secret")
                or normalized_row.get("totp")
                or normalized_row.get("2fa")
                or normalized_row.get("secret")
                or None
            )
            proxy_url = normalized_row.get("proxy_url") or normalized_row.get("proxy") or None
            notes = normalized_row.get("notes") or None
            if not email or "@" not in email or not password:
                errors.append({"line": idx, "error": "Missing valid email or password"})
                continue
            records.append(
                {
                    "line": idx,
                    "email": email,
                    "password": password,
                    "totp_secret": totp_secret,
                    "proxy_url": proxy_url,
                    "notes": notes,
                }
            )
        return records, errors

    # Delimited text format: email----password[----totp_secret][----proxy_url]
    for idx, line in enumerate(lines, start=1):
        parts = [p.strip() for p in line.split(delimiter)]
        if len(parts) < 2:
            errors.append({"line": idx, "raw": line[:80], "error": f"Expected at least 2 fields separated by '{delimiter}'"})
            continue
        email = parts[0].lower()
        password = parts[1]
        totp_secret = parts[2] if len(parts) >= 3 and parts[2] else None
        proxy_url = parts[3] if len(parts) >= 4 and parts[3] else None
        if not email or "@" not in email:
            errors.append({"line": idx, "raw": line[:80], "error": "Invalid email address"})
            continue
        if not password:
            errors.append({"line": idx, "raw": line[:80], "error": "Empty password"})
            continue
        records.append(
            {
                "line": idx,
                "email": email,
                "password": password,
                "totp_secret": totp_secret,
                "proxy_url": proxy_url,
                "notes": None,
            }
        )
    return records, errors


def import_accounts_batch(
    db: Session,
    raw_text: str,
    delimiter: str = "----",
    group_id: int | None = None,
    auto_assign_proxy: bool = False,
    overwrite_existing: bool = True,
    recheck_interval_hours: int | None = None,
) -> dict[str, Any]:
    vault = get_vault()
    parsed, errors = parse_import_records(raw_text, delimiter=delimiter)
    created = 0
    updated = 0
    skipped = 0

    for item in parsed:
        totp_clean = None
        if item["totp_secret"]:
            ok, norm_or_err = validate_totp_secret(item["totp_secret"])
            if not ok:
                errors.append({"line": item["line"], "email": item["email"], "error": norm_or_err})
                continue
            totp_clean = norm_or_err

        custom_proxy_enc = None
        custom_proxy_masked = None
        if item.get("proxy_url"):
            try:
                pinfo = parse_proxy_url(item["proxy_url"])
                custom_proxy_enc = vault.encrypt(pinfo["normalized"])
                custom_proxy_masked = pinfo["masked"]
            except ValueError as exc:
                errors.append({"line": item["line"], "email": item["email"], "error": str(exc)})
                continue

        existing = db.query(Account).filter(Account.email == item["email"]).first()
        if existing:
            if not overwrite_existing:
                skipped += 1
                continue
            existing.password_encrypted = vault.encrypt(item["password"]) or ""
            if totp_clean is not None:
                existing.totp_secret_encrypted = vault.encrypt(totp_clean)
                existing.has_totp_secret = True
                existing.totp_secret_masked = mask_secret(totp_clean)
            if group_id is not None:
                existing.group_id = group_id
            if custom_proxy_enc is not None:
                existing.custom_proxy_encrypted = custom_proxy_enc
                existing.custom_proxy_masked = custom_proxy_masked
            if recheck_interval_hours is not None:
                existing.recheck_interval_hours = recheck_interval_hours
            if item.get("notes"):
                existing.notes = item["notes"]
            updated += 1
        else:
            bound_proxy_id = None
            if auto_assign_proxy and custom_proxy_enc is None:
                candidate = assign_least_loaded_proxy(db)
                if candidate is not None:
                    bound_proxy_id = candidate.id
            account = Account(
                email=item["email"],
                password_encrypted=vault.encrypt(item["password"]) or "",
                totp_secret_encrypted=vault.encrypt(totp_clean) if totp_clean else None,
                has_totp_secret=bool(totp_clean),
                totp_secret_masked=mask_secret(totp_clean) if totp_clean else None,
                group_id=group_id,
                proxy_id=bound_proxy_id,
                custom_proxy_encrypted=custom_proxy_enc,
                custom_proxy_masked=custom_proxy_masked,
                recheck_interval_hours=recheck_interval_hours,
                notes=item.get("notes"),
            )
            db.add(account)
            db.flush()
            created += 1

    db.commit()
    return {
        "total_lines": len(parsed) + len(errors),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }
