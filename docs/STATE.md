# Project state

Updated 2026-12-28. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base. Architecture contracts, local gates, hooks, bootstrap, docs and test integrity checks, CI, PR rules
- Phases 1 and 2, in `docs/model-card.md`. Data, training, study of the simulator, promotion gates and the champion
- Phase 3. The local stack, card history, online store, replay, updates and parity. Feast and Redpanda were accepted
- F1 to F2.2 of the console, in `docs/plans/console.md`. Recorded results from exported files, playground on the API
- Phase 5, tasks 1 to 3. Expected answers, ADR-015, the release check and `poe release`. Task 4 is next there
- Leakage checks in `tests/unit/leakage.py`, input rules for evaluation, and `tools/check_test_strength.py`
- Phase 8, only task 3, approved alone. `streaming/histories.py` loads the training histories in seconds

## In progress

- Phase 4. The tools of tasks 6 and 9 are on `main`, without official times yet, so no limit of ADR-014 is confirmed
- Phase 5, task 4, in #66. It also corrects tests of the rollback that lost the reason of a failure. Task 5 is next
- Console, F3.2. It runs in the cluster since #71. #74 makes its command wait for the page, then #72 closes the task

## Next step

- The official runs of tasks 6 and 9 of `docs/plans/phase-4.md`, on a machine with nothing else. Then task 10

## Blocked

- Every merge but #74 and #66, until the job `cluster` is green on `main` again
- Phase 6, until the owner approves its plan in #64. Phase 7 too, whose first decision is in #73, and the rest of Phase 8

## Decisions to remember

- The pages of the console calculate no result, and the 97.4% comes from the export (ADR-013)
- Sparkov replaced ULB as the main dataset (ADR-009). It is simulated, so never say "real data".
  Kaggle serves the file without login through an endpoint that could change
- Split is chronological 70/15/15. Fraud rate falls in each split, so prevalence shift is expected
- 91 cards contain only fraud. Card history features can leak the label through them, so card ids are
  shuffled and never used as a feature
- Features need the three splits joined before building. Without train, 86,440 validation rows change
- The 30 day count almost identifies the cards with only fraud, and fraud is about 18 times more common
  from 22:00 to 03:59. Both come from the simulator. Without the count alone the result hardly changes
- The cost values in ADR-004 are approved as simulated premises, not real market costs
- XGBoost costs less than the logistic regression on validation, 15,059 against 86,463 in simulated cost.
  It stays ahead without each artifact. Never present either as a result on real fraud
- XGBoost depends most on amount, card history and hour. Amount and history also help against real fraud,
  so the study does not say which part is artificial
- Official runs refuse untracked files. A clean clone works, with `--raw` and `--splits` for the data
- On Windows two MLflow servers can share one port and hang the training. Check that none is running first
- The test split was used on 2026-12-27. PR-AUC 0.959 and simulated cost 12,628. Never choose anything with it
- `ci.yml` ignores CVE-2026-137940 in Pillow until a fixed version exists
- Promotion rules are in ADR-012. The limits of 5% and 10% are provisional, to be reviewed in Phase 6
- Runs that opened the test split also have the checksum of `test.parquet`. The promotion gives the gates the
  checksums of the whole manifest, without opening the test file
- MLflow shows its address in errors, so reach it through `registry/server.py`, which takes the password out
- The champion is `fcebf683`, version 1 of `fraud-model`. Version 2 is the logistic regression, blocked
- After an official run, a promotion or a new `benchmarks/model.json`, export the file of the console again (ADR-013)
- Feast (ADR-010) stays, with a rare lost write as an accepted risk. Review it when Phase 4 sets the time budget of a
  prediction. Only the owner decides to change it to Redis. It needs pandas below 3, so it runs in its own environment
- The open transaction of the updater gives each card a single writer (ADR-010). Its id is new in each process
- The main dependencies in `pyproject.toml` go into the image. The others belong to the group `batch`
- Tests that stop a service use a private copy of the stack, as `tests/stack/test_store_outage.py` does
