# Phase 3: feature store and streaming

Goal: a chronological replay through Redpanda gives each transaction the same feature values online and offline.
Feast ([ADR-010](../adr/010-feast-feature-store.md)) and Redpanda ([ADR-011](../adr/011-redpanda-event-streaming.md))
were proposals that this phase tested, and task 7 accepted both.
Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [x] **1. Local stack.** `compose.yaml`, `feature_store/`, `pyproject.toml`, `.github/workflows/ci.yml`. Redpanda, Redis
  and the Feast server, with pinned images and ports open only to this machine. Feast gets its own locked
  environment. CI starts the stack on Linux, runs the tests marked `stack` and audits the second lock file. A contract
  keeps `streaming` away from `training` and `evaluation`.
  Check: from a clean clone one command brings every service up healthy, a value is written and read through Feast, and
  the CI job fails with a service down.
  Evidence: `tests/stack/test_stack.py`. On 2026-12-27 the commands of the CI job ran on Windows with Docker 29.1.5. All
  tests passed with the three services up, and some failed with Redis, Redpanda or Feast stopped, one at a time.
- [x] **2. Card history.** `features/history.py`. What the store keeps for each card: the transactions of the last 30
  days, the latest one, and always the one before it at another time. Without that one, the second of two tied
  transactions after a gap over 30 days would lose the time since the last. The features come from this history with the
  same code as the batch.
  Check: same values as the batch on hand-made cases with tied times, a gap over 30 days and a new card. A repeated
  transaction changes nothing, one older than the latest is refused, and the leakage checks pass.
  Evidence: `tests/unit/test_history.py`. On 2026-12-27, with the training and validation splits sent in time order,
  41,701 rows were exactly equal to the batch, 27,766 of them from validation. They include the 62 tied rows and the
  first row of the 994 cards. No card in these splits has a gap over 30 days, so only the tests cover it.
- [x] **3. Replay.** `ingestion/splits.py`, `training/dataset.py`, `streaming/events.py`, `streaming/replay.py`,
  `pyproject.toml`. Send the transactions of a split in time order, keyed by card. The reader that checks the files
  moves out of `training`. Events carry only what the features need, never the label.
  Check: the topic has every transaction, in the order of the file for each card, also after a replay is stopped and
  started again. The test split is refused.
  Evidence: `tests/stack/test_replay.py`, `tests/unit/test_events.py` and `tests/unit/test_splits.py`. On 2026-12-27 the
  replay of the validation split was killed 5 times and started again. The topic had the 277,859 transactions once each,
  with every value equal and in the order of the file for the 919 cards. The training split, 1,296,675 rows, went in 43
  seconds with 1.6 GB of memory.
- [x] **4. Online store.** `features/online_store.py`, `feature_store/`. Read and write the history of a card through the
  Feast server, with a time limit on every call, and load the history of the training split.
  Check: two transactions of a card at the same time are both kept. A new card gives an empty history, and a store that
  is down or late gives an error, never an empty history.
  Evidence: `tests/unit/test_online_store.py`, `tests/stack/test_feast_history.py` and `tests/stack/test_store_outage.py`,
  which stops Redis and Feast on a private copy of the stack. On 2026-12-27 the training split, 1,296,675 rows, was
  loaded through Feast. The 85,202 transactions kept for the 983 cards were equal to a separate calculation in pandas,
  and loading again wrote nothing.
- [x] **5. Feature updates.** `streaming/updater.py`, `streaming/topics.py`. For each event read the history, publish the
  features, save the history and only then confirm the event. It reads only committed events, because a replay that was
  killed leaves others in the topic. Feast can lose a write when two write the same card at once
  ([ADR-010](../adr/010-feast-feature-store.md)), so each card has a single writer, also while partitions change hands.
  After an error the updater reads the card again and repeats the same event, never the next one.
  Check: with the process killed after each of these steps and started again, the features and the final history are the
  same as without the failure. A second updater never writes a card that the first one can still write.
  Evidence: `tests/stack/test_feature_updates.py`, `tests/stack/test_store_outage.py` and `tests/unit/test_updater.py`. On
  2026-12-28, with made-up cards on the local stack, a process was killed after each step and the features and histories
  ended equal to the batch, once each. An updater removed from the group in the middle of a save kept the next one
  waiting until that save was over, and one that had not started to write was refused by the broker. One updater does
  about 22 events per second, so task 6 needs one for each of the 4 partitions, near an hour in all, or groups of cards.
