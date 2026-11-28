# Monitoring report (live replay, synthetic data)

Predictions with a known 72h outcome: 17,111 (2025-08-31 to 2025-12-26)

| Window | Precision | Recall | PR-AUC | Alerts | Positives |
|---|---|---|---|---|---|
| Whole replay | 0.147 | 0.938 | 0.360 | 6,592 | 1,035 |
| Last 28 days | 0.130 | 0.933 | 0.329 | 1,281 | 178 |

## Weekly

| Week of | Rows | Positives | Alerts | Precision | Recall |
|---|---|---|---|---|---|
| 2025-08-25 | 146 | 10 | 52 | 0.154 | 0.800 |
| 2025-09-01 | 1022 | 60 | 413 | 0.138 | 0.950 |
| 2025-09-08 | 1031 | 80 | 433 | 0.171 | 0.925 |
| 2025-09-15 | 964 | 110 | 400 | 0.242 | 0.882 |
| 2025-09-22 | 951 | 66 | 446 | 0.130 | 0.879 |
| 2025-09-29 | 1024 | 40 | 345 | 0.113 | 0.975 |
| 2025-10-06 | 1035 | 30 | 396 | 0.076 | 1.000 |
| 2025-10-13 | 1028 | 65 | 497 | 0.127 | 0.969 |
| 2025-10-20 | 951 | 98 | 460 | 0.200 | 0.939 |
| 2025-10-27 | 965 | 119 | 542 | 0.210 | 0.958 |
| 2025-11-03 | 908 | 82 | 511 | 0.153 | 0.951 |
| 2025-11-10 | 1014 | 41 | 350 | 0.117 | 1.000 |
| 2025-11-17 | 1056 | 34 | 243 | 0.132 | 0.941 |
| 2025-11-24 | 1061 | 29 | 312 | 0.093 | 1.000 |
| 2025-12-01 | 1070 | 52 | 345 | 0.145 | 0.962 |
| 2025-12-08 | 1049 | 53 | 355 | 0.132 | 0.887 |
| 2025-12-15 | 1072 | 31 | 285 | 0.102 | 0.935 |
| 2025-12-22 | 764 | 35 | 207 | 0.159 | 0.943 |

## Feature drift (PSI, live vs training)

PSI < 0.1 stable, 0.1-0.25 moderate, > 0.25 significant. Calendar features drift by construction when the live window covers only part of the year.

| Feature | Kind | PSI | Status |
|---|---|---|---|
| month | calendar | 5.802 | significant |
| days_to_festival | calendar | 0.851 | significant |
| stock_ratio | operational | 0.155 | moderate |
| stock_gap | operational | 0.131 | moderate |
| city_group_dos | operational | 0.129 | moderate |
| inventory_end | operational | 0.117 | moderate |
| days_of_stock_28 | operational | 0.083 | stable |
| days_of_stock | operational | 0.065 | stable |
| city_demand_ratio_1_28 | operational | 0.064 | stable |
| dos_after_expiry | operational | 0.064 | stable |
| exam_next3 | calendar | 0.050 | stable |
| neighbor_dos_mean | operational | 0.034 | stable |
| days_to_exam | calendar | 0.028 | stable |
| neighbor_dos_min | operational | 0.024 | stable |
| donations_mean_28 | operational | 0.011 | stable |

Operational features with significant drift: none
