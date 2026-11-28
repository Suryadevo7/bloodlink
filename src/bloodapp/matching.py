"""Find and rank donors for a request.

Hard filters (a donor is never contacted unless all hold):
  active account with a donor profile, marked available, current consent for
  donor matching, compatible ABO/RhD group, eligible under the India rules
  (age, 90/120-day interval), within the search radius, not already contacted
  for this request, under the monthly contact cap, and demo donors only for
  demo banks (real people are never contacted about demo requests).

Ranking: P(respond) from the bloodlink response model x distance decay by
urgency x rare-donor preservation x recent-contact fatigue. The response model
was trained on the synthetic world, so for real donors it is a starting prior
until it can be retrained on the app's own request outcomes.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .eligibility import compatible_groups
from .eligibility import check as eligibility_check
from .models import Bank, DonorProfile, RequestContact, User
from .settings import IST, utcnow

log = logging.getLogger("bloodapp.matching")

SEARCH_RADII_KM = (15.0, 30.0)
DISTANCE_SCALE_KM = {"critical": 8.0, "high": 15.0, "standard": 25.0}
RARE_PRESERVE = 0.6
FATIGUE_DAYS = 7
FATIGUE_PENALTY = 0.5
MAX_CONTACTS_PER_30_DAYS = 4
FEATURES = ["distance_km", "hour", "hist_contacts", "hist_responses", "resp_rate_smooth", "n_donations",
            "days_since_donation", "days_since_contact", "age", "exact_match"]


@lru_cache(maxsize=1)
def response_model():
    try:
        import joblib

        from bloodlink import config as C
        return joblib.load(C.MODEL_DIR / "response.joblib")
    except Exception as exc:
        log.warning("response model unavailable (%s); ranking by distance and history only", exc)
        return None


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


@dataclass
class Candidate:
    user_id: str
    name: str | None
    blood_group: str
    distance_km: float
    p_response: float
    score: float


_CONSENTED = text("""
    SELECT DISTINCT ON (user_id) user_id, granted FROM consents
    WHERE purpose = 'donor_matching' ORDER BY user_id, id DESC
""")


def _history(db: Session, user_ids: list[str], today: date) -> pd.DataFrame:
    if not user_ids:
        return pd.DataFrame(columns=["n", "accepted", "last", "recent"])
    since = utcnow() - timedelta(days=30)
    rows = db.execute(select(
        RequestContact.donor_user_id,
        func.count(),
        func.count().filter(RequestContact.status.in_(["accepted", "donated", "no_show"])),
        func.max(RequestContact.notified_at),
        func.count().filter(RequestContact.notified_at >= since),
    ).where(RequestContact.donor_user_id.in_(user_ids)).group_by(RequestContact.donor_user_id)).all()
    return pd.DataFrame(rows, columns=["uid", "n", "accepted", "last", "recent"]).set_index("uid")


def rank(db: Session, bank: Bank, blood_group: str, urgency: str, k: int, exclude: set[str] = frozenset(),
         hour: int | None = None) -> tuple[list[Candidate], float]:
    now = utcnow()
    today = now.astimezone(IST).date()
    hour = now.astimezone(IST).hour if hour is None else hour
    comp = list(compatible_groups(blood_group))
    q = (select(User.id, User.name, DonorProfile)
         .join(DonorProfile, DonorProfile.user_id == User.id)
         .where(User.is_active.is_(True), User.deleted_at.is_(None), User.is_demo.is_(bank.is_demo),
                DonorProfile.available.is_(True), DonorProfile.blood_group.in_(comp)))
    rows = db.execute(q).all()
    consent = {uid: g for uid, g in db.execute(_CONSENTED)}
    rows = [r for r in rows if consent.get(r[0]) and r[0] not in exclude]
    rows = [r for r in rows if eligibility_check(r[2].sex.value, r[2].date_of_birth, r[2].last_donation_date,
                                                 today).eligible]
    if not rows:
        return [], SEARCH_RADII_KM[0]
    lat = np.array([r[2].lat for r in rows])
    lon = np.array([r[2].lon for r in rows])
    dist = haversine_km(lat, lon, bank.lat, bank.lon)
    hist = _history(db, [r[0] for r in rows], today)
    radius = SEARCH_RADII_KM[0]
    for radius in SEARCH_RADII_KM:
        if (dist <= radius).sum() >= k:
            break
    keep = []
    for i, r in enumerate(rows):
        h = hist.loc[r[0]] if r[0] in hist.index else None
        if dist[i] > radius or (h is not None and h.recent >= MAX_CONTACTS_PER_30_DAYS):
            continue
        keep.append(i)
    if not keep:
        return [], radius
    feats = []
    for i in keep:
        p = rows[i][2]
        h = hist.loc[rows[i][0]] if rows[i][0] in hist.index else None
        n_c = p.prior_contacts + (int(h.n) if h is not None else 0)
        n_r = p.prior_responses + (int(h.accepted) if h is not None else 0)
        last_c = (now - h["last"]).days if h is not None and pd.notna(h["last"]) else 365
        feats.append({
            "distance_km": dist[i], "hour": hour, "hist_contacts": n_c, "hist_responses": n_r,
            "resp_rate_smooth": (n_r + 1) / (n_c + 5), "n_donations": p.donations_count,
            "days_since_donation": 1000.0 if p.last_donation_date is None else min((today - p.last_donation_date).days, 1000),
            "days_since_contact": float(min(last_c, 365)),
            "age": today.year - p.date_of_birth.year, "exact_match": int(p.blood_group == blood_group),
        })
    f = pd.DataFrame(feats)
    art = response_model()
    if art is not None:
        prob = art["model"].predict_proba(f[FEATURES], num_iteration=art["best_iteration"])[:, 1]
    else:
        prob = f.resp_rate_smooth.values
    score = prob * np.exp(-f.distance_km.values / DISTANCE_SCALE_KM[urgency])
    groups = np.array([rows[i][2].blood_group for i in keep])
    score = score * np.where((groups == "O-") & (blood_group != "O-"), RARE_PRESERVE, 1.0)
    score = score * np.where(f.days_since_contact.values < FATIGUE_DAYS, FATIGUE_PENALTY, 1.0)
    order = np.argsort(-score, kind="stable")[:k]
    out = [Candidate(rows[keep[j]][0], rows[keep[j]][1], groups[j], float(f.distance_km.iat[j]),
                     float(prob[j]), float(score[j])) for j in order]
    return out, radius
