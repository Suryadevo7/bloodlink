"""Monitoring: feature drift (PSI vs. training) and recent prediction performance.

Inputs are only what the live service logged (logs/predictions.jsonl) plus the
training reference stored in the model artifact. Outcomes are reconstructed
from the logs themselves: a prediction made at the end of day t is a hit if the
logged stock at the end of t+1..t+3 fell below the safe level.
"""
from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import config as C
from .drift import psi, psi_table
from .metrics import classification_report

CALENDAR_FEATURES = {"month", "is_monsoon", "is_festival", "is_exam", "festival_next3", "exam_next3",
                     "days_to_festival", "days_to_exam", "dow", "weekend_next3"}


def load_log(path: Path | None = None) -> pd.DataFrame:
    path = path or C.LOG_DIR / "predictions.jsonl"
    rows = []
    with open(path) as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get("type") != "risk":
                continue
            feats = rec.pop("features")
            rec.update({f"f_{k}": v for k, v in feats.items()})
            rows.append(rec)
    df = pd.DataFrame(rows)
    df["as_of"] = pd.to_datetime(df["as_of"])
    return df.drop_duplicates(["as_of", "bank_id", "blood_group"], keep="last")


def attach_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["bank_id", "blood_group", "as_of"]).reset_index(drop=True)
    below = (df.inventory_end < df.safe_level).astype(float)
    g = below.groupby([df.bank_id, df.blood_group])
    fut = pd.concat([g.shift(-k) for k in range(1, C.HORIZON_DAYS + 1)], axis=1)
    # require consecutive logged days so a gap in the log never fakes an outcome
    nxt = df.groupby(["bank_id", "blood_group"]).as_of.shift(-C.HORIZON_DAYS)
    complete = fut.notna().all(axis=1) & ((nxt - df.as_of).dt.days == C.HORIZON_DAYS)
    df["outcome"] = np.where(complete, fut.max(axis=1), np.nan)
    return df


def performance(df: pd.DataFrame, threshold: float) -> dict:
    ev = df[df.outcome.notna() & ~df.in_shortage]
    overall = classification_report(ev.outcome.astype(int).values, ev.risk.values, threshold)
    weekly = []
    for wk, part in ev.groupby(ev.as_of.dt.to_period("W-SUN")):
        y = part.outcome.astype(int).values
        r = classification_report(y, part.risk.values, threshold)
        weekly.append({"week": str(wk.start_time.date()), "rows": r["rows"], "positives": r["positives"],
                       "alerts": r["alerts"], "precision": round(r["precision"], 3),
                       "recall": round(r["recall"], 3) if r["positives"] else None})
    last_day = ev.as_of.max()
    recent = ev[ev.as_of > last_day - pd.Timedelta(days=28)]
    rec = classification_report(recent.outcome.astype(int).values, recent.risk.values, threshold)
    return {"evaluated_rows": int(len(ev)), "period": [str(ev.as_of.min().date()), str(last_day.date())],
            "overall": overall, "last_28_days": rec, "weekly": weekly}


def drift(df: pd.DataFrame, reference: dict) -> dict:
    live = df[[c for c in df.columns if c.startswith("f_")]].rename(columns=lambda c: c[2:])
    table = psi_table(reference, live)
    table["kind"] = np.where(table.feature.isin(CALENDAR_FEATURES), "calendar", "operational")
    # PSI by month for the most drifted operational features
    ops = table[table.kind == "operational"].head(5).feature.tolist()
    by_month = []
    for m, part in df.groupby(df.as_of.dt.to_period("M")):
        row = {"month": str(m)}
        for f in ops:
            row[f] = round(psi(reference[f], part[f"f_{f}"].values), 4)
        by_month.append(row)
    return {"psi": table.to_dict(orient="records"), "psi_by_month": by_month,
            "operational_significant": table[(table.kind == "operational") &
                                             (table.status == "significant")].feature.tolist()}


def run(log_path: Path | None = None) -> dict:
    art = joblib.load(C.MODEL_DIR / "forecast.joblib")
    df = attach_outcomes(load_log(log_path))
    out = {"threshold": art["threshold"], "performance": performance(df, art["threshold"]),
           "drift": drift(df, art["psi_reference"])}
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (C.REPORT_DIR / "monitoring.json").write_text(json.dumps(out, indent=2, default=float))
    (C.REPORT_DIR / "monitoring.md").write_text(format_md(out))
    return out


def format_md(out: dict) -> str:
    p = out["performance"]
    o, r = p["overall"], p["last_28_days"]
    lines = ["# Monitoring report (live replay, synthetic data)", "",
             f"Predictions with a known 72h outcome: {p['evaluated_rows']:,} ({p['period'][0]} to {p['period'][1]})",
             "", "| Window | Precision | Recall | PR-AUC | Alerts | Positives |", "|---|---|---|---|---|---|",
             f"| Whole replay | {o['precision']:.3f} | {o['recall']:.3f} | {o['pr_auc']:.3f} | {o['alerts']:,} | {o['positives']:,} |",
             f"| Last 28 days | {r['precision']:.3f} | {r['recall']:.3f} | {r['pr_auc']:.3f} | {r['alerts']:,} | {r['positives']:,} |",
             "", "## Weekly", "", "| Week of | Rows | Positives | Alerts | Precision | Recall |", "|---|---|---|---|---|---|"]
    for w in p["weekly"]:
        rec = "n/a" if w["recall"] is None else f"{w['recall']:.3f}"
        lines.append(f"| {w['week']} | {w['rows']} | {w['positives']} | {w['alerts']} | {w['precision']:.3f} | {rec} |")
    lines += ["", "## Feature drift (PSI, live vs training)", "",
              "PSI < 0.1 stable, 0.1-0.25 moderate, > 0.25 significant. Calendar features drift by "
              "construction when the live window covers only part of the year.", "",
              "| Feature | Kind | PSI | Status |", "|---|---|---|---|"]
    for row in out["drift"]["psi"][:15]:
        lines.append(f"| {row['feature']} | {row['kind']} | {row['psi']:.3f} | {row['status']} |")
    sig = out["drift"]["operational_significant"]
    lines += ["", "Operational features with significant drift: " + (", ".join(sig) if sig else "none")]
    return "\n".join(lines) + "\n"


def main() -> None:
    out = run()
    print(format_md(out))


if __name__ == "__main__":
    main()
