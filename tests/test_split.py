"""No-leakage checks: time split with purge gap, label definition, and feature causality."""
import numpy as np
import pandas as pd
import pytest

from bloodlink import config as C
from bloodlink.features import FEATURES, add_labels, build_features, split_masks
from bloodlink.generate import generate


@pytest.fixture(scope="module")
def small_frames():
    ds = generate(seed=11, n_days=80)
    full = add_labels(build_features(ds.daily, ds.banks))
    return ds, full


def _synthetic_calendar_frame():
    dates = pd.date_range(C.START_DATE, periods=C.N_DAYS, freq="D")
    return pd.DataFrame({"date": dates, "label": 0.0})


def test_splits_are_ordered_disjoint_and_purged():
    df = _synthetic_calendar_frame()
    m = split_masks(df)
    tr, va, te = df.date[m["train"]], df.date[m["val"]], df.date[m["test"]]
    assert not (m["train"] & m["val"]).any() and not (m["val"] & m["test"]).any()
    gap = pd.Timedelta(days=C.HORIZON_DAYS)
    # a training label looks at most HORIZON days ahead; it must not reach the validation period
    assert tr.max() + gap < va.min()
    assert va.max() + gap < te.min()
    assert tr.min() >= pd.Timestamp(C.START_DATE) + pd.Timedelta(days=C.WARMUP_DAYS)


def test_label_is_future_window(small_frames):
    _, df = small_frames
    df = df.sort_values(["bank_id", "blood_group", "date"])
    for (_, _), g in df.groupby(["bank_id", "blood_group"]):
        below = (g.inventory_end < g.safe_level).astype(int).values
        lab = g.label.values
        for i in range(len(g) - C.HORIZON_DAYS):
            assert lab[i] == below[i + 1:i + 1 + C.HORIZON_DAYS].max()
        assert np.isnan(lab[-C.HORIZON_DAYS:]).all()
        break


def test_features_do_not_use_future_data(small_frames):
    """Features for day T must be identical whether or not days after T exist."""
    ds, full = small_frames
    cutoff = pd.Timestamp(C.START_DATE) + pd.Timedelta(days=50)
    trunc_daily = ds.daily[ds.daily.date <= cutoff]
    trunc = build_features(trunc_daily, ds.banks)
    a = full[full.date <= cutoff].sort_values(["date", "bank_id", "blood_group"]).reset_index(drop=True)
    b = trunc.sort_values(["date", "bank_id", "blood_group"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(a[FEATURES], b[FEATURES], check_dtype=False)


def test_no_label_or_truth_columns_in_features():
    banned = {"label", "onset", "in_shortage", "true_demand", "spike_multiplier", "below_safe"}
    assert not banned & set(FEATURES)
