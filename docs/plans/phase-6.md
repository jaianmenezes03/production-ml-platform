# Phase 6: monitoring and retraining

Goal: delayed labels are joined to predictions, injected drift is detected, a candidate is trained and an unsafe
promotion stays blocked. Paths are relative to `src/fraud_platform/` unless they start with another root folder.

The owner approved this plan on 2026-12-28, with the conditions in [decisions](#decisions-of-the-owner). Tasks 1
to 4 were done on 2026-12-29. Tasks 21 and 22 came with the approval. The other
numbers stay the same, so the [order](#order) is what counts and not the number.

## What each piece is for

| Piece | Keeps | Never |
| --- | --- | --- |
| Redis with Feast | The history of each card, for `/predict` | Monitoring data |
| Redpanda | Transactions, predictions and labels on their way | The only copy of something that has to last |
| ClickHouse | The history of events, aggregates and evaluation results | A dependency of `/predict` |
| PostgreSQL | Alerts, retraining requests, approvals and the audit | The history of events, or a dependency of `/predict` |
| pgvector, in the same PostgreSQL | The memory of past incidents, with search by meaning | Evidence. It only points to it |
| MLflow | Runs, reports, benchmarks and the champion | It stays the only authority on the champion (ADR-012) |
| Prometheus, fed by OpenTelemetry | Health of the services, in real time | Cards, transactions or quality of the model |
| Evidently, NannyML | Nothing. They calculate drift and estimated performance | A decision |

```mermaid
flowchart LR
    driver[Replay driver] -->|1. request| api["/predict"]
    feast[(Feast on Redis)] --> api
    driver -->|2. transaction| broker[[Redpanda]]
    driver -->|label, after a delay| broker
    api -.->|prediction, without waiting| broker
    broker --> updater[Updaters] --> feast
    broker --> ingest[Ingestion, in batches] --> click[(ClickHouse)]
    ingest -->|cannot be read| dlq[[Dead letters]]
    click --> monitor[Monitoring jobs]
    monitor -->|results| click
    monitor -->|alerts, requests| pg[(PostgreSQL)]
    monitor -->|reports| mlflow[(MLflow)]
    pg -->|approved by a person| training[Training] --> gates{Gates of ADR-012}
    gates --> mlflow
    api -.->|metrics| prom[(Prometheus)]
    ingest -.-> prom
    click --> export[Export] --> console[FraudOps Console]
    pg --> export
```

## Rules of the phase

- **`/predict` never waits for ClickHouse, PostgreSQL, Prometheus or the broker.** Its answer and its limits in
  [ADR-014](../adr/014-online-serving.md) are the same with all of them down
- **At least once, with an effect that happens once.** Every event has an id, and processing it again changes nothing.
  No document says "exactly once" about a path without a test that kills it at each step
- **Three clocks.** The time of the event and the time a label is known are simulated, from 2019 to early 2023. The time
  of arrival is real. Retention and TTL use the arrival, because a TTL on the event time would delete everything at once
- **A missing label is not a good transaction.** Every transaction is `pending`, `confirmed_fraud` or
  `matured_legitimate`, and only the [label policy](#labels) changes the state
- **Official numbers use only mature cohorts.** That is performance, cost, retraining and promotion. Provisional results
  are kept and shown apart, always with their label coverage
- **A late event never changes the past in silence.** It cannot corrupt a card history, and a result that changes
  because of it becomes a new version next to the old one
- **Drift alone never justifies retraining.** It opens an investigation. A request needs confirmed labels or a person
- **The limits of ADR-012 do not change in this phase.** The results on the new period are reported next to them, for a
  later decision of the owner
- **Events are data and not logs.** Logs, traces, metrics and MLflow never get a card, an amount or a feature of one row
- **The original test split stays frozen.** It is not opened, replayed, used as history or as a reference. Everything
  here uses the training and validation splits, or the [new period](#new-period)
- **Every result can be traced.** It has the commit, the run in MLflow, the checksum of the data, the seeds and the
  version of the label policy

## Tasks

### A. Foundation

- [x] **1. Decisions.** `docs/adr/`, `docs/architecture/overview.md`. Three records: the stores and what each one owns,
  the delivery of events, and monitoring with retraining. Each has the options left out, its limits and what would
  change it. Flink, Spark with Delta, Databricks and object storage stay out, each waiting for an ADR of its own.
  Check: every rule above is in one record and points to the task that proves it. The owner approved the records, and
  they say the same as the decisions below.
  Evidence: ADR-017, ADR-018 and ADR-019, merged in #82 on 2026-12-29 with the approval of the owner. The limits of
  ADR-018 are provisional, and the owner still reviews them.
- [x] **2. Stores and profiles.** `compose.yaml`, `configs/`, `pyproject.toml`, `tests/stack/`,
  `.github/workflows/ci.yml`. PostgreSQL with pgvector, ClickHouse and Prometheus, with images by digest, memory limits
  and ports only for this machine. They are in a profile, so `poe stack` stays as it is. These two databases have users
  with different rights, so a command creates local passwords in an ignored file.
  Check: one command brings the profile up healthy from a clean clone, and the health check fails when each service is
  broken. No password is in the repository, an image or a log. The memory of each service is measured idle and under the
  normal load, and replaces the [budget](#memory) below. Without the profile nothing changes.
  Evidence: `tests/stack/test_monitoring_stores.py` in the CI job `monitoring` on 2026-12-29, which starts from a clean
  clone with `poe monitoring`, and `tests/unit/test_compose.py`. Each service was frozen with its port open, and its check
  failed and came back. The job `stack` passed without the profile. The rights on each table come with task 4.
- [x] **3. Contracts of the events.** `events/`, `streaming/events.py`, `docs/`, `pyproject.toml`. A new module for the
  events of transactions, predictions and labels, because `serving` cannot import `streaming`. It imports only
  `features`, and an import contract checks it. Each event has an id, a version, the time it happened, the time it was
  sent and who produced it, and its JSON Schema is committed. A new version can add an optional field. Anything else is
  a new topic.
  Check: one broken example for each rule is refused, and no error has a value of the event. Events of the previous
  version are still read. A test fails when a field is removed, renamed or changes type without a new topic. The events
  of Phase 3 keep the same bytes.
  Evidence: [events](../events.md) and `tests/unit/test_event_contracts.py` on 2026-12-29. Each broken example is refused by
  the code and by the committed schema. The first 100,000 rows of the validation split gave the same bytes as the code of
  Phase 3, and the tests of that phase pass without a change. A transaction with a sender is version 2, in the same topic.
- [x] **4. Schemas and migrations.** `migrations/`, `monitoring/storage/`, `tools/`, `tests/stack/`. Numbered SQL files for both
  databases, applied by one command that records version and checksum. ClickHouse has three databases, for raw events,
  operational aggregates and evaluation results, and each job can write only in its own. In PostgreSQL the audit only
  accepts new rows. One command writes a backup of PostgreSQL to an ignored folder, and another restores it.
  Check: an empty database and one from the previous version end with the same schema. Running it again changes nothing,
  two at once do not collide, and an edited file is refused. A migration killed halfway can be run again, which matters
  more in ClickHouse, where a file is not one transaction. Each user is refused what it should not do.
  A backup made while rows are being written is restored into an empty server. Every table has the rows of one moment, the
  audit still refuses a change, and the migrations find nothing to do. A database with data and a cut file are refused,
  and nothing is left half restored.
  Evidence: [tables, rights and backup](../monitoring-stores.md), and `tests/stack/test_migrations.py` in the CI job
  `monitoring` on 2026-12-29, with 27 tests. The command was killed after each of its calls to the databases, and always
  ended with the same schema when it ran again. In ClickHouse the user `monitoring` writes the aggregates and the evaluation
  results, and `ingestion` only the events. Tables for the aggregates and the results come with the tasks that fill them.
- [ ] **5. PostgreSQL against ClickHouse.** `tools/`, `benchmarks/`, `configs/`. The
  [benchmark](#benchmark-of-the-databases) with 100 thousand, 1 million and 10 million events. It comes before the
  pipeline, so its result can still change the design.
  Check: both give the same answer to every query before they are timed. The report has every run, the plan of each
  query and the settings of both, in a JSON file and in MLflow. It says where each one is better, also when the answer
  is that this volume does not need ClickHouse.
  So far: `tools/benchmark_databases.py`, `configs/database-benchmark.yaml` and `tests/stack/test_database_stores.py`, which
  runs all of it with 3,000 predictions in the CI job `monitoring`. There are no official times yet, so nothing says where
  each one is better. The run waits for the same quiet machine as tasks 6 and 9 of Phase 4.

### B. Events

- [ ] **6. Predictions as events.** `serving/`, `deploy/fraud-api/`, `docs/prediction-api.md`. After the answer is
  ready, the service puts an event in a small buffer that another thread sends. It has the score, decision, thresholds,
  digest, features, request id and a sequence number of the process. When the buffer is full the event is dropped and
  counted.
  Check: with the broker down, slow or full, the answers and the limits of ADR-014 stay the same, and memory does not
  grow. A normal stop sends what is left. After a kill by force, the gaps in the sequence give the number of lost
  events, except the last ones, which the client of the test counts. The benchmark of Phase 4 runs again with and
  without it.
- [ ] **7. Delayed labels.** `streaming/labels.py`, `monitoring/labels.py`, `configs/labels.yaml`. The [label
  policy](#labels), with its three states. The replay gives each fraud a delay from a versioned seed. Some labels arrive
  twice, some arrive after their confirmation time, and some are corrected. Only a fraud sends a label.
  Check: 50% of the frauds are confirmed within 7 days, 95% within 30 and 100% within 60. The first two are within one
  percentage point on the whole new period, and the last one is exact. A label is invisible before its confirmation
  time, for every row. The same seed gives the same labels. No transaction becomes `matured_legitimate` before day 60 or
  in a cohort that is still open, and a test fails if an official measure accepts a `pending` one. A correction keeps
  the earlier value, so a measure of the past can be repeated with what was known then.
  Evidence: `tests/unit/test_label_policy.py` and `tests/unit/test_delayed_labels.py`. On 2026-12-29, with the 8,727 frauds
  of the training and validation splits, 50.2% were confirmed within 7 days, 95.2% within 30 and all within 60. The task
  stays open until the same is measured on the new period of task 21. Task 9 sends the labels. The owner let this task
  start before the benchmark of task 5, because it uses no database.
- [ ] **8. Ingestion.** `monitoring/ingest.py`, `tests/stack/`. A consumer group for each topic writes to ClickHouse in
  batches, by size or time, and confirms the offsets only after the write. When ClickHouse is slow it stops asking for
  more, with a fixed limit of memory. A temporary error is tried again with a growing pause. An event that can never be
  read goes to a dead letter topic with the reason, the origin and no value in the log. One that can be read but breaks
  the [rules of late events](#late-events) goes to the quarantine, which is another topic.
  Check: killed after each step and started again, the unique ids in ClickHouse are the ones of the topic. So are they
  after a rebalance and after the same batch sent twice. The same id with other content is never merged, it goes to the
  quarantine. One bad event does not stop the others, and after a fix it is sent again from the dead letters. Lag,
  retries, batches, dead letters and quarantine are metrics.
- [ ] **9. Replay driver and backfill.** `streaming/`, `monitoring/`, `docs/`. The driver asks for a prediction, then
  publishes the transaction, and later its label. The other order would answer 409, because the history would already
  have the transaction. A backfill builds a period again from the topics in new tables, compares them and only then
  swaps.
  Check: two replays with the same seed have the same events, scores and decisions. Replaying a period that is already
  there changes no history, aggregate or label. A backfill gives the same aggregates as the live path, also when it is
  stopped and started again, and queries during it see the old or the new table and never a mix. A part of the
  validation split and a small part of each scenario run in CI. A larger part, and the whole validation split once, run
  on this machine.
- [ ] **10. Late events and the card history.** `features/history.py`, `streaming/updater.py`,
  `docs/adr/010-feast-feature-store.md`. Today an event older than the history of its card stops the whole partition.
  The [rules of late events](#late-events) replace that. The dead letters of task 8 are not used for it, because
  skipping an event in silence makes the next features of that card wrong.
  Check: with events late, repeated, out of order and from the future, every card ends with the same history as the
  batch over the accepted events. Features after an accepted late event are equal to the batch. While an event of a card
  is in quarantine the card is marked, and the others go on. Releasing the quarantine twice gives the same histories as
  once. Killed at each step of a rebuild, the card has the old history or the new one. The tests of Phase 3 keep
  passing, except the three in [tests that change](#tests-of-phase-3-that-change), which follow the rule written there.
- [ ] **11. Kafka compatibility.** `tests/stack/`, `.github/workflows/ci.yml`. The tests of the topics, updaters,
  ingestion and dead letters run against Apache Kafka, by changing only the address.
  Check: the same tests pass on both, and any difference is written in
  [ADR-011](../adr/011-redpanda-event-streaming.md). Kafka runs only in this test, in the place of Redpanda.
- [ ] **21. New period of synthetic data.** `ingestion/`, `configs/scenarios.yaml`, `data/README.md`, `docs/adr/`. The
  [new period](#new-period), with stable scenarios and scenarios with a controlled drift. A command makes it from the
  public generator, at a fixed commit, with every seed in the repository. The files stay out of Git, with their
  checksums in it.
  Check: two machines, one Windows and one Linux with another number of CPUs, make files with the same checksums. No
  transaction id, card or period is also in the older data. The original splits keep their checksums, and the command
  fails if it is asked to read the test file. The stable scenario is compared with the training split, and each
  difference is written down before anything uses it. The answer of each scenario, with its date and size, is in a
  separate file that no monitoring job can read.

### C. Monitoring

- [ ] **12. Aggregates.** `migrations/clickhouse/`, `monitoring/`. Views for the
  [queries](#queries-that-decide-the-design) that need them, with compression and TTL. A view of ClickHouse sees each
  inserted block, with its repetitions, and a join there does not notice a label that arrives later. So the ones over
  predictions use states that a repetition does not change, and the ones with labels are calculated again for the days
  that changed. All of them group by the time of the event, never by its arrival.
  Check: with 5% of repeated events, late events and labels up to 60 days late, every aggregate is equal to a separate
  calculation over the unique events. A late event changes only its own day, and an official result already published
  stays readable next to its new version. The plan of each query shows how many rows it read, before and after each
  index. A heavy query is stopped by its limits of memory and time, and ingestion goes on. Each job has its own limits,
  also of queries at once.
- [ ] **13. Telemetry.** `serving/`, `monitoring/`, `configs/prometheus/`. OpenTelemetry sends metrics to Prometheus,
  which accepts them directly, so there is no collector. Metrics: requests, errors, times, dropped events, lag,
  freshness and age of the histories. The id of the trace travels with the event. Where traces are kept is not decided,
  so only the id is.
  Check: every alert is shown firing and going back. A stopped process gives an alert, and not only silence. The labels
  of the metrics have a fixed list of values, without cards or ids. The cost in time and CPU is in the result of task 6.
- [ ] **14. Drift, freshness and skew.** `monitoring/`, `configs/monitoring.yaml`, `pyproject.toml`. Drift of the
  features and of the scores with Evidently, distribution of the scores and decisions, freshness, and training-serving
  skew. For the skew, the batch calculates the features again and compares them with the ones in the event, with the
  parity of ADR-014. The reference is the part of the training period that only the calibration used, or the
  stable part of a scenario if task 21 shows that the new period is different from the old one.
  Check: the false alarms are measured first, on the stable scenarios and on many weeks sampled again from the
  reference, and stay under 5%. The 14 weeks of validation are too few for that, so there every alarm is only listed.
  Each controlled drift is found, or listed as not found with its size, with the time it took. An updater stopped on
  purpose shows as skew and freshness, and not as drift.
- [ ] **15. Performance with delayed labels.** `monitoring/`, `evaluation/`, `pyproject.toml`. The official result uses
  mature cohorts only: PR-AUC, precision, recall, calibration and cost of the decisions with the functions of
  `evaluation`, in total and by category, amount, hour and new card. The provisional result is in another table, with
  its coverage. NannyML estimates the performance of the cohorts that are still open, where its assumptions hold.
  Check: every measure can be repeated as it was known on any date. In a mature cohort it is equal to the batch with all
  labels. A cohort with one `pending` transaction, or with an event in quarantine, is refused as official. A provisional
  result without its coverage is refused, and none treats `pending` as good. A slice with few frauds says so and has no
  verdict. Official, provisional and estimated values are never in the same field. Every estimate is kept, and compared
  with the observed value when its cohort matures, by scenario. A change in what is fraud, with the same inputs, shows
  where the estimate fails.
- [ ] **16. Retraining and blocked promotion.** `monitoring/`, `training/`, `configs/`,
  `docs/adr/012-model-promotion.md`. A request is a record with its evidence, and a person approves it. The candidate
  trains only on mature cohorts, is an official run and goes through every gate, with the champion scored again on the
  same mature cohorts of the new period. ADR-012 gets one more gate, which refuses any cohort that is not mature,
  because none of today looks at it. This is the exit criterion of the [roadmap](../ROADMAP.md).
  Check: drift without a loss of performance opens no request. A real loss in a mature cohort opens one, once, also if
  the job runs twice. An estimated or provisional loss opens only an investigation. Three candidates are tried: one
  trained with cohorts that are not mature, one worse than the champion and one trained as it should. The first two are
  blocked and the champion does not move. The third gets the result that the gates give, and it is reported either way.
  A test fails if a limit of ADR-012 is different from today.

### D. Proof

- [ ] **17. Failures.** `tests/stack/`, `tests/load/`, `benchmarks/`. The [eight failures](#failures) under the normal
  load, on a private copy of the stack.
  Check: the column "has to happen" is true for each one, with the times of failure, alert and recovery in a JSON file.
  The counts of events before and after agree by id.
- [ ] **18. Memory of incidents.** `migrations/postgres/`, `monitoring/incidents.py`. Each failure of task 17 becomes an
  incident with its summary, times, cause and links to the evidence. The search by meaning uses pgvector, first with the
  two [embedding models](#embeddings) as they are published. Each row has the name, revision and checksum of its model.
  It starts with an exact search, because there are few rows and an index would only lose results.
  Check: a set of questions, written before the search and with known answers, compares both models with the text search
  of PostgreSQL. If they are not better, the report says so. A different model or size of vector is refused. Both models
  give 384 numbers, so the size alone would not notice a mix, and a test mixes them on purpose. An incident text with
  instructions or HTML is stored and returned as plain text. With the network off the search still works.
- [ ] **22. Embedding models for incidents.** `incident_embeddings/`, `benchmarks/`, `configs/`. BGE Small and Granite
  Small R2, as published and with fine-tuning, following the [rules below](#embeddings). It has its own locked
  environment, as Feast has, so PyTorch never enters the image of the API.
  Check: the benchmark was frozen, with its checksum, before the first training, and no family of incidents is in both.
  The report has the text search, both models before and after fine-tuning, and the optimized versions, with quality,
  P50, P95, memory and size on the CPU. Training again with the same seed gives the same result, within a difference
  that the report states. A tuned or optimized model is used only if it passes the rule fixed below. If none passes, the
  published one stays, and that is also a result. No text leaves this machine.
- [ ] **19. Evidence in the console.** `monitoring/export.py`, `frontend/`, `docs/architecture/console.md`. This is F4
  of the [console](console.md), without the cost of Phase 7. A command exports the recorded periods, alerts, requests,
  gates, failures and the database benchmark to files with run and commit.
  Check: a healthy period, a drifted one and one without labels, which shows no performance. An open cohort shows its
  provisional result apart, with its coverage. Every number is equal to its source, and an estimate is never shown as
  measured. The files have no card and no transaction. The page works with every service stopped, and the made-up data
  of its design is removed.
- [ ] **20. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. It is the last one. Accept or change
  the three records with the results, and update ADR-003, ADR-010, ADR-011, ADR-012 and the diagrams.
  Check: every command runs as written from a clean clone, each decision points to its measurement, and the exit
  criterion points to the records of task 16. Every number in the documents leads to its run, data and commit.

## Order

1. Task 1, then 2 and 3 side by side, then 4, then 5. **The owner sees the benchmark before group B.**
2. Tasks 6, 7 and 21 side by side, then 8, then 9. Then 10 and 11 side by side.
3. Tasks 12 and 13 side by side, then 14, 15 and 16, one after the other. **The exit criterion is met here**, and the
   owner sees it before group D.
4. Tasks 17 and 18, then 19 and 22 side by side, then 20. The page of task 5 comes earlier, right after it. The phase
   closes only after all 22.

What it needs from the open phases:

- Task 6 needs tasks 6 and 9 of [Phase 4](phase-4.md), to compare the times of the API. Tasks 1 to 5 do not
- Task 17 needs the load test of task 9 of Phase 4
- The image with the events is released by [Phase 5](phase-5.md). Its analysis can use Prometheus after task 13
- Phase 7 uses the predictions with labels of task 15, the alerts of tasks 13 and 14, and the records of task 17

Tasks 2, 3, 11, 13, 14, 15 and 22 change the tool settings or a workflow, so they wait for the owner to add
`gate-change`. Tasks that share `pyproject.toml`, `compose.yaml` or `migrations/` do not run side by side.

## New period

ADR-012 asks for newer data. It comes from the same public simulator as the first dataset, so it is synthetic too, and
every report says it.

- **Window.** From 2021-01-01 to 2022-12-31, after the last transaction of the test split. The generator gives almost
  every card one episode of fraud in each run, whatever its length. So a shorter window would raise the fraud rate, and
  24 months is the length of the first dataset
- **New cards.** About 1,000, with new ids. Going on with the old cards would need the last 30 days of the test split as
  their history, and that split is frozen. The first 30 days only build the histories and are never scored. The original
  cards also have no profile in the public file, and the generator needs it
- **Seeds.** The option of the generator only fixes a part of the customers. The transactions use random numbers without
  a seed, the work is divided by the number of CPUs, and the ages depend on the current date. So our command fixes the
  seed of each part, the division and the date. The seeds, the commit of the generator, the settings and the checksums
  are versioned
- **Roles.** Warm-up, reference, change, training of candidates, gates, and 60 days after the end for the last labels.
  The dates are written in `configs/scenarios.yaml` before the data is made. The period of the gates is never used to
  train or to choose thresholds

| Scenario | What changes | What is expected |
| --- | --- | --- |
| Stable, with 5 seeds | Nothing | False alarms under the limit, and no request |
| Inputs | Amounts and categories, suddenly and slowly | Drift. No request if the performance holds |
| Fraud rate | More and fewer frauds, of the same kind | Listed if the scores show it. The cost changes with the rate |
| Kind of fraud | Frauds that look like good transactions | A real loss, confirmed only by labels. The estimate can miss it |
| Pipeline | An updater that is late, nothing in the data | Skew and freshness, and no drift of the data |

Each change in the data has two sizes and a known date. It is made on top of the stable period, with a seed of its own,
so everything before that date is equal row by row. At 60 events per second, the 1.85 million expected in one scenario
would take over 8 hours. So the replay through all the services uses fewer cards, and the statistics use the whole
scenario, loaded by the backfill. Both paths have to agree on the cards that they share.

## Labels

**These percentages are hypotheses of the simulation. They are not real statistics of the financial sector, and do not
come from a source or from data.** The configuration, the reports and the console say the same.

| Time after the transaction | Frauds confirmed |
| --- | ---: |
| 7 days | 50% |
| 30 days | 95% |
| 60 days | 100% |

Between these points the delay is uniform, and it does not depend on the amount or the card. That is one more premise.

| State | When |
| --- | --- |
| `pending` | No fraud was confirmed, and the cohort is not mature. It says nothing about the transaction |
| `confirmed_fraud` | A label confirmed it, at any age |
| `matured_legitimate` | The cohort is mature and no fraud was confirmed |

- **Mature cohort.** All the transactions of one day, when three things are true: 60 days passed since the last of them,
  the labels were read up to that moment, and none of its events is in quarantine. If the labels are late, the cohort
  waits. Weeks and months are made only of mature days
- **Confirmed frauds of an open cohort** do not enter an official number. Alone they would make the fraud rate look
  higher
- **Provisional results** use only what is known: frauds confirmed so far, how many of them were caught, and the loss of
  the missed ones. Precision, PR-AUC, false declines and total cost need good transactions, so they do not exist before
  maturity. Each result has its coverage, which is the share of its transactions that are no longer `pending`, and the
  share of frauds expected by that age, marked as a hypothesis
- **Corrections.** A label that is taken back returns to `pending`, or to `matured_legitimate` if its cohort is mature.
  A fraud found after maturity creates a new version of the official result, with the reason
- **The price.** An official loss is seen at least 60 days after it happens. The estimates of NannyML fill that time,
  and only open an investigation

This replaces the earlier proposal, where a transaction counted as good after 30 days.

## Late events

An event is late when it is older than the latest one of its card. The limits are provisional, in simulated time.

| Event | What happens |
| --- | --- |
| Same id and same content | Nothing. It is counted |
| Same id and other content | Quarantine |
| Up to 24 hours late | Goes into its place in the history, and its day is calculated again |
| More than 24 hours late | Quarantine, and its card is marked |
| More than 5 minutes ahead of the clock of the replay | Quarantine. In a history, it would make every next event late |

- **Card histories** keep 24 hours more than their longest window of 30 days, so an event inside the limit has
  everything that it needs. The version of a history in the store grows with each save and does not depend on the time
  of the event, so the store can accept the write
- **Predictions already made never change.** They keep the features that the model saw. The ones that a late event would
  have changed are marked, and count as skew and not as drift
- **Training** uses the order in which events happened. The time of arrival is kept, so it can also be repeated with
  what the service knew
- **Quarantine** keeps the event, the reason and the origin. A person releases or refuses it, with a record in the
  audit. To release it, the owner of the partition builds the history of the card again from the topic, in order of the
  time of the events, and changes it in one write. A quarantine over 7 real days gives an alert
- **Aggregates** are by the time of the event. An affected day is calculated again from the unique events. An official
  result gets a new version, and the old one stays
- **One step.** The event in quarantine and its offset are in the same Kafka transaction, so a kill neither loses the event
  nor sends it twice

### Tests of Phase 3 that change

Today an older event stops the updater, and three tests expect that. The owner allowed the change only if the new rules are
covered and nothing gets weaker. So the new tests come in the same pull request, which explains each change, and no
test is removed.

| Test | Stays | Changes |
| --- | --- | --- |
| `test_an_event_out_of_order_changes_nothing`, in `tests/stack/test_feature_updates.py` | An event 72 hours late does not touch the history or the features of its card | It is in the quarantine, once, and the partition goes on |
| `test_an_event_older_than_the_history_is_refused`, in `tests/unit/test_updater.py` | An event over the limit is never saved | Refused means quarantine. The case of exactly 24 hours is accepted, and one microsecond more is not |
| `test_older_transaction_is_refused`, in `tests/unit/test_history.py` | A history refuses what it can no longer calculate | Inside the limit it accepts the event, with the features of the batch |

The API still answers 409 to a transaction older than the history, and its tests do not change.

## Queries that decide the design

The sort keys and partitions come from these, and the benchmark uses the same ones.

1. Scores and decisions of a model by hour, in a period
2. Distribution of each feature in a period, to compare with the reference
3. Predictions of a period with the labels known on a date, by day and slice
4. Delay and freshness of the last hour
5. Everything about one transaction
6. The latest predictions of a card
7. Features of the service against the batch, in a period
8. Unique ids and gaps in the sequence, by producer

First proposal for the predictions, to be confirmed or changed by the plans of the queries:

- **Partition** by month of the event, which gives 48 with the new period. Never by card, model or day, which would
  give too many small parts
- **Order** by model, hour, transaction and prediction. It serves 1, 2, 3 and 7. Queries 5 and 6 get a second index, and
  only if the measurement asks for it
- **Repetitions.** A table that replaces rows with the same key, which also removes a repetition that comes much later.
  It does that at some point and only inside a partition, so the key and the partition use only values that never change
  in an event, and queries do not trust that it already happened. A batch sent again also has the same token
- **Labels** keep every version, ordered by transaction and version. Only the query says which one was known on a date
- **Batches** of up to 10,000 rows or 5 seconds. Small inserts would create too many parts

## Benchmark of the databases

It follows the rules of the benchmarks in [Phase 4](phase-4.md), including a quiet machine. The rule to read the result
is fixed here, before any number:

- **Data.** Rows of the training split with new ids and later times, because 10 million is 5.4 times the whole dataset.
  Exact copies would compress too well, so amounts, positions and scores change a little. The file says how, with the
  seed
- **Same conditions.** One database at a time, with 4 CPUs and 4 GB each, the same rows, and the same eight queries.
  Each one gets the indexes, partitions and settings that its own documentation recommends
- **What is measured.** P50, P95 and P99 of each query, with cold and warm cache, with 1, 4 and 8 clients. Rows per
  second of a load in batches, disk, memory, CPU, and the times of queries while events and late labels arrive
- **Reading.** A difference under 20%, or one that is not in every run, is a tie. The summary is by query and by size,
  never one winner
- **Consequence.** If PostgreSQL answers every query under 1 second at P95 with 10 million events and the ingestion
  running, this volume alone does not need ClickHouse, and the report says it. ClickHouse stays, by decision of the
  owner, and no document presents it as a need of this volume

## Embeddings

This is the first part of MLIncidentEmbed, on its approved roadmap: published models as baselines, hard negatives,
fine-tuning and a comparison on data that the training never saw. No paid API is used, not even to write the examples.

| Model | License | Parameters | Vector | Longest text |
| --- | --- | ---: | ---: | ---: |
| `BAAI/bge-small-en-v1.5` | MIT | 33.4 million | 384 | 512 tokens |
| `ibm-granite/granite-embedding-small-english-r2` | Apache 2.0 | 47.7 million | 384 | 8,192 tokens |

- **Versions.** Each model is fixed by revision and checksum, and loaded from `safetensors` without running code from
  the repository of the model. Each one is used as its own page says, also in how it reads a question. For a fair
  comparison, both get texts of up to 512 tokens. The longer limit of Granite is measured apart
- **Examples.** The failures of task 17 are too few to train with. The rest are synthetic incidents, made by rules from
  the kinds of failure of this platform, with a seed, and marked as synthetic
- **Hard negatives.** Incidents with the same symptoms and another cause, such as a stopped updater and a real drift.
  Some are written by rule, others are the wrong answers that the published models rank first, checked so that a right
  answer never enters as a wrong one
- **Independent benchmark.** At least 150 questions about families of incidents that are not in the training, written by
  someone who did not make the training examples. It includes the real failures of task 17, so their
  families stay out of the training, and questions without an answer. It is frozen first and opened once, at the end.
  Choices use a separate development set
- **Measures.** nDCG at 10, recall at 5 and MRR, with a 95% interval sampled by incident. Hard negatives and the real
  failures are reported apart
- **Inference.** ONNX Runtime on the CPU, with and without 8 bit integers, against PyTorch, with 1 and 4 threads and
  with batches of 1, 8 and 32
- **Rule to choose, fixed now.** The development set picks one tuned model. It replaces the published one only if the
  whole interval of the difference in nDCG at 10 is above zero in the benchmark. An optimized version is used only if it
  loses at most 0.01 and has a lower P95
- **Traceability.** Data, seeds, settings, runs and results are in MLflow. The weights stay out of Git. Publishing them
  is another decision of the owner

## Failures

The normal load is 50 predictions per second. In all of them `/predict` stays inside ADR-014.

| Failure | Has to happen |
| --- | --- |
| ClickHouse down for 10 minutes | Lag grows in Redpanda and an alert fires. Afterwards nothing is missing or repeated |
| Redpanda down for 10 minutes | Predictions go on. Events over the buffer are counted as lost, with an alert. The histories get old, and it shows |
| Consumer stopped | Lag and freshness fire. Another member takes its partitions |
| Repeated events, 5% | No aggregate, metric or alert changes |
| Late, repeated and future events | Histories and aggregates equal the batch of the accepted events. A release fixes the card |
| Late and corrected labels | The affected days change, the others do not, and the earlier report can be repeated |
| Backlog at 150 per second | Memory stays limited. The time to catch up is measured, for ingestion and for the updaters |
| Heavy analytical query | It is stopped by its limits. Ingestion stays inside its freshness limit |

The updaters are the known weak point. In Phase 3 four of them did about 60 events per second, over the normal load and
under the peak of 150. So the histories get old during a peak. Task 17 measures it, and a faster updater is a new
decision.

## Limits

Provisional premises for one machine, like the ones of ADR-014. Task 1 approves them and task 20 reviews them.

- 95% of the events are in ClickHouse within 60 seconds at the normal load
- The events and the telemetry add at most 5% to the CPU of a prediction and 2 ms to its P95
- After a failure, ingestion reads at least 150 events per second, three times the normal load
- No event that the broker confirmed is missing in ClickHouse
- Events up to 24 hours late or 5 minutes ahead are accepted. The rest goes to the quarantine
- An official result needs cohorts of 60 days. This one is the policy of the owner and not provisional
- A slice needs at least 50 confirmed frauds for a verdict. Validation has about 82 in a week and 12 in a day, so the
  total is judged by week and most slices by month

## Tests

- **Unit.** Contracts, delays, windows and rules of an alert, with hand-made cases. The expected value never comes from
  the code under test
- **Leakage.** The checks of `tests/unit/leakage.py` also for labels: removing what was only known later changes
  nothing. Also between the older data and the new period, and between the training and the benchmark of the embeddings
- **Properties.** Any order, repetition or delay of the same events, inside the limits, gives the same histories,
  aggregates and label states
- **Stack.** Real services, each test with its own topics and databases. Kills after each step, as in Phase 3
- **Statistics.** Periods without a change measure the false alarms, and injected changes of several sizes measure what
  is found. The changes are in the files of the scenarios, and never in the original splits
- **Load.** The benchmark of Phase 4 with and without events and telemetry
- **CI.** One new job for the profile, with small data, small memory limits and a time limit of 20 minutes. Heavy tests
  run there and not on this machine. Only what CI cannot prove runs here: the 10 million events, the whole split, the
  whole scenarios, the measured times and the failures of 10 minutes
- **Independent review** of tasks 3, 6, 7, 8, 10, 15, 16, 21 and 22, by someone who did not write them

## Memory

The machine has 32 GB, 31.2 of them visible to Windows. By default Docker on WSL 2 can use half, near 15.6 GB, and there
is no file here that changes it. The limits did not change after the measurement, because the benchmark of task 5 needs
more than this load does.

| Service | Idle | Under load | Limit |
| --- | ---: | ---: | ---: |
| kind, with up to 4 pods of 512 MB | not measured | not measured | 3.0 GB |
| ClickHouse | 92 MiB | 264 MiB | 4.0 GB |
| Redpanda | 194 MiB | 216 MiB | 1.5 GB |
| PostgreSQL with pgvector | 48 MiB | 52 MiB | 1.0 GB |
| Feast | 166 MiB | 176 MiB | 0.75 GB |
| Redis | 6 MiB | 8 MiB | 0.5 GB |
| Prometheus | 32 MiB | 39 MiB | 0.5 GB |
| **Total in Docker** | | | **11.25 GB** |
| Updaters, ingestion, driver, MLflow and one monitoring job, outside Docker | not measured | not measured | 4 to 5 GB |

`tools/measure_memory.py` took them in CI on 2026-12-29, on Linux and with empty stores. It is the highest of a sample
every few seconds, so a short peak can be missed. The load is a million events of 20 numbers in batches of 10,000, with
queries, and a search over 1,000 vectors. For Redis, Redpanda and Feast it is the tests of the stack. On the machine of
the project, idle after 8 hours, Redpanda had 988 MiB, Feast 180 MiB and Redis 22 MiB. Only the three monitoring services
have their limit in `compose.yaml`, so that `poe stack` stays as it was. Task 17 measures all of them with the real replay.

It leaves about 15 GB for Windows and everything else. What does not fit together:

- Training, the database benchmark and the load test run one at a time, and only with what they need
- Fine-tuning and the benchmark of the embeddings run alone. Their time and memory on this CPU are not known yet, so
  task 22 measures a small run first
- Kafka never runs together with Redpanda or ClickHouse
- The Argo profile of Phase 5 stays off
- The ClickHouse documentation recommends 32 GB and says that under 16 it needs other settings. So it gets a smaller
  cache, fewer threads, smaller blocks, no system log tables that nobody reads, and a limit for each query. If 4 GB is
  not enough for 10 million events, the report says it before the limit changes
- The disk is measured with 1 million events before the 10 million are loaded

## Decisions of the owner

Approved on 2026-12-28, except where another date is given. Changing one needs the owner again.

1. **Newer data.** A later synthetic period with versioned seeds, no overlap with the older data, and stable and drifted
   scenarios. The original test split stays frozen
2. **Labels.** Half of the frauds in 7 days, 95% in 30 and all in 60, as hypotheses. Three explicit states, and official
   numbers only from mature cohorts of 60 days
3. **Losing a prediction event.** A buffer in memory, where a kill by force or a long failure of the broker loses
   events, with a count. Writing first in PostgreSQL would lose nothing, but `/predict` would depend on it. For a real
   bank the answer could be the other one
4. **Features inside the event.** Yes, because the skew cannot be measured without what the model really saw. They stay
   in Redpanda and ClickHouse, with a TTL of 90 days of arrival, and only the monitoring user reads them
5. **Late events.** Time of the event, no repetitions, a limit of lateness, quarantine and a replay that can be repeated.
   They never corrupt the features or the aggregates of the past. The tests of the updater can change only as
   written in [tests that change](#tests-of-phase-3-that-change)
6. **Source of the console.** Exported files, as in F1. They are evidence of what happened, and work with everything
   stopped. A live page needs a read API with its own access rules, which can come later
7. **Embeddings.** BGE Small and Granite Small R2, open and on the CPU, with fine-tuning, an independent benchmark, hard
   negatives and faster inference. pgvector does the search, and no paid API is used
8. **Size of the phase.** Tasks 18 and 19 stay here, without being moved or made simpler, and no acceptance criterion gets
   weaker
9. **Tools.** Redpanda, ClickHouse, Evidently, NannyML and MLflow stay, with tests of failures, benchmarks and results
   that can be traced. If one cannot do its job, the owner decides, and it is not replaced in silence
10. **Left out.** Recharts stays in the console, and the promotion limits of ADR-012 do not change
11. **Backup of PostgreSQL.** A simple one, with a test that restores it. Approved on 2026-12-29

Quality comes before speed. The goal is a system that is reliable, can be reproduced and follows the practices of a
large company.

The dates, the new cards, the limits of 24 hours and 5 minutes, and the rule to choose an embedding are how this plan
applies the conditions. Task 1 writes them in the records, where the owner can still change them.

## Later, with the incident projects

Task 22 makes the first models of MLIncidentEmbed, for the incidents of this platform. The rest of that project, and all
of MLIncidentBench, stay separate, and their integration needs an ADR. This phase leaves the borders ready, so that
five things never mix:

- **Evidence** is in ClickHouse, and nobody edits it
- **Memory** is in pgvector, and each incident points to its evidence
- **Investigation** is an agent that only reads. It gets a short list of tools with typed parameters, such as the
  summary of a period, one alert or similar incidents. Each tool is a reviewed query with limits of rows, period and
  time, and a user that can only read. It never sends SQL, and every call is in the audit. What it reads is data, never
  an instruction
- **Evaluation** has deterministic checks first, then Jev, then a language model as a judge. Each result stays apart,
  and one that did not run is not a pass. The expected answer of a case never reaches the agent
- **Training** of the models is independent, also in task 22. It gets exported and versioned files, and never a
  connection to these databases

## Risks

- **The size.** Three new services and 22 tasks for one machine. The stops after tasks 5 and 16 show numbers to the
  owner. They do not cut scope or criteria
- **NannyML had no release since July 2025.** Its version resolves with the pandas of the platform, but it never ran
  here. It is used in one job only, with its own environment if the one of the platform does not fit. If it still
  fails, the owner decides
- **The estimate is blind to the worst case.** It assumes that the relation between inputs and fraud did not change,
  which is what a new kind of fraud does. That is why it never justifies retraining alone
- **The same simulator made both periods.** The new one can show if the platform reacts well, and not how a model gets
  old with real customers. The settings behind the public dataset may not be the ones of today, so the stable scenario
  can already be different from the training split. Task 21 measures that first
- **A loss is confirmed late.** With 60 days of maturity, a bad model can stay in use for two months of simulated time.
  The estimates warn earlier but can be wrong
- **The incidents are few and synthetic.** A tuned model can learn how the rules write and not what an incident means.
  The benchmark with other families and real failures exists for that
- **We inject the drift that we look for.** Finding it shows that the monitor works, not that it would find a real one
- **The labels are too good.** In a real company a declined transaction rarely gets a label. Here the simulator knows
  all of them, so the report also shows the result with only the labels that a company would have
- **Few frauds.** A weekly measure has a wide interval, so a small loss takes weeks to confirm

## What was checked for this plan

On 2026-12-28, by reading the code and the documentation, and resolving versions without installing. Nothing was run:

- `streaming/topics.py` keeps every event for ever, with 4 partitions, and `streaming/updater.py` stops on an older
  event
- `origin.data` in `evaluation/gates.py` compares the candidate with the current split only, and the champion is scored
  again on the same rows. So newer data needs a new split and no change in a gate
- The API saves no prediction, and `serving` cannot import `streaming` or `monitoring`
- ClickHouse says that a view sees only the inserted block, that a join only notices the table on the left, that
  replaced rows are not guaranteed to be gone, and that repeated inserts are not refused by default outside a replicated
  table
- NannyML says that its estimate needs calibrated scores and does not work when the relation between inputs and target
  changes
- Prometheus receives OpenTelemetry metrics directly, with an option that is off by default
- Evidently 0.7.23 and NannyML 0.13.1 resolve together with pandas 3.1.2 on Python 3.12
- The Sparkov generator has an MIT license and its last commit, `b5eb45c`, is from June 2022. It accepts dates and a
  file of customers. Its seed never reaches the transactions, `datagen.py` divides the work by the number of CPUs, and a
  card gets at most one episode of fraud in each run
- The version of a history in `features/online_store.py` counts the writes, so it does not refuse an event put in the
  middle. `features/history.py` does refuse it today
- The license, size and longest text of both embedding models are in their pages on Hugging Face

Not checked: if the generator runs today with fixed seeds and gives the same bytes on two systems, how close its data is
to the public dataset, the real memory of each service, if Evidently and NannyML work with pandas 3, and the time to
train an embedding on this CPU. Tasks 2, 14, 15, 21 and 22 start with them.

## Not in this phase

- Flink, Spark with Delta, Databricks and object storage. Each needs an ADR, and a measured limit that the current
  pieces do not meet
- Retraining or promotion without a person
- Changing the promotion limits of ADR-012, or replacing Recharts in the console
- Measured cost of a prediction, runbooks and exercises with people, which are Phase 7
- The investigation agent, its tools and its evaluations
- Publishing the weights of an embedding model, a reranker, and any paid API
- A live monitoring API, a page for traces, and alerts sent to a phone or a chat
- More than one node or a copy of each database. ClickHouse is recovered with a backfill, only up to what the broker
  keeps, and PostgreSQL from its last backup. Scheduled backups and copies on another machine stay out
