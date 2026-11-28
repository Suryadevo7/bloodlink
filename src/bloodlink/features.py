"""Feature engineering for the 72-hour shortage forecast.

Every feature for (bank, group, day t) uses only data observed up to the end of
day t, plus the public calendar (festival/exam/monsoon windows are known in
advance). The label looks at days t+1..t+3. The same function is used offline
(training) and online (API), so there is no train/serve skew.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from . import config as C
from .generate import haversine_km
from .seasons import days_until, is_exam, is_festival, is_monsoon

N_NEIGHBORS = 3
DOS_CAP = 60.0

FEATURES = [
    "group_code", "is_rare", "inventory_end", "safe_level", "stock_ratio", "stock_gap",
    "demand_mean_3", "demand_mean_7", "demand_mean_14", "demand_mean_28", "demand_std_7",
    "donations_mean_3", "donations_mean_7", "donations_mean_14", "donations_mean_28",
    "net_flow_7", "days_of_stock", "days_of_stock_28", "expiring_3d", "dos_after_expiry",
    "inv_change_3", "inv_change_7", "unmet_sum_7", "recalled_sum_7", "demand_ratio_1_28",
    "dow", "month", "is_festival", "is_exam", "is_monsoon",
    "festival_next3", "exam_next3", "weekend_next3", "days_to_festival", "days_to_exam",
    "neighbor_dos_mean", "neighbor_dos_min", "neighbor_below_safe", "city_group_dos",
    "city_demand_ratio_1_28",
]


def nearest_neighbors(banks: pd.DataFrame, k: int = N_NEIGHBORS) -> dict[str, list[str]]:
    lat, lon = banks.lat.values, banks.lon.values
    dist = haversine_km(lat[:, None], lon[:, None], lat[None, :], lon[None, :])
    np.fill_diagonal(dist, np.inf)
    ids = banks.bank_id.values
    return {ids[i]: list(ids[np.argsort(dist[i])[:k]]) for i in range(len(ids))}


def _calendar_features(dates: pd.Series) -> pd.DataFrame:
    uniq = pd.Series(pd.to_datetime(dates.unique()))
    rows = []
    for ts in uniq:
        d = ts.date()
        nxt = [d + timedelta(days=k) for k in (1, 2, 3)]
        rows.append({
            "date": ts,
            "dow": d.weekday(),
            "month": d.month,
            "is_festival": int(is_festival(d)),
            "is_exam": int(is_exam(d)),
            "is_monsoon": int(is_monsoon(d)),
            "festival_next3": sum(is_festival(x) for x in nxt),
            "exam_next3": sum(is_exam(x) for x in nxt),
            "weekend_next3": sum(x.weekday() >= 5 for x in nxt),
            "days_to_festival": days_until(d + timedelta(days=1), is_festival),
            "days_to_exam": days_until(d + timedelta(days=1), is_exam),
        })
    return pd.DataFrame(rows)


def build_features(daily: pd.DataFrame, banks: pd.DataFrame) -> pd.DataFrame:
    """daily: one row per (bank_id, blood_group, date) with the observable columns."""
    df = daily.sort_values(["bank_id", "blood_group", "date"]).reset_index(drop=True).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["demand"] = df["units_used"] + df["unmet_units"]
    g = df.groupby(["bank_id", "blood_group"], sort=False)

    def roll(col: str, w: int, how: str, min_periods: int = 1) -> np.ndarray:
        r = getattr(g[col].rolling(w, min_periods=min_periods), how)()
        return r.reset_index(level=[0, 1], drop=True).sort_index().values

    for w in (3, 7, 14, 28):
        df[f"demand_mean_{w}"] = roll("demand", w, "mean")
        df[f"donations_mean_{w}"] = roll("donations_in", w, "mean")
    df["demand_std_7"] = np.nan_to_num(roll("demand", 7, "std", min_periods=2), nan=0.0)
    df["unmet_sum_7"] = roll("unmet_units", 7, "sum")
    df["recalled_sum_7"] = roll("donations_recalled", 7, "sum")
    df["inv_change_3"] = df["inventory_end"] - g["inventory_end"].shift(3)
    df["inv_change_7"] = df["inventory_end"] - g["inventory_end"].shift(7)
    df["demand_ratio_1_28"] = df["demand"] / df["demand_mean_28"].clip(lower=0.1)

    df["net_flow_7"] = df["donations_mean_7"] - df["demand_mean_7"]
    df["days_of_stock"] = (df["inventory_end"] / df["demand_mean_7"].clip(lower=0.1)).clip(upper=DOS_CAP)
    df["days_of_stock_28"] = (df["inventory_end"] / df["demand_mean_28"].clip(lower=0.1)).clip(upper=DOS_CAP)
    df["dos_after_expiry"] = ((df["inventory_end"] - df["expiring_3d"]) /
                              df["demand_mean_7"].clip(lower=0.1)).clip(upper=DOS_CAP)
    df["stock_ratio"] = df["inventory_end"] / df["safe_level"]
    df["stock_gap"] = df["inventory_end"] - df["safe_level"]
    df["group_code"] = df["blood_group"].map({g_: i for i, g_ in enumerate(C.BLOOD_GROUPS)})
    df["is_rare"] = df["blood_group"].isin(C.RARE_GROUPS).astype(int)

    # neighbour and city context: same group, same day
    nbrs = nearest_neighbors(banks)
    dos_wide = df.pivot_table(index=["date", "blood_group"], columns="bank_id", values="days_of_stock")
    below_wide = df.assign(b=(df.inventory_end < df.safe_level).astype(float)).pivot_table(
        index=["date", "blood_group"], columns="bank_id", values="b")
    parts = []
    for bank, nb in nbrs.items():
        if bank not in dos_wide.columns:
            continue
        nb = [x for x in nb if x in dos_wide.columns]
        parts.append(pd.DataFrame({
            "bank_id": bank,
            "neighbor_dos_mean": dos_wide[nb].mean(axis=1),
            "neighbor_dos_min": dos_wide[nb].min(axis=1),
            "neighbor_below_safe": below_wide[nb].sum(axis=1),
        }).reset_index())
    df = df.merge(pd.concat(parts, ignore_index=True), on=["date", "blood_group", "bank_id"], how="left")

    city = df.groupby(["date", "blood_group"]).agg(inv=("inventory_end", "sum"),
                                                   dm=("demand_mean_7", "sum")).reset_index()
    city["city_group_dos"] = (city.inv / city.dm.clip(lower=0.1)).clip(upper=DOS_CAP)
    df = df.merge(city[["date", "blood_group", "city_group_dos"]], on=["date", "blood_group"], how="left")

    city_all = df.groupby("date")["demand"].sum().sort_index()
    ratio = city_all / city_all.rolling(28, min_periods=1).mean()
    df = df.merge(ratio.rename("city_demand_ratio_1_28").reset_index(), on="date", how="left")

    df = df.merge(_calendar_features(df["date"]), on="date", how="left")
    return df.sort_values(["date", "bank_id", "blood_group"]).reset_index(drop=True)


def add_labels(df: pd.DataFrame) -> pd.DataFrame:
    """Label: inventory drops below safe level at the end of any of days t+1..t+3."""
    df = df.sort_values(["bank_id", "blood_group", "date"]).reset_index(drop=True)
    below = (df["inventory_end"] < df["safe_level"]).astype(float)
    g = below.groupby([df["bank_id"], df["blood_group"]])
    fut = pd.concat([g.shift(-k) for k in range(1, C.HORIZON_DAYS + 1)], axis=1)
    df["in_shortage"] = below.astype(int)
    df["label"] = fut.max(axis=1)
    df.loc[fut.isna().any(axis=1), "label"] = np.nan  # horizon runs past the data
    # onset: first day below safe after a day at/above safe
    prev = g.shift(1)
    df["onset"] = ((below == 1) & (prev == 0)).astype(int)
    return df.sort_values(["date", "bank_id", "blood_group"]).reset_index(drop=True)


def split_masks(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Time-based split with a HORIZON-day purge gap so no label crosses a boundary."""
    day = (df["date"] - pd.Timestamp(C.START_DATE)).dt.days
    h = C.HORIZON_DAYS
    return {
        "train": (day >= C.WARMUP_DAYS) & (day <= C.TRAIN_END_DAY - h),
        "val": (day > C.TRAIN_END_DAY) & (day <= C.VAL_END_DAY - h),
        "test": (day > C.VAL_END_DAY) & df["label"].notna(),
    }


def modelling_rows(df: pd.DataFrame) -> pd.Series:
    """Rows we forecast for: label known and not already in shortage (an alert is already active)."""
    return df["label"].notna() & (df["in_shortage"] == 0)
