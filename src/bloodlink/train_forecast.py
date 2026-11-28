"""Train the 72-hour shortage forecaster (LightGBM) and tune its alert threshold on validation.

The test period is not touched here; see evaluate.py.
"""
from __future__ import annotations

import json

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from . import config as C
from .drift import fit_reference
from .features import FEATURES, add_labels, build_features, modelling_rows, split_masks
from .metrics import classification_report, threshold_for_recall
from .store import load_table

TARGET_RECALL = 0.90
BASELINE_RULE_DAYS = 3.0
PARAMS = dict(objective="binary", metric="average_precision", learning_rate=0.03, num_leaves=31, min_child_samples=50,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0,
              n_estimators=3000, random_state=C.SEED, deterministic=True, force_row_wise=True,
              verbose=-1)


def baseline_score(df: pd.DataFrame) -> np.ndarray:
    """Naive baseline: fewer days of stock left = higher risk."""
    return -df["days_of_stock"].values


def load_feature_frame() -> pd.DataFrame:
    daily = load_table("daily")
    banks = load_table("banks")
    return add_labels(build_features(daily, banks))


def train(df: pd.DataFrame | None = None, verbose: bool = True) -> dict:
    df = load_feature_frame() if df is None else df
    masks = split_masks(df)
    use = modelling_rows(df)
    tr, va = df[masks["train"] & use], df[masks["val"] & use]
    if verbose:
        for name in ("train", "val", "test"):
            part = df[masks[name] & use]
            print(f"{name:5s}: {part.date.min().date()} .. {part.date.max().date()}  rows={len(part):,} "
                  f"positive_rate={part.label.mean():.3f}")

    model = lgb.LGBMClassifier(**PARAMS)
    model.fit(tr[FEATURES], tr["label"].astype(int), eval_X=(va[FEATURES],), eval_y=(va["label"].astype(int),),
              callbacks=[lgb.early_stopping(200, first_metric_only=True, verbose=False)])

    y_va = va["label"].astype(int).values
    s_model = model.predict_proba(va[FEATURES], num_iteration=model.best_iteration_)[:, 1]
    s_base = baseline_score(va)
    thr_model = threshold_for_recall(y_va, s_model, TARGET_RECALL)
    thr_base = threshold_for_recall(y_va, s_base, TARGET_RECALL)
    val = {
        "lightgbm": classification_report(y_va, s_model, thr_model),
        "baseline_rule_dos_lt_3": classification_report(y_va, s_base, -BASELINE_RULE_DAYS + 1e-9),
        "baseline_dos_tuned": classification_report(y_va, s_base, thr_base),
    }
    imp = pd.Series(model.booster_.feature_importance("gain"), index=FEATURES).sort_values(ascending=False)

    artifact = {
        "model": model, "features": FEATURES, "threshold": thr_model,
        "best_iteration": int(model.best_iteration_),
        "baseline_threshold_days": float(-thr_base), "target_recall": TARGET_RECALL,
        "psi_reference": fit_reference(tr, FEATURES),
        "train_period": [str(tr.date.min().date()), str(tr.date.max().date())],
        "val_period": [str(va.date.min().date()), str(va.date.max().date())],
    }
    C.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, C.MODEL_DIR / "forecast.joblib")
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = {"validation": val, "best_iteration": artifact["best_iteration"],
           "top_features_gain": {k: round(float(v), 1) for k, v in imp.head(10).items()}}
    (C.REPORT_DIR / "forecast_train.json").write_text(json.dumps(out, indent=2))
    if verbose:
        print(f"best_iteration={artifact['best_iteration']}  threshold={thr_model:.4f} "
              f"(target val recall {TARGET_RECALL})  baseline tuned rule: days_of_stock < {-thr_base:.2f}")
        print("validation:")
        for k, v in val.items():
            print(f"  {k:24s} precision={v['precision']:.3f} recall={v['recall']:.3f} "
                  f"pr_auc={v['pr_auc']:.3f} alerts={v['alerts']}")
        print("top features (gain):", ", ".join(imp.head(8).index))
    return artifact


if __name__ == "__main__":
    train()
