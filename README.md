# bloodlink

**Predict blood shortages 72 hours ahead and line up the right donors before the shelves run empty.**

> ⚠️ **All data in this project is synthetic.** It comes from a seeded, deterministic simulator
> (`src/bloodlink/generate.py`). No real patients, donors or blood banks are represented, and
> every metric below describes performance on that simulator.

![dashboard](docs/screenshots/dashboard_map.png)

## The bloodlink app (Android + web)

The research pipeline below is wrapped in a product for Indian blood banks and volunteer donors:

- **Donors (Android app):**
  - Phone login with a one-time code, and a consent screen before any data is stored.
  - Eligibility under Indian rules: age 18–65, 90 days between donations for men, 120 for women.
  - Alerts only when a nearby bank needs a compatible group; accept or decline with one tap.
  - The donor's number reaches the bank **only after they accept**.
  - Download their data or delete their account at any time.
- **Blood-bank staff (app or web):**
  - Live stock for each blood group, entered as units received, issued and discarded.
  - A 72-hour risk level that updates in real time.
  - Ask the best-ranked donors to come in, and see who accepted.
  - A city-wide risk view.
- **Admin:** onboard banks and staff.

| Donor: request alert | Donor: status | Staff: live stock | Staff: request with accepted donor |
|---|---|---|---|
| ![](docs/screenshots/app/03_donor_request.png) | ![](docs/screenshots/app/02_donor_status.png) | ![](docs/screenshots/app/05_staff_stock.png) | ![](docs/screenshots/app/06_staff_request_detail.png) |

Screenshots are from the web build of the same Flutter code, running against the real API with demo data.

**Under the hood:**
- **API:** FastAPI + PostgreSQL (`src/bloodapp`, Alembic migrations).
- **Stock tracking:** dated batches with a per-unit draw ledger, so issued units are traceable and expiry is exact.
- **Forecasting:**
  - Banks whose model has been validated (the demo city) use the LightGBM forecaster from this repo.
  - Real banks use a transparent days-of-stock rule until the model is validated on their own data.
- **Donor matching:** hard eligibility, consent and compatibility filters. Ranking uses the response model, plus a 7-day fatigue rule and a cap of 4 contacts per donor per 30 days.
- **Live updates and push:** WebSocket live updates, Firebase push with quiet hours.
- **Privacy and security:** DPDP-style consent ledger, data export and erasure, audit log, rate limits.

```bash
make app-test                                   # 64 backend tests (needs PostgreSQL; see tests/app/conftest.py)
cd mobile && flutter test                       # 9 widget tests
make app-up                                     # Postgres + API + scheduler + web app via docker compose
```

**Docs:**
- [docs/DEPLOY.md](docs/DEPLOY.md): servers, SMS, push, Android signing, backups.
- [docs/PLAY_STORE.md](docs/PLAY_STORE.md): release checklist, listing text, Data Safety answers.
- [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md): a **draft** that needs legal review.

**Status, honestly:**
- **Built and tested:**
  - All backend features above, with 103 Python tests including 64 for the app.
  - The Flutter app, with 9 widget tests and an end-to-end web check against the API.
  - The docker-compose stack.
  - CI builds the Android APK and App Bundle.
- **Not yet done:**
  - Real-world validation: the forecasts and response model were trained on **synthetic data**.
  - Legal review.
  - DLT/SMS and Firebase accounts.
  - The final app icon and application ID.
  - Reviewer access for Google.
  - Running on real phones beyond the CI build.

## The problem

A blood bank runs out of a specific group, often O-neg or AB-neg, with little warning. When it
does, a patient's family is handed a phone and told to find donors. They message friends, post
on social media and call strangers, while the patient waits.

Most shortages are predictable a few days out. Stock is falling, a festival is pausing donation
camps, the monsoon is driving up dengue cases, and nearby banks are low too. Banks also have
donor registries, but recalls usually start only after the shelf is empty, and they call whoever
is nearest or at random.

bloodlink does two things:
1. **Forecasts**, for every bank and blood group, the probability that stock falls below the
   safe level within the next 72 hours.
2. **Recommends** which eligible, compatible donors to call first. It ranks them by likelihood
   of responding, distance and urgency, and avoids calling the same people again and again.

