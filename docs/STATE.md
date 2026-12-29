# Project state

Updated 2026-12-29. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base. Architecture contracts, local gates, hooks, bootstrap, docs and test integrity checks, CI, PR rules
- Phase 1. Data, features, evaluation, training and the study of the simulator, in `docs/model-card.md`
- Phase 2. Versions, promotion gates and the champion with its trace, on the real store and in `docs/model-card.md`
- Phase 3. The local stack, card history, online store, replay, updates and parity. Feast and Redpanda were accepted
- F1 to F3.2 of the console, in `docs/plans/console.md`. Recorded results from exported files, playground on the API
- Phase 5, tasks 1 to 5. `poe release` goes back by itself, and leaves a record with the version that the pods serve
- Leakage checks in `tests/unit/leakage.py`, input rules for evaluation, and `tools/check_test_strength.py`
- Phase 7, task 1. How to count the cost of a prediction, with provisional premises without a source (ADR-016)
- Phase 8, tasks 3 to 5. `streaming/histories.py` loads the training histories in seconds, `docs/inspecting-experiments.md`
  follows numbers to their origin, and `tools/compare_benchmark.py` compares a new benchmark of the model with ours

## In progress

- Phase 6, task 1. ADR-017 to ADR-019 wait for the owner. Then tasks 2 and 3, side by side, which need `gate-change`
- Phase 8, task 6. The README is done and tested. It needs a reader new to the project and a link to the journey of task 1
- Open pull requests: #78 (Phase 5, task 5), #79 (Phase 7, task 5) and #51, old and with conflicts

## Next step

- The official runs of tasks 6 and 9 of `docs/plans/phase-4.md`, on a machine with nothing else. Then task 10, which needs them
- Phase 5, task 7, needs `gate-change`. Task 6 waits for task 9 of Phase 4. F3.3 of the console can start
- Phases 7 and 8 are approved. Task 3 of Phase 7 waits for task 9 of Phase 4, and task 2 for Phase 6
- Phase 8, task 1, the journey in a new clone. No other machine has compared the benchmark of the model yet

## Blocked

- Nothing

## Decisions to remember

- MLflow records every official run, from validation report to model. Local first, cloud is optional (ADR-008)
- Sparkov replaced ULB as the main dataset (ADR-009). Say "full Sparkov dataset" and never "real data", it is simulated
- Training and online inference are separate workloads (ADR-003)
- Split is chronological 70/15/15. Fraud rate falls in each split, so prevalence shift is expected
- 91 cards contain only fraud and can leak the label, so card ids are shuffled and never used as a feature
- Features need the three splits joined before building. Without train, 86,440 validation rows change
- The simulator makes the 30 day count almost identify those cards, and fraud 18 times more common from 22:00 to 03:59
- The cost values in ADR-004 are approved as simulated premises, not real market costs
- XGBoost costs less than the logistic regression on validation, 15,059 against 86,463 in simulated cost, also without
  each artifact. Never present either as a result on real fraud. The study does not say which part is artificial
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
