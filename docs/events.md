# Events

What travels through Redpanda, and how it can change. The rules come from [ADR-018](adr/018-event-delivery.md). The code
is in `src/fraud_platform/events/`, and it imports only `features`, so the service and the streaming can share it.

| Contract | Says | Id | Schema |
| --- | --- | --- | --- |
| Transactions | One transaction, without its label | `trans_num` | [version 2](../src/fraud_platform/events/schemas/transactions/v2.json) |
| Predictions | The score, what decided it and the features that the model saw | `request_id` | [version 1](../src/fraud_platform/events/schemas/predictions/v1.json) |
| Labels | A fraud was confirmed, or a confirmation was taken back | `transaction_id` with `revision` | [version 1](../src/fraud_platform/events/schemas/labels/v1.json) |

No service sends predictions or labels yet. Tasks 6 and 9 of [Phase 6](plans/phase-6.md) do it.

## Simulated labels

`streaming/labels.py` gives each fraud its labels, and `monitoring/labels.py` says what was known about a transaction at a
moment. Both read `configs/labels.yaml`. **Every number in it is a hypothesis of the simulation**, and not a statistic of
the financial sector.

- The delays come from the seed and the id of the transaction, so fewer cards get the same labels as the whole period
- 5% of the labels arrive twice, 5% arrive late, by up to 10 days, and 1% of the frauds are taken back and given again.
  The owner approved these hypotheses on 2026-12-29
- The version of the policy covers the whole file, with the seed. `KnownLabels` has it as `policy_version`, and every saved
  result has to keep it. Any change in the file needs a new version
- A corrected fraud ends confirmed, because the data says that it is a fraud
- An official number takes its labels from `KnownLabels.official`, which refuses any row of a cohort that is not mature

## Fields that every event has

- **When it happened**, on the clock of the data and without time zone. A label has two of them, `occurred_at` for the
  confirmation and `known_at` for its arrival, which can be later. Nothing may use a label before `known_at`
- **`sent_at`**, on a real clock in UTC. Sending again can change it, so two events have the same content when everything
  but `version`, `sent_at` and `producer` is equal
- **`producer`**, the program that sent it. A prediction also has the `process_id` and a `sequence` from 1, so a gap in one
  process is a lost event
- **`version`** of the contract

Transactions of Phase 3 are version 1. They have none of the last three, and their bytes did not change. Version 2 has the
three together. Both have the same features.

## What is refused

A missing, unknown or repeated field, a wrong type, a value outside of its limits, NaN and infinity. The error has the name
of the field and never its value. Some rules are only in the code, because JSON Schema cannot say them:

- An amount needs its decimal point, so 1 is refused. A count or an id cannot have one, so 1.0 is refused
- A date has to exist, and `known_at` is never before `occurred_at`

Very large amounts can make the sum of a card infinite. A prediction with it cannot be an event, and counts as lost.

## Changing a contract

A new version can add an optional field. To remove, rename or change a field, or to make one required, use a new topic with
a contract of its own.

1. Add the field and raise the version in `events/versions.py`. The code goes on accepting the earlier versions
2. Run `uv run python -m fraud_platform.events.versions`. It writes the file of the new version, and refuses a change that
   needs a new topic. It never writes over a published file
3. Release the programs that read before the ones that write, because an older reader refuses a field that it does not know

`tests/unit/test_event_contracts.py` compares every version with the one before it. It also has one event of each version,
written by hand, that always has to be read.
