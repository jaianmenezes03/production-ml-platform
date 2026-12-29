# ADR-017: Stores for monitoring

Status: proposed
Date: 2026-12-28

## Context

Nothing keeps the predictions today. Monitoring needs their history, the labels that arrive later, the alerts and the
approvals. These are read and changed in different ways, and none of them may make a prediction slower.

## Options

For the history and the state:

1. PostgreSQL for everything. One service less, but large scans of events are not what it is made for
2. ClickHouse for everything. Made for large scans, and not for a few rows that change with rules, such as an approval
3. ClickHouse for the history and PostgreSQL for the state. Two services, each with one job
4. Files in object storage with Spark and Delta, or Databricks. Made for a volume that this project does not have

For the search of past incidents:

1. A vector database. One more service for a few hundred rows
2. pgvector, in the PostgreSQL that is already there

## Decision

The owner approved option 3 and pgvector on 2026-12-28, and the backup on 2026-12-29. This record stays proposed until the
tasks of the [plan](../plans/phase-6.md) measure it.

| Store | Owns | Written by |
| --- | --- | --- |
| Redis with Feast | The history of each card, for `/predict` | The updaters |
| Redpanda | Events on their way, and the source to build the rest again | The producers |
| ClickHouse | Raw events, aggregates and evaluation results, in three databases | Ingestion and the monitoring jobs, each in its own |
| PostgreSQL | Alerts, retraining requests, approvals and the audit | The monitoring jobs and the person who approves |
| pgvector | The memory of incidents, with links to the evidence | One job |
| MLflow | Runs, reports and the champion ([ADR-012](012-model-promotion.md)) | Training, promotion and the monitoring reports |
| Prometheus | Health of the services | OpenTelemetry, from the services |

- **`/predict` depends on none of the new ones.** With ClickHouse, PostgreSQL, Prometheus or the broker down, its answers
  and limits stay the ones of [ADR-014](014-online-serving.md)
- **Events are data and not logs.** Logs, traces, metrics and MLflow never get a card, an amount or a feature of one row.
  The labels of a metric come from a fixed list
- **Rights.** Each job has a user that can write only what it owns. The audit accepts new rows and no change
- **Retention.** Raw events stay in ClickHouse for 90 days, counted from their arrival. The times of the events are from
  2019 to 2023, so a limit on them would delete everything at once
- **Backup of PostgreSQL.** One command writes the whole database to a file with `pg_dump`, and another restores it, only
  into an empty database. A person runs them, without a schedule or a second server. The files stay out of Git. A backup
  counts only after a test restored one
- **Search by meaning.** The size of a vector does not say which model made it, so each row has the name, revision and
  checksum of its model, and a search never mixes two. It starts exact, without an index
- **Embedding models.** Open and small, on the CPU, without a paid API. BGE Small and Granite Small R2 are compared as
  published and after fine-tuning. A tuned one is used only if it wins in a benchmark that the training never saw, by the
  [rule fixed in the plan](../plans/phase-6.md#embeddings)

## Consequences

- Three more services on one machine, in a profile that is off by default. The
  [memory](../plans/phase-6.md#memory) was measured without the real replay, which comes in task 17
- ClickHouse stays also if the benchmark says that this volume does not need it. Then the report and the README say so
- There is one copy of each database. A lost ClickHouse is built again from the broker, up to what the broker keeps. A lost
  PostgreSQL comes back from its last backup, and the approvals and audit written after it are lost
- A backup on the same disk does not survive the loss of that disk. Someone has to copy the file to another place
- `pg_dump` does not save the users of the server. The setup creates them again, with new passwords, before a restore
- PostgreSQL and ClickHouse share no transaction. A job writes the result first and the alert after it, and can run again
- Flink, Spark with Delta, Databricks and object storage stay out. Each needs its own record, and a measured limit that
  these pieces do not meet

## Evidence

Only the memory was measured. These tasks of the plan prove each rule:

- Tasks 6 and 17, that `/predict` does not depend on the new services
- Tasks 2 and 4, memory, users and rights
- Task 4, a backup restored into an empty server
- Task 5, PostgreSQL against ClickHouse with up to 10 million events
- Tasks 8 and 13, that no value of an event reaches a log or a metric
- Task 12, the retention
- Tasks 18 and 22, the search of incidents and its models
