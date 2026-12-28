# ADR-010: Feast as the feature store

Status: proposed
Date: 2026-12-26

## Context

Training needs historical feature values as of each transaction. Serving needs the latest values fast.

## Options

1. Feast with local files offline and Redis online
2. Databricks feature engineering in Unity Catalog
3. A custom store

## Decision

Option 1, because it runs locally (ADR-008). Feature logic stays in `features` as plain Python, so
Feast stores and retrieves values but does not own the calculations.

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
  more than 2. Only a store that compares and writes in one step closes both gaps, such as option 3 straight on Redis.
  Task 7 of Phase 3 weighs this

## Evidence

None yet. Accept or replace it after the parity test and a latency measurement in Phase 3.
