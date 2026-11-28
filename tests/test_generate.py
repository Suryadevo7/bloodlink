import numpy as np
import pandas as pd
import pytest

from bloodlink import config as C
from bloodlink.generate import generate, true_response_prob
from bloodlink.inventory import AgedInventory


@pytest.fixture(scope="module")
def small():
    return generate(seed=7, n_days=60)


def test_generator_is_deterministic(small):
    again = generate(seed=7, n_days=60)
    for name in ["banks", "daily", "donors", "donor_donations", "requests", "contacts",
                 "gt_daily", "gt_donors", "gt_contacts", "inventory_snapshot"]:
        pd.testing.assert_frame_equal(getattr(small, name), getattr(again, name), check_exact=True)


def test_different_seed_changes_data(small):
    other = generate(seed=8, n_days=60)
    assert not small.daily.equals(other.daily)


def test_shapes_and_calendar(small):
    d = small.daily
    assert len(small.banks) == 20
    assert d.blood_group.nunique() == 8
    assert len(d) == 20 * 8 * 60
    assert d.date.min() == pd.Timestamp(C.START_DATE)  # fixed calendar, not the system clock
    assert len(small.donors) == C.N_DONORS


def test_inventory_balance(small):
    d = small.daily.sort_values(["bank_id", "blood_group", "day"])
    prev = d.groupby(["bank_id", "blood_group"]).inventory_end.shift(1)
    flow = prev + d.donations_in - d.units_used - d.units_expired
    ok = prev.notna()
    assert (flow[ok] == d.inventory_end[ok]).all()
    assert (d.inventory_end >= 0).all()


def test_ground_truth_is_separate(small):
    assert "latent_reliability" not in small.donors.columns
    assert "true_response_prob" not in small.contacts.columns
    assert "spike_multiplier" not in small.daily.columns


def test_fifo_and_42_day_expiry():
    hist = np.zeros((1, C.SHELF_LIFE_DAYS), dtype=np.int64)
    inv = AgedInventory(hist)
    inv.add(np.array([5]))  # 5 fresh units, age 0
    for _ in range(C.SHELF_LIFE_DAYS - 1):
        assert inv.start_day()[0] == 0
    assert inv.total[0] == 5  # still usable on day 41
    assert inv.start_day()[0] == 5  # expire when they reach 42 days
    assert inv.total[0] == 0


def test_fifo_uses_oldest_first():
    hist = np.zeros((1, C.SHELF_LIFE_DAYS), dtype=np.int64)
    hist[0, 30] = 3
    hist[0, 2] = 4
    inv = AgedInventory(hist)
    used, unmet = inv.use(np.array([5]))
    assert used[0] == 5 and unmet[0] == 0
    assert inv.hist[0, 30] == 0 and inv.hist[0, 2] == 2


def test_response_prob_monotone_in_distance():
    p_near = true_response_prob(0.0, 1.0, 18, 2, np.inf)
    p_far = true_response_prob(0.0, 12.0, 18, 2, np.inf)
    assert p_near > p_far
