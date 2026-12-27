# Phase 2: model lifecycle

Goal: a bad candidate cannot be promoted, and the model in use can be traced to its code and data.
The rules are in [ADR-012](../adr/012-model-promotion.md).
Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [x] **1. Model versions.** `registry/server.py`, `registry/versions.py`, `training/tracking.py`,
  `pyproject.toml`. Register the model of an official run with its digest, run, commit, data checksums,
  thresholds and cost premises. The server checks move out of `training`, and a contract keeps `registry` apart.
  Check: a development run, an unfinished run and a changed file are refused, and registering twice gives one version.
  Evidence: `tests/unit/test_versions.py`. On 2026-12-27, on a copy of the MLflow store, the official runs `fcebf683` and
  `6b341c61` were registered, and a development run and an edited threshold were refused. The real store has no version yet.
- [x] **2. Cost comparison.** `evaluation/comparison.py`. Interval of the cost difference between two models on
  the same rows, resampled by card.
  Check: hand-computed cases, equal models give zero, and the numbers of ADR-012 come out again.
  Evidence: `tests/unit/test_comparison.py`, and the three comparisons of ADR-012 repeated on the validation split on
  2026-12-27, with the same differences and intervals.
- [x] **3. Gates.** `evaluation/gates.py`, `evaluation/comparison.py`, `configs/promotion.yaml`. Turn measurements into one result per gate,
  with the value, the limit and the reason.
  Check: for each gate one candidate passes and one is blocked, and a missing or NaN value blocks.
  Evidence: `tests/unit/test_gates.py`. On 2026-12-27, with the official models scored again on validation, `fcebf683`
  passed as the first champion. Against it, the logistic regression and the two XGBoost variants of ADR-012 were blocked.
- [x] **4. Promotion.** `registry/promotion.py`, `training/promotion.py`, `registry/versions.py`, `registry/server.py`,
  `training/dataset.py`. Score again, run the gates, record the
  attempt in `fraud-promotion` and only then move `champion`.
  Check: on a temporary store a bad candidate leaves the alias where it was, and so does a failure at each step.
  Evidence: `tests/unit/test_promotion.py`. On 2026-12-27, on a copy of the MLflow store behind a server, `fcebf683` became
  the champion. The logistic regression, two XGBoost variants and a development run were blocked and recorded, and the
  alias stayed. The real store has no champion yet.
- [x] **5. Trace.** `registry/champion.py`, `registry/promotion.py`, `registry/server.py`,
  `training/promotion.py`. Load the champion with its thresholds, and print its version, digest,
  run, commit and data.
  The promotion uses it too, so it never compares with a version that nobody approved.
  Check: an alias moved by hand to a version without an approved record is refused.
  Evidence: `tests/unit/test_champion.py`. On 2026-12-27, on a copy of the MLflow store behind a server, `fcebf683` was
  promoted and its trace printed. With the alias moved by hand to `6b341c61`, the command and a new promotion were
  refused, also with the tag of a blocked attempt. The real store has no champion yet.
- [x] **6. Demonstration.** `docs/model-card.md`, `README.md`, `CONTRIBUTING.md`. Promote `fcebf683`, then try the
  logistic regression `6b341c61`.
  Check: the second one is blocked, the champion does not change, and its commit and data match the run.
  Evidence: on 2026-12-27, on the real MLflow store and from commit `17a4e0b`, `fcebf683` became version 1 and the
  champion in attempt `26c4678e`. `6b341c61` was blocked by three gates in attempt `e3c297fe`, and the champion stayed.
  The commit and checksums of the champion match its run and its identity file. See `docs/model-card.md`.

## Order

1. Tasks 1 and 2, side by side. They share no files.
2. Tasks 3, 4, 5 and 6, one after the other.

CI already runs `poe check` on Linux and Windows. The tests of tasks 3 and 4 run there too, so a change that lets a
bad candidate through fails the pull request.

## Not in this phase

Rollback belongs to Phase 5, retraining to Phase 6 and the inference API to Phase 4.
