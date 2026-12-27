"""Codes from an authenticator app (RFC 6238), and the recovery codes for a lost phone."""

import base64
import hashlib
import hmac
import re
import secrets
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import settings

STEP_S = 30
RECOVERY_CODES = 10
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike


def _box() -> Fernet:
    s = settings()
    key = HKDF(hashes.SHA256(), 32, None, b"two-step secrets").derive((s.data_key or s.jwt_secret).encode())
    return Fernet(base64.urlsafe_b64encode(key))


def new_secret() -> tuple[str, str]:
    """The secret for the person's app, and how it is stored."""
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    return secret, _box().encrypt(secret.encode()).decode()


def opened(stored: str) -> str:
    try:
        return _box().decrypt(stored.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("DATA_KEY is not the one these two-step secrets were stored with") from exc


def address(secret: str, email: str) -> str:
    name = quote(settings().product_name)
    return f"otpauth://totp/{name}:{quote(email)}?secret={secret}&issuer={name}"


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    start = digest[-1] & 15
    return f"{(int.from_bytes(digest[start:start + 4], 'big') & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code: str, after: int | None) -> int | None:
    """A phone's clock may be half a minute off either way."""
    now = int(time.time()) // STEP_S
    for step in (now, now - 1, now + 1):
        if hmac.compare_digest(code_at(secret, step), code) and (after is None or step > after):
            return step
    return None


def _tidy(code: str) -> str:
    return re.sub(r"[\s-]", "", code).upper()


def _fingerprint(user_id, code: str) -> str:
    return hashlib.sha256(f"{user_id}:{code}".encode()).hexdigest()


def accept(db, user: dict, code: str) -> str | None:
    """'app' or 'recovery' when the code is right. Either kind works once."""
    code = _tidy(code)
    if code.isascii() and code.isdigit() and len(code) == 6:
        step = matching_step(opened(user["totp_secret"]), code, user["totp_step"])
        if step:
            db.execute("UPDATE users SET totp_step = %s WHERE id = %s", [step, user["id"]])
        return "app" if step else None
    used = db.execute("UPDATE recovery_codes SET used_at = now() WHERE user_id = %s AND code_hash = %s AND used_at IS NULL RETURNING 1",
                      [user["id"], _fingerprint(user["id"], code)]).fetchone()
    return "recovery" if used else None


def new_recovery_codes(db, user_id) -> list[str]:
    codes = ["".join(secrets.choice(LETTERS) for _ in range(12)) for _ in range(RECOVERY_CODES)]
    db.execute("DELETE FROM recovery_codes WHERE user_id = %s", [user_id])
    for code in codes:
        db.execute("INSERT INTO recovery_codes (user_id, code_hash) VALUES (%s,%s)", [user_id, _fingerprint(user_id, code)])
    return [f"{c[:4]}-{c[4:8]}-{c[8:]}" for c in codes]


def switch_off(db, user_id) -> None:
    db.execute("UPDATE users SET totp_secret = NULL, totp_waiting = NULL, totp_step = NULL WHERE id = %s", [user_id])
    db.execute("DELETE FROM recovery_codes WHERE user_id = %s", [user_id])
