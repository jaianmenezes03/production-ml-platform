# Project state

Updated 2026-12-28. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base. Architecture contracts, local gates, hooks, bootstrap, docs and test integrity checks, CI, PR rules
- Phase 1. Data, features, evaluation, training and the study of the simulator, in `docs/model-card.md`
- Phase 2. Versions, promotion gates and the champion with its trace, on the real store and in `docs/model-card.md`
- Phase 3. The local stack, card history, online store, replay, updates and parity. Feast and Redpanda were accepted
- F1 to F2.2 of the console, in `docs/plans/console.md`. Recorded results from exported files, playground on the API
- Phase 5, tasks 1 to 3. Expected answers, ADR-015, the release check and `poe release`. Task 4 is next there
- Leakage checks in `tests/unit/leakage.py`, input rules for evaluation, and `tools/check_test_strength.py`
- Phase 7, task 1. How to count the cost of a prediction, with provisional premises without a source (ADR-016)

## In progress

- Phase 4, task 6. The tool is on `main` and the official run is missing
- Open pull requests: #74 fixes the console in the cluster, #66 is task 4 of Phase 5, #72 closes F3.2 of the console, #69
  makes its bundle smaller, #64 is the plan of Phase 6, and #51 is an old restyle with conflicts
- Phase 8, task 3 is in the branch `feat/load-histories`, without a pull request

## Next step

- The official runs of tasks 6 and 9 of `docs/plans/phase-4.md`, on a machine with nothing else. Then task 10, which needs them
- Phases 7 and 8 are approved. Task 3 of Phase 7 waits for task 9 of Phase 4, and task 2 for Phase 6

## Blocked

- Every merge except #74, until `main` is green. The job `cluster` failed there in `test_console.py`, and #74 has the fix. In #69 and
  #72 other tests of the same job failed too, in `test_rollback.py` and `test_cluster.py`, and #74 does not explain them

## Decisions to remember

- MLflow records every official run, from validation report to model. Local first, cloud is optional (ADR-008)
- Sparkov replaced ULB as the main dataset (ADR-009). Say "full Sparkov dataset" and never "real data", it is simulated
- Training and online inference are separate workloads (ADR-003)
- Split is chronological 70/15/15. Fraud rate falls in each split, so prevalence shift is expected
- 91 cards contain only fraud and can leak the label, so card ids are shuffled and never used as a feature
- Features need the three splits joined before building. Without train, 86,440 validation rows change
- The simulator makes the 30 day count almost identify those cards, and fraud 18 times more common from 22:00 to 03:59
- The cost values in ADR-004 are approved as simulated premises, not real market costs
- XGBoost costs less than the logistic regression on validation, 15,059 against 86,463 in simulated cost.
  It stays ahead without each artifact. Never present either as a result on real fraud
- XGBoost depends most on amount, card history and hour. The study does not say which part is artificial
- Official runs refuse untracked files. A clean clone works, with `--raw` and `--splits` for the data
- On Windows two MLflow servers can share one port and hang the training. Check that none is running first
- The test split was used on 2026-12-27. PR-AUC 0.959 and simulated cost 12,628. Never choose anything with it
- `ci.yml` ignores CVE-2026-137940 in Pillow until a fixed version exists
- Promotion rules are in ADR-012. The limits of 5% and 10% are provisional, to be reviewed in Phase 6
- The promotion gives the gates the checksums of the whole manifest, without opening the test file
- MLflow shows its address in errors, so reach it through `registry/server.py`, which takes the password out
- The champion is `fcebf683`, version 1 of `fraud-model`. Version 2 is the logistic regression, blocked
- After an official run, a promotion or a new `benchmarks/model.json`, export the file of the console again (ADR-013)
- Feast (ADR-010) stays, with a rare lost write as an accepted risk. Review it when Phase 4 sets the time budget of a
  prediction. Only the owner decides to change it to Redis. It needs pandas below 3, so it runs in its own environment
- The open transaction of the updater gives each card a single writer (ADR-010)
- The main dependencies in `pyproject.toml` go into the image. The others belong to the group `batch`
- Tests that stop a service use a private copy of the stack, as `tests/stack/test_store_outage.py` does
- Kaggle serves the file without login through an endpoint that could change
