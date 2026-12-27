# Project state

Updated 2026-12-27. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base with architecture contracts, local gates and git hooks
- Bootstrap command, documentation checks, test integrity check, CI and pull request rules
- Phase 1, tasks 1 to 5b. Download, validation, split, features, evaluation and experiment tracking
- Leakage checks that every feature must pass, in `tests/unit/leakage.py`
- Input rules for every public evaluation function, and `tools/check_test_strength.py` to test the tests

## In progress

- Nothing

## Next step

- Task 6 in `docs/plans/phase-1.md`, the first real training. Then task 7, the simulator artifacts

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
- The cost values in ADR-004 are assumptions, still to be confirmed
- `ci.yml` ignores CVE-2026-137940 in Pillow until a fixed version exists
- Feast (ADR-010) and Redpanda (ADR-011) are proposed, to be confirmed in Phase 3
- Kaggle serves the file without login through an endpoint that could change
