"""Central configuration. Everything is deterministic: fixed seed, fixed calendar.

No module in this package reads the system clock to build data. The simulated
calendar starts on START_DATE and runs for N_DAYS.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

SEED = int(os.environ.get("BLOODLINK_SEED", "42"))
START_DATE = date(2024, 1, 1)
N_DAYS = int(os.environ.get("BLOODLINK_N_DAYS", "730"))
N_BANKS = 20
N_DONORS = int(os.environ.get("BLOODLINK_N_DONORS", "5000"))

BLOOD_GROUPS = ["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]
# Approximate population frequencies (South-Asian city profile). Rh-negative groups are rare.
GROUP_FREQ = {
    "O+": 0.36, "B+": 0.30, "A+": 0.22, "AB+": 0.07,
    "O-": 0.02, "B-": 0.015, "A-": 0.01, "AB-": 0.005,
}
RARE_GROUPS = {"O-", "AB-", "A-", "B-"}

SHELF_LIFE_DAYS = 42          # red cells expire after 42 days
MIN_DONATION_GAP_DAYS = 90    # whole-blood donation interval
HORIZON_DAYS = 3              # forecast horizon: 72 hours
EARLY_DAYS = 2                # "caught early" = alarm at least 48 hours before onset
WARMUP_DAYS = 28              # rolling-feature warm-up, dropped from modelling

# City centre (a fictional city; coordinates only give the map a realistic scale)
CITY_LAT, CITY_LON = 17.40, 78.48
NEIGHBOR_RADIUS_KM = 6.0

# Time-based split (inclusive dates).
TRAIN_END = date(2025, 4, 30)
VAL_END = date(2025, 8, 31)
# test = everything after VAL_END

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("BLOODLINK_DATA_DIR", ROOT / "data"))
MODEL_DIR = Path(os.environ.get("BLOODLINK_MODEL_DIR", ROOT / "models"))
REPORT_DIR = Path(os.environ.get("BLOODLINK_REPORT_DIR", ROOT / "reports"))
LOG_DIR = Path(os.environ.get("BLOODLINK_LOG_DIR", ROOT / "logs"))

WAREHOUSE = DATA_DIR / "bloodlink.duckdb"
GROUND_TRUTH_DIR = DATA_DIR / "ground_truth"


def day_to_date(day: int) -> date:
    return START_DATE + timedelta(days=int(day))


def date_to_day(d: date) -> int:
    return (d - START_DATE).days


TRAIN_END_DAY = date_to_day(TRAIN_END)
VAL_END_DAY = date_to_day(VAL_END)
