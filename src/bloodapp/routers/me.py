"""The signed-in user's own account: profile, consent, availability, push token."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import consent as consent_mod
from ..db import get_db
from ..deps import audit, current_user, require
from ..eligibility import check
from ..models import Consent, DonorProfile, Role, Sex, User
from ..schemas import AvailabilityIn, ConsentIn, DonorProfileIn, PushTokenIn
from ..settings import settings, utcnow

router = APIRouter(prefix="/me", tags=["me"])


def _profile_out(p: DonorProfile | None) -> dict | None:
    if p is None:
        return None
    el = check(p.sex.value, p.date_of_birth, p.last_donation_date, utcnow().date())
    return {"blood_group": p.blood_group, "group_verified": p.group_verified, "sex": p.sex.value,
            "date_of_birth": p.date_of_birth.isoformat(), "lat": p.lat, "lon": p.lon,
            "last_donation_date": p.last_donation_date.isoformat() if p.last_donation_date else None,
            "available": p.available, "push_enabled": p.push_token is not None,
            "eligibility": {"eligible": el.eligible, "reason": el.reason,
                            "next_eligible_date": el.next_eligible_date.isoformat() if el.next_eligible_date else None}}


@router.get("")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"id": user.id, "phone": user.phone, "name": user.name, "role": user.role.value,
            "bank": {"id": user.bank.id, "name": user.bank.name} if user.bank else None,
            "consents": consent_mod.current(db, user.id), "donor_profile": _profile_out(user.donor)}


@router.get("/consents/purposes")
def consent_purposes():
    return {"policy_version": consent_mod.POLICY_VERSION, "purposes": consent_mod.PURPOSES}


@router.post("/consents")
def set_consent(body: ConsentIn, request: Request, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    if body.policy_version != consent_mod.POLICY_VERSION:
        raise HTTPException(409, f"please review the current privacy policy ({consent_mod.POLICY_VERSION})")
    db.add(Consent(user_id=user.id, purpose=body.purpose, policy_version=body.policy_version, granted=body.granted))
    if body.purpose == "donor_matching" and not body.granted and user.donor:
        user.donor.available = False  # withdrawing consent stops all matching immediately
    if body.purpose == "push_notifications" and not body.granted and user.donor:
        user.donor.push_token = None
    audit(db, user, "consent.set", "consent", body.purpose, {"granted": body.granted}, request)
    db.commit()
    return consent_mod.current(db, user.id)


@router.put("/donor-profile")
def upsert_profile(body: DonorProfileIn, request: Request, user: User = Depends(require(Role.donor)),
                   db: Session = Depends(get_db)):
    if not consent_mod.has(db, user.id, "donor_matching"):
        raise HTTPException(403, "consent for donor matching is required before registering as a donor")
    today = utcnow().date()
    if body.date_of_birth >= today:
        raise HTTPException(422, "date of birth must be in the past")
    if body.last_donation_date and body.last_donation_date > today:
        raise HTTPException(422, "last donation date cannot be in the future")
    nd = settings.location_precision
    p = user.donor or DonorProfile(user_id=user.id)
    if user.donor is not None and p.blood_group != body.blood_group:
        p.group_verified = False  # a changed group must be re-verified by a bank
    p.blood_group = body.blood_group
    p.sex = Sex(body.sex)
    p.date_of_birth = body.date_of_birth
    p.lat, p.lon = round(body.lat, nd), round(body.lon, nd)
    p.last_donation_date = body.last_donation_date
    p.available = body.available
    user.name = body.name
    if user.donor is None:
        db.add(p)
    audit(db, user, "donor.profile_upsert", "user", user.id, request=request)
    db.commit()
    db.refresh(user)
    return _profile_out(user.donor)


@router.put("/availability")
def set_availability(body: AvailabilityIn, user: User = Depends(require(Role.donor)), db: Session = Depends(get_db)):
    if user.donor is None:
        raise HTTPException(404, "complete your donor profile first")
    if body.available and not consent_mod.has(db, user.id, "donor_matching"):
        raise HTTPException(403, "consent for donor matching is required")
    user.donor.available = body.available
    db.commit()
    return {"available": user.donor.available}


@router.put("/push-token")
def set_push_token(body: PushTokenIn, user: User = Depends(require(Role.donor)), db: Session = Depends(get_db)):
    if user.donor is None:
        raise HTTPException(404, "complete your donor profile first")
    if not consent_mod.has(db, user.id, "push_notifications"):
        raise HTTPException(403, "consent for push notifications is required")
    user.donor.push_token = body.token
    db.commit()
    return {"push_enabled": True}
