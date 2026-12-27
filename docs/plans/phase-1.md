# Phase 1: data and training

Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [x] **1. Download.** `ingestion/download.py`, `data/README.md`. Fetch the files and verify SHA-256.
  Check: tampered content is rejected and a second run does not download again.
  Evidence: `tests/unit/test_download.py`, plus a real download, a repeated run and the recovery of a
  corrupted copy on 2026-12-26.
- [x] **2. Validation.** `features/schema.py`, `ingestion/validation.py`. Types, ranges, missing values.
  Check: the full Sparkov files pass with 1,852,394 rows and one broken fixture per rule fails.
  Evidence: `tests/unit/test_validation.py`. The full Sparkov files gave 1,852,394 rows, 9,651 frauds, 999 cards
  and 693 merchants on 2026-12-26.
- [x] **3. Split.** `ingestion/split.py`. Sort by time, split 70/15/15 to Parquet, drop personal data.
  Check: no timestamp in two splits, frauds are 7,506, 1,221 and 924.
  Evidence: `tests/unit/test_split.py`. The full Sparkov dataset gave 1,296,675, 277,859 and 277,860 rows with those
  frauds, and two runs wrote identical files on 2026-12-26. Card ids are shuffled, because numbers in order
  of appearance revealed the cards that contain only fraud.
- [x] **4. Features.** `features/behaviour.py`, `features/geography.py`, `features/calendar.py`. Card
  counts and amounts over past windows, time since last transaction, distance to merchant, hour.
  Check: removing future events, or events with the same timestamp, does not change any value.
  Every builder passes `check_no_leakage`, and `check_history` for each window, both in `tests/unit/leakage.py`.
  They were written before the features. A builder takes the columns of `ingestion/split.py` and returns one
  row per input row, with the same index. A window covers `[t - W, t)`. Without history, counts and sums are 0
  and averages are missing. `card_id` and `is_fraud` are never features.
  Evidence: `tests/unit/test_behaviour.py`, `test_geography.py` and `test_calendar.py`. On the full Sparkov dataset
  all 1,852,394 rows were kept, and separate calculations matched on 35 cards and on 20,000 rows per
  split on 2026-12-27. Not used by a model yet.
- [x] **5. Evaluation.** `evaluation/metrics.py`, `evaluation/cost.py`, `evaluation/thresholds.py`.
  PR-AUC, calibration, intervals resampled by card, and a cost-based threshold chosen on validation.
  Record the cost assumptions in ADR-004. Check: hand-computed cases.
  Evidence: `tests/unit/test_metrics.py`, `test_cost.py` and `test_thresholds.py`, with hand-computed cases
  and a brute-force comparison of the threshold search. Not run on a real model yet.
- [x] **5b. Experiment tracking.** `training/tracking.py`. One MLflow run per training, with data hash,
  commit, validation report, split sizes, feature list, parameters, metrics, plots and model.
  Check: a run on a temporary store holds every item, a dirty tree is refused for official runs, and
  no transaction rows or personal data are logged.
  Evidence: `tests/unit/test_tracking.py`, plus a run with synthetic data on a local server, read back with
  equal predictions on 2026-12-26. Not used by a real training yet.
- [x] **6. Training.** `training/pipeline.py`, `configs/training.yaml`. Logistic regression baseline
  and XGBoost challenger, both tracked in MLflow through `training/tracking.py`.
  Join the splits before building the features, or validation and test lose their history.
  Calibrate on the last 15% of the training period, choose the policy on validation, and keep the test
  file closed until task 8. Check: two runs with the same seed give the same metrics.
  Evidence: three development runs on the full Sparkov dataset on 2026-12-27, with the same 143 metrics for each model.
  Validation PR-AUC was 0.667 (0.619 to 0.711) for the logistic regression and 0.959 (0.945 to 0.969) for
  XGBoost, on simulated data. The official runs from `24a424e` gave the same metrics, `8fd02b8a` for the
  logistic regression and `f570aa33` for XGBoost.
- [x] **6b. Cost sensitivity.** `evaluation/sensitivity.py`. The 11 scenarios of ADR-004, logged with each
  run. Check: hand-computed cases, and thresholds that stay frozen on other data.
  Evidence: `tests/unit/test_sensitivity.py`, and the 11 scenarios logged by both runs of task 6.
- [x] **7. Simulator artifacts.** `training/artifacts.py`, `docs/model-card.md`. Measure results without the 91 cards that contain only fraud, and
  without hour and amount. Include the 30 day count, which almost identifies those cards.
  Check: the model card reports how much each one explains.
  Evidence: `tests/unit/test_artifacts.py`, and 16 official runs on the full Sparkov dataset from `638ee4f`
  on 2026-12-27, two models in eight variants, listed in the model card. The complete variant repeats the
  official results of task 6. Without hour and amount, the validation PR-AUC of XGBoost falls from 0.959 to
  0.603. The test split stayed closed, so 86 of the 91 cards were visible.
- [x] **8. Report.** `docs/model-card.md`, `README.md`. Results, limitations and cost assumptions.
  Run the final evaluation on test once, with `--final-test`.
  Check: every number matches a tracked run, reproduced from a clean copy.
  Evidence: official runs `fcebf683` and `6b341c61` on 2026-12-27, from a new clone of `c4bc769`. The split
  made there has the same checksums, and the 143 validation metrics of each model match task 6. Test
  PR-AUC was 0.959 (0.942 to 0.972), with a simulated cost of 12,628. The final numbers in the model card were
  compared with MLflow.

## Order

1. Tasks 2, 5 and 5b, side by side. They share no files.
2. Task 3, together with the leakage tests of task 4, written before the features exist.
3. Task 4, split into behaviour on one side and geography and calendar on the other.
4. Tasks 6, 7 and 8, one after the other.

Validation and split return reports and do not know about MLflow. The training pipeline logs them.
Official runs start from a clean `main`. Tests use a temporary store.
