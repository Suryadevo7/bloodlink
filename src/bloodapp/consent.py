"""Consent ledger helpers (DPDP Act 2023: consent must be specific, recorded and withdrawable)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Consent

POLICY_VERSION = "2026-11"
PURPOSES = {
    "donor_matching": "Use my blood group, approximate location and donation history to match me "
                      "with blood requests from registered blood banks.",
    "push_notifications": "Send me notifications about urgent blood requests that match my blood group.",
}


def current(db: Session, user_id: str) -> dict[str, bool]:
    rows = db.execute(select(Consent).where(Consent.user_id == user_id).order_by(Consent.id)).scalars()
    state: dict[str, bool] = {}
    for r in rows:
        state[r.purpose] = r.granted
    return {p: state.get(p, False) for p in PURPOSES}


def has(db: Session, user_id: str, purpose: str) -> bool:
    return current(db, user_id).get(purpose, False)
