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

## Evidence

None yet. Accept or replace it after the parity test and a latency measurement in Phase 3.
