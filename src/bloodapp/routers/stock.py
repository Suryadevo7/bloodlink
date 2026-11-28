"""Stock entry by bank staff, live stock view and 72-hour risk."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import demo, forecast, stock
from ..db import get_db
from ..deps import audit, require, staff_bank_id
from ..models import Bank, DailyStock, GroupLevel, Role, User
from ..realtime import hub
from ..schemas import DiscardIn, DonationIn, LevelsIn, UsageIn
from ..settings import today

router = APIRouter(tags=["stock"])
staff_or_admin = require(Role.staff, Role.admin)


def _bank(db: Session, user: User, bank_id: str) -> Bank:
    staff_bank_id(user, bank_id)
    b = db.get(Bank, bank_id)
    if b is None or not b.is_active:
        raise HTTPException(404, "bank not found")
    return b


def _after_change(db: Session, bank: Bank) -> list[dict]:
    db.commit()
    items = forecast.live_risk(db, [bank])
    msg = {"bank_id": bank.id, "summary": forecast.summarize(items), "groups": items}
    hub.publish(f"bank:{bank.id}", "risk.updated", msg)
    hub.publish("admin", "risk.updated", msg)
    return items


@router.post("/banks/{bank_id}/stock/donations", status_code=201)
def record_donation(bank_id: str, body: DonationIn, request: Request, user: User = Depends(staff_or_admin),
                    db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    forecast.refresh(db, before_close=demo.feed_day)
    stock.lock_bank(db, bank.id)
    donor_id = None
    if body.donor_phone:
        donor = db.scalar(select(User).where(User.phone == body.donor_phone, User.role == Role.donor))
        if donor is None or donor.donor is None:
            raise HTTPException(404, "no registered donor with that phone number")
        if donor.donor.blood_group != body.blood_group:
            raise HTTPException(409, f"donor is registered as {donor.donor.blood_group}; verify the group first")
        donor.donor.last_donation_date = today()
        donor.donor.donations_count += 1
        donor.donor.group_verified = True
        donor_id = donor.id
    ev = stock.add_donation(db, bank.id, body.blood_group, body.units, source=body.source,
                            shelf_life_days=body.shelf_life_days, actor_id=user.id, donor_user_id=donor_id)
    audit(db, user, "stock.donation", "bank", bank.id, {"group": body.blood_group, "units": body.units,
                                                        "event": ev.id, "donor": donor_id}, request)
    return {"event_id": ev.id, "risk": _after_change(db, bank)}


@router.post("/banks/{bank_id}/stock/usage", status_code=201)
def record_usage(bank_id: str, body: UsageIn, request: Request, user: User = Depends(staff_or_admin),
                 db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    forecast.refresh(db, before_close=demo.feed_day)
    stock.lock_bank(db, bank.id)
    ev = stock.issue(db, bank.id, body.blood_group, body.units, actor_id=user.id)
    audit(db, user, "stock.usage", "bank", bank.id, {"group": body.blood_group, "units": body.units,
                                                     "served": ev.units_applied, "unmet": ev.unmet}, request)
    return {"event_id": ev.id, "served": ev.units_applied, "unmet": ev.unmet, "risk": _after_change(db, bank)}


@router.post("/banks/{bank_id}/stock/discards", status_code=201)
def record_discard(bank_id: str, body: DiscardIn, request: Request, user: User = Depends(staff_or_admin),
                   db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    forecast.refresh(db, before_close=demo.feed_day)
    stock.lock_bank(db, bank.id)
    ev = stock.discard(db, bank.id, body.blood_group, body.units, body.reason, actor_id=user.id)
    audit(db, user, "stock.discard", "bank", bank.id, {"group": body.blood_group, "units": body.units,
                                                       "reason": body.reason}, request)
    return {"event_id": ev.id, "risk": _after_change(db, bank)}


@router.get("/banks/{bank_id}/stock")
def bank_stock(bank_id: str, user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    forecast.refresh(db, before_close=demo.feed_day)
    items = forecast.live_risk(db, [bank])
    return {"bank": {"id": bank.id, "code": bank.code, "name": bank.name, "forecast_method": bank.forecast_method},
            "today": today().isoformat(), "summary": forecast.summarize(items), "groups": items}


@router.get("/banks/{bank_id}/history")
def bank_history(bank_id: str, days: int = Query(default=30, ge=1, le=365), user: User = Depends(staff_or_admin),
                 db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    forecast.refresh(db, before_close=demo.feed_day)
    rows = db.scalars(select(DailyStock).where(DailyStock.bank_id == bank.id,
                                               DailyStock.day > today() - timedelta(days=days + 1))
                      .order_by(DailyStock.day, DailyStock.blood_group))
    return [{c.name: (getattr(r, c.name).isoformat() if c.name == "day" else getattr(r, c.name))
             for c in DailyStock.__table__.columns if c.name != "bank_id"} for r in rows]


@router.put("/banks/{bank_id}/levels")
def set_levels(bank_id: str, body: LevelsIn, request: Request, user: User = Depends(staff_or_admin),
               db: Session = Depends(get_db)):
    bank = _bank(db, user, bank_id)
    for g, lv in body.levels.items():
        row = db.get(GroupLevel, (bank.id, g)) or GroupLevel(bank_id=bank.id, blood_group=g)
        row.safe_level, row.target_level = lv.safe_level, lv.target_level
        db.add(row)
    audit(db, user, "bank.levels", "bank", bank.id, {g: lv.model_dump() for g, lv in body.levels.items()}, request)
    db.commit()
    return stock.levels(db, bank.id)


@router.get("/risk")
def city_risk(city: str | None = None, user: User = Depends(staff_or_admin), db: Session = Depends(get_db)):
    """Risk across all active banks (or one city): lets staff see where nearby stock may be available."""
    forecast.refresh(db, before_close=demo.feed_day)
    q = select(Bank).where(Bank.is_active.is_(True)).order_by(Bank.code)
    if city:
        q = q.where(Bank.city.ilike(city))
    items = forecast.live_risk(db, db.scalars(q).all())
    return {"today": today().isoformat(), "summary": forecast.summarize(items), "items": items}

