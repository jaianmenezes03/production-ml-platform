# Architecture

Status: target design. `monitoring` only creates its tables, and `serving` runs in a local cluster without a load test yet.

```mermaid
flowchart LR
    ingestion --> features
    features --> training
    training --> evaluation
    evaluation -->|gates passed| registry
    registry -->|pinned version| serving
    ingestion -->|history| replay[streaming: replay]
    replay -->|transactions| serving
    replay -->|transactions| updater[streaming: feature updates]
    updater --> store[(Online feature store)]
    store --> serving
    serving -->|predictions| monitoring
    replay -->|labels after a delay| monitoring
    monitoring -->|candidate request| training
```

Arrows show data flow, not Python imports.

## Modules

- `ingestion` downloads, validates and splits historical transactions
- `features` owns the schema and the point-in-time feature calculations
- `events` has the [contracts](../events.md) of what travels through the broker
- `training` fits candidates and tracks experiments
- `evaluation` computes metrics, business cost, thresholds and promotion gates
- `registry` manages model versions, aliases and promotion history
- `serving` exposes the inference API and applies the decision policy
- `streaming` replays transactions and labels, and updates online features
- `monitoring` joins delayed labels, measures drift and performance, and requests retraining

The [console](console.md) in `frontend/` shows the records of `registry` from a committed file, and
its playground asks the prediction API through a proxy that has the key. It is not part of the
Python package, and no module depends on it.

## Online features

Redpanda carries the transactions ([ADR-011](../adr/011-redpanda-event-streaming.md)) and Feast keeps the history of
each card in Redis ([ADR-010](../adr/010-feast-feature-store.md)). The features are calculated from that history with the
code of the batch. All events of a card are in one partition and each partition has one updater, so a card has a single
writer.

## Monitoring

Proposed for Phase 6, and not built yet. A dotted arrow never makes a prediction wait.

```mermaid
flowchart LR
    serving -.->|predictions| broker[[Redpanda]]
    replay[streaming: replay] -->|transactions, delayed labels| broker
    broker --> ingest[monitoring: ingestion] --> history[(ClickHouse)]
    ingest -->|too late, or changed| quarantine[[Quarantine]]
    history --> jobs[monitoring: jobs]
    jobs -->|results| history
    jobs -->|alerts, requests| state[(PostgreSQL)]
    state -->|approved by a person| training
    serving -.->|metrics| prometheus[(Prometheus)]
```

- [ADR-017](../adr/017-monitoring-stores.md) says what each store owns
- [ADR-018](../adr/018-event-delivery.md) has the delivery of events, the late ones and the quarantine. The
  contracts are in `events`, so that `serving` and `streaming` can share them
- [ADR-019](../adr/019-monitoring-and-retraining.md) has the states of a label, the mature cohorts and what can start a
  retraining

## Import rules

- `serving` never imports `ingestion`, `training`, `evaluation`, `monitoring` or `streaming`
- Batch modules and `streaming` never import `serving`
- `streaming` never imports `training` or `evaluation`
- `events` imports only `features`
- `features` never imports another platform module

`import-linter` enforces these rules. See [ADR-003](../adr/003-separate-training-from-inference.md).

## Reuse

The platform should support a second use case later, but no generic layer is built before that case
exists. Dataset-specific code stays in `ingestion` and `features`.
