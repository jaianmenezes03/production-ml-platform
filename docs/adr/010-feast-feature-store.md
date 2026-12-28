# ADR-010: Feast as the feature store

Status: accepted
Date: 2026-12-28

## Context

Training needs historical feature values as of each transaction. Serving needs the latest values fast.

## Options

1. Feast with local files offline and Redis online
2. Databricks feature engineering in Unity Catalog
3. A custom store

## Decision

Option 1, because it runs locally (ADR-008). Feature logic stays in `features` as plain Python, so
Feast stores and retrieves values but does not own the calculations.

Review this when Phase 4 sets the time budget of a prediction. Option 3, straight on Redis, stays as the documented
alternative, and changing to it is a decision of the repository owner.

## Consequences

- One more service to run locally
- Batch and streaming calculations need a parity test on the same transactions
- Each card needs a single writer. Feast 0.69.0 compares the time of a write and stores it in two steps, so when two
  write the same card at once, one write can be lost without an error. A write that failed can also arrive later, when
  Redis comes back. The consumer therefore keeps one writer for each card, also while partitions change hands, and
  after an error it reads the card and repeats the same event. The history is written before the event is confirmed
- Feast has no lock, so the broker gives it. The updater puts the offset in a Kafka transaction before it writes the
  history, and the broker shows that offset to no other updater until the transaction ends. If a process dies after the
  write and before the commit, the next owner of the partition waits for the 30 seconds of the transaction, and no write
  starts after the first 15
- That still leaves two gaps. A process that freezes for more than 15 seconds right before it sends a write can send it
  when it wakes up, when the card already has another owner. Feast normally drops it, because it is not newer
- And a failed write that stopped between the two steps can go on after newer ones and erase them, even with a single
  writer. After a crash it would have to stay stopped for more than 10 seconds, and after an error that is tried again,
  more than 2. Only a store that compares and writes in one step closes both gaps, such as option 3 straight on Redis
- Both gaps are accepted for now, because the normal flow has one writer for each card. The key of the card decides the
  partition, each partition has one updater, and an event in another partition is refused
- An updater stops with "The store lost a history" when a card that it saved goes back. It forgets what it saved at a
  restart and each time the partitions change hands, also for the ones that it keeps, and then the loss is not noticed
- After that error do not start it again on the same data. It would go on from the old history without an error, and only
  the comparison at the end of the parity would show it. Start with an empty store and a new topic
- An event older than the history of its card stops the partition until the topic is replaced. The replay refuses to send
  one, so it can only come from another producer
- Training does not read from Feast. It builds the same features from the splits, with the same code

## Evidence

Measured on 2026-12-28, in task 6 of [Phase 3](../plans/phase-3.md), which has the machine and the limits:

- The 277,859 rows of the validation split were exactly equal to the batch, and so were the 994 final histories
- 0.08% of the reads took over 50 ms, and the limit was 1%. The median was 5 to 6 ms with one client, and near 1 ms
  straight from Redis. Reads while the updaters write were not measured

`tests/stack/test_feature_updates.py` covers the writes on the real services. An event out of order stops the updater and
changes nothing. A late write is dropped by Feast, and one that Feast had already compared stops the updater before it
publishes from it. That last write is made by hand on Redis, because the gap was read in the code of Feast 0.69.0 and
never seen in a run.
