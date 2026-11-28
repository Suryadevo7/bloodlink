"""Shared fixtures. `pipeline` makes sure the warehouse and models exist (builds them if not)."""
import pytest

from bloodlink import config as C


@pytest.fixture(scope="session")
def pipeline():
    if not C.WAREHOUSE.exists():
        from bloodlink.generate import generate, save
        save(generate())
    if not (C.MODEL_DIR / "forecast.joblib").exists():
        from bloodlink.train_forecast import train
        train(verbose=False)
    if not (C.MODEL_DIR / "response.joblib").exists():
        from bloodlink.donors import train_response_model
        train_response_model(verbose=False)
    return C
