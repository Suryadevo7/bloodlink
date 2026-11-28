"""The trained models must beat their naive baselines on the held-out test period."""
import joblib

from bloodlink.features import modelling_rows, split_masks
from bloodlink.metrics import classification_report
from bloodlink.train_forecast import baseline_score, load_feature_frame


def test_forecaster_beats_days_of_stock_baseline(pipeline):
    df = load_feature_frame()
    art = joblib.load(pipeline.MODEL_DIR / "forecast.joblib")
    te = df[split_masks(df)["test"] & modelling_rows(df)]
    y = te.label.astype(int).values
    s_model = art["model"].predict_proba(te[art["features"]], num_iteration=art["best_iteration"])[:, 1]
    s_base = baseline_score(te)
    m = classification_report(y, s_model, art["threshold"])
    b = classification_report(y, s_base, -art["baseline_threshold_days"] + 1e-9)
    assert m["pr_auc"] > b["pr_auc"] + 0.05
    assert m["recall"] >= 0.8                     # high-recall operating point holds on test
    assert m["precision"] > b["precision"]        # fewer false alarms than the baseline at similar recall


def test_donor_ranking_beats_nearest_first(pipeline):
    from bloodlink.donors import evaluate_ranking
    res = evaluate_ranking(verbose=False, max_requests=150)
    pol = res["policies"]
    assert pol["bloodlink"]["expected_precision_at_k"] > pol["nearest_first"]["expected_precision_at_k"]
    assert pol["bloodlink"]["realized_precision_at_k"] > pol["nearest_first"]["realized_precision_at_k"]
    assert res["response_model_test"]["auc"] > 0.7