## Results (held-out test period: 2025-09-01 → 2025-12-27)

All numbers below are copied from `reports/evaluation.md` and `reports/monitoring.md`, produced
by `make evaluate` and `make monitor`.

### Shortage forecast (72h horizon)

| System | Precision | Recall | PR-AUC | Alerts | Onsets caught ≥48h early | Caught at any lead |
|---|---|---|---|---|---|---|
| **LightGBM** (threshold tuned for 90% val recall) | 0.147 | **0.938** | **0.360** | 6,586 | **334/393 (85.0%)** | 390/393 (99.2%) |
| Baseline: days of stock < 3 | 0.196 | 0.356 | 0.178 | 1,876 | 136/393 (34.6%) | 198/393 (50.4%) |
| Baseline: days of stock, threshold tuned for 90% val recall | 0.072 | 0.887 | 0.178 | 12,694 | 320/393 (81.4%) | 364/393 (92.6%) |

- **Rows scored:** 17,116 bank-group-days that were not already in shortage. 6.0% of them were
  followed by a shortage within 72 hours.
- **Onset:** the first day a bank-group drops below its safe level. It counts as "caught ≥48h
  early" if an alert was raised at the end of day *s*−3 or *s*−2.
- **Against the rule-of-thumb baseline** (days of stock < 3): LightGBM doubles PR-AUC and
  catches 2.5× as many onsets two or more days ahead.
- **At equal recall** (the tuned baseline row): LightGBM issues about half as many alerts.

![PR curve](reports/figures/pr_curve.png)

Per blood group (LightGBM, test):

| Group | Rows | Positives | Precision | Recall | PR-AUC |
|---|---|---|---|---|---|
| O+ | 2,274 | 60 | 0.108 | 0.833 | 0.478 |
| O- | 1,929 | 286 | 0.234 | 0.969 | 0.451 |
| A+ | 2,300 | 60 | 0.092 | 0.917 | 0.237 |
| A- | 2,074 | 141 | 0.132 | 0.965 | 0.341 |
| B+ | 2,293 | 68 | 0.116 | 0.853 | 0.369 |
| B- | 2,014 | 167 | 0.167 | 0.946 | 0.301 |
| AB+ | 2,207 | 151 | 0.128 | 0.927 | 0.251 |
| AB- | 2,025 | 100 | 0.123 | 0.950 | 0.319 |

### Donor ranking (precision@10 on 858 test-period recall requests)

| Policy | Expected precision@10 | Realized precision@10 | Mean distance (km) | Distinct donors shortlisted | Max shortlists for one donor | Top-1% donors' share |
|---|---|---|---|---|---|---|
| **bloodlink ranking (with fairness rules)**, the default | **0.576** | **0.571** | 3.02 | 2,412 | 78 | 14.7% |
| bloodlink ranking (no fairness rules) | 0.685 | 0.690 | 2.56 | 1,040 | 115 | 30.5% |
| Response model only | 0.710 | 0.721 | 4.26 | 730 | 245 | 43.1% |
| Baseline: nearest donors first | 0.350 | 0.353 | 1.09 | 872 | 94 | 27.9% |
| Random eligible donors | 0.169 | 0.169 | 8.83 | 3,017 | 16 | 6.8% |

- **Response model** on 23,918 test-period contacts: AUC 0.810, Brier 0.0931, mean predicted
  0.131 vs observed 0.131.
- **How it's scored:** each candidate's true response probability comes from the generator's
  hidden ground truth. All policies share the same seeded Bernoulli draws, so the "realized"
  column compares like with like.
