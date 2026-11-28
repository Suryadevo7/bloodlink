"""Inventory engine: batches, FIFO issue, discards and day close.

Stock for any past day is reconstructed exactly from batches (units in) and
batch draws (units out), so a day can be closed late without losing accuracy.
A batch is usable up to the day before `expires_on`; on `expires_on` its
remaining units count as expired.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .eligibility import BLOOD_GROUPS
from .models import Bank, Batch, BatchDraw, DailyStock, GroupLevel, StockEvent
from .settings import today

RARE = {"O-", "A-", "B-", "AB-"}
DEFAULT_SHELF_LIFE_DAYS = 35   # CPDA-1 whole blood / red cells; SAGM red cells keep 42 days
MAX_BACKFILL_DAYS = 400


def lock_bank(db: Session, bank_id: str) -> None:
    """Serialise stock changes and day closes per bank (row lock, released at commit)."""
    db.execute(select(Bank.id).where(Bank.id == bank_id).with_for_update())


def create_default_levels(db: Session, bank_id: str) -> None:
    for g in BLOOD_GROUPS:
        safe, target = (2, 6) if g in RARE else (5, 15)
        db.add(GroupLevel(bank_id=bank_id, blood_group=g, safe_level=safe, target_level=target))


def levels(db: Session, bank_id: str) -> dict[str, tuple[int, int]]:
    rows = db.scalars(select(GroupLevel).where(GroupLevel.bank_id == bank_id))
    return {r.blood_group: (r.safe_level, r.target_level) for r in rows}


# ------------------------------------------------------------------ movements
def add_donation(db: Session, bank_id: str, group: str, units: int, *, day: date | None = None,
                 source: str = "walk_in", shelf_life_days: int = DEFAULT_SHELF_LIFE_DAYS,
                 actor_id: str | None = None, donor_user_id: str | None = None) -> StockEvent:
    day = day or today()
    ev = StockEvent(bank_id=bank_id, blood_group=group, kind="donation", source=source, units=units,
                    units_applied=units, day=day, created_by=actor_id, donor_user_id=donor_user_id)
    db.add(ev)
    db.flush()
    db.add(Batch(bank_id=bank_id, blood_group=group, collected_on=day,
                 expires_on=day + timedelta(days=shelf_life_days), units_initial=units,
                 units_remaining=units, event_id=ev.id))
    return ev


def _draw(db: Session, bank_id: str, group: str, units: int, day: date, ev: StockEvent) -> int:
    batches = db.scalars(select(Batch).where(
        Batch.bank_id == bank_id, Batch.blood_group == group, Batch.units_remaining > 0,
        Batch.collected_on <= day, Batch.expires_on > day,
    ).order_by(Batch.expires_on, Batch.collected_on, Batch.id).with_for_update()).all()
    left = units
    for b in batches:
        if left == 0:
            break
        take = min(left, b.units_remaining)
        b.units_remaining -= take
        db.add(BatchDraw(batch_id=b.id, event_id=ev.id, day=day, units=take))
        left -= take
    return units - left


def issue(db: Session, bank_id: str, group: str, units: int, *, day: date | None = None,
          actor_id: str | None = None) -> StockEvent:
    """Issue units for transfusion, oldest-expiry first. Shortfall is recorded as unmet demand."""
    day = day or today()
    ev = StockEvent(bank_id=bank_id, blood_group=group, kind="usage", units=units, units_applied=0,
                    day=day, created_by=actor_id)
    db.add(ev)
    db.flush()
    served = _draw(db, bank_id, group, units, day, ev)
    ev.units_applied, ev.unmet = served, units - served
    return ev


def discard(db: Session, bank_id: str, group: str, units: int, reason: str, *, day: date | None = None,
            actor_id: str | None = None) -> StockEvent:
    day = day or today()
    if units > current_stock(db, bank_id, day).get(group, 0):
        raise HTTPException(409, f"only {current_stock(db, bank_id, day).get(group, 0)} units of {group} in stock")
    ev = StockEvent(bank_id=bank_id, blood_group=group, kind="discard", source=reason, units=units,
                    units_applied=0, day=day, created_by=actor_id)
    db.add(ev)
    db.flush()
    ev.units_applied = _draw(db, bank_id, group, units, day, ev)
    return ev


# ------------------------------------------------------------------ queries
def current_stock(db: Session, bank_id: str, day: date | None = None) -> dict[str, int]:
    day = day or today()
    rows = db.execute(select(Batch.blood_group, func.sum(Batch.units_remaining)).where(
        Batch.bank_id == bank_id, Batch.collected_on <= day, Batch.expires_on > day,
    ).group_by(Batch.blood_group)).all()
    out = {g: 0 for g in BLOOD_GROUPS}
    out.update({g: int(u) for g, u in rows})
    return out


def expiring_soon(db: Session, bank_id: str, day: date | None = None, within: int = 3) -> dict[str, int]:
    day = day or today()
    rows = db.execute(select(Batch.blood_group, func.sum(Batch.units_remaining)).where(
        Batch.bank_id == bank_id, Batch.expires_on > day, Batch.expires_on <= day + timedelta(days=within),
        Batch.collected_on <= day,
    ).group_by(Batch.blood_group)).all()
    out = {g: 0 for g in BLOOD_GROUPS}
    out.update({g: int(u) for g, u in rows})
    return out


_REMAINING_AT = text("""
    SELECT b.blood_group,
      SUM(CASE WHEN b.expires_on > :d THEN b.units_initial - COALESCE(dr.drawn, 0) ELSE 0 END) AS stock_end,
      SUM(CASE WHEN b.expires_on > :d AND b.expires_on <= :d3 THEN b.units_initial - COALESCE(dr.drawn, 0)
          ELSE 0 END) AS expiring_3d
    FROM batches b
    LEFT JOIN (SELECT batch_id, SUM(units) AS drawn FROM batch_draws WHERE day <= :d GROUP BY batch_id) dr
      ON dr.batch_id = b.id
    WHERE b.bank_id = :bank AND b.collected_on <= :d AND b.expires_on > :d
    GROUP BY b.blood_group
