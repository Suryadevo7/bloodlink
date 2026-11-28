"""Live state behind the API: event ingestion, day close, risk scoring and prediction logging.

The live store starts from the warehouse at the end of the validation period
(inventory unit-age snapshot + recent daily history + donor registry state) and
then advances only from events it receives. Days are taken from event
timestamps, never from the system clock.
"""
from __future__ import annotations

import json
import threading
from datetime import date

import duckdb
import joblib
import numpy as np
import pandas as pd

from . import config as C
from .donors import FATIGUE_WINDOW_DAYS, DonorState, rank_donors
from .features import build_features
from .inventory import AgedInventory
from .store import load_table

HISTORY_DAYS = 45
HIGH_RISK = 0.25
SEARCH_RADII_KM = (15.0, 30.0)
DAILY_COLS = ["date", "day", "bank_id", "blood_group", "donations_in", "donations_walkin",
              "donations_recalled", "units_used", "unmet_units", "units_expired", "expiring_3d",
              "inventory_end", "safe_level", "target_level"]


def risk_level(in_shortage: bool, p: float, threshold: float) -> str:
    if in_shortage:
        return "shortage"
    if p >= HIGH_RISK:
        return "high"
    if p >= threshold:
        return "watch"
    return "ok"


class LiveStore:
    def __init__(self, live_db: str | None = None, log_path: str | None = None):
        self.lock = threading.RLock()
        self.forecast = joblib.load(C.MODEL_DIR / "forecast.joblib")
        self.response = joblib.load(C.MODEL_DIR / "response.joblib")
        self.banks = load_table("banks")
        self.bank_xy = self.banks.set_index("bank_id")[["lat", "lon"]]
        self.series = [(b, g) for b in self.banks.bank_id for g in C.BLOOD_GROUPS]
        self.s_index = {k: i for i, k in enumerate(self.series)}

        snap = load_table("inventory_snapshot")
        self.day = int(snap.day.iloc[0])  # last closed day
        hist = np.zeros((len(self.series), C.SHELF_LIFE_DAYS), dtype=np.int64)
        for r in snap.itertuples(index=False):
            hist[self.s_index[(r.bank_id, r.blood_group)], int(r.age_days)] += int(r.units)
        self.inv = AgedInventory(hist)

        daily = load_table("daily")
        hist_df = daily[(daily.day > self.day - HISTORY_DAYS) & (daily.day <= self.day)][DAILY_COLS]
        self.history = hist_df.reset_index(drop=True)
        last = self.history[self.history.day == self.day].set_index(["bank_id", "blood_group"])
        self.safe = np.array([last.at[k, "safe_level"] for k in self.series])
        self.target = np.array([last.at[k, "target_level"] for k in self.series])

        donors = load_table("donors")
        dd = load_table("donor_donations")
        con = load_table("contacts")
        self.donor_state = DonorState(donors, dd[dd.day <= self.day], con[con.day <= self.day])
        self.donor_state.advance_to(self.day + 1)  # contacts up to the last closed day are history
        self.last_shortlisted = np.full(len(donors), -999.0)

        self.events_processed = 0
        self.predictions_logged = 0
        self.latest_risk: pd.DataFrame | None = None
        self._open_new_day()

        C.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log_path = log_path or str(C.LOG_DIR / "predictions.jsonl")
        open(self.log_path, "w").close()
        live_db = live_db or str(C.DATA_DIR / "live.duckdb")
        self.db = duckdb.connect(live_db)
        self.db.execute("DROP TABLE IF EXISTS events; DROP TABLE IF EXISTS predictions; "
                        "DROP TABLE IF EXISTS donor_recommendations")
        self.db.execute("CREATE TABLE events (received_seq BIGINT, day INT, ts TIMESTAMP, event_type VARCHAR, "
                        "bank_id VARCHAR, blood_group VARCHAR, units INT, donor_id VARCHAR, source VARCHAR)")
        self.db.execute("CREATE TABLE predictions (as_of DATE, bank_id VARCHAR, blood_group VARCHAR, "
                        "inventory_end INT, safe_level INT, in_shortage BOOLEAN, risk DOUBLE, alert BOOLEAN, "
                        "level VARCHAR, model_threshold DOUBLE)")
        self.db.execute("CREATE TABLE donor_recommendations (as_of DATE, bank_id VARCHAR, blood_group VARCHAR, "
                        "urgency VARCHAR, rank INT, donor_id VARCHAR, p_response DOUBLE, score DOUBLE, "
                        "distance_km DOUBLE)")
        self.latest_risk = self._score_day()

    # ------------------------------------------------------------------ days
    @property
    def current_date(self) -> date:
        return C.day_to_date(self.day + 1)  # the open (not yet closed) day

    def _open_new_day(self) -> None:
        n = len(self.series)
        self.expired_today = self.inv.start_day()
        self.acc = {"walkin": np.zeros(n, int), "recalled": np.zeros(n, int),
                    "used": np.zeros(n, int), "unmet": np.zeros(n, int)}

    def _close_day(self) -> None:
        d = self.day + 1
        dt = pd.Timestamp(C.day_to_date(d))
        end = self.inv.total
        exp3 = self.inv.expiring_within(C.HORIZON_DAYS)
        rows = pd.DataFrame({
            "date": dt, "day": d,
            "bank_id": [b for b, _ in self.series], "blood_group": [g for _, g in self.series],
            "donations_in": self.acc["walkin"] + self.acc["recalled"],
            "donations_walkin": self.acc["walkin"], "donations_recalled": self.acc["recalled"],
            "units_used": self.acc["used"], "unmet_units": self.acc["unmet"],
            "units_expired": self.expired_today, "expiring_3d": exp3, "inventory_end": end,
            "safe_level": self.safe.astype(int), "target_level": self.target,
        })
        self.history = pd.concat([self.history, rows], ignore_index=True)
        self.history = self.history[self.history.day > d - HISTORY_DAYS].reset_index(drop=True)
        self.day = d
        self.donor_state.advance_to(d + 1)
        self.latest_risk = self._score_day()
        self._open_new_day()

    def advance_to(self, event_day: int) -> int:
        """Close every day before event_day. Returns the number of days closed."""
        closed = 0
        while self.day + 1 < event_day:
            self._close_day()
            closed += 1
        return closed

    # ---------------------------------------------------------------- events
    def ingest(self, events: list[dict]) -> dict:
        with self.lock:
            closed = 0
            rows = []
            for e in events:
                ev_day = C.date_to_day(e["timestamp"].date())
                if ev_day <= self.day:
                    raise ValueError(f"event for {e['timestamp'].date()} is in an already closed day "
                                     f"(last closed {C.day_to_date(self.day)})")
                closed += self.advance_to(ev_day)
                i = self.s_index[(e["bank_id"], e["blood_group"])]
                units = int(e["units"])
                if e["event_type"] == "donation":
                    add = np.zeros(len(self.series), int)
                    add[i] = units
                    self.inv.add(add)
                    key = "recalled" if e.get("source") == "recall" else "walkin"
                    self.acc[key][i] += units
                    if e.get("donor_id"):
                        self.donor_state.record_donation(e["donor_id"], ev_day)
                else:
                    dem = np.zeros(len(self.series), int)
                    dem[i] = units
                    used, unmet = self.inv.use(dem)
                    self.acc["used"][i] += int(used[i])
                    self.acc["unmet"][i] += int(unmet[i])
                self.events_processed += 1
                rows.append((self.events_processed, ev_day, e["timestamp"], e["event_type"], e["bank_id"],
                             e["blood_group"], units, e.get("donor_id"), e.get("source")))
            if rows:
                self.db.executemany("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
            return {"accepted": len(events), "days_closed": closed,
                    "open_day": str(self.current_date), "last_closed_day": str(C.day_to_date(self.day))}

    # ------------------------------------------------------------------ risk
    def _score_day(self) -> pd.DataFrame:
        feats = build_features(self.history, self.banks)
        today = feats[feats.day == self.day].copy()
        art = self.forecast
        p = art["model"].predict_proba(today[art["features"]], num_iteration=art["best_iteration"])[:, 1]
        today["in_shortage"] = today.inventory_end < today.safe_level
        today["risk"] = np.where(today.in_shortage, 1.0, p)
        today["alert"] = today.in_shortage | (p >= art["threshold"])
        today["level"] = [risk_level(s, r, art["threshold"]) for s, r in zip(today.in_shortage, p)]
        out = today[["date", "bank_id", "blood_group", "inventory_end", "safe_level", "days_of_stock",
                     "expiring_3d", "in_shortage", "risk", "alert", "level"]].reset_index(drop=True)
        self._log_predictions(out, today[art["features"]].reset_index(drop=True))
        return out

    def _log_predictions(self, out: pd.DataFrame, feats: pd.DataFrame) -> None:
        thr = self.forecast["threshold"]
        recs = [(r.date.date(), r.bank_id, r.blood_group, int(r.inventory_end), int(r.safe_level),
                 bool(r.in_shortage), float(r.risk), bool(r.alert), r.level, thr)
                for r in out.itertuples(index=False)]
        self.db.executemany("INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", recs)
        with open(self.log_path, "a") as fh:
            for (r, (_, f)) in zip(out.itertuples(index=False), feats.iterrows()):
                fh.write(json.dumps({
                    "type": "risk", "as_of": str(r.date.date()), "bank_id": r.bank_id,
                    "blood_group": r.blood_group, "inventory_end": int(r.inventory_end),
                    "safe_level": int(r.safe_level), "in_shortage": bool(r.in_shortage),
                    "risk": round(float(r.risk), 6), "alert": bool(r.alert), "level": r.level,
                    "threshold": thr, "features": {k: float(v) for k, v in f.items()},
                }) + "\n")
        self.predictions_logged += len(recs)

    def risk(self, bank_id: str | None = None, blood_group: str | None = None) -> pd.DataFrame:
        with self.lock:
            df = self.latest_risk
            if bank_id:
                df = df[df.bank_id == bank_id]
            if blood_group:
                df = df[df.blood_group == blood_group]
            return df.copy()

    # ---------------------------------------------------------------- donors
    def donors(self, bank_id: str, blood_group: str, k: int = 10, hour: int = 18,
               preview: bool = False) -> dict:
        with self.lock:
            r = self.latest_risk
            row = r[(r.bank_id == bank_id) & (r.blood_group == blood_group)].iloc[0]
            urgency = {"shortage": "critical", "high": "high"}.get(row.level, "standard")
            today = self.day + 1
            lat, lon = self.bank_xy.at[bank_id, "lat"], self.bank_xy.at[bank_id, "lon"]
            for radius in SEARCH_RADII_KM:
                ranked = rank_donors(self.donor_state, self.response, lat, lon, blood_group, today, hour,
                                     urgency=urgency, recent_shortlist_day=self.last_shortlisted, k=k,
                                     max_km=radius)
                if len(ranked.idx) >= k:
                    break
            # best hour to call each shortlisted donor, according to the response model
            best_hours = []
            hours = np.arange(8, 23)
            for j in range(len(ranked.idx)):
                f = pd.concat([ranked.features.iloc[[j]]] * len(hours), ignore_index=True)
                f["hour"] = hours
                pr = self.response["model"].predict_proba(
                    f[self.response["features"]], num_iteration=self.response["best_iteration"])[:, 1]
                best_hours.append(int(hours[pr.argmax()]))
            if not preview:  # a preview (e.g. dashboard browsing) does not count towards fatigue
                self.last_shortlisted[ranked.idx] = today
            ds = self.donor_state
            items = []
            for j, i in enumerate(ranked.idx):
                items.append({
                    "rank": j + 1, "donor_id": ds.donors.donor_id.iat[i], "blood_group": ds.group[i],
                    "distance_km": round(float(ranked.features.distance_km.iat[j]), 2),
                    "p_response": round(float(ranked.p_response[j]), 4),
                    "score": round(float(ranked.score[j]), 4),
                    "days_since_last_donation": None if np.isnan(ds.last_don[i]) else int(today - ds.last_don[i]),
                    "best_call_hour": best_hours[j],
                })
            as_of = C.day_to_date(today)
            if items:
                self.db.executemany(
                    "INSERT INTO donor_recommendations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(as_of, bank_id, blood_group, urgency, it["rank"], it["donor_id"], it["p_response"],
                      it["score"], it["distance_km"]) for it in items])
            with open(self.log_path, "a") as fh:
                fh.write(json.dumps({"type": "donors", "preview": preview, "as_of": str(as_of), "bank_id": bank_id,
                                     "blood_group": blood_group, "urgency": urgency, "hour": hour,
                                     "donors": items}) + "\n")
            return {"bank_id": bank_id, "blood_group": blood_group, "as_of": str(as_of),
                    "risk_level": row.level, "urgency": urgency, "contact_hour": hour,
                    "search_radius_km": radius,
                    "fatigue_window_days": FATIGUE_WINDOW_DAYS, "donors": items}

    def health(self) -> dict:
        return {"status": "ok", "last_closed_day": str(C.day_to_date(self.day)),
                "open_day": str(self.current_date), "events_processed": self.events_processed,
                "predictions_logged": self.predictions_logged, "banks": len(self.banks),
                "forecast_threshold": self.forecast["threshold"]}
