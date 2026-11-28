"""Donor eligibility, response-probability model and ranking.

Ranking score = P(respond) x distance decay (tighter when urgent)
                x rare-donor preservation x contact-fatigue penalty.
"""
from __future__ import annotations

from dataclasses import dataclass

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score

from . import config as C
from .compat import compatible_donor_groups
from .generate import haversine_km, true_response_prob
from .metrics import precision_at_k

RESPONSE_FEATURES = ["distance_km", "hour", "hist_contacts", "hist_responses", "resp_rate_smooth",
                     "n_donations", "days_since_donation", "days_since_contact", "age", "exact_match"]
URGENCY_DISTANCE_SCALE_KM = {"critical": 8.0, "high": 15.0, "standard": 25.0}
MAX_DISTANCE_KM = 15.0
RARE_PRESERVE = 0.6           # down-weight universal O- donors for non-O- requests
FATIGUE_WINDOW_DAYS = 7       # donors shortlisted/contacted this recently are deprioritised
FATIGUE_PENALTY = 0.5
NEVER = 1000.0


def eligible_mask(last_donation_day: np.ndarray, today: int) -> np.ndarray:
    """At least MIN_DONATION_GAP_DAYS since the last whole-blood donation (NaN = never donated)."""
    last = np.asarray(last_donation_day, dtype=float)
    return np.isnan(last) | (today - last >= C.MIN_DONATION_GAP_DAYS)


class DonorState:
    """Replays donation and contact logs to give each donor's observable state as of a day."""

    def __init__(self, donors: pd.DataFrame, donations: pd.DataFrame, contacts: pd.DataFrame):
        self.donors = donors.reset_index(drop=True)
        self.idx = {d: i for i, d in enumerate(self.donors.donor_id)}
        self.group = self.donors.blood_group.values
        self.lat, self.lon = self.donors.lat.values, self.donors.lon.values
        self.age = self.donors.age.values
        self.n_don = self.donors.n_donations.values.astype(float).copy()
        self.last_don = self.donors.last_donation_day.values.astype(float).copy()
        self.n_contacts = self.donors.prior_contacts.values.astype(float).copy()
        self.n_resp = self.donors.prior_responses.values.astype(float).copy()
        self.last_contact = self.donors.last_contact_day.values.astype(float).copy()
        self._don = donations.sort_values("day").reset_index(drop=True)
        self._con = contacts.sort_values(["day", "contact_id"]).reset_index(drop=True)
        self._don_ptr = 0
        self._con_ptr = 0
        self.day = -1

    def record_donation(self, donor_id: str, day: int) -> None:
        i = self.idx[donor_id]
        self.n_don[i] += 1
        self.last_don[i] = day

    def advance_to(self, day: int) -> None:
        """Apply donations with day <= `day` and contacts with day < `day`."""
        don = self._don
        while self._don_ptr < len(don) and don.day.iat[self._don_ptr] <= day:
            self.record_donation(don.donor_id.iat[self._don_ptr], int(don.day.iat[self._don_ptr]))
            self._don_ptr += 1
        con = self._con
        while self._con_ptr < len(con) and con.day.iat[self._con_ptr] < day:
            i = self.idx[con.donor_id.iat[self._con_ptr]]
            self.n_contacts[i] += 1
            self.n_resp[i] += bool(con.responded.iat[self._con_ptr])
            self.last_contact[i] = con.day.iat[self._con_ptr]
            self._con_ptr += 1
        self.day = day

    def features(self, idx: np.ndarray, bank_lat: float, bank_lon: float, hour, day: int,
                 requested_group: str) -> pd.DataFrame:
        idx = np.asarray(idx)
        dist = haversine_km(self.lat[idx], self.lon[idx], bank_lat, bank_lon)
        dsd = day - self.last_don[idx]
        dsc = day - self.last_contact[idx]
        return pd.DataFrame({
            "distance_km": dist,
            "hour": np.broadcast_to(np.asarray(hour), idx.shape).astype(int),
            "hist_contacts": self.n_contacts[idx],
            "hist_responses": self.n_resp[idx],
            "resp_rate_smooth": (self.n_resp[idx] + 1) / (self.n_contacts[idx] + 5),
            "n_donations": self.n_don[idx],
            "days_since_donation": np.where(np.isnan(dsd), NEVER, np.minimum(dsd, NEVER)),
            "days_since_contact": np.where(np.isnan(dsc), 365.0, np.minimum(dsc, 365.0)),
            "age": self.age[idx],
            "exact_match": (self.group[idx] == requested_group).astype(int),
        })

    def candidates(self, bank_lat: float, bank_lon: float, requested_group: str, day: int,
                   max_km: float = MAX_DISTANCE_KM) -> np.ndarray:
        comp = np.isin(self.group, list(compatible_donor_groups(requested_group)))
        dist = haversine_km(self.lat, self.lon, bank_lat, bank_lon)
        return np.flatnonzero(comp & eligible_mask(self.last_don, day) & (dist <= max_km))