- [x] **6. Parity.** `streaming/parity.py`, `streaming/topics.py`, `configs/streaming.yaml`. Load the training
  history, replay the whole validation split and compare every row with the batch. Measure how long a read takes, through
  Feast and straight from Redis.
  Check: the 277,859 rows are there once each. Counts, hour, category and missing values are equal, and the other numbers
  differ by at most 1e-9 of their value. One transaction taken out of a history makes the comparison fail.
  Evidence: `tests/stack/test_stream_parity.py` and `tests/unit/test_parity.py`. On 2026-12-28 the 277,859 rows were
  there once each and exactly equal to the batch, and so were the final histories of the 994 cards. Four updaters took 77
  minutes, about 60 events per second, on a Ryzen 5 7535HS with 31 GB, Windows and Docker 29.1.5. In two measurements of
  10,000 reads, from the call to a checked history, Feast had a median of 5 to 6 ms with one client and 8 to 9 ms with
  four. Its worst p99 was 25 ms, and 0.08% of the reads took over 50 ms, the longest 248 ms. Straight from Redis the
  median was near 1 ms and the worst p99 2.1 ms. Not measured: reads while the updaters write. The missing transaction
  was tried only with made-up cards.
- [x] **7. Decision and demonstration.** `docs/adr/`, `docs/architecture/overview.md`, `README.md`, `CONTRIBUTING.md`.
  Accept or replace both ADRs with the results of task 6, and write down how to run the replay. For Feast, also weigh
  the write that can be lost after a failure, described in ADR-010.
  Check: every command runs as written from a clean clone, and each ADR points to its measurement.
  Evidence: both were accepted by the owner. On 2026-12-28 a clean clone with new volumes ran the setup, the stack and the
  replay as written in `CONTRIBUTING.md`. The parity was stopped after 7 minutes, the replay and one updater ran alone,
  and the parity went on to the end. The 277,859 rows and the 994 histories were exactly equal again. No read of 20,000
  through Feast took over 50 ms, and the worst p99 was 9.8 ms. All 60 tests of the stack passed. The lost write is
  weighed in ADR-010, with new tests in `tests/stack/test_feature_updates.py`.

## Order

1. Tasks 1 and 2, side by side. They share no files.
2. Tasks 3 and 4, side by side, after both.
3. Tasks 5, 6 and 7, one after the other.

Task 1 changes the workflow and the tool settings, so its pull request waits for the owner to add `gate-change`. The other
gate changes of the phase go in the same pull request.

## What was checked for this plan

On 2026-12-27, with the numbers from the training and validation splits:

- Feast 0.69.0, the latest release, needs pandas below 3 and the platform uses 3.1. Without a minimum version, `uv`
  picks Feast 0.20.0 and an old protobuf. That is why Feast runs apart and the platform talks to it over HTTP.
- Ready values cannot be stored, because the windows move with the time of the next transaction. The store keeps the
  history instead. On 3,062 rows, a history of 30 days gave exactly the values of the batch.
- 31 pairs of transactions have the same card and time. By the code of Feast 0.69.0, a write to Redis is dropped
  without an error when its time is not newer than the stored one, so one of each pair would be lost. Not run yet.
- Feast 0.69.0 with Redis answers `PRESENT` for a key that was never written. The value is null and the time is 1970, so
  task 4 has to look at the time to recognise a new card.
- A card has at most 361 earlier transactions in 30 days, which limits the size of a history.

## When to replace a proposal

- **Feast**, if it causes a difference in task 6 that cannot be fixed, or if 1% of the reads or more take over 50 ms on
  the documented machine. The limit is provisional until Phase 4 sets the time budget of a prediction. The replacement
  is option 3 of ADR-010, straight on Redis. Only `features/online_store.py` and `feature_store/` would change.
- **Redpanda**, if it loses events or changes their order within a card. The replacement is Apache Kafka, with the same
  client.

## Not in this phase

- Training keeps building its features from the splits. Feast serves only the online side, and task 7 decides if that is
  enough reason to keep it.
- The test split stays closed.
- The prediction API belongs to Phase 4, and delayed labels to Phase 6.
