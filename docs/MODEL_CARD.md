# Model card — bloodlink

> **All data used to build and evaluate these models is synthetic.** No real patient,
> donor or blood-bank records were used. The numbers below describe performance on a
> simulator, not on any real city.

bloodlink contains two models plus a ranking policy:

| Component | Type | Artifact |
|---|---|---|
| Shortage forecaster | LightGBM binary classifier | `models/forecast.joblib` |
| Donor response model | LightGBM binary classifier (monotone decreasing in distance) | `models/response.joblib` |
| Donor ranking policy | Rule-based score on top of the response model | `src/bloodlink/donors.py` |

## Intended use

- **Shortage forecaster:** for each blood bank and blood group, estimate the probability
  that red-cell stock will fall below the bank's safe level at the end of any of the
  next three days (72 hours). The purpose is to give coordinators time to run donor
  recalls or inter-bank transfers *before* the shortage happens.
- **Donor ranking:** for a bank and blood group that needs units, list eligible,
  compatible donors to contact first.

The outputs support human decisions. They do not decide anything on their own:
- A coordinator decides whether to act on an alert.
- Clinical staff decide transfusion compatibility. The ABO/RhD table in code is a
  filter, not a cross-match.

**Out of scope:** platelets and plasma (which have different shelf lives), cross-matching,
antibody screening, real-world deployment without retraining and validation on local data.

## Data

Everything comes from `src/bloodlink/generate.py`, which is seeded (seed 42) and never
reads the system clock. The calendar runs from 2024-01-01 for 730 days.

- 20 banks, 8 blood groups, daily donations, usage, unmet demand, expiry (42-day red-cell
  shelf life, FIFO issue) and end-of-day inventory: 116,800 bank-group-days.
- Demand effects: weekday pattern, monsoon surge (Jun 15 – Sep 30), local accident/outbreak
  spikes that hit nearby banks, slow hospital-census drift. O-neg demand is inflated
  because it is used as universal red cells in trauma.
- Supply effects: weekend camps, festivals and exam seasons with fewer donations, bank
  drives that react to low stock with a two-day lag, and structurally thin rare-group
  supply (O-, A-, B-, AB-).
- 5,000 registry donors. Each has a hidden reliability, a location, an age and donation
  history. Their response probability depends on distance, time of day, reliability
  (visible through past responses), experience and contact fatigue.
- The legacy policy (random compatible donors nearby) generated 9,124 recall requests
  and 121,416 contacts.

Ground truth (true response probabilities, hidden reliability, demand spikes) is written
to `data/ground_truth/` and only read by evaluation code.

## Training and evaluation protocol

- **Time-based split, no shuffling:**

  | Split | Dates | Note |
  |---|---|---|
  | Train | 2024-01-29 → 2025-04-27 | the first 28 days are dropped as rolling-feature warm-up |
  | Validation | 2025-05-01 → 2025-08-28 | |
  | Test | 2025-09-01 → 2025-12-27 | |

  A 3-day purge gap at each boundary stops any label window crossing into the next split.
  A test checks this (`tests/test_split.py`).
- **Feature causality:** another test rebuilds features from data truncated at day T and
  checks they are identical to features computed on the full data.
- **Rows already below the safe level are excluded** from training and scoring. An alert
  is already active for them, and keeping them would inflate every metric with trivial
  "it's still short" predictions.
- **Alert threshold:** tuned on validation as the highest threshold that keeps recall
  ≥ 90%. The test period is scored once, in `evaluate.py`.
- **Response model:** trained on contacts from the train period, early-stopped on
  validation contacts, and evaluated on test-period contacts.
- **Ranking evaluation:**
  - Covers each of the 858 test-period recall requests.
  - Every eligible, compatible donor within 15 km is a candidate.
  - Each candidate's true response probability comes from the hidden generator formula.
    One seeded Bernoulli draw per (request, donor) is shared by all policies (common
    random numbers).

## Metrics (held-out test period)

### Shortage forecaster

| System | Precision | Recall | PR-AUC | Onsets caught ≥48h early |
|---|---|---|---|---|
| LightGBM (threshold 0.0327, tuned for 90% val recall) | 0.147 | 0.938 | 0.360 | 334/393 (85.0%) |
| Baseline: days of stock < 3 | 0.196 | 0.356 | 0.178 | 136/393 (34.6%) |
| Baseline: days of stock, tuned for 90% val recall (< 20 days) | 0.072 | 0.887 | 0.178 | 320/393 (81.4%) |

