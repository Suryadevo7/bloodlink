"""Deterministic synthetic data generator for bloodlink.

Simulates 20 blood banks x 8 blood groups x N_DAYS days of red-cell inventory,
plus a 5,000-donor registry with recall requests and responses.

Observable tables go to the DuckDB warehouse (data/bloodlink.duckdb).
Hidden quantities (donor reliability, true response probabilities, demand
spikes, true shortage flags) go to data/ground_truth/ and are only read by
evaluation code, never by feature or model code.

The system clock is never read: dates come from config.START_DATE + day index.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

from . import config as C
from .compat import compatible_donor_groups
from .inventory import AgedInventory
from .seasons import is_exam, is_festival, is_monsoon

KM_PER_DEG_LAT = 111.0
KM_PER_DEG_LON = 111.0 * math.cos(math.radians(C.CITY_LAT))

# Day-of-week multipliers (Mon=0). Elective surgery is weekday-heavy; camps are weekend-heavy.
DEMAND_DOW = np.array([1.10, 1.08, 1.05, 1.05, 1.00, 0.87, 0.80])
SUPPLY_DOW = np.array([0.90, 0.90, 0.95, 0.95, 0.90, 1.20, 1.40])

# Trauma use of O groups means O-neg demand runs well above its population share.
DEMAND_SHARE_BOOST = {"O-": 1.8, "O+": 1.1}
# Rare groups have structurally thin walk-in supply and depend on recalls.
SUPPLY_RATIO = {g: (1.0 if g in C.RARE_GROUPS else 1.08) for g in C.BLOOD_GROUPS}

CONTACT_HOURS = np.arange(8, 23)


def hour_effect(hour: np.ndarray) -> np.ndarray:
    """Hidden time-of-day effect on response (log-odds)."""
    hour = np.asarray(hour)
    eff = np.full(hour.shape, -1.2)
    eff = np.where((hour >= 7) & (hour < 9), 0.1, eff)
    eff = np.where((hour >= 9) & (hour < 17), -0.45, eff)
    eff = np.where((hour >= 17) & (hour < 21), 0.55, eff)
    eff = np.where((hour >= 21) & (hour < 23), -0.2, eff)
    return eff


def true_response_prob(latent, distance_km, hour, n_donations, days_since_contact):
    """Ground-truth probability that a contacted donor responds and donates.

    Depends on distance, time of day, the donor's hidden reliability (which drives
    their past response history), donation experience and contact fatigue.
    """
    latent = np.asarray(latent, dtype=float)
    dsc = np.asarray(days_since_contact, dtype=float)
    fatigue = np.where(np.isfinite(dsc) & (dsc < 14), -0.8, 0.0)
    logit = (
        -0.2
        + 1.1 * latent
        - 0.17 * np.asarray(distance_km, dtype=float)
        + hour_effect(hour)
        + 0.25 * np.log1p(np.asarray(n_donations, dtype=float))
        + fatigue
    )
    return 1.0 / (1.0 + np.exp(-logit))


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


@dataclass
class Dataset:
    banks: pd.DataFrame
    daily: pd.DataFrame
    donors: pd.DataFrame
    donor_donations: pd.DataFrame
    requests: pd.DataFrame
    contacts: pd.DataFrame
    gt_daily: pd.DataFrame
    gt_donors: pd.DataFrame
    gt_contacts: pd.DataFrame
    inventory_snapshot: pd.DataFrame


def _make_banks(rng: np.random.Generator) -> pd.DataFrame:
    r = 11.0 * np.sqrt(rng.uniform(0.02, 1.0, C.N_BANKS))
    theta = rng.uniform(0, 2 * np.pi, C.N_BANKS)
    lat = C.CITY_LAT + r * np.sin(theta) / KM_PER_DEG_LAT
    lon = C.CITY_LON + r * np.cos(theta) / KM_PER_DEG_LON
    size = np.round(rng.lognormal(mean=np.log(18), sigma=0.45, size=C.N_BANKS), 1)
    kinds = rng.choice(["government", "hospital", "charitable"], C.N_BANKS, p=[0.35, 0.45, 0.2])
    return pd.DataFrame({
        "bank_id": [f"B{i:02d}" for i in range(C.N_BANKS)],
        "name": [f"{k.title()} Blood Centre {i:02d}" for i, k in enumerate(kinds)],
        "kind": kinds,
        "lat": np.round(lat, 5),
        "lon": np.round(lon, 5),
        "daily_demand_units": size,
    })


def _make_donors(rng: np.random.Generator, banks: pd.DataFrame):
    n = C.N_DONORS
    groups = rng.choice(C.BLOOD_GROUPS, n, p=[C.GROUP_FREQ[g] for g in C.BLOOD_GROUPS])
    near_bank = rng.random(n) < 0.7
    bank_idx = rng.integers(0, len(banks), n)
    lat = np.where(near_bank, banks.lat.values[bank_idx] + rng.normal(0, 2.5, n) / KM_PER_DEG_LAT, np.nan)
    lon = np.where(near_bank, banks.lon.values[bank_idx] + rng.normal(0, 2.5, n) / KM_PER_DEG_LON, np.nan)
    r = 15.0 * np.sqrt(rng.random(n))
    th = rng.uniform(0, 2 * np.pi, n)
    lat = np.where(near_bank, lat, C.CITY_LAT + r * np.sin(th) / KM_PER_DEG_LAT)
    lon = np.where(near_bank, lon, C.CITY_LON + r * np.cos(th) / KM_PER_DEG_LON)

    latent = rng.normal(0, 1, n)  # hidden reliability
    age = rng.integers(18, 61, n)
    has_donated = rng.random(n) < 0.65
    n_prior_don = np.where(has_donated, 1 + rng.poisson(1 + 3 / (1 + np.exp(-latent))), 0)
    last_don = np.where(has_donated, -rng.integers(1, 500, n), np.nan)
    prior_contacts = rng.poisson(4, n)
    p0 = 1 / (1 + np.exp(-(-1.2 + 1.1 * latent)))
    prior_responses = rng.binomial(prior_contacts, p0)
    last_contact = np.where(prior_contacts > 0, -rng.integers(1, 200, n), np.nan)

    donors = pd.DataFrame({
        "donor_id": [f"D{i:05d}" for i in range(n)],
        "blood_group": groups,
        "lat": np.round(lat, 5),
        "lon": np.round(lon, 5),
        "age": age,
        # registry snapshot at START_DATE (day indices are relative to START_DATE)
        "n_donations": n_prior_don.astype(int),
        "last_donation_day": last_don,
        "prior_contacts": prior_contacts.astype(int),
        "prior_responses": prior_responses.astype(int),
        "last_contact_day": last_contact,
    })
    gt = pd.DataFrame({"donor_id": donors.donor_id, "latent_reliability": latent})
    return donors, gt


def generate(seed: int = C.SEED, n_days: int = C.N_DAYS) -> Dataset:
    rng = np.random.default_rng(seed)
    banks = _make_banks(rng)
    donors, gt_donors = _make_donors(rng, banks)

    G = len(C.BLOOD_GROUPS)
    B = len(banks)
    S = B * G
    series_bank = np.repeat(np.arange(B), G)
    series_group = np.tile(np.arange(G), B)
    group_names = np.array(C.BLOOD_GROUPS)

    share = np.array([C.GROUP_FREQ[g] * DEMAND_SHARE_BOOST.get(g, 1.0) for g in C.BLOOD_GROUPS])
    mu = banks.daily_demand_units.values[series_bank] * share[series_group]
    supply_ratio = np.array([SUPPLY_RATIO[g] for g in C.BLOOD_GROUPS])[series_group]
    target = np.maximum(6.0, 7.0 * mu)
    safe = np.maximum(2.0, np.round(2.0 * mu))

    init_total = rng.poisson(target)
    init = np.zeros((S, C.SHELF_LIFE_DAYS), dtype=np.int64)
    for s in range(S):
        ages = rng.integers(0, 30, init_total[s])
        np.add.at(init[s], ages, 1)
    inv = AgedInventory(init)

    # bank-to-bank distance (for local accident spikes)
    bank_lat, bank_lon = banks.lat.values, banks.lon.values

    # donor state
    d_group = donors.blood_group.values
    d_group_idx = np.array([C.BLOOD_GROUPS.index(g) for g in d_group])
    d_lat, d_lon = donors.lat.values, donors.lon.values
    d_latent = gt_donors.latent_reliability.values
    d_last_don = donors.last_donation_day.values.astype(float).copy()
    d_last_contact = donors.last_contact_day.values.astype(float).copy()
    d_n_don = donors.n_donations.values.astype(float).copy()
    donor_bank_dist = haversine_km(d_lat[:, None], d_lon[:, None], bank_lat[None, :], bank_lon[None, :])
    d_home_bank = donor_bank_dist.argmin(axis=1)
    spont_rate = (0.4 + 1.6 / (1 + np.exp(-d_latent))) / 365.0

    log_drift = np.zeros(B)  # slow bank-level demand drift (hospital census)
    hist_end = np.zeros((3, S))  # end-of-day stock for lags
    hist_end[:] = init_total
    pending_recall = np.zeros(S, dtype=np.int64)
    last_request_day = np.full(S, -999)
    spike = np.ones(B)
    spike_left = np.zeros(B, dtype=int)

    daily_rows, gt_rows = [], []
    don_log, req_log, contact_log, gt_contact = [], [], [], []
    req_id = 0
    contact_id = 0
    snapshot = None

    for t in range(n_days):
        d = C.day_to_date(t)
        dow = d.weekday()
        fest, exam, mons = is_festival(d), is_exam(d), is_monsoon(d)

        # --- demand process -------------------------------------------------
        log_drift = 0.92 * log_drift + rng.normal(0, 0.06, B)
        city_noise = rng.lognormal(0, 0.06)
        spike_left = np.maximum(spike_left - 1, 0)
        spike = np.where(spike_left > 0, spike, 1.0)
        accident_rate = (1 / 20) * (2.0 if mons else 1.0)
        if rng.random() < accident_rate:  # a major accident / outbreak cluster
            clat = C.CITY_LAT + rng.normal(0, 6) / KM_PER_DEG_LAT
            clon = C.CITY_LON + rng.normal(0, 6) / KM_PER_DEG_LON
            dist = haversine_km(clat, clon, bank_lat, bank_lon)
            hit = dist < 5.0
            mult = rng.uniform(1.8, 3.0)
            dur = rng.integers(1, 4)
            spike = np.where(hit, np.maximum(spike, mult), spike)
            spike_left = np.where(hit, np.maximum(spike_left, dur), spike_left)
        trauma = np.isin(group_names[series_group], ["O-", "O+"])
        spike_s = spike[series_bank]
        spike_s = np.where(trauma, spike_s, 1 + (spike_s - 1) * 0.6)
        lam_d = (mu * DEMAND_DOW[dow] * (1.3 if mons else 1.0) * city_noise
                 * np.exp(log_drift)[series_bank] * spike_s)
        demand = rng.poisson(lam_d)

        # --- supply process -------------------------------------------------
        season_sup = (0.55 if fest else 1.0) * (0.7 if exam else 1.0) * (0.9 if mons else 1.0)
        drive = np.clip((target / (hist_end[1] + 1.0)) ** 0.6, 0.5, 2.0)  # drives react with a 2-day lag
        lam_s = mu * supply_ratio * SUPPLY_DOW[dow] * season_sup * drive
        walkin = rng.poisson(lam_s)

        # registry donors donating spontaneously (only if eligible)
        elig = ~(d_last_don > t - C.MIN_DONATION_GAP_DAYS)  # NaN (never) -> eligible
        spont = elig & (rng.random(len(d_lat)) < spont_rate * season_sup)
        sp_idx = np.flatnonzero(spont)
        for i in sp_idx:
            s = d_home_bank[i] * G + d_group_idx[i]
            walkin[s] += 1
            don_log.append((donors.donor_id.values[i], t, banks.bank_id.values[d_home_bank[i]], "walk_in"))
        d_last_don[sp_idx] = t
        d_n_don[sp_idx] += 1

        recalled = pending_recall.copy()
        pending_recall[:] = 0

        expired = inv.start_day()
        inv.add(walkin + recalled)
        used, unmet = inv.use(demand)
        end = inv.total
        expiring = inv.expiring_within(C.HORIZON_DAYS)

        for s in range(S):
            daily_rows.append((t, series_bank[s], series_group[s], int(walkin[s]), int(recalled[s]),
                               int(used[s]), int(unmet[s]), int(expired[s]), int(expiring[s]), int(end[s])))
            gt_rows.append((t, series_bank[s], series_group[s], float(lam_d[s]), float(spike_s[s]),
                            int(demand[s])))

        if t == min(C.VAL_END_DAY, n_days - 1):
            # unit-age profile at the end of the last validation day: the live API starts from it
            nz = np.argwhere(inv.hist > 0)
            snapshot = pd.DataFrame({
                "day": t,
                "bank_id": banks.bank_id.values[series_bank[nz[:, 0]]],
                "blood_group": group_names[series_group[nz[:, 0]]],
                "age_days": nz[:, 1],
                "units": inv.hist[nz[:, 0], nz[:, 1]],
            })

        hist_end = np.roll(hist_end, 1, axis=0)
        hist_end[0] = end

        # --- recall requests (legacy policy: random compatible donors nearby) ---
        need = (end < 0.5 * target) & (t - last_request_day >= 3)
        for s in np.flatnonzero(need):
            b, g = series_bank[s], series_group[s]
            last_request_day[s] = t
            rgroup = C.BLOOD_GROUPS[g]
            comp = np.isin(d_group, list(compatible_donor_groups(rgroup)))
            dist = donor_bank_dist[:, b]
            elig = ~(d_last_don > t - C.MIN_DONATION_GAP_DAYS)
            cand = comp & elig & (dist < 15.0)
            exact = np.flatnonzero(cand & (d_group_idx == g))
            other = np.flatnonzero(cand & (d_group_idx != g))
            n_contact = 15 if rgroup in C.RARE_GROUPS else 25
            pick = rng.permutation(exact)[:n_contact]
            if len(pick) < n_contact:
                pick = np.concatenate([pick, rng.permutation(other)[: n_contact - len(pick)]])
            if len(pick) == 0:
                continue
            hours = rng.choice(CONTACT_HOURS, len(pick))
            dsc = t - d_last_contact[pick]
            p = true_response_prob(d_latent[pick], dist[pick], hours, d_n_don[pick], dsc)
            resp = rng.random(len(pick)) < p
            req_log.append((req_id, t, banks.bank_id.values[b], rgroup, len(pick)))
            for j, i in enumerate(pick):
                contact_log.append((contact_id, req_id, t, int(hours[j]), donors.donor_id.values[i],
                                    banks.bank_id.values[b], rgroup, d_group[i],
                                    round(float(dist[i]), 3), bool(resp[j])))
                gt_contact.append((contact_id, float(p[j])))
                contact_id += 1
                if resp[j]:
                    # responder donates the next day at the requesting bank, into their own group
                    pending_recall[b * G + d_group_idx[i]] += 1
                    don_log.append((donors.donor_id.values[i], t + 1, banks.bank_id.values[b], "recall"))
            d_last_contact[pick] = t
            d_last_don[pick[resp]] = t + 1
            d_n_don[pick[resp]] += 1
            req_id += 1

    daily = pd.DataFrame(daily_rows, columns=[
        "day", "bank_idx", "group_idx", "donations_walkin", "donations_recalled", "units_used",
        "unmet_units", "units_expired", "expiring_3d", "inventory_end"])
    daily["bank_id"] = banks.bank_id.values[daily.bank_idx]
    daily["blood_group"] = group_names[daily.group_idx]
    daily["date"] = pd.to_datetime(C.START_DATE) + pd.to_timedelta(daily.day, unit="D")
    daily["donations_in"] = daily.donations_walkin + daily.donations_recalled
    s_idx = daily.bank_idx * G + daily.group_idx
    daily["safe_level"] = safe[s_idx].astype(int)
    daily["target_level"] = np.round(target[s_idx], 1)
    daily = daily[["date", "day", "bank_id", "blood_group", "donations_in", "donations_walkin",
                   "donations_recalled", "units_used", "unmet_units", "units_expired", "expiring_3d",
                   "inventory_end", "safe_level", "target_level"]]

    gt_daily = pd.DataFrame(gt_rows, columns=["day", "bank_idx", "group_idx", "true_demand_rate",
                                              "spike_multiplier", "true_demand"])
    gt_daily.insert(1, "bank_id", banks.bank_id.values[gt_daily.bank_idx])
    gt_daily.insert(2, "blood_group", group_names[gt_daily.group_idx])
    gt_daily = gt_daily.drop(columns=["bank_idx", "group_idx"])
    gt_daily["below_safe"] = (daily.inventory_end.values < daily.safe_level.values)

    donor_donations = pd.DataFrame(don_log, columns=["donor_id", "day", "bank_id", "source"])
    donor_donations = donor_donations[donor_donations.day < n_days].reset_index(drop=True)
    requests = pd.DataFrame(req_log, columns=["request_id", "day", "bank_id", "blood_group", "n_contacted"])
    contacts = pd.DataFrame(contact_log, columns=[
        "contact_id", "request_id", "day", "hour", "donor_id", "bank_id", "requested_group",
        "donor_group", "distance_km", "responded"])
    gt_contacts = pd.DataFrame(gt_contact, columns=["contact_id", "true_response_prob"])

    return Dataset(banks, daily, donors, donor_donations, requests, contacts,
                   gt_daily, gt_donors, gt_contacts, snapshot)


def save(ds: Dataset) -> None:
    C.DATA_DIR.mkdir(parents=True, exist_ok=True)
    C.GROUND_TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    if C.WAREHOUSE.exists():
        C.WAREHOUSE.unlink()
    con = duckdb.connect(str(C.WAREHOUSE))
    for name in ["banks", "daily", "donors", "donor_donations", "requests", "contacts",
                 "inventory_snapshot"]:
        df = getattr(ds, name)
        con.register("tmp_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
    con.close()
    ds.gt_daily.to_parquet(C.GROUND_TRUTH_DIR / "daily_truth.parquet", index=False)
    ds.gt_donors.to_parquet(C.GROUND_TRUTH_DIR / "donor_truth.parquet", index=False)
    ds.gt_contacts.to_parquet(C.GROUND_TRUTH_DIR / "contact_truth.parquet", index=False)


def summarize(ds: Dataset) -> str:
    d = ds.daily
    below = (d.inventory_end < d.safe_level)
    lines = [
        f"banks={len(ds.banks)} groups={d.blood_group.nunique()} days={d.day.nunique()} "
        f"({d.date.min().date()} .. {d.date.max().date()}) rows={len(d):,}",
        f"donors={len(ds.donors):,} registry_donations={len(ds.donor_donations):,} "
        f"requests={len(ds.requests):,} contacts={len(ds.contacts):,} "
        f"response_rate={ds.contacts.responded.mean():.3f}",
        f"units: donated={d.donations_in.sum():,} used={d.units_used.sum():,} "
        f"unmet={d.unmet_units.sum():,} expired={d.units_expired.sum():,}",
        "share of bank-days below safe stock, by group:",
    ]
    by = below.groupby(d.blood_group).mean().reindex(C.BLOOD_GROUPS)
    lines.append("  " + "  ".join(f"{g}:{v:.3f}" for g, v in by.items()))
    return "\n".join(lines)


def main() -> None:
    ds = generate()
    save(ds)
    print(summarize(ds))
    print(f"warehouse -> {C.WAREHOUSE}")
    print(f"ground truth -> {C.GROUND_TRUTH_DIR}")


if __name__ == "__main__":
    main()
