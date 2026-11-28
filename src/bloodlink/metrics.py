"""Evaluation metrics shared by training, offline evaluation and monitoring."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_recall_curve

from . import config as C


def classification_report(y: np.ndarray, score: np.ndarray, threshold: float) -> dict:
    y = np.asarray(y).astype(int)
    pred = np.asarray(score) >= threshold
    tp = int((pred & (y == 1)).sum())
    fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum())
    return {
        "threshold": float(threshold),
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "pr_auc": float(average_precision_score(y, score)) if y.sum() else float("nan"),
        "alerts": int(pred.sum()),
        "positives": int(y.sum()),
        "rows": int(len(y)),
        "tp": tp, "fp": fp, "fn": fn,
    }


def threshold_for_recall(y: np.ndarray, score: np.ndarray, target_recall: float) -> float:
    """Highest threshold whose recall is still >= target_recall (fewest false alarms)."""
    prec, rec, thr = precision_recall_curve(y, score)
    ok = np.flatnonzero(rec[:-1] >= target_recall)
    return float(thr[ok[-1]]) if len(ok) else float(thr[0])


def early_catch(df: pd.DataFrame, alarm: pd.Series, day_mask: pd.Series) -> dict:
    """Of the shortage onsets in the masked period, how many had an alarm >= 48h before.

    df needs bank_id, blood_group, date, onset, in_shortage. An alarm raised at the
    end of day t covers days t+1..t+3, so an onset on day s is caught >= 48h early
    if an alarm was raised on day s-3 or s-2, and caught at all if on s-1..s-3.
    """
    key = ["bank_id", "blood_group", "date"]
    alarms = df.loc[alarm.astype(bool) & (df["in_shortage"] == 0), key]
    alarm_set = set(map(tuple, alarms.values.tolist()))
    onsets = df.loc[(df["onset"] == 1) & day_mask, key]
    early = anytime = 0
    for b, g, s in onsets.itertuples(index=False):
        hits = [(b, g, s - pd.Timedelta(days=k)) in alarm_set for k in (1, 2, 3)]
        early += any(hits[C.EARLY_DAYS - 1:])
        anytime += any(hits)
    n = len(onsets)
    return {"onsets": n, "caught_48h_early": early, "caught_any_lead": anytime,
            "share_48h_early": early / n if n else float("nan"),
            "share_caught": anytime / n if n else float("nan")}


def precision_at_k(responded_sorted: np.ndarray, k: int = 10) -> float:
    top = np.asarray(responded_sorted)[:k]
    return float(top.mean()) if len(top) else float("nan")