Validation (used for threshold selection): LightGBM PR-AUC 0.338, recall 0.901,
precision 0.154.

Recall stays between 0.833 (O+) and 0.969 (O-) across blood groups. Full table in
`reports/evaluation.md`.

### Donor ranking (precision@10 against ground truth)

| Policy | Expected P@10 | Realized P@10 | Distinct donors shortlisted | Top-1% donors' share of shortlists |
|---|---|---|---|---|
| bloodlink (with fairness rules) — default | 0.576 | 0.571 | 2,412 | 14.7% |
| bloodlink (no fairness rules) | 0.685 | 0.690 | 1,040 | 30.5% |
| Response model only | 0.710 | 0.721 | 730 | 43.1% |
| Nearest donors first (baseline) | 0.350 | 0.353 | 872 | 27.9% |

Response model on 23,918 test-period contacts: AUC 0.810, Brier 0.0931, mean predicted
0.131 vs observed 0.131.

## Limitations

- **Synthetic data:** the simulator encodes our assumptions about seasonality, spikes and
  donor behaviour. A model that does well here can fail on real data whose dynamics
  differ, so real deployment needs retraining and fresh evaluation.
- **Low precision at the chosen operating point:** about 6 of 7 alerts are false alarms.
  On average 70.6 of 160 bank-group pairs were alerted per day during the live replay
  (this count includes pairs already below safe stock). Alert fatigue is a real risk.
  Tiered levels (watch / high / shortage) help, but the threshold should be re-tuned with
  the people who receive the alerts.
- **Rare groups are noisy:** they have tiny daily volumes, so one or two units decide a
  shortage. Their PR-AUC is lower than O+ and O-.
- **Unforecastable spikes:** sudden accident spikes can't be seen 72 hours in advance.
  Some misses are irreducible.
- **The response model learns from the legacy contact policy.** If bloodlink changes who
  gets contacted, the training distribution shifts. Logged recommendations should be
  used to retrain with care, for example with exploration or inverse-propensity weighting.
- **Donor responses are not linked to units in the forecast:** the forecaster does not
  yet use pending recall responses as an input.
- **Simplified eligibility:** a single 90-day interval for all donors. Real rules vary by
  sex, haemoglobin, travel, medication and recent illness. Hospitals also hold
  inter-bank transfer options that are not modelled.

## Fairness and donor wellbeing

- **Over-contacting:** a pure "most likely to respond" ranking keeps calling the same
  reliable donors. In the test simulation it gave 43% of all shortlist slots to 1% of
  donors, and one donor was shortlisted 245 times in four months. bloodlink's default
  ranking halves a donor's score if they were contacted or shortlisted in the last 7 days.
  This spreads requests over 2,412 donors (top-1% share 14.7%), at a cost in
  precision@10 (0.576 vs 0.685 without the rule). This trade-off is deliberate and
  configurable (`FATIGUE_WINDOW_DAYS`, `FATIGUE_PENALTY`).
- **Rare-donor preservation:** O-neg donors can give to anyone, but they are the only
  source for O-neg patients. For non-O-neg requests their score is multiplied by 0.6, so
  they are saved for O-neg requests.
- **Distance and geography:** distance strongly affects predicted response. Donors in
  outlying areas are contacted less, and banks on the city edge get fewer close donors.
  A real deployment should check recommendations by neighbourhood.
- **Protected attributes:** the response model uses age but not sex, religion, income or
  neighbourhood identity. Age is plausibly linked to availability. Its effect on who gets
  contacted should be audited before use.
- **Privacy:** the API returns donor IDs, distance and blood group only, never contact
  details. Contact happens through the bank's existing, consented channels.

## Monitoring

`python -m bloodlink.monitor` reads the service's prediction log and reports:
- PSI for each feature against training-time bins
- weekly and last-28-day precision and recall, with outcomes rebuilt from the log itself

In the replay of the test period:
- Live performance matched the offline test: precision 0.147, recall 0.938, PR-AUC 0.360.
- Only calendar features drifted significantly (month PSI 5.80, expected because the
  replay covers only Sep–Dec).
- Stock-level features drifted moderately (stock_ratio 0.155, stock_gap 0.131).
