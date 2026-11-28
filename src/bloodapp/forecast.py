"""72-hour shortage risk for every bank and blood group.

Two methods:
- "model": the LightGBM forecaster from the bloodlink research package, scored on
  the last closed day's features. Used only for banks whose `forecast_method` is
  "model" (the demo city, where it was trained and validated) and that have at
  least 28 closed days of history.
- "rule": a transparent days-of-stock rule. The default for real banks until a
  model has been validated on their own data.

Both are combined with *live* stock: a group whose current stock is already
below its safe level is a "shortage" immediately, and the live rule can raise
(never lower) the level between day closes.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from functools import lru_cache

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import stock
from .eligibility import BLOOD_GROUPS
from .models import Bank, DailyStock, RiskSnapshot
from .settings import today

log = logging.getLogger("bloodapp.forecast")
LEVELS = ["ok", "watch", "high", "shortage"]
HIGH_RISK = 0.25
MIN_MODEL_HISTORY = 28
HISTORY_DAYS = 45


@lru_cache(maxsize=1)
def model_artifact():
    try:
        import joblib

        from bloodlink import config as C
        return joblib.load(C.MODEL_DIR / "forecast.joblib")
    except Exception as exc:  # model not built: everything falls back to the rule
        log.warning("forecast model unavailable (%s); using the days-of-stock rule only", exc)
        return None


def rule_level(stock_units: int, safe: int, target: int, avg_demand: float | None, expiring_3d: int) -> tuple[str, float | None]:
    """Days-of-stock rule. Returns (level, days_of_stock)."""
    if stock_units < safe:
        return "shortage", None if avg_demand is None else stock_units / max(avg_demand, 0.1)
    dos = None if avg_demand is None else stock_units / max(avg_demand, 0.1)
    if (dos is not None and dos < 2) or stock_units - expiring_3d < safe:
        return "high", dos
    if (dos is not None and dos < 3) or stock_units < 0.5 * target:
        return "watch", dos
    return "ok", dos


def _worst(a: str, b: str) -> str:
    return a if LEVELS.index(a) >= LEVELS.index(b) else b


def _history(db: Session, since: date) -> pd.DataFrame:
    rows = db.execute(select(DailyStock).where(DailyStock.day >= since)).scalars().all()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([{c.name: getattr(r, c.name) for c in DailyStock.__table__.columns} for r in rows])
    df["date"] = pd.to_datetime(df["day"])
    df["day"] = (df["date"] - pd.Timestamp("2000-01-01")).dt.days
    return df


def _model_scores(db: Session, banks: list[Bank], as_of: date, hist: pd.DataFrame) -> dict:
    """{(bank_id, group): (p, features)} for model banks with enough history."""
    art = model_artifact()
    model_banks = [b for b in banks if b.forecast_method == "model"]
    if art is None or not model_banks or hist.empty:
        return {}
    from bloodlink.features import build_features
    counts = hist[hist.date <= pd.Timestamp(as_of)].groupby("bank_id").date.nunique()
    eligible = {b.id for b in model_banks if counts.get(b.id, 0) >= MIN_MODEL_HISTORY}
    if not eligible:
        return {}
    banks_df = pd.DataFrame([{"bank_id": b.id, "lat": b.lat, "lon": b.lon} for b in banks
                             if b.id in set(hist.bank_id)])
    feats = build_features(hist[hist.date <= pd.Timestamp(as_of)], banks_df)
    today_rows = feats[(feats.date == pd.Timestamp(as_of)) & feats.bank_id.isin(eligible)]
    if today_rows.empty:
        return {}
    p = art["model"].predict_proba(today_rows[art["features"]], num_iteration=art["best_iteration"])[:, 1]
    out = {}
    for (_, r), pi in zip(today_rows.iterrows(), p):
        out[(r.bank_id, r.blood_group)] = (float(pi), {f: float(r[f]) for f in art["features"]})
    return out


def refresh(db: Session, before_close=None) -> date:
    """Close all banks through yesterday and store yesterday's closed-day forecasts. Idempotent."""
    as_of = today() - timedelta(days=1)
    banks = db.scalars(select(Bank).where(Bank.is_active.is_(True))).all()
    for b in banks:
        stock.ensure_closed(db, b, as_of, before_close=before_close)
    db.flush()
    done = {bid for (bid,) in db.execute(select(RiskSnapshot.bank_id).where(RiskSnapshot.as_of == as_of))}
    todo = [b for b in banks if b.id not in done and stock.last_closed_day(db, b.id) == as_of]
    if todo:
        hist = _history(db, as_of - timedelta(days=HISTORY_DAYS))
        scores = _model_scores(db, banks, as_of, hist)
        thr = model_artifact()["threshold"] if model_artifact() else None
        day_rows = hist[hist.date == pd.Timestamp(as_of)].set_index(["bank_id", "blood_group"])
        demand7 = _avg_demand(hist, as_of)
        for b in todo:
            for g in BLOOD_GROUPS:
                r = day_rows.loc[(b.id, g)]
                avg = demand7.get((b.id, g))
                level, dos = rule_level(int(r.inventory_end), int(r.safe_level), int(r.target_level), avg,
                                        int(r.expiring_3d))
                method, risk, feats = "rule", None, None
                if (b.id, g) in scores:
                    p, feats = scores[(b.id, g)]
                    method, risk = "model", p
                    model_lvl = "shortage" if r.inventory_end < r.safe_level else (
                        "high" if p >= HIGH_RISK else "watch" if p >= thr else "ok")
                    level = model_lvl
                db.add(RiskSnapshot(bank_id=b.id, blood_group=g, as_of=as_of, method=method, risk=risk,
                                    level=level, inventory_end=int(r.inventory_end), safe_level=int(r.safe_level),
                                    days_of_stock=None if dos is None else round(float(dos), 2), features=feats))
    db.commit()
    return as_of


