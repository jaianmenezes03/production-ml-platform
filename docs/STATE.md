# Project state

Updated 2026-12-29. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base. Contracts, gates, hooks, CI and PR rules. Leakage checks in `tests/unit/leakage.py`, and `tools/check_test_strength.py`
- Phase 1. Data, features, evaluation, training and the study of the simulator, in `docs/model-card.md`
- Phase 2. Versions, promotion gates and the champion with its trace, on the real store and in `docs/model-card.md`
- Phase 3. The local stack, card history, online store, replay, updates and parity. Feast and Redpanda were accepted
- F1 to F3.3 of the console, in `docs/plans/console.md`. Recorded results from exported files, playground on the API
- Phase 5, tasks 1 to 5, 7 and 8 (#95). `poe release` goes back by itself, and `poe gitops` is the optional profile with Argo CD
- Phase 6, tasks 1 to 4. `poe monitoring`, `docs/events.md` and `docs/monitoring-stores.md`. ADR-018 is under review
- Phase 7, tasks 1, 5 and 6, part of 2 (#101) and half of 8. ADR-016, with provisional premises, and four runbooks with exercises
- Phase 8, tasks 1 to 5. `docs/journey.md` goes from a new clone to a prediction, and `training.compare` judges a training

## In progress

- Phase 6, task 5. The database benchmark has no official times yet. Group B and the six tasks of F4 of the console wait for them
- F3.4 of the console, a release of the champion with `poe release`. The page has only the tests of CI, and says so
- Phase 8, task 6. The README is done and tested. It needs a reader new to the project. Task 7 is done, `journey.yml`
- Open pull requests: #103 and #108 (console), #104 and #105 (Phase 5), #106 (Phase 7, part of task 7), #107 (Phase 6) and #51, old

## Next step

- The official runs of tasks 6 and 9 of Phase 4, which its task 10 needs, and of task 5 of Phase 6, on a machine with nothing else
- Phase 5, task 6, waits for task 9 of Phase 4. Task 9, the canary, can start. GitHub as an origin stays for task 11
- Phase 7 waits. Task 3 needs task 9 of Phase 4, and the rest of 2, 7 and 8 needs Phase 6
- Phase 8, task 8, on another machine. None has compared a training or the benchmark yet
- Phase 6, task 7, started before the rest of group B. The labels and their states are done. The proof on the new period waits for task 21

## Blocked

- Nothing

## Decisions to remember

- MLflow records every official run, from validation report to model. Local first, cloud is optional (ADR-008)
- Sparkov replaced ULB as the main dataset (ADR-009). Say "full Sparkov dataset" and never "real data", it is simulated
- Training and online inference are separate workloads (ADR-003)
- 91 cards contain only fraud and can leak the label, so card ids are shuffled and never used as a feature
- Features need the three splits joined before building. Without train, 86,440 validation rows change
- The simulator makes the 30 day count almost identify those cards, and fraud 18 times more common from 22:00 to 03:59
- XGBoost costs less than the logistic regression on validation, 15,059 against 86,463 in simulated cost, also without
  each artifact. Never present either as a result on real fraud. The study does not say which part is artificial
- Official runs refuse untracked files. A clean clone works, with `--raw` and `--splits` for the data
- On Windows two MLflow servers can share one port and hang the training, and more than one worker loses requests
- The test split was used on 2026-12-27. PR-AUC 0.959 and simulated cost 12,628. Never choose anything with it
- Promotion rules are in ADR-012. The limits of 5% and 10% are provisional, to be reviewed in Phase 6
- MLflow shows its address in errors, so reach it through `registry/server.py`, which takes the password out
- The champion is `fcebf683`, version 1 of `fraud-model`. Version 2 is the logistic regression, blocked
- After an official run, a promotion or a new `benchmarks/model.json`, export the file of the console again (ADR-013)
- Feast (ADR-010) stays, with a rare lost write as an accepted risk. Review it when Phase 4 sets the time budget of a
  prediction. Only the owner decides to change it to Redis. It needs pandas below 3, so it runs in its own environment
- The main dependencies in `pyproject.toml` go into the image. The others belong to the group `batch`
- Kaggle serves the file without login through an endpoint that could change
