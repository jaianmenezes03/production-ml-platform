# ADR-011: Redpanda for event replay

Status: proposed
Date: 2026-12-26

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

None yet. Accept or replace it after the replay test in Phase 3.