- **Result:** the default ranking gets ~1.6× more responders per 10 calls than calling the
  nearest donors. It deliberately gives up some precision so that reliable donors aren't
  called constantly (see [Design decisions](#design-decisions)).

### Live replay (the test period streamed through the API)

| Check | Result |
|---|---|
| Days replayed / events posted | 121 days / 26,120 events (~100 s) |
| API inventory vs. warehouse | 19,360 / 19,360 bank-group-days identical |
| Live precision / recall / PR-AUC (from the prediction log) | 0.147 / 0.938 / 0.360 |
| Live recall, last 28 days | 0.933 |
| Feature drift (PSI) | only calendar features significant (`month` 5.80, `days_to_festival` 0.85); `stock_ratio` 0.155 and `stock_gap` 0.131 moderate |

Live metrics match the offline test, which is evidence that serving and training compute the
same features.

## Architecture

```mermaid
flowchart LR
    subgraph Offline
        G["generate.py<br/>seeded simulator"] -->|observable tables| W[("DuckDB warehouse<br/>data/bloodlink.duckdb")]
        G -->|hidden truth| GT[("data/ground_truth/*.parquet")]
        W --> F["features.py<br/>causal features + 72h labels"]
        F --> TF["train_forecast.py<br/>LightGBM + recall-tuned threshold"]
        W --> TR["donors.py<br/>response model"]
        TF --> M[("models/*.joblib")]
        TR --> M
        M --> E["evaluate.py<br/>test period only"]
        GT --> E
        E --> R[("reports/")]
    end
    subgraph Online
        S["scripts/simulate.py<br/>replays test period"] -->|POST /events| A["FastAPI api.py<br/>LiveStore: FIFO inventory,<br/>day close, scoring"]
        A -->|GET /risk, /donors| D["Streamlit dashboard"]
        A --> L[("logs/predictions.jsonl<br/>data/live.duckdb")]
        L --> MON["monitor.py<br/>PSI + live performance"]
    end
    M --> A
    W -->|end-of-validation snapshot| A
    R --> D
```

## Run it

### One command

```bash
make all          # venv + deps, generate data, train both models, evaluate on test, run pytest
```

Or with Docker:

```bash
docker compose up --build                        # API on :8000, dashboard on :8501
docker compose --profile sim run --rm simulator  # stream the test period into the running API
```

The Docker image generates the synthetic data and trains the models at build time. This is
deterministic, so every build produces the same models.

### Step by step

| Command | What it does |
|---|---|
| `make setup` | create `.venv`, install pinned `requirements.txt` (Python 3.13) |
| `make generate` | build `data/bloodlink.duckdb` + `data/ground_truth/` (~30 s) |
| `make train` | train the forecaster and the response model, tune the threshold on validation |
| `make evaluate` | score the test period, write `reports/metrics.json`, `evaluation.md`, PR curve |
| `make serve` | start the API on :8000 |
| `make simulate` | replay the test period to the API (`API_URL=...` to point elsewhere) |
| `make monitor` | drift + live performance report from the prediction log |
| `make dashboard` | Streamlit on :8501 (`API_URL` env var, default `http://localhost:8000`) |
| `make test` | pytest (39 tests) |

### API

```bash
curl localhost:8000/health
curl "localhost:8000/risk?blood_group=O-"
curl "localhost:8000/donors/B03/A%2B?hour=18&k=10"   # '+' must be URL-encoded; 'Apos' / 'Aneg' also work
curl -X POST localhost:8000/events -H 'content-type: application/json' -d '{
  "event_type": "usage", "bank_id": "B03", "blood_group": "O-", "units": 2,
  "timestamp": "2025-09-01T14:30:00"}'
```

| Endpoint | Purpose |
|---|---|
| `POST /events` | one event or `{"events": [...]}`. Types: `donation` (optional `donor_id`, `source`) or `usage`. Validated with Pydantic: known bank, valid blood group, 1–500 units, no events for days already closed (409). |
| `GET /risk` | latest 72h risk for every bank and group (filters: `bank_id`, `blood_group`). Levels: `shortage` (already below safe), `high` (p ≥ 0.25), `watch` (p ≥ tuned threshold), `ok`. |
| `GET /donors/{bank}/{group}` | top-k donors to contact, with P(respond), score, distance, days since last donation and the model's best hour to call. Urgency follows the current risk level. `preview=true` doesn't count as a contact. |
| `GET /health` | status, last closed day, counters |

The simulated day comes from event timestamps, never from the server clock. When the first
event for a new day arrives, the previous day is closed: units age and expire, the day's row is
recorded, every bank-group is re-scored, and the predictions are logged to DuckDB and
`logs/predictions.jsonl`. Every donor shortlist is logged too.

## Screenshots

Taken from the dashboard after the full test-period replay. Map tiles were not available in the
offline screenshot environment, so the map shows bank markers only.

| City risk map + banks needing action | Risk by bank and blood group |
|---|---|
| ![map](docs/screenshots/dashboard_map.png) | ![table](docs/screenshots/dashboard_risk_table.png) |
| **Donor shortlist** | **Model metrics** |
| ![donors](docs/screenshots/dashboard_donors.png) | ![metrics](docs/screenshots/dashboard_metrics.png) |

## The synthetic world

The simulated calendar runs 2024-01-01 → 2025-12-30 (730 days).

- **Banks and stock:**
  - 20 banks across one city, with sizes from a log-normal distribution.
  - 8 blood groups with South-Asian population frequencies (O+ 36%, B+ 30%, A+ 22%,
    AB+ 7%, Rh-negative groups 5% combined).
- **Inventory:**
  - Tracked by unit age.
  - Units are issued oldest-first and expire on day 42.
  - Each day: units age and expire → donations arrive → demand is served → whatever can't be
    served is recorded as unmet.
- **Demand:**
  - Weekdays are busier (elective surgery).
  - The monsoon adds ~30% (dengue, malaria, road accidents).
  - Random accident or outbreak spikes hit banks within 5 km at 1.8–3× demand, mostly for O
    groups, and come twice as often in the monsoon.
  - Slow drift in hospital census.
  - O-neg demand is 1.8× its population share (trauma use).
- **Supply:**
  - Weekend camps.
  - Festivals (−45%) and exam seasons (−30%, no college camps).
  - Banks run drives when stock is low, with a two-day lag.
  - Rare groups have structurally thinner walk-in supply.
- **Recall requests:** when stock drops below half of target, the legacy policy calls 15–25
  random compatible donors within 15 km. Responders donate the next day.
- **Donors:** 5,000, each with:
  - location, age and donation history
  - a hidden reliability
  - a hidden response probability: `logistic(−0.2 + 1.1·reliability − 0.17·km + hour effect + 0.25·log(1+donations) − 0.8·[contacted <14 days ago])`

Resulting shortage rates (share of days below the safe level):

| Group | O+ | A+ | B+ | AB+ | O- | A- | B- | AB- |
|---|---|---|---|---|---|---|---|---|
| Days below safe level | 3.0% | 2.7% | 2.2% | 5.5% | 14.4% | 12.7% | 9.2% | 15.3% |

March, with festivals overlapping exams, is the worst month (14.7% of bank-group-days below
safe), and demand peaks in July–September. Observable tables go to DuckDB. Hidden quantities
go to `data/ground_truth/` and are read only by evaluation code.

## Design decisions

- **Recall over precision, on purpose.**
  - A missed shortage means a patient's family scrambling for donors, or a delayed
    transfusion. A false alarm costs a few phone calls or an early transfer request.
  - So the threshold is the highest one that still gives ≥ 90% recall on validation. That is a
    probability of only 0.033, because shortages are rare: about 6% of rows.
  - On test this gives 93.8% recall and catches 85% of onsets at least 48 hours ahead.
  - **The price:** precision is 0.147, so roughly 6 of every 7 alerts don't become a shortage.
    During the replay an average of 70.6 of 160 bank-group pairs were on alert per day (this
    includes pairs already short).
  - To keep this usable, alerts are tiered (`watch` / `high` / `shortage`), so coordinators
    can treat `watch` as "check stock and line up donors" and `high` as "start recalls now".
  - The threshold is a single number in the model artifact. Re-tune it with the people who
    receive the alerts.
- **Exclude rows already in shortage.** If a bank is already below its safe level, "will it be
  below in 72h?" is nearly always yes. Scoring those rows inflates every metric while saying
  nothing about early warning. They are reported as `shortage`, not forecast.
- **Time-based split with a purge gap.** Train, validation and test are consecutive date
  ranges. The last 3 days before each boundary are dropped, so no label window reaches into
  the next split. Rolling features may look back across a boundary (that's the past), never
  forward. `tests/test_split.py` checks both, plus feature causality (truncating the future
  doesn't change any feature).
- **One feature function, offline and online.** The API keeps a 45-day rolling history and
  calls the same `build_features`. It also starts from the exact unit-age inventory snapshot at
  the end of validation. The live replay reproduces the warehouse inventory exactly (19,360 /
  19,360) and the offline test metrics.
- **Neighbouring-bank stock as a signal.** Each bank's 3 nearest banks (days of stock: mean
  and min; count below safe) plus citywide days of stock for the group. Spikes hit
  geographically, and banks borrow from each other.
- **Ranking is more than "most likely to respond".**
  - score = P(respond) × exp(−km / s), where s is 8 / 15 / 25 km for critical / high /
    standard urgency, so urgent requests favour donors who can arrive fast.
  - × 0.6 for O-neg donors on non-O-neg requests, keeping the universal donors for O-neg
    patients.
  - × 0.5 for donors contacted or shortlisted in the last 7 days.
  - **What the fatigue rule costs:** without it, 1% of donors would fill 43% of all shortlist
    slots and one donor would be shortlisted 245 times in four months. With it, 2,412 donors
    share the load at precision@10 0.576 instead of 0.685.
- **Real compatibility table and the 90-day rule** (`compat.py`), both tested exhaustively
  against ABO/RhD logic.
- **Monotone response model.** Predicted response can only fall as distance grows, which keeps
  the model's behaviour sensible outside the training range.

## Limitations

- **Synthetic data:** the simulator embodies our assumptions. Real data will have
  different seasonality, reporting delays, inter-bank transfers, component separation
  (platelets, plasma) and messy records. Treat the metrics as evidence that the method
  works, not as a forecast of real-world accuracy.
- **Many false alarms at 90% recall** (see above). Precision is lowest for common groups,
  where shortages are rare.
- **Sudden spikes** (a bus crash today) are not predictable 72 hours ahead.
- **Learned from the legacy policy:** the response model is trained on contacts chosen by the
  legacy random policy. Once bloodlink chooses who gets called, retraining on its own logs
  creates selection bias and would need exploration or propensity weighting.
- **Pending recall responses aren't a forecast input:** units promised by donors who agreed to
  come don't yet lower the forecast risk.
- **Simplified eligibility:** a single 90-day interval for everyone. Real rules also depend on
  sex, haemoglobin, deferrals and component type.
- **Single process:** the live store is in-memory and single-process (DuckDB writer + lock).
  It is fine for a city-scale demo, but it isn't horizontally scalable and restarts from the
  validation snapshot.
- **Screenshot environment:** the dashboard map uses public map tiles, which weren't
  reachable when the screenshots were taken.

## Next steps

- Use outstanding recall responses and inter-bank transfers as forecast inputs. Recommend
  transfers between banks, not just donor calls.
- Model the shortage *size* (units short) and time-to-shortage, not just a 72h yes/no.
- Calibrate the probabilities (isotonic regression on validation) and set thresholds for each
  blood group with stakeholders.
- Add a bandit or exploration policy to donor contacting so the response model can learn from
  its own choices without bias.
- Add sex-specific donation intervals and deferral reasons. Audit the shortlists by
  neighbourhood and age band.
- Persist live state (Postgres or DuckDB with checkpoints), add auth and rate limits, and
  replace the JSONL log with a proper event bus.
- Retrain automatically when PSI on operational features crosses 0.25 or rolling recall drops
  below 0.85.

## Project layout

```
src/generate.py              entry point for the generator
src/bloodlink/
  config.py                  seed, calendar, split dates, paths (no system clock)
  seasons.py                 festival / exam / monsoon windows
  inventory.py               FIFO unit-age inventory (shared by generator and API)
  generate.py                synthetic world + ground truth
  compat.py                  ABO/RhD compatibility, 90-day eligibility
  features.py                causal features, labels, purged time split
  train_forecast.py          LightGBM forecaster + recall-tuned threshold
  donors.py                  donor state, response model, ranking, precision@k evaluation
  evaluate.py                held-out test evaluation and reports
  live.py, api.py            live state engine and FastAPI service
  drift.py, monitor.py       PSI and live performance monitoring
scripts/simulate.py          replay the test period as an event stream
scripts/screenshots.js       dashboard screenshots (Playwright, dev only)
dashboard/app.py             Streamlit dashboard
tests/                       pytest suite
docs/MODEL_CARD.md           model card
```

See [`docs/MODEL_CARD.md`](docs/MODEL_CARD.md) for the model card.

## License

MIT, see [LICENSE](LICENSE).
