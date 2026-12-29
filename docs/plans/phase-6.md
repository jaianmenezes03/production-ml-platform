# Phase 6: monitoring and retraining

Goal: delayed labels are joined to predictions, injected drift is detected, a candidate is trained and an unsafe promotion
stays blocked.
Paths are relative to `src/fraud_platform/` unless they start with another root folder.

The owner approved the scope of this phase on 2026-12-28. This plan, its order, its limits and the
[decisions](#decisions-for-the-owner) below are proposals. No task starts before the owner approves them.

## What each piece is for

| Piece | Keeps | Never |
| --- | --- | --- |
| Redis with Feast | The history of each card, for `/predict` | Monitoring data |
| Redpanda | Transactions, predictions and labels on their way | The only copy of something that has to last |
| ClickHouse | The history of events, aggregates and evaluation results | A dependency of `/predict` |
| PostgreSQL | Alerts, retraining requests, approvals and the audit | The history of events, or a dependency of `/predict` |
| pgvector, in the same PostgreSQL | The memory of past incidents | Evidence. It only points to it |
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
- **At least once, with an effect that happens once.** Every event has an id, and processing it again changes nothing. No
  document says "exactly once" about a path without a test that kills it at each step
- **Three clocks.** The time of the event and the time a label is known are simulated, from 2019 to 2020. The time of
  arrival is real. Retention and TTL use the arrival, because a TTL on the event time would delete everything at once
- **A missing label is not a good transaction.** Every measure has its period, sample size and share of known labels
- **Drift alone never justifies retraining.** It opens an investigation. A request needs confirmed labels or a person
- **The limits of ADR-012 are never relaxed.** The review it asks for in this phase can only keep them or make them stricter
- **Events are data and not logs.** Logs, traces, metrics and MLflow never get a card, an amount or a feature of one row
- **The test split stays closed.** Everything here uses the training and validation splits, or new data

## Tasks

### A. Foundation

- [ ] **1. Decisions.** `docs/adr/`, `docs/architecture/overview.md`. Three records: the stores and what each one owns, the
  delivery of events, and monitoring with retraining. Each has the options left out, its limits and what would change it.
  Flink, Spark with Delta, Databricks and object storage stay out, each waiting for an ADR of its own.
  Check: every rule above is in one record and points to the task that proves it. The owner approved the records and the
  answers to the decisions below.
- [ ] **2. Stores and profiles.** `compose.yaml`, `configs/`, `pyproject.toml`, `tests/stack/`,
  `.github/workflows/ci.yml`. PostgreSQL with pgvector, ClickHouse and Prometheus, with images by digest, memory limits
  and ports only for this machine. They are in a profile, so `poe stack` stays as it is. These two databases have users
  with different rights, so a command creates local passwords in an ignored file.
  Check: one command brings the profile up healthy from a clean clone, and the health check fails when each service is
  broken. No password is in the repository, an image or a log. The memory of each service is measured idle and under the
  normal load, and replaces the [budget](#memory) below. Without the profile nothing changes.
- [ ] **3. Contracts of the events.** `events/`, `streaming/events.py`, `docs/`, `pyproject.toml`. A new module for the
  events of transactions, predictions and labels, because `serving` cannot import `streaming`. It imports only `features`,
  and an import contract checks it. Each event has an id, a version, its times and who produced it, and its JSON Schema is
  committed. A new version can add an optional field. Anything else is a new topic.
  Check: one broken example for each rule is refused, and no error has a value of the event. Events of the previous version
  are still read. A test fails when a field is removed, renamed or changes type without a new topic. The events of
  Phase 3 keep the same bytes.
- [ ] **4. Schemas and migrations.** `migrations/`, `monitoring/storage/`, `tests/stack/`. Numbered SQL files for both
  databases, applied by one command that records version and checksum. ClickHouse has three databases, for raw events,
  operational aggregates and evaluation results, and each job can write only in its own. In PostgreSQL the audit only
  accepts new rows.
  Check: an empty database and one from the previous version end with the same schema. Running it again changes nothing,
  two at once do not collide, and an edited file is refused. A migration killed halfway can be run again, which matters
  more in ClickHouse, where a file is not one transaction. Each user is refused what it should not do.
- [ ] **5. PostgreSQL against ClickHouse.** `tools/`, `benchmarks/`, `configs/`. The
  [benchmark](#benchmark-of-the-databases) with 100 thousand, 1 million and 10 million events. It comes before the
  pipeline, so its result can still change the design.
  Check: both give the same answer to every query before they are timed. The report has every run, the plan of each
  query and the settings of both, in a JSON file and in MLflow. It says where each one is better, also when the answer
  is that this volume does not need ClickHouse.

### B. Events

- [ ] **6. Predictions as events.** `serving/`, `deploy/fraud-api/`, `docs/prediction-api.md`. After the answer is
  ready, the service puts an event in a small buffer that another thread sends. It has the score, decision, thresholds,
  digest, features, request id and a sequence number of the process. When the buffer is full the event is dropped and
  counted.
  Check: with the broker down, slow or full, the answers and the limits of ADR-014 stay the same, and memory does not
  grow. A normal stop sends what is left. After a kill by force, the gaps in the sequence give the number of lost
  events, except the last ones, which the client of the test counts. The benchmark of Phase 4 runs again with and
  without it.
- [ ] **7. Delayed labels.** `streaming/labels.py`, `configs/labels.yaml`. The replay gives each label a delay, from a fixed
  seed and premises marked as simulated. Some arrive late, some twice, and some are corrected afterwards. Only a fraud
  sends a label. A good transaction becomes known when its time to complain ends.
  Check: a label is invisible before its confirmation time, for every row. The same seed gives the same labels. A correction
  keeps the earlier value, so a measure of the past can be repeated with what was known then.
- [ ] **8. Ingestion.** `monitoring/ingest.py`, `tests/stack/`. A consumer group for each topic writes to ClickHouse in
  batches, by size or time, and confirms the offsets only after the write. When ClickHouse is slow it stops asking for
  more, with a fixed limit of memory. A temporary error is tried again with a growing pause. An event that can never be
  read goes to a dead letter topic with the reason, the origin and no value in the log.
  Check: killed after each step and started again, the unique ids in ClickHouse are the ones of the topic. So are they
  after a rebalance and after the same batch sent twice. One bad event does not stop the others, and after a fix it is
  sent again from the dead letters. Lag, retries, batches and dead letters are metrics.
- [ ] **9. Replay driver and backfill.** `streaming/`, `monitoring/`, `docs/`. The driver asks for a prediction, then
  publishes the transaction, and later its label. The other order would answer 409, because the history would already
  have the transaction. A backfill builds a period again from the topics in new tables, compares them and only then
  swaps.
  Check: two replays with the same seed have the same events, scores and decisions. A backfill gives the same aggregates
  as the live path, also when it is stopped and started again, and queries during it see the old or the new table and
  never a mix. A part of the validation split runs in CI, and the whole split once on this machine.
- [ ] **10. Late events and the card history.** `streaming/updater.py`, `docs/adr/010-feast-feature-store.md`. Today an
  event older than the history of its card stops the whole partition. The policy of decision 5 is built here. The dead
  letters of task 8 are not used for it, because skipping an event makes the next features of that card wrong.
  Check: events late, repeated and out of order in one card leave the other cards of the partition equal to the batch.
  The affected card is marked, counted and shown in the training-serving skew. The tests of Phase 3 stay as they are.
- [ ] **11. Kafka compatibility.** `tests/stack/`, `.github/workflows/ci.yml`. The tests of the topics, updaters,
  ingestion and dead letters run against Apache Kafka, by changing only the address.
  Check: the same tests pass on both, and any difference is written in
  [ADR-011](../adr/011-redpanda-event-streaming.md). Kafka runs only in this test, in the place of Redpanda.

### C. Monitoring

- [ ] **12. Aggregates.** `migrations/clickhouse/`, `monitoring/`. Views for the
  [queries](#queries-that-decide-the-design) that need them, with compression and TTL. A view of ClickHouse sees each
  inserted block, with its repetitions, and a join there does not notice a label that arrives later. So the ones over
  predictions use states that a repetition does not change, and the ones with labels are calculated again for the days
  that changed.
  Check: with 5% of repeated events and labels up to weeks late, every aggregate is equal to a separate calculation over
  the unique events. The plan of each query shows how many rows it read, before and after each index. A heavy query is
  stopped by its limits of memory and time, and ingestion goes on. Each job has its own limits, also of queries at once.
- [ ] **13. Telemetry.** `serving/`, `monitoring/`, `configs/prometheus/`. OpenTelemetry sends metrics to Prometheus, which
  accepts them directly, so there is no collector. Metrics: requests, errors, times, dropped events, lag, freshness and
  age of the histories. The id of the trace travels with the event. Where traces are kept is not decided, so only the id is.
  Check: every alert is shown firing and going back. A stopped process gives an alert, and not only silence. The labels of
  the metrics have a fixed list of values, without cards or ids. The cost in time and CPU is in the result of task 6.
- [ ] **14. Drift, freshness and skew.** `monitoring/`, `configs/monitoring.yaml`, `pyproject.toml`. Drift of the
  features and of the scores with Evidently, distribution of the scores and decisions, freshness, and training-serving
  skew. For the skew, the batch calculates the features again and compares them with the ones in the event, with the
  parity of ADR-014. The reference is the part of the training period that only the calibration used.
  Check: the false alarms are measured first, on many weeks sampled again from the reference, and stay under 5%. The 14
  weeks of validation are too few for that, so there every alarm is only listed. Each injected change is found, or
  listed as not found with its size. An updater stopped on purpose shows as skew and freshness, and not as drift.
- [ ] **15. Performance with delayed labels.** `monitoring/`, `evaluation/`, `pyproject.toml`. PR-AUC, precision,
  recall, calibration and cost of the decisions with the functions of `evaluation`, in total and by category, amount,
  hour and new card. NannyML estimates the performance of the period without labels.
  Check: every measure can be repeated as it was known on any date. With all labels it is equal to the batch. A slice
  with few frauds says so and has no verdict. Estimated and measured values are never in the same field, and the error
  of the estimate is measured when the labels arrive. A change in what is fraud, with the same inputs, shows where the
  estimate fails.
- [ ] **16. Retraining and blocked promotion.** `monitoring/`, `training/`, `configs/`,
  `docs/adr/012-model-promotion.md`. A request is a record with its evidence, and a person approves it. The candidate
  trains only with labels already known, is an official run and goes through every gate. ADR-012 gets one more gate, for
  the age of the labels, because none of today looks at it. This is the exit criterion of the [roadmap](../ROADMAP.md).
  Check: drift without a loss of performance opens no request. A real loss opens one, once, also if the job runs twice.
  Three candidates are tried: one trained with labels too recent to trust, one worse than the champion and one trained
  as it should. The first two are blocked and the champion does not move. The third gets the result that the gates give,
  and it is reported either way. A test fails if a limit of ADR-012 is higher than today.

### D. Proof

- [ ] **17. Failures.** `tests/stack/`, `tests/load/`, `benchmarks/`. The [seven failures](#failures) under the normal
  load, on a private copy of the stack.
  Check: the column "has to happen" is true for each one, with the times of failure, alert and recovery in a JSON file.
  The counts of events before and after agree by id.
- [ ] **18. Memory of incidents.** `migrations/postgres/`, `monitoring/incidents.py`. Each failure of task 17 becomes an
  incident with its summary, times, cause and links to the evidence. The search by meaning uses pgvector and has the
  name of its embedding model in each row. It starts with an exact search, because there are few rows and an index would
  only lose results.
  Check: a set of questions, written before the search and with known answers, compares it with the text search of
  PostgreSQL. If it is not better, the report says so. A different model or size of vector is refused. An incident text
  with instructions or HTML is stored and returned as plain text.
- [ ] **19. Evidence in the console.** `monitoring/export.py`, `frontend/`, `docs/architecture/console.md`. This is F4
  of the [console](console.md), without the cost of Phase 7. A command exports the recorded periods, alerts, requests,
  gates, failures and the database benchmark to files with run and commit.
  Check: a healthy period, a drifted one and one without labels, which shows no performance. Every number is equal to
  its source, and an estimate is never shown as measured. The files have no card and no transaction. The page works with
  every service stopped, and the made-up data of its design is removed.
- [ ] **20. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. Accept or change the three records
  with the results, and update ADR-003, ADR-010, ADR-011, ADR-012 and the diagrams.
  Check: every command runs as written from a clean clone, each decision points to its measurement, and the exit
  criterion points to the records of task 16.

## Order

1. Task 1, then 2 and 3 side by side, then 4, then 5. **The owner sees the benchmark before group B.**
2. Tasks 6 and 7 side by side, then 8, then 9. Then 10 and 11 side by side.
3. Tasks 12 and 13 side by side, then 14, 15 and 16, one after the other. **The exit criterion is met here.**
4. Tasks 17, 18, 19 and 20, one after the other.

What it needs from the open phases:

- Task 6 needs tasks 6 and 9 of [Phase 4](phase-4.md), to compare the times of the API. Tasks 1 to 5 do not
- Task 17 needs the load test of task 9 of Phase 4
- The image with the events is released by [Phase 5](phase-5.md). Its analysis can use Prometheus after task 13
- Phase 7 uses the predictions with labels of task 15, the alerts of tasks 13 and 14, and the records of task 17

Tasks 2, 3, 11, 13, 14 and 15 change the tool settings or a workflow, so they wait for the owner to add `gate-change`. Tasks
that share `pyproject.toml`, `compose.yaml` or `migrations/` do not run side by side.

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

- **Partition** by month of the event, which gives 24 in the whole dataset. Never by card, model or day, which would
  give too many small parts
- **Order** by model, hour, transaction and prediction. It serves 1, 2, 3 and 7. Queries 5 and 6 get a second index, and
  only if the measurement asks for it
- **Repetitions.** A table that replaces rows with the same key, which also removes a repetition that comes much later. It
  does that at some point and only inside a partition, so the key and the partition use only values that never change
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
- **What is measured.** P50, P95 and P99 of each query, with cold and warm cache, with 1, 4 and 8 clients. Rows per second
  of a load in batches, disk, memory, CPU, and the times of queries while events and late labels arrive
- **Reading.** A difference under 20%, or one that is not in every run, is a tie. The summary is by query and by size,
  never one winner
- **Consequence.** If PostgreSQL answers every query under 1 second at P95 with 10 million events and the ingestion running,
  ClickHouse is not needed for this volume. The report says it, and the owner decides if it stays

## Failures

The normal load is 50 predictions per second. In all of them `/predict` stays inside ADR-014.

| Failure | Has to happen |
| --- | --- |
| ClickHouse down for 10 minutes | Lag grows in Redpanda and an alert fires. Afterwards nothing is missing or repeated |
| Redpanda down for 10 minutes | Predictions go on. Events over the buffer are counted as lost, with an alert. The histories get old, and it shows |
| Consumer stopped | Lag and freshness fire. Another member takes its partitions |
| Repeated events, 5% | No aggregate, metric or alert changes |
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
- A slice needs at least 50 confirmed frauds for a verdict. Validation has about 82 in a week and 12 in a day, so the
  total is judged by week and most slices by month

## Tests

- **Unit.** Contracts, delays, windows and rules of an alert, with hand-made cases. The expected value never comes from the
  code under test
- **Leakage.** The checks of `tests/unit/leakage.py` also for labels: removing what was only known later changes nothing
- **Stack.** Real services, each test with its own topics and databases. Kills after each step, as in Phase 3
- **Statistics.** Periods without a change measure the false alarms, and injected changes of several sizes measure what is
  found. The changes happen in the replay and never in the files of the splits
- **Load.** The benchmark of Phase 4 with and without events and telemetry
- **CI.** One new job for the profile, with small data, small memory limits and a time limit of 20 minutes. The 10 million
  events, the whole split and the failures of 10 minutes run only on this machine
- **Independent review** of tasks 3, 6, 8, 15 and 16, by someone who did not write them

## Memory

The machine has 32 GB, 31.2 of them visible to Windows. By default Docker on WSL 2 can use half, near 15.6 GB, and there
is no file here that changes it. These are proposed limits and not measurements.

| Service | Limit |
| --- | ---: |
| kind, with up to 4 pods of 512 MB | 3.0 GB |
| ClickHouse | 4.0 GB |
| Redpanda | 1.5 GB |
| PostgreSQL with pgvector | 1.0 GB |
| Feast | 0.75 GB |
| Redis | 0.5 GB |
| Prometheus | 0.5 GB |
| **Total in Docker** | **11.25 GB** |
| Updaters, ingestion, driver, MLflow and one monitoring job, outside Docker | 4 to 5 GB |

It leaves about 15 GB for Windows and everything else. What does not fit together:

- Training, the database benchmark and the load test run one at a time, and only with what they need
- Kafka never runs together with Redpanda or ClickHouse
- The Argo profile of Phase 5 stays off
- The ClickHouse documentation recommends 32 GB and says that under 16 it needs other settings. So it gets a smaller
  cache, fewer threads, smaller blocks, no system log tables that nobody reads, and a limit for each query. If 4 GB is
  not enough for 10 million events, the report says it before the limit changes
- The disk is measured with 1 million events before the 10 million are loaded

## Decisions for the owner

1. **Newer data for the gates.** ADR-012 asks for it, and the platform has none. Validation already chose the
   thresholds, and the test split was used once. Proposed: a later period from the public Sparkov generator, with its
   seed and settings in the repository, after a test that shows how close it is to the dataset. The other options are to
   go on with validation, which gets less honest with each candidate, or to open the test split again, which breaks a
   rule of the project
2. **How long a label takes.** The dataset does not say. Proposed premises: half of the frauds are known in 7 days and
   95% in 30, the rest up to 60, and a transaction counts as good after 30. Validation has 104 days, so more than that
   leaves little to measure
3. **Losing a prediction event.** Proposed: a buffer in memory, where a kill by force or a long failure of the broker
   loses events, with a count. Writing first in PostgreSQL would lose nothing, but `/predict` would depend on it. For a
   real bank the answer could be the other one
4. **Features inside the event.** Proposed: yes, because the skew cannot be measured without what the model really saw.
   They stay in Redpanda and ClickHouse, with a TTL of 90 days of arrival, and only the monitoring user reads them
5. **A late event in the history of a card.** Proposed: put the event aside, mark the card and go on. The features of
   that card stay incomplete until the history is built again, but the other cards keep working. The other option is to
   stop the partition, as today, which protects one card and stops a quarter of them
6. **Source of the console.** Proposed: exported files, as in F1. They are evidence of what happened, and work with
   everything stopped. A live page needs a read API with its own access rules, which can come later
7. **Embedding model of the incidents.** Proposed: a small open model that runs here on the CPU, by version and
   checksum. The alternative is to wait for the one of MLIncidentEmbed
8. **Size of the phase.** It has 20 tasks, and the exit criterion is met in the 16th. Proposed: keep everything here,
   and close the phase only after task 20. The other option is to move tasks 18 and 19 to Phase 7

## Later, with the incident projects

MLIncidentEmbed and MLIncidentBench are separate projects. Nothing here depends on them, and their integration needs an
ADR. This phase only leaves the borders ready, so that five things never mix:

- **Evidence** is in ClickHouse, and nobody edits it
- **Memory** is in pgvector, and each incident points to its evidence
- **Investigation** is an agent that only reads. It gets a short list of tools with typed parameters, such as the
  summary of a period, one alert or similar incidents. Each tool is a reviewed query with limits of rows, period and
  time, and a user that can only read. It never sends SQL, and every call is in the audit. What it reads is data, never
  an instruction
- **Evaluation** has deterministic checks first, then Jev, then a language model as a judge. Each result stays apart,
  and one that did not run is not a pass. The expected answer of a case never reaches the agent
- **Training** of those models is independent. It gets exported and versioned files, and never a connection to these
  databases

## Risks

- **The size.** Three new services and twenty tasks for one machine. The stops after tasks 5 and 16 exist to cut scope
  with numbers
- **NannyML had no release since July 2025.** Its version resolves with the pandas of the platform, but it never ran
  here. It is used in one job only, and if it fails task 15 replaces it with the same estimate, which is simple for
  calibrated scores
- **The estimate is blind to the worst case.** It assumes that the relation between inputs and fraud did not change,
  which is what a new kind of fraud does. That is why it never justifies retraining alone
- **We inject the drift that we look for.** Finding it shows that the monitor works, not that it would find a real one
- **The labels are too good.** In a real company a declined transaction rarely gets a label. Here the simulator knows all of
  them, so the report also shows the result with only the labels that a company would have
- **Few frauds.** A weekly measure has a wide interval, so a small loss takes weeks to confirm

## What was checked for this plan

On 2026-12-28, by reading the code and the documentation, and resolving versions without installing. Nothing was run:

- `streaming/topics.py` keeps every event for ever, with 4 partitions, and `streaming/updater.py` stops on an older event
- `origin.data` in `evaluation/gates.py` compares the candidate with the current split only, and the champion is scored
  again on the same rows. So newer data needs a new split and no change in a gate
- The API saves no prediction, and `serving` cannot import `streaming` or `monitoring`
- ClickHouse says that a view sees only the inserted block, that a join only notices the table on the left, that replaced
  rows are not guaranteed to be gone, and that repeated inserts are not refused by default outside a replicated table
- NannyML says that its estimate needs calibrated scores and does not work when the relation between inputs and target
  changes
- Prometheus receives OpenTelemetry metrics directly, with an option that is off by default
- Evidently 0.7.23 and NannyML 0.13.1 resolve together with pandas 3.1.2 on Python 3.12
- The Sparkov generator has an MIT license and had no change since June 2022

Not checked: if the generator can continue the same cards after 2020, the real memory of each service, and if Evidently and
NannyML work with pandas 3. Tasks 2, 14, 15 and 16 start with them.

## Not in this phase

- Flink, Spark with Delta, Databricks and object storage. Each needs an ADR, and a measured limit that the current
  pieces do not meet
- Retraining or promotion without a person
- Measured cost of a prediction, runbooks and exercises with people, which are Phase 7
- The investigation agent, its tools and its evaluations
- A live monitoring API, a page for traces, and alerts sent to a phone or a chat
- More than one node or a copy of each database. A lost disk is recovered with a backfill, and only up to what the
  broker keeps
