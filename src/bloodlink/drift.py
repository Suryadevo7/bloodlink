"""Population Stability Index (PSI) for feature drift."""
from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-4


def fit_reference(df: pd.DataFrame, features: list[str], bins: int = 10) -> dict:
    ref = {}
    for f in features:
        x = df[f].astype(float).dropna().values
        edges = np.unique(np.quantile(x, np.linspace(0, 1, bins + 1)))
        if len(edges) < 2:
            edges = np.array([x.min() - 0.5, x.min() + 0.5])
        edges[0], edges[-1] = -np.inf, np.inf
        counts = np.histogram(x, edges)[0]
        ref[f] = {"edges": edges.tolist(), "props": (counts / counts.sum()).tolist()}
    return ref


def psi(reference: dict, x: np.ndarray) -> float:
    edges = np.asarray(reference["edges"], dtype=float)
    p = np.asarray(reference["props"], dtype=float)
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) == 0:
        return float("nan")
    q = np.histogram(x, edges)[0] / len(x)
    p, q = np.clip(p, EPS, None), np.clip(q, EPS, None)
    return float(np.sum((q - p) * np.log(q / p)))


def psi_table(reference: dict, live: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for f, ref in reference.items():
        if f in live:
            v = psi(ref, live[f].values)
            status = "stable" if v < 0.1 else ("moderate" if v < 0.25 else "significant")
            rows.append({"feature": f, "psi": round(v, 4), "status": status})
    return pd.DataFrame(rows).sort_values("psi", ascending=False).reset_index(drop=True)