def load_donor_tables():
    from .store import load_table
    return load_table("donors"), load_table("donor_donations"), load_table("contacts"), \
        load_table("requests"), load_table("banks")


def build_contact_features(donors, donations, contacts, banks) -> pd.DataFrame:
    """Features for every logged contact, computed from history strictly before the contact."""
    state = DonorState(donors, donations, contacts)
    bank_xy = banks.set_index("bank_id")[["lat", "lon"]]
    parts = []
    for day, part in contacts.sort_values(["day", "contact_id"]).groupby("day", sort=True):
        # donations up to and including today (walk-ins precede recall calls), contacts before today
        state.advance_to(int(day))
        for (bank, rgroup), p in part.groupby(["bank_id", "requested_group"]):
            idx = np.array([state.idx[d] for d in p.donor_id])
            f = state.features(idx, bank_xy.at[bank, "lat"], bank_xy.at[bank, "lon"], p.hour.values,
                               int(day), rgroup)
            f.index = p.index
            parts.append(pd.concat([p[["contact_id", "day", "responded"]], f], axis=1))
    return pd.concat(parts).sort_values("contact_id").reset_index(drop=True)


def train_response_model(verbose: bool = True) -> dict:
    donors, donations, contacts, _, banks = load_donor_tables()
    feats = build_contact_features(donors, donations, contacts, banks)
    tr = feats[feats.day <= C.TRAIN_END_DAY]
    va = feats[(feats.day > C.TRAIN_END_DAY) & (feats.day <= C.VAL_END_DAY)]
    mono = [-1 if f == "distance_km" else 0 for f in RESPONSE_FEATURES]
    model = lgb.LGBMClassifier(objective="binary", metric="binary_logloss", learning_rate=0.03,
                               num_leaves=15, min_child_samples=100, n_estimators=2000,
                               monotone_constraints=mono, random_state=C.SEED, deterministic=True,
                               force_row_wise=True, verbose=-1)
    model.fit(tr[RESPONSE_FEATURES], tr.responded.astype(int),
              eval_X=(va[RESPONSE_FEATURES],), eval_y=(va.responded.astype(int),),
              callbacks=[lgb.early_stopping(100, first_metric_only=True, verbose=False)])
    p_va = model.predict_proba(va[RESPONSE_FEATURES], num_iteration=model.best_iteration_)[:, 1]
    val = {"auc": float(roc_auc_score(va.responded, p_va)),
           "brier": float(brier_score_loss(va.responded, p_va)),
           "base_rate": float(va.responded.mean()), "mean_pred": float(p_va.mean()),
           "rows_train": int(len(tr)), "rows_val": int(len(va))}
    art = {"model": model, "features": RESPONSE_FEATURES, "best_iteration": int(model.best_iteration_),
           "validation": val}
    C.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(art, C.MODEL_DIR / "response.joblib")
    if verbose:
        print(f"contacts: train={len(tr):,} val={len(va):,}  best_iteration={art['best_iteration']}")
        print(f"validation: AUC={val['auc']:.3f} Brier={val['brier']:.4f} "
              f"base_rate={val['base_rate']:.3f} mean_pred={val['mean_pred']:.3f}")
    return art