def _avg_demand(hist: pd.DataFrame, as_of: date, days: int = 7) -> dict:
    if hist.empty:
        return {}
    win = hist[(hist.date > pd.Timestamp(as_of - timedelta(days=days))) & (hist.date <= pd.Timestamp(as_of))]
    g = win.assign(demand=win.units_used + win.unmet_units).groupby(["bank_id", "blood_group"])
    n = g.demand.count()
    mean = g.demand.mean()
    return {k: float(v) for k, v in mean.items() if n[k] >= 3}


def live_risk(db: Session, banks: list[Bank]) -> list[dict]:
    """Current risk per bank/group: closed-day forecast combined with live stock."""
    as_of = today() - timedelta(days=1)
    snaps = {(s.bank_id, s.blood_group): s for s in db.scalars(
        select(RiskSnapshot).where(RiskSnapshot.as_of == as_of, RiskSnapshot.bank_id.in_([b.id for b in banks])))}
    hist = _history(db, as_of - timedelta(days=7))
    demand7 = _avg_demand(hist, as_of)
    thr = model_artifact()["threshold"] if model_artifact() else None
    out = []
    for b in banks:
        cur = stock.current_stock(db, b.id)
        exp3 = stock.expiring_soon(db, b.id)
        lv = stock.levels(db, b.id)
        for g in BLOOD_GROUPS:
            safe, target = lv.get(g, (2, 6))
            live_lvl, dos = rule_level(cur[g], safe, target, demand7.get((b.id, g)), exp3[g])
            s = snaps.get((b.id, g))
            level = _worst(s.level, live_lvl) if s else live_lvl
            if cur[g] >= safe and level == "shortage":
                level = "high"  # restocked since the close: no longer short, but still at risk
            out.append({
                "bank_id": b.id, "bank_code": b.code, "bank_name": b.name, "lat": b.lat, "lon": b.lon,
                "blood_group": g, "stock": cur[g], "expiring_3d": exp3[g], "safe_level": safe,
                "target_level": target, "days_of_stock": None if dos is None else round(float(dos), 1),
                "level": level, "risk": None if s is None or s.risk is None else round(s.risk, 4),
                "method": s.method if s else "rule", "forecast_as_of": as_of.isoformat() if s else None,
                "alert_threshold": thr if s is not None and s.method == "model" else None,
            })
    return out


def summarize(items: list[dict]) -> dict:
    counts = {lvl: 0 for lvl in LEVELS}
    for it in items:
        counts[it["level"]] += 1
    return counts


__all__ = ["refresh", "live_risk", "rule_level", "summarize"]
