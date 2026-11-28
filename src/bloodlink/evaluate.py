"""Held-out test evaluation. This is the only place the test period is scored.

Writes reports/metrics.json, reports/evaluation.md and figures in reports/figures/.
"""
from __future__ import annotations

import json

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import precision_recall_curve  # noqa: E402

from . import config as C  # noqa: E402
from .features import modelling_rows, split_masks  # noqa: E402
from .metrics import classification_report, early_catch  # noqa: E402
from .train_forecast import BASELINE_RULE_DAYS, baseline_score, load_feature_frame  # noqa: E402


def evaluate_forecast(df: pd.DataFrame | None = None) -> dict:
    df = load_feature_frame() if df is None else df
    art = joblib.load(C.MODEL_DIR / "forecast.joblib")
    masks = split_masks(df)
    use = modelling_rows(df)
    test_mask = masks["test"] & use
    te = df[test_mask]
    y = te["label"].astype(int).values

    s_model_all = np.full(len(df), np.nan)
    s_model_all[use.values] = art["model"].predict_proba(
        df.loc[use, art["features"]], num_iteration=art["best_iteration"])[:, 1]
    s_model = s_model_all[test_mask.values]
    s_base = baseline_score(te)

    systems = {
        "lightgbm": (s_model, art["threshold"], s_model_all >= art["threshold"]),
        "baseline_rule_dos_lt_3": (s_base, -BASELINE_RULE_DAYS + 1e-9,
                                   df["days_of_stock"].values < BASELINE_RULE_DAYS),
        "baseline_dos_tuned": (s_base, -art["baseline_threshold_days"] + 1e-9,
                               df["days_of_stock"].values < art["baseline_threshold_days"]),
    }
    test_days = masks["test"] | ((df["date"] > pd.Timestamp(C.VAL_END)) & df["label"].isna())
    test_days = test_days & (df["date"] >= pd.Timestamp(C.VAL_END) + pd.Timedelta(days=C.HORIZON_DAYS + 1))
    out = {}
    for name, (score, thr, alarm_all) in systems.items():
        rep = classification_report(y, score, thr)
        rep.update(early_catch(df, pd.Series(alarm_all, index=df.index) & use, test_days))
        out[name] = rep

    # per-group recall/precision for the model
    te = te.assign(score=s_model, alert=s_model >= art["threshold"])
    per_group = []
    for g, part in te.groupby("blood_group"):
        r = classification_report(part.label.astype(int).values, part.score.values, art["threshold"])
        per_group.append({"blood_group": g, "rows": r["rows"], "positives": r["positives"],
                          "precision": round(r["precision"], 3), "recall": round(r["recall"], 3),
                          "pr_auc": round(r["pr_auc"], 3)})
    order = {g: i for i, g in enumerate(C.BLOOD_GROUPS)}
    per_group = sorted(per_group, key=lambda r: order[r["blood_group"]])

    # PR curve figure
    C.REPORT_DIR.joinpath("figures").mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 4.2))
    for label, sc in (("LightGBM", s_model), ("Baseline: days of stock", s_base)):
        p, r, _ = precision_recall_curve(y, sc)
        ax.plot(r, p, label=label)
    ax.axvline(art["target_recall"], color="grey", ls=":", lw=1)
    ax.scatter([out["lightgbm"]["recall"]], [out["lightgbm"]["precision"]], color="C0", zorder=3)
    ax.scatter([out["baseline_rule_dos_lt_3"]["recall"]], [out["baseline_rule_dos_lt_3"]["precision"]],
               color="C1", marker="s", zorder=3, label="Rule: days of stock < 3")
    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")
    ax.set_title("72-hour shortage forecast — test period (synthetic)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(C.REPORT_DIR / "figures" / "pr_curve.png", dpi=150)
    plt.close(fig)

    te[["date", "bank_id", "blood_group", "label", "score", "alert"]].to_parquet(
        C.DATA_DIR / "test_scored.parquet", index=False)
    return {"test_period": [str(te.date.min().date()), str(te.date.max().date())],
            "threshold": art["threshold"], "target_recall": art["target_recall"],
            "systems": out, "per_group": per_group}


def _fmt_forecast_md(f: dict) -> str:
    names = {"lightgbm": "LightGBM (threshold tuned for 90% val recall)",
             "baseline_rule_dos_lt_3": "Baseline: days of stock < 3",
             "baseline_dos_tuned": "Baseline: days of stock, threshold tuned for 90% val recall"}
    lines = ["| System | Precision | Recall | PR-AUC | Alerts | Onsets caught ≥48h early | Caught at any lead |",
             "|---|---|---|---|---|---|---|"]
    for k, v in f["systems"].items():
        lines.append(f"| {names[k]} | {v['precision']:.3f} | {v['recall']:.3f} | {v['pr_auc']:.3f} | "
                     f"{v['alerts']:,} | {v['caught_48h_early']}/{v['onsets']} ({v['share_48h_early']:.1%}) | "
                     f"{v['caught_any_lead']}/{v['onsets']} ({v['share_caught']:.1%}) |")
    lines += ["", "| Group | Rows | Positives | Precision | Recall | PR-AUC |", "|---|---|---|---|---|---|"]
    for r in f["per_group"]:
        lines.append(f"| {r['blood_group']} | {r['rows']:,} | {r['positives']:,} | {r['precision']:.3f} | "
                     f"{r['recall']:.3f} | {r['pr_auc']:.3f} |")
    return "\n".join(lines)


def main() -> None:
    metrics = {"forecast": evaluate_forecast()}
    try:
        from .donors import evaluate_ranking
        metrics["donors"] = evaluate_ranking()
    except (ImportError, FileNotFoundError) as exc:  # response model not trained yet
        print(f"skipping donor evaluation: {exc}")
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (C.REPORT_DIR / "metrics.json").write_text(json.dumps(metrics, indent=2, default=float))
    md = ["# Evaluation (held-out test period, synthetic data)", "",
          f"Test period: {metrics['forecast']['test_period'][0]} to {metrics['forecast']['test_period'][1]}", "",
          "## Shortage forecast (72h)", "", _fmt_forecast_md(metrics["forecast"])]
    if "donors" in metrics:
        from .donors import format_ranking_md
        md += ["", "## Donor ranking", "", format_ranking_md(metrics["donors"])]
    text = "\n".join(md) + "\n"
    (C.REPORT_DIR / "evaluation.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
