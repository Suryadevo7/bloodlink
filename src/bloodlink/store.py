"""Read helpers for the DuckDB warehouse."""
from __future__ import annotations

import duckdb
import pandas as pd

from . import config as C


def load_table(name: str) -> pd.DataFrame:
    con = duckdb.connect(str(C.WAREHOUSE), read_only=True)
    try:
        return con.execute(f"SELECT * FROM {name}").df()
    finally:
        con.close()


def load_ground_truth(name: str) -> pd.DataFrame:
    return pd.read_parquet(C.GROUND_TRUTH_DIR / f"{name}.parquet")
