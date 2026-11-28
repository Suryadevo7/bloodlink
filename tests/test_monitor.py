import numpy as np
import pandas as pd

from bloodlink.drift import fit_reference, psi, psi_table


def test_psi_near_zero_for_same_distribution():
    rng = np.random.default_rng(0)
    ref = fit_reference(pd.DataFrame({"x": rng.normal(size=20000)}), ["x"])
    assert psi(ref["x"], rng.normal(size=20000)) < 0.01


def test_psi_flags_shift():
    rng = np.random.default_rng(0)
    ref = fit_reference(pd.DataFrame({"x": rng.normal(size=20000)}), ["x"])
    assert psi(ref["x"], rng.normal(loc=1.0, size=20000)) > 0.25
    tab = psi_table(ref, pd.DataFrame({"x": rng.normal(loc=1.0, size=5000)}))
    assert tab.status.iloc[0] == "significant"


def test_psi_handles_constant_feature():
    ref = fit_reference(pd.DataFrame({"x": np.zeros(100)}), ["x"])
    assert psi(ref["x"], np.zeros(50)) < 1e-6
