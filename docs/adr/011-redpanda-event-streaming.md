# ADR-011: Redpanda for event replay

Status: accepted
Date: 2026-12-28

## Context

Historical transactions are replayed in order to simulate production traffic and delayed labels.

## Options

1. Redpanda, one container with the Kafka API
2. Apache Kafka

## Decision

Option 1 for local use. Clients use only the Kafka protocol, so the broker can be swapped.

## Consequences

- Events are keyed by card, which keeps order per card and not across cards
- Consumers must be idempotent, using `trans_num` as the event identifier
- The broker has to refuse offsets from a consumer that left its group, and hide the offsets of open transactions. A
  replacement needs the same, checked by `tests/stack/test_feature_updates.py`
- Synchronous scoring stays on the HTTP API. Streaming updates features and carries telemetry

## Evidence

Measured on 2026-12-27 and 2026-12-28, in tasks 3 and 6 of [Phase 3](../plans/phase-3.md):

- The replay of the validation split was killed 5 times and started again. The topic had the 277,859 transactions once
  each, in the order of the file for each card
- Four updaters read all of them and published each one once, about 60 events per second. That is the
  speed of a whole update, because a replay alone sent the 1,296,675 rows of the training split in 43 seconds

`tests/stack/test_replay.py` repeats the first check with fewer rows.
