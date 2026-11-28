# Evaluation (held-out test period, synthetic data)

Test period: 2025-09-01 to 2025-12-27

## Shortage forecast (72h)

| System | Precision | Recall | PR-AUC | Alerts | Onsets caught ≥48h early | Caught at any lead |
|---|---|---|---|---|---|---|
| LightGBM (threshold tuned for 90% val recall) | 0.147 | 0.938 | 0.360 | 6,586 | 334/393 (85.0%) | 390/393 (99.2%) |
| Baseline: days of stock < 3 | 0.196 | 0.356 | 0.178 | 1,876 | 136/393 (34.6%) | 198/393 (50.4%) |
| Baseline: days of stock, threshold tuned for 90% val recall | 0.072 | 0.887 | 0.178 | 12,694 | 320/393 (81.4%) | 364/393 (92.6%) |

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

## Donor ranking

Test-period recall requests: 858

| Policy | Expected precision@10 | Realized precision@10 | Mean distance (km) | Distinct donors shortlisted | Max shortlists for one donor | Top-1% donors' share |
|---|---|---|---|---|---|---|
| bloodlink ranking (with fairness rules) | 0.576 | 0.571 | 3.02 | 2,412 | 78 | 14.7% |
| bloodlink ranking (no fairness rules) | 0.685 | 0.690 | 2.56 | 1,040 | 115 | 30.5% |
| Response model only | 0.710 | 0.721 | 4.26 | 730 | 245 | 43.1% |
| Baseline: nearest donors first | 0.350 | 0.353 | 1.09 | 872 | 94 | 27.9% |
| Random eligible donors | 0.169 | 0.169 | 8.83 | 3,017 | 16 | 6.8% |

Response model on 23,918 test-period contacts: AUC 0.810, Brier 0.0931, observed rate 0.131, mean predicted 0.131.
