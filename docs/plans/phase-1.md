# Phase 1: data and training

Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [x] **1. Download.** `ingestion/download.py`, `data/README.md`. Fetch the files and verify SHA-256.
  Check: tampered content is rejected and a second run does not download again.
  Evidence: `tests/unit/test_download.py`, plus a real download, a repeated run and the recovery of a
  corrupted copy on 2026-12-26.
- [ ] **2. Validation.** `features/schema.py`, `ingestion/validation.py`. Types, ranges, missing values.
  Check: the real files pass with 1,852,394 rows and one broken fixture per rule fails.
- [ ] **3. Split.** `ingestion/split.py`. Sort by time, split 70/15/15 to Parquet, drop personal data.
  Check: no timestamp in two splits, frauds are 7,506, 1,221 and 924.
- [ ] **4. Features.** `features/behaviour.py`, `features/geography.py`, `features/calendar.py`. Card
  counts and amounts over past windows, time since last transaction, distance to merchant, hour.
  Check: removing future events, or events with the same timestamp, does not change any value.
- [ ] **5. Evaluation.** `evaluation/metrics.py`, `evaluation/cost.py`, `evaluation/thresholds.py`.
  PR-AUC, calibration, intervals resampled by card, and a cost-based threshold chosen on validation.
  Record the cost assumptions in ADR-004. Check: hand-computed cases.
- [ ] **6. Training.** `training/pipeline.py`, `configs/training.yaml`. Logistic regression baseline
  and XGBoost challenger, tracked in MLflow with data hash and code revision.
  Check: two runs with the same seed give the same metrics.
- [ ] **7. Simulator artifacts.** Measure results without the 91 cards that contain only fraud, and
  without hour and amount. Check: the model card reports how much each one explains.
- [ ] **8. Report.** `docs/model-card.md`, `README.md`. Results, limitations and cost assumptions.
  Check: every number matches a tracked run, reproduced from a clean copy.

Tasks 1 to 4 run in order. Task 5 is independent. Task 6 needs all of them.