@dataclass
class Ranked:
    idx: np.ndarray
    p_response: np.ndarray
    score: np.ndarray
    features: pd.DataFrame


def rank_donors(state: DonorState, model_art: dict, bank_lat: float, bank_lon: float,
                requested_group: str, day: int, hour: int = 18, urgency: str = "high",
                recent_shortlist_day: np.ndarray | None = None, k: int | None = 10,
                fairness: bool = True, max_km: float = MAX_DISTANCE_KM) -> Ranked:
    cand = state.candidates(bank_lat, bank_lon, requested_group, day, max_km=max_km)
    if len(cand) == 0:
        empty = np.array([], dtype=float)
        return Ranked(cand, empty, empty, pd.DataFrame(columns=RESPONSE_FEATURES))
    f = state.features(cand, bank_lat, bank_lon, hour, day, requested_group)
    p = model_art["model"].predict_proba(f[RESPONSE_FEATURES],
                                         num_iteration=model_art["best_iteration"])[:, 1]
    score = p * np.exp(-f.distance_km.values / URGENCY_DISTANCE_SCALE_KM[urgency])
    if fairness:
        universal = (state.group[cand] == "O-") & (requested_group != "O-")
        score = score * np.where(universal, RARE_PRESERVE, 1.0)
        recent = f.days_since_contact.values < FATIGUE_WINDOW_DAYS
        if recent_shortlist_day is not None:
            recent |= (day - recent_shortlist_day[cand]) < FATIGUE_WINDOW_DAYS
        score = score * np.where(recent, FATIGUE_PENALTY, 1.0)
    order = np.argsort(-score, kind="stable")
    if k is not None:
        order = order[:k]
    return Ranked(cand[order], p[order], score[order], f.iloc[order].reset_index(drop=True))


