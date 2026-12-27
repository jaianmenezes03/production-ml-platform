# Project state

Updated 2026-12-27. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base with architecture contracts, local gates and git hooks
- Bootstrap command, documentation checks, test integrity check, CI and pull request rules
- Phase 1, tasks 1 to 5b. Download, validation, split, features, evaluation and experiment tracking
- Leakage checks that every feature must pass, in `tests/unit/leakage.py`
- Input rules for every public evaluation function, and `tools/check_test_strength.py` to test the tests

## In progress

- Task 6, on `feat/training-pipeline`. The code and its tests are committed and not pushed. Two
  development runs on the real data were stopped after the logistic regression, before XGBoost was
  logged, so there is no complete run. Replace the parameter `C`, deprecated in scikit-learn 1.10
- Task 6b, on `feat/cost-sensitivity`, already included in the branch above and not pushed. Its review
  has six findings still to be judged

## Next step

- Judge the findings of 6b and open its pull request. Then run task 6 twice on the real data to compare
  the metrics, review it, open its pull request and make the official run from `main`
- After that, task 7, the simulator artifacts, and task 8, the report

## Blocked

- Nothing

## Decisions to remember

- MLflow records every official run, from validation report to model
- Local first, cloud is optional (ADR-008)
- Sparkov replaced ULB as the main dataset (ADR-009). It is simulated, see `data/README.md`
- Training and online inference are separate workloads (ADR-003)
- Split is chronological 70/15/15. Fraud rate falls in each split, so prevalence shift is expected
- 91 cards contain only fraud. Card history features can leak the label through them, so card ids are
  shuffled and never used as a feature
- Features need the three splits joined before building. Without train, 86,440 validation rows change
- The 30 day count almost identifies the cards with only fraud, and fraud is about 18 times more common
  from 22:00 to 03:59. Both come from the simulator, so task 7 measures results without them
- The cost values in ADR-004 are approved as simulated premises, not real market costs
- The test split stays closed until task 8. Training only opens it with `--final-test`
- `ci.yml` ignores CVE-2026-137940 in Pillow until a fixed version exists
- Feast (ADR-010) and Redpanda (ADR-011) are proposed, to be confirmed in Phase 3
- Kaggle serves the file without login through an endpoint that could change
