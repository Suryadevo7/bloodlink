"""Data-principal rights (DPDP Act 2023): access, erasure; plus admin oversight."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..consent import POLICY_VERSION, PURPOSES
from ..db import get_db
from ..deps import audit, current_user, require
from ..models import AuditLog, Bank, Consent, DonationRequest, OtpChallenge, RequestContact, Role, User
from ..settings import utcnow

router = APIRouter(tags=["privacy"])


@router.get("/me/export")
def export_my_data(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = user.donor
    consents = db.scalars(select(Consent).where(Consent.user_id == user.id).order_by(Consent.id)).all()
    contacts = db.execute(select(RequestContact, DonationRequest, Bank)
                          .join(DonationRequest, DonationRequest.id == RequestContact.request_id)
                          .join(Bank, Bank.id == DonationRequest.bank_id)
                          .where(RequestContact.donor_user_id == user.id).order_by(RequestContact.id)).all()
    activity = db.scalars(select(AuditLog).where(AuditLog.actor_id == user.id).order_by(AuditLog.id)).all()
    audit(db, user, "privacy.export", "user", user.id, request=request)
    db.commit()
    return {
        "generated_at": utcnow().isoformat(),
        "account": {"id": user.id, "phone": user.phone, "name": user.name, "role": user.role.value,
                    "created_at": user.created_at.isoformat() if user.created_at else None},
        "donor_profile": None if p is None else {
            "blood_group": p.blood_group, "group_verified": p.group_verified, "sex": p.sex.value,
            "date_of_birth": p.date_of_birth.isoformat(), "approx_lat": p.lat, "approx_lon": p.lon,
            "last_donation_date": p.last_donation_date.isoformat() if p.last_donation_date else None,
            "available": p.available, "donations_count": p.donations_count,
            "push_notifications_enabled": p.push_token is not None},
        "consents": [{"purpose": c.purpose, "granted": c.granted, "policy_version": c.policy_version,
                      "at": c.created_at.isoformat() if c.created_at else None} for c in consents],
        "requests_received": [{"bank": b.name, "blood_group": r.blood_group, "status": c.status,
                               "notified_at": c.notified_at.isoformat(), "distance_km": round(c.distance_km, 1)}
                              for c, r, b in contacts],
        "activity": [{"action": a.action, "at": a.at.isoformat() if a.at else None} for a in activity],
    }


@router.delete("/me")
def delete_my_account(request: Request, user: User = Depends(require(Role.donor)), db: Session = Depends(get_db)):
    """Erase personal data. Pseudonymous records (anonymous stock movements, request statistics,
    audit entries) are kept without anything that identifies the person."""
    for purpose in PURPOSES:
        db.add(Consent(user_id=user.id, purpose=purpose, policy_version=POLICY_VERSION, granted=False))
    if user.donor is not None:
        db.delete(user.donor)
    db.execute(update(RequestContact).where(RequestContact.donor_user_id == user.id,
                                            RequestContact.status == "notified").values(status="expired"))
    db.execute(delete(OtpChallenge).where(OtpChallenge.phone == user.phone))
    user.phone = f"deleted-{user.id[:8]}"
    user.name = None
    user.is_active = False
    user.deleted_at = utcnow()
    audit(db, user, "privacy.delete", "user", user.id, request=request)
    db.commit()
    return {"deleted": True}


@router.post("/admin/users/{user_id}/deactivate")
def deactivate_user(user_id: str, request: Request, admin: User = Depends(require(Role.admin)),
                    db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "user not found")
    if u.id == admin.id:
        raise HTTPException(409, "you cannot deactivate yourself")
    u.is_active = False
    audit(db, admin, "user.deactivate", "user", u.id, request=request)
    db.commit()
    return {"id": u.id, "is_active": False}


@router.get("/admin/audit")
def audit_log(limit: int = Query(default=100, ge=1, le=1000), action: str | None = None,
              admin: User = Depends(require(Role.admin)), db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        q = q.where(AuditLog.action == action)
    return [{"at": a.at.isoformat() if a.at else None, "actor_id": a.actor_id, "action": a.action,
             "entity": a.entity, "entity_id": a.entity_id, "detail": a.detail, "ip": a.ip} for a in db.scalars(q)]


def purge(db: Session) -> dict:
    """Retention: drop used/expired OTP challenges after 1 day; strip IPs from audit entries after 180 days."""
    now = utcnow()
    n_otp = db.execute(delete(OtpChallenge).where(OtpChallenge.created_at < now - timedelta(days=1))).rowcount
    n_ip = db.execute(update(AuditLog).where(AuditLog.at < now - timedelta(days=180), AuditLog.ip.is_not(None))
                      .values(ip=None)).rowcount
    db.commit()
    return {"otp_deleted": n_otp, "audit_ips_cleared": n_ip}
