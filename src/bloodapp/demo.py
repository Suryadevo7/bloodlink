"""Demo city: loads the synthetic bloodlink world into the app and keeps it moving.

Everything created here is flagged `is_demo` and is fictional. Demo donors get
phone numbers starting +910 (not a valid Indian mobile prefix), so they can
never receive an SMS or log in.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from . import stock
from .consent import POLICY_VERSION
from .models import AppMeta, Bank, Batch, Consent, DailyStock, DonorProfile, GroupLevel, Role, Sex, StockEvent, User
from .settings import today

log = logging.getLogger("bloodapp.demo")
DEMO_SHELF_LIFE = 42  # the synthetic world simulates 42-day red cells
HISTORY_DAYS = 45
CITY = "Demo City"


@lru_cache(maxsize=1)
def _world():
    from bloodlink import config as C
    from bloodlink.store import load_table
    daily = load_table("daily")
    return C, daily.set_index(["day", "bank_id", "blood_group"]).sort_index(), int(daily.day.max())


def anchor(db: Session) -> date | None:
    m = db.get(AppMeta, "demo_anchor")
    return date.fromisoformat(m.value) if m else None


def seed(db: Session) -> dict:
    """Create the demo city with history ending yesterday. Refuses to run twice."""
    if anchor(db) is not None:
        raise RuntimeError("demo city already seeded")
    from bloodlink.donors import DonorState
    from bloodlink.store import load_table
    C, daily_idx, _ = _world()
    banks = load_table("banks")
    snap = load_table("inventory_snapshot")
    end_syn = C.VAL_END_DAY
    anc = today() - timedelta(days=1)

    def real(syn_day: int) -> date:
        return anc + timedelta(days=int(syn_day) - end_syn)

    bank_ids = {}
    for b in banks.itertuples(index=False):
        bank = Bank(code=f"DEMO-{b.bank_id}", name=f"{b.name} (demo)", kind=b.kind, city=CITY,
                    lat=float(b.lat), lon=float(b.lon), is_demo=True, forecast_method="model")
        db.add(bank)
        db.flush()
        bank_ids[b.bank_id] = bank.id

    daily = daily_idx.reset_index()
    hist = daily[(daily.day > end_syn - HISTORY_DAYS) & (daily.day <= end_syn)]
    last = hist[hist.day == end_syn]
    for r in last.itertuples(index=False):
        db.add(GroupLevel(bank_id=bank_ids[r.bank_id], blood_group=r.blood_group,
                          safe_level=int(r.safe_level), target_level=int(round(r.target_level))))
    db.execute(insert(DailyStock), [{
        "bank_id": bank_ids[r.bank_id], "blood_group": r.blood_group, "day": real(r.day),
        "donations_in": int(r.donations_in), "donations_walkin": int(r.donations_walkin),
        "donations_recalled": int(r.donations_recalled), "units_used": int(r.units_used),
        "unmet_units": int(r.unmet_units), "units_expired": int(r.units_expired), "units_discarded": 0,
        "expiring_3d": int(r.expiring_3d), "inventory_end": int(r.inventory_end),
        "safe_level": int(r.safe_level), "target_level": int(round(r.target_level)),
    } for r in hist.itertuples(index=False)])
    db.execute(insert(Batch), [{
        "bank_id": bank_ids[r.bank_id], "blood_group": r.blood_group,
        "collected_on": anc - timedelta(days=int(r.age_days)),
        "expires_on": anc - timedelta(days=int(r.age_days)) + timedelta(days=DEMO_SHELF_LIFE),
        "units_initial": int(r.units), "units_remaining": int(r.units), "event_id": None,
    } for r in snap.itertuples(index=False)])

    # donors with their history as of the end of the synthetic validation period
    donors = load_table("donors")
    dd = load_table("donor_donations")
    con = load_table("contacts")
    st = DonorState(donors, dd[dd.day <= end_syn], con[con.day <= end_syn])
    st.advance_to(end_syn + 1)
    rng = np.random.default_rng(C.SEED + 7)
    sexes = rng.choice(["male", "female"], len(donors), p=[0.7, 0.3])
    users, profiles, consents = [], [], []
    for i, d in enumerate(donors.itertuples(index=False)):
        uid = f"demo-donor-{i:05d}"
        users.append({"id": uid, "phone": f"+910{i:09d}", "name": f"Demo donor {i:04d}", "role": Role.donor,
                      "is_active": True, "is_demo": True})
        age = int(d.age)
        last = st.last_don[i]
        profiles.append({
            "user_id": uid, "blood_group": d.blood_group, "group_verified": True, "sex": Sex(sexes[i]),
            "date_of_birth": date(anc.year - age, 1 + i % 12, 1 + i % 28), "lat": float(d.lat), "lon": float(d.lon),
            "last_donation_date": None if np.isnan(last) else real(last), "available": True,
            "donations_count": int(st.n_don[i]), "prior_contacts": int(st.n_contacts[i]),
            "prior_responses": int(st.n_resp[i]), "push_token": None})
        consents.append({"user_id": uid, "purpose": "donor_matching", "policy_version": POLICY_VERSION,
                         "granted": True})
    db.execute(insert(User), users)
    db.execute(insert(DonorProfile), profiles)
    db.execute(insert(Consent), consents)
    db.add(AppMeta(key="demo_anchor", value=anc.isoformat()))
    db.commit()
    return {"banks": len(bank_ids), "history_days": HISTORY_DAYS, "donors": len(users),
            "batches": len(snap), "anchor": anc.isoformat()}


def feed_day(db: Session, bank: Bank, d: date) -> None:
    """Before a demo bank closes day d, replay that day's synthetic donations and demand."""
    if not bank.is_demo:
        return
    anc = anchor(db)
    if anc is None or d <= anc:
        return
    already = db.scalar(select(StockEvent.id).where(StockEvent.bank_id == bank.id, StockEvent.day == d,
                                                    StockEvent.created_by.is_(None)).limit(1))
    if already:
        return
    C, daily_idx, last_syn = _world()
    n_test = last_syn - C.VAL_END_DAY
    off = (d - anc).days
    syn = C.VAL_END_DAY + 1 + (off - 1) % n_test  # replay the test period, wrapping around
    syn_bank = bank.code.removeprefix("DEMO-")
    for g in ["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]:
        r = daily_idx.loc[(syn, syn_bank, g)]
        if r.donations_walkin:
            stock.add_donation(db, bank.id, g, int(r.donations_walkin), day=d, source="walk_in",
                               shelf_life_days=DEMO_SHELF_LIFE)
        if r.donations_recalled:
            stock.add_donation(db, bank.id, g, int(r.donations_recalled), day=d, source="recall",
                               shelf_life_days=DEMO_SHELF_LIFE)
        demand = int(r.units_used + r.unmet_units)
        if demand:
            stock.issue(db, bank.id, g, demand, day=d)
