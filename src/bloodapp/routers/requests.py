"""Donation requests: staff create and track them; donors receive and answer them."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import consent as consent_mod
from .. import demo, forecast, matching, notify, stock
from ..db import get_db
from ..deps import audit, require, staff_bank_id
from ..models import Bank, DonationRequest, RequestContact, Role, User
from ..realtime import hub
from ..schemas import CloseRequestIn, NotifyMoreIn, OutcomeIn, RequestIn, RespondIn
from ..settings import IST, today, utcnow

router = APIRouter(tags=["requests"])
staff_or_admin = require(Role.staff, Role.admin)
REQUEST_TTL_HOURS = 48
QUIET_HOURS = (22, 7)  # no push 22:00-07:00 IST unless critical


def _masked(name: str | None) -> str:
    if not name:
        return "Donor"
    parts = name.split()
    return " ".join(p[0] + "." for p in parts[:-1]) + (" " if len(parts) > 1 else "") + parts[-1][0] + "."


def _expire_stale(db: Session, req: DonationRequest) -> None:
    if req.status == "open" and req.expires_at <= utcnow():
        req.status = "expired"
        req.closed_at = req.expires_at
        for c in db.scalars(select(RequestContact).where(RequestContact.request_id == req.id,
                                                         RequestContact.status == "notified")):
            c.status = "expired"


def _contact_out(db: Session, c: RequestContact) -> dict:
    u = db.get(User, c.donor_user_id)
    shared = c.status in ("accepted", "donated", "no_show")
    return {"contact_id": c.id, "rank": c.rank, "donor": _masked(u.name) if u else "Donor",
            "blood_group": u.donor.blood_group if u and u.donor else None,
            "distance_km": round(c.distance_km, 1), "p_response": round(c.p_response, 3),
            "status": c.status, "push_sent": c.push_sent,
            "notified_at": c.notified_at.isoformat(), "responded_at": c.responded_at.isoformat() if c.responded_at else None,
            # the donor's phone is shared only after they accept
            "phone": u.phone if (shared and u) else None}


def _request_out(db: Session, r: DonationRequest, with_contacts: bool = True) -> dict:
    contacts = db.scalars(select(RequestContact).where(RequestContact.request_id == r.id)
                          .order_by(RequestContact.rank)).all()
    counts = {s: 0 for s in ["notified", "accepted", "declined", "donated", "no_show", "expired"]}
    for c in contacts:
        counts[c.status] += 1
    out = {"id": r.id, "bank_id": r.bank_id, "blood_group": r.blood_group, "units_needed": r.units_needed,
           "urgency": r.urgency, "status": r.status, "note": r.note, "created_at": r.created_at.isoformat(),
           "expires_at": r.expires_at.isoformat(), "counts": counts}
    if with_contacts:
        out["contacts"] = [_contact_out(db, c) for c in contacts]
    return out


def _notify(db: Session, bank: Bank, req: DonationRequest, count: int) -> tuple[int, float]:
    already = {uid for (uid,) in db.execute(select(RequestContact.donor_user_id)
                                             .where(RequestContact.request_id == req.id))}
    start_rank = len(already)
    cands, radius = matching.rank(db, bank, req.blood_group, req.urgency, count, exclude=already)
    now = utcnow()
    hour = now.astimezone(IST).hour
    quiet = (hour >= QUIET_HOURS[0] or hour < QUIET_HOURS[1]) and req.urgency != "critical"
    for i, c in enumerate(cands):
        rc = RequestContact(request_id=req.id, donor_user_id=c.user_id, rank=start_rank + i + 1,
                            p_response=c.p_response, score=c.score, distance_km=c.distance_km, notified_at=now)
        db.add(rc)
        db.flush()
        u = db.get(User, c.user_id)
        token = u.donor.push_token if u and u.donor else None
        if token and not quiet and consent_mod.has(db, u.id, "push_notifications"):
            rc.push_sent = notify.push().send(
                token, f"Urgent: {req.blood_group} blood needed",
                f"{bank.name} is {c.distance_km:.1f} km from you. Can you donate?",
                {"type": "donation_request", "contact_id": rc.id, "request_id": req.id})
        hub.publish(f"user:{c.user_id}", "request.new", {"contact_id": rc.id, "request_id": req.id})
    return len(cands), radius


def _get_request(db: Session, user: User, bank_id: str, request_id: str) -> tuple[Bank, DonationRequest]:
    staff_bank_id(user, bank_id)
    req = db.get(DonationRequest, request_id)
    if req is None or req.bank_id != bank_id:
        raise HTTPException(404, "request not found")
    _expire_stale(db, req)
    return db.get(Bank, bank_id), req


# ------------------------------------------------------------------ staff
@router.post("/banks/{bank_id}/requests", status_code=201)
def create_request(bank_id: str, body: RequestIn, request: Request, user: User = Depends(staff_or_admin),
                   db: Session = Depends(get_db)):
    staff_bank_id(user, bank_id)
    bank = db.get(Bank, bank_id)
    if bank is None:
        raise HTTPException(404, "bank not found")
    urgency = body.urgency
    if urgency is None:  # derive from current risk
        forecast.refresh(db, before_close=demo.feed_day)
        lvl = next(it["level"] for it in forecast.live_risk(db, [bank]) if it["blood_group"] == body.blood_group)
        urgency = {"shortage": "critical", "high": "high"}.get(lvl, "standard")
    now = utcnow()
    req = DonationRequest(bank_id=bank.id, blood_group=body.blood_group, units_needed=body.units_needed,
                          urgency=urgency, note=body.note, created_by=user.id, created_at=now,
                          expires_at=now + timedelta(hours=REQUEST_TTL_HOURS))
    db.add(req)
    db.flush()
    n, radius = _notify(db, bank, req, body.notify_count)
    audit(db, user, "request.create", "request", req.id, {"group": body.blood_group, "units": body.units_needed,
                                                          "urgency": urgency, "notified": n}, request)
    db.commit()
    out = _request_out(db, req)
    out["search_radius_km"] = radius
    hub.publish(f"bank:{bank.id}", "request.updated", {"request_id": req.id})
    return out


@router.get("/banks/{bank_id}/requests")
def list_requests(bank_id: str, status: str | None = None, user: User = Depends(staff_or_admin),
                  db: Session = Depends(get_db)):
    staff_bank_id(user, bank_id)
    q = select(DonationRequest).where(DonationRequest.bank_id == bank_id).order_by(DonationRequest.created_at.desc())
    reqs = db.scalars(q.limit(100)).all()
    for r in reqs:
        _expire_stale(db, r)
    db.commit()
    return [_request_out(db, r, with_contacts=False) for r in reqs if status is None or r.status == status]


@router.get("/banks/{bank_id}/requests/{request_id}")
def get_request(bank_id: str, request_id: str, user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    _, req = _get_request(db, user, bank_id, request_id)
    db.commit()
    return _request_out(db, req)


@router.post("/banks/{bank_id}/requests/{request_id}/notify-more")
def notify_more(bank_id: str, request_id: str, body: NotifyMoreIn, request: Request,
                user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    bank, req = _get_request(db, user, bank_id, request_id)
    if req.status != "open":
        raise HTTPException(409, f"request is {req.status}")
    n, _ = _notify(db, bank, req, body.count)
    audit(db, user, "request.notify_more", "request", req.id, {"notified": n}, request)
    db.commit()
    hub.publish(f"bank:{bank.id}", "request.updated", {"request_id": req.id})
    return _request_out(db, req)


@router.post("/banks/{bank_id}/requests/{request_id}/close")
def close_request(bank_id: str, request_id: str, body: CloseRequestIn, request: Request,
                  user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    _, req = _get_request(db, user, bank_id, request_id)
    if req.status != "open":
        raise HTTPException(409, f"request is already {req.status}")
    req.status, req.closed_at = body.status, utcnow()
    for c in db.scalars(select(RequestContact).where(RequestContact.request_id == req.id,
                                                     RequestContact.status == "notified")):
        c.status = "expired"
        hub.publish(f"user:{c.donor_user_id}", "request.closed", {"contact_id": c.id})
    audit(db, user, "request.close", "request", req.id, {"status": body.status}, request)
    db.commit()
    hub.publish(f"bank:{bank_id}", "request.updated", {"request_id": req.id})
    return _request_out(db, req)


@router.post("/banks/{bank_id}/requests/{request_id}/contacts/{contact_id}/outcome")
def record_outcome(bank_id: str, request_id: str, contact_id: int, body: OutcomeIn, request: Request,
                   user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    bank, req = _get_request(db, user, bank_id, request_id)
    c = db.get(RequestContact, contact_id)
    if c is None or c.request_id != req.id:
        raise HTTPException(404, "contact not found")
    if c.status != "accepted":
        raise HTTPException(409, "only donors who accepted can be marked donated or no-show")
    c.status = body.outcome
    if body.outcome == "donated":
        donor = db.get(User, c.donor_user_id)
        forecast.refresh(db, before_close=demo.feed_day)
        stock.lock_bank(db, bank.id)
        stock.add_donation(db, bank.id, donor.donor.blood_group, 1, source="recall",
                           shelf_life_days=body.shelf_life_days, actor_id=user.id, donor_user_id=donor.id)
        donor.donor.last_donation_date = today()
        donor.donor.donations_count += 1
        donor.donor.group_verified = True
    audit(db, user, "request.outcome", "request", req.id, {"contact": c.id, "outcome": body.outcome}, request)
    db.commit()
    hub.publish(f"bank:{bank.id}", "request.updated", {"request_id": req.id})
    hub.publish(f"user:{c.donor_user_id}", "request.outcome", {"contact_id": c.id, "outcome": body.outcome})
    return _request_out(db, req)


# ------------------------------------------------------------------ donor
@router.get("/me/requests")
def my_requests(user: User = Depends(require(Role.donor)), db: Session = Depends(get_db)):
    rows = db.execute(select(RequestContact, DonationRequest, Bank)
                      .join(DonationRequest, DonationRequest.id == RequestContact.request_id)
                      .join(Bank, Bank.id == DonationRequest.bank_id)
                      .where(RequestContact.donor_user_id == user.id)
                      .order_by(RequestContact.notified_at.desc()).limit(50)).all()
    out = []
    for c, r, b in rows:
        _expire_stale(db, r)
        accepted = c.status in ("accepted", "donated", "no_show")
        out.append({"contact_id": c.id, "status": c.status, "request_status": r.status,
                    "blood_group": r.blood_group, "urgency": r.urgency, "units_needed": r.units_needed,
                    "note": r.note, "distance_km": round(c.distance_km, 1), "notified_at": c.notified_at.isoformat(),
                    "expires_at": r.expires_at.isoformat(),
                    "bank": {"name": b.name, "city": b.city, "lat": b.lat, "lon": b.lon,
                             "phone": b.phone if accepted else None}})
    db.commit()
    return out


@router.post("/me/requests/{contact_id}/respond")
def respond(contact_id: int, body: RespondIn, request: Request, user: User = Depends(require(Role.donor)),
            db: Session = Depends(get_db)):
    c = db.get(RequestContact, contact_id)
    if c is None or c.donor_user_id != user.id:
        raise HTTPException(404, "request not found")
    req = db.get(DonationRequest, c.request_id)
    _expire_stale(db, req)
    if req.status != "open" or c.status != "notified":
        db.commit()
        raise HTTPException(409, "this request is no longer open")
    c.status = "accepted" if body.accept else "declined"
    c.responded_at = utcnow()
    audit(db, user, "request.respond", "request", req.id, {"accept": body.accept}, request)
    db.commit()
    hub.publish(f"bank:{req.bank_id}", "request.updated", {"request_id": req.id, "contact_id": c.id,
                                                           "status": c.status})
    bank = db.get(Bank, req.bank_id)
    return {"contact_id": c.id, "status": c.status,
            "bank": {"name": bank.name, "phone": bank.phone if body.accept else None,
                     "lat": bank.lat, "lon": bank.lon}}
