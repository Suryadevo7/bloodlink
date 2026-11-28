"""Phone normalisation, OTP hashing and JWT tokens."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import timedelta

import jwt

from .settings import settings, utcnow

_IN_MOBILE = re.compile(r"^[6-9]\d{9}$")


def normalize_phone(raw: str) -> str:
    """Return an Indian mobile number in E.164 (+91XXXXXXXXXX) or raise ValueError."""
    digits = re.sub(r"[\s\-()]", "", raw or "")
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("0091"):
        digits = digits[4:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not _IN_MOBILE.match(digits):
        raise ValueError("enter a valid 10-digit Indian mobile number")
    return "+91" + digits


def new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(phone: str, code: str) -> str:
    return hmac.new(settings.jwt_secret.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def otp_matches(phone: str, code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_otp(phone, code), code_hash)


def issue_token(user_id: str, role: str, bank_id: str | None) -> str:
    now = utcnow()
    payload = {"sub": user_id, "role": role, "bank": bank_id, "iat": int(now.timestamp()),
               "exp": int((now + timedelta(hours=settings.jwt_ttl_hours)).timestamp())}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    """Verify signature, then check expiry against the app clock (so tests can move time)."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                         options={"require": ["exp", "sub"], "verify_exp": False})
    if payload["exp"] < int(utcnow().timestamp()):
        raise jwt.ExpiredSignatureError("token expired")
    return payload
