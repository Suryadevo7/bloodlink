"""Phone + one-time-code login."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import notify
from ..db import get_db
from ..deps import audit
from ..models import OtpChallenge, Role, User
from ..schemas import OtpVerifyIn, PhoneIn, TokenOut
from ..security import hash_otp, issue_token, new_otp, otp_matches
from ..settings import settings, utcnow

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/otp/request")
def request_otp(body: PhoneIn, request: Request, db: Session = Depends(get_db)):
    now = utcnow()
    window_start = now - timedelta(seconds=settings.otp_window_seconds)
    recent = db.scalar(select(func.count()).select_from(OtpChallenge).where(
        OtpChallenge.phone == body.phone, OtpChallenge.created_at >= window_start))
    if recent >= settings.otp_max_requests_per_window:
        raise HTTPException(429, "too many codes requested; try again in a few minutes")
    code = new_otp()
    db.add(OtpChallenge(phone=body.phone, code_hash=hash_otp(body.phone, code), created_at=now,
                        expires_at=now + timedelta(seconds=settings.otp_ttl_seconds)))
    audit(db, None, "otp.request", "phone", body.phone[-4:], request=request)
    db.commit()
    notify.sms().send_otp(body.phone, code)
    out = {"sent": True, "expires_in": settings.otp_ttl_seconds}
    if settings.app_env == "dev" and settings.otp_provider == "console":
        out["dev_code"] = code  # convenience for local development only; never in prod
    return out


@router.post("/otp/verify", response_model=TokenOut)
def verify_otp(body: OtpVerifyIn, request: Request, db: Session = Depends(get_db)):
    now = utcnow()
    ch = db.scalar(select(OtpChallenge).where(OtpChallenge.phone == body.phone, OtpChallenge.consumed.is_(False))
                   .order_by(OtpChallenge.id.desc()).limit(1))
    if ch is None or ch.expires_at < now:
        raise HTTPException(400, "code expired or not requested; request a new one")
    if ch.attempts >= settings.otp_max_attempts:
        raise HTTPException(429, "too many wrong attempts; request a new code")
    if not otp_matches(body.phone, body.code, ch.code_hash):
        ch.attempts += 1
        db.commit()
        raise HTTPException(400, "incorrect code")
    ch.consumed = True
    user = db.scalar(select(User).where(User.phone == body.phone))
    is_new = user is None
    if is_new:
        user = User(phone=body.phone, role=Role.donor)
        db.add(user)
        db.flush()
    elif not user.is_active or user.deleted_at is not None:
        raise HTTPException(403, "this account has been deleted or disabled")
    audit(db, user, "auth.login", "user", user.id, {"new": is_new}, request)
    db.commit()
    return TokenOut(access_token=issue_token(user.id, user.role.value, user.bank_id),
                    role=user.role.value, is_new_user=is_new)
