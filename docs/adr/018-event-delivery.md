# ADR-018: Delivery of events

Status: proposed
Date: 2026-12-28

## Context

Predictions and labels will travel through the broker, as the transactions already do
([ADR-011](011-redpanda-event-streaming.md)). Events can be repeated, late, changed or lost. Today an event older than
the history of its card stops the whole partition ([ADR-010](010-feast-feature-store.md)), which protects one card and
stops a quarter of them.

## Options

To send a prediction:

1. Send it before the answer. Nothing is lost, and `/predict` depends on the broker
2. Write it in PostgreSQL first, and send it from there. Nothing is lost, and `/predict` depends on PostgreSQL
3. A small buffer in memory, sent by another thread. `/predict` depends on nothing, and a kill loses what is in the buffer

For an event that arrives late:

1. Stop the partition, as today
2. Skip it. The next features of that card would be wrong, and nobody would know
3. Accept it up to a limit, in its right place, and put the others in quarantine

## Decision

The owner approved option 3 of both on 2026-12-28. This record stays proposed until the tasks of the
[plan](../plans/phase-6.md) measure it.

- **At least once, with an effect that happens once.** Every event has an id. The same id with the same content changes
  nothing, and with other content it goes to the quarantine. No document says "exactly once" about a path without a test
  that kills it at each step
- **Contracts.** A new module, `events`, has the events of transactions, predictions and labels. It imports only
  `features`, because `serving` cannot import `streaming`. A new version can add an optional field, and anything else is
  a new topic
- **Three clocks.** The time of the event and the time a label is known are simulated. The time of arrival is real.
  Features, cohorts and aggregates use the time of the event. Retention uses the arrival
- **Lost predictions are counted.** A full buffer drops the event and counts it. After a kill, the gaps in the sequence of
  each process give the number, except for its last events
- **Limits.** Also provisional, for one machine. At the normal load 95% of the events are in ClickHouse within 60 seconds.
  Events and telemetry add at most 5% to the CPU of a prediction and 2 ms to its P95. After a failure, ingestion reads at
  least 150 events per second. No event that the broker confirmed is missing

### Late events

The limits are provisional, in simulated time.

| Event | What happens |
| --- | --- |
| Up to 24 hours older than the latest of its card | It goes into its place in the history |
| Older than that | Quarantine, and the card is marked |
| More than 5 minutes ahead of the clock of the replay | Quarantine, or every next event would look late |

- The history of a card keeps 24 hours more than its longest window, so an accepted event has everything it needs
- The event in quarantine and its offset are in one Kafka transaction, so the partition goes on without losing it
- A person releases or refuses it, with a record in the audit. To release, the owner of the partition builds the history
  of that card again from the topic and changes it in one write. Doing it twice gives the same history
- Predictions already made keep the features that the model saw. The ones that a late event would have changed are marked,
  and count as training-serving skew
- An affected day is calculated again from the unique events. An official result gets a new version next to the old one
- An event that cannot be read is another case. It goes to a topic of dead letters, with the reason and no value in the
  log

## Consequences

- A kill by force, or a long failure of the broker, loses predictions. A real bank could need option 2
- The features of a marked card are incomplete until the quarantine is solved. The other cards go on
- Three tests of Phase 3 expect an older event to be refused. Over the limit it still never reaches the history. The plan
  has what each test keeps, and ADR-010 changes in the same pull request as the code
- The API still answers 409 to a transaction older than the history
- The features travel inside the event, because the skew cannot be measured without what the model saw. Only the
  monitoring user reads them

## Evidence

Nothing was measured yet. Two facts were read in the code: `features/history.py` refuses an older event, and the version
of a history in `features/online_store.py` counts the writes, so the store does not refuse one put in the middle. These
tasks of the plan prove each rule:

- Tasks 3 and 11, the contracts, also against Apache Kafka
- Task 6, the buffer, the lost events and the time that it adds
- Tasks 8 and 9, kills at each step, repetitions and a replay done twice
- Tasks 10 and 12, late events in the histories and in the aggregates
- Task 17, the failures under load