def evaluate_ranking(k: int = 10, verbose: bool = True, max_requests: int | None = None) -> dict:
    """precision@k on test-period recall requests against ground-truth donor behaviour.

    Every eligible, compatible donor within 15 km is a candidate. Each candidate's
    true response probability comes from the hidden generator formula; one
    seeded Bernoulli draw per (request, donor) is shared by all policies
    (common random numbers), so policies differ only in who they pick.
    """
    from .store import load_ground_truth
    donors, donations, contacts, requests, banks = load_donor_tables()
    art = joblib.load(C.MODEL_DIR / "response.joblib")
    latent = load_ground_truth("donor_truth").set_index("donor_id").loc[donors.donor_id,
                                                                         "latent_reliability"].values
    test_req = requests[requests.day > C.VAL_END_DAY].sort_values("request_id")
    if max_requests is not None:
        test_req = test_req.head(max_requests)
    first_hour = contacts.groupby("request_id").hour.first()
    bank_xy = banks.set_index("bank_id")[["lat", "lon"]]
    state = DonorState(donors, donations, contacts)
    rng = np.random.default_rng(C.SEED + 1)

    policies = ["bloodlink", "bloodlink_no_fairness", "response_model_only", "nearest_first", "random"]
    exp_p = {p: [] for p in policies}
    real_p = {p: [] for p in policies}
    dist_top = {p: [] for p in policies}
    shortlisted = {p: np.zeros(len(donors)) for p in policies}
    last_short = {p: np.full(len(donors), -999.0) for p in policies}
    n_req = 0
    for r in test_req.itertuples(index=False):
        state.advance_to(int(r.day))
        blat, blon = bank_xy.at[r.bank_id, "lat"], bank_xy.at[r.bank_id, "lon"]
        hour = int(first_hour.get(r.request_id, 18))
        cand = state.candidates(blat, blon, r.blood_group, int(r.day))
        if len(cand) < k:
            continue
        f = state.features(cand, blat, blon, hour, int(r.day), r.blood_group)
        dsc = int(r.day) - state.last_contact[cand]
        p_true = true_response_prob(latent[cand], f.distance_km.values, hour, state.n_don[cand],
                                    np.where(np.isnan(dsc), np.inf, dsc))
        outcome = rng.random(len(cand)) < p_true
        pos = {d: j for j, d in enumerate(cand)}
        picks = {}
        for pol in ("bloodlink", "bloodlink_no_fairness"):
            rk = rank_donors(state, art, blat, blon, r.blood_group, int(r.day), hour,
                             urgency="high", recent_shortlist_day=last_short[pol], k=k,
                             fairness=(pol == "bloodlink"))
            picks[pol] = np.array([pos[i] for i in rk.idx])
        p_model = art["model"].predict_proba(f[RESPONSE_FEATURES], num_iteration=art["best_iteration"])[:, 1]
        picks["response_model_only"] = np.argsort(-p_model, kind="stable")[:k]
        picks["nearest_first"] = np.argsort(f.distance_km.values, kind="stable")[:k]
        picks["random"] = rng.permutation(len(cand))[:k]
        for pol, sel in picks.items():
            exp_p[pol].append(p_true[sel].mean())
            real_p[pol].append(precision_at_k(outcome[sel], k))
            dist_top[pol].append(f.distance_km.values[sel].mean())
            shortlisted[pol][cand[sel]] += 1
            last_short[pol][cand[sel]] = r.day
        n_req += 1

    res = {"k": k, "test_requests": n_req, "policies": {}}
    for pol in policies:
        s = shortlisted[pol]
        top1 = np.sort(s)[::-1][: max(1, len(s) // 100)].sum() / max(s.sum(), 1)
        res["policies"][pol] = {
            "expected_precision_at_k": float(np.mean(exp_p[pol])),
            "realized_precision_at_k": float(np.mean(real_p[pol])),
            "mean_distance_km": float(np.mean(dist_top[pol])),
            "distinct_donors_shortlisted": int((s > 0).sum()),
            "max_times_one_donor_shortlisted": int(s.max()),
            "top1pct_donor_share_of_shortlists": float(top1),
        }

    # response model calibration/discrimination on actual test-period contacts
    cf = build_contact_features(donors, donations, contacts, banks)
    cf = cf[(cf.day > C.VAL_END_DAY) & (cf.day <= test_req.day.max())]
    p = art["model"].predict_proba(cf[RESPONSE_FEATURES], num_iteration=art["best_iteration"])[:, 1]
    res["response_model_test"] = {"contacts": int(len(cf)), "auc": float(roc_auc_score(cf.responded, p)),
                                  "brier": float(brier_score_loss(cf.responded, p)),
                                  "base_rate": float(cf.responded.mean()), "mean_pred": float(p.mean())}
    if verbose:
        print(format_ranking_md(res))
    return res


def format_ranking_md(res: dict) -> str:
    names = {"bloodlink": "bloodlink ranking (with fairness rules)",
             "bloodlink_no_fairness": "bloodlink ranking (no fairness rules)",
             "response_model_only": "Response model only",
             "nearest_first": "Baseline: nearest donors first",
             "random": "Random eligible donors"}
    k = res["k"]
    lines = [f"Test-period recall requests: {res['test_requests']:,}", "",
             f"| Policy | Expected precision@{k} | Realized precision@{k} | Mean distance (km) | "
             "Distinct donors shortlisted | Max shortlists for one donor | Top-1% donors' share |",
             "|---|---|---|---|---|---|---|"]
    for pol, v in res["policies"].items():
        lines.append(f"| {names[pol]} | {v['expected_precision_at_k']:.3f} | {v['realized_precision_at_k']:.3f} | "
                     f"{v['mean_distance_km']:.2f} | {v['distinct_donors_shortlisted']:,} | "
                     f"{v['max_times_one_donor_shortlisted']} | {v['top1pct_donor_share_of_shortlists']:.1%} |")
    m = res["response_model_test"]
    lines += ["", f"Response model on {m['contacts']:,} test-period contacts: AUC {m['auc']:.3f}, "
              f"Brier {m['brier']:.4f}, observed rate {m['base_rate']:.3f}, mean predicted {m['mean_pred']:.3f}."]
    return "\n".join(lines)