""")
_EXPIRED_ON = text("""
    SELECT b.blood_group, SUM(b.units_initial - COALESCE(dr.drawn, 0)) AS expired
    FROM batches b
    LEFT JOIN (SELECT batch_id, SUM(units) AS drawn FROM batch_draws WHERE day < :d GROUP BY batch_id) dr
      ON dr.batch_id = b.id
    WHERE b.bank_id = :bank AND b.expires_on = :d AND b.collected_on < :d
    GROUP BY b.blood_group
""")


def close_day(db: Session, bank_id: str, d: date) -> None:
    """Write the DailyStock rows for bank/day d (idempotent)."""
    if db.scalar(select(func.count()).select_from(DailyStock).where(
            DailyStock.bank_id == bank_id, DailyStock.day == d)):
        return
    lv = levels(db, bank_id)
    rem = {r.blood_group: r for r in db.execute(_REMAINING_AT, {"d": d, "d3": d + timedelta(days=3), "bank": bank_id})}
    exp = {r.blood_group: int(r.expired) for r in db.execute(_EXPIRED_ON, {"d": d, "bank": bank_id})}
    ev = db.execute(select(
        StockEvent.blood_group,
        func.sum(StockEvent.units_applied).filter(StockEvent.kind == "donation"),
        func.sum(StockEvent.units_applied).filter((StockEvent.kind == "donation") & (StockEvent.source == "recall")),
        func.sum(StockEvent.units_applied).filter(StockEvent.kind == "usage"),
        func.sum(StockEvent.unmet).filter(StockEvent.kind == "usage"),
        func.sum(StockEvent.units_applied).filter(StockEvent.kind == "discard"),
    ).where(StockEvent.bank_id == bank_id, StockEvent.day == d).group_by(StockEvent.blood_group)).all()
    agg = {r[0]: [int(x or 0) for x in r[1:]] for r in ev}
    for g in BLOOD_GROUPS:
        don, rec, used, unmet, disc = agg.get(g, [0, 0, 0, 0, 0])
        r = rem.get(g)
        safe, target = lv.get(g, (2, 6))
        db.add(DailyStock(bank_id=bank_id, blood_group=g, day=d, donations_in=don, donations_walkin=don - rec,
                          donations_recalled=rec, units_used=used, unmet_units=unmet, units_expired=exp.get(g, 0),
                          units_discarded=disc, expiring_3d=int(r.expiring_3d) if r else 0,
                          inventory_end=int(r.stock_end) if r else 0, safe_level=safe, target_level=target))


def first_activity_day(db: Session, bank_id: str) -> date | None:
    d1 = db.scalar(select(func.min(Batch.collected_on)).where(Batch.bank_id == bank_id))
    d2 = db.scalar(select(func.min(StockEvent.day)).where(StockEvent.bank_id == bank_id))
    days = [d for d in (d1, d2) if d is not None]
    return min(days) if days else None


def last_closed_day(db: Session, bank_id: str) -> date | None:
    return db.scalar(select(func.max(DailyStock.day)).where(DailyStock.bank_id == bank_id))


def ensure_closed(db: Session, bank: Bank, through: date | None = None, before_close=None) -> int:
    """Close every day up to `through` (default: yesterday). Returns days closed."""
    through = through or (today() - timedelta(days=1))
    last = last_closed_day(db, bank.id)
    start = last + timedelta(days=1) if last else first_activity_day(db, bank.id)
    if start is None or start > through:
        return 0
    start = max(start, through - timedelta(days=MAX_BACKFILL_DAYS))
    lock_bank(db, bank.id)
    n = 0
    d = start
    while d <= through:
        if before_close:
            before_close(db, bank, d)
        close_day(db, bank.id, d)
        n += 1
        d += timedelta(days=1)
    return n
