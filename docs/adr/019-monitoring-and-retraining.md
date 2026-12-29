# ADR-019: Monitoring and retraining

Status: proposed
Date: 2026-12-28

## Context

Fraud is confirmed days after a transaction. Until then nobody knows if a decision was right, and a wrong reading of that
silence would make the model look better than it is. The validation split already chose the thresholds, the test split
was used once, and [ADR-012](012-model-promotion.md) asks for newer data.

## Options

For a transaction without a label:

1. Count it as good after a few days. Results come early, and late frauds count as right decisions
2. Keep it pending until every label had time to arrive. Results come late, and nothing is counted by mistake

To start a retraining:

1. When the inputs drift. Inputs can change without any loss
2. When a loss is confirmed by labels, or a person asks for it, always with approval

For newer data:

1. Go on with validation. It gets less honest with each candidate
2. Open the test split again. It breaks a rule of the project
3. A later synthetic period, from the same public generator

## Decision

The owner approved keeping it pending, the confirmed loss and the later synthetic period on 2026-12-28. This record stays
proposed until the tasks of the [plan](../plans/phase-6.md) measure it.

### Labels

Half of the frauds are confirmed within 7 days, 95% within 30 and all within 60. **These are hypotheses of the simulation.
They are not real statistics of the financial sector.**

Also as hypotheses, approved by the owner on 2026-12-29, 5% of the labels arrive twice, 5% arrive up to 10 days late and 1% of
the frauds are taken back and given again. All of them, with the seed, are in `configs/labels.yaml` under one version, and
every saved result has that version.

| State | When |
| --- | --- |
| `pending` | No fraud was confirmed, and the cohort is not mature |
| `confirmed_fraud` | A label confirmed it, at any age |
| `matured_legitimate` | The cohort is mature and no fraud was confirmed |

- **Mature cohort.** The transactions of one day, 60 days after the last of them, with the labels read up to that moment
  and no event in quarantine
- **Official numbers use only mature cohorts.** That is performance, cost, training of candidates and promotion
- **Provisional results** are kept and shown apart, with the share of transactions that are no longer pending. Without
  that share they are refused. They have no precision, PR-AUC or total cost, which need good transactions
- **Estimates.** NannyML estimates the open cohorts where its assumptions hold. Each estimate is compared with the
  observed value when the cohort matures

### Retraining and promotion

- **Drift alone never justifies retraining.** Drift, an estimate or a provisional loss opens an investigation
- **A request** needs a confirmed loss in a mature cohort, or a person who asks. A person always approves it
- **The limits of ADR-012 do not change in this phase.** There is one more gate, which blocks a candidate trained or
  measured with a cohort that is not mature. No gate looks at that today

### Newer data

- From 2021-01-01 to 2022-12-31, with new cards, after everything in the first dataset. The old cards would need the test
  split as their history
- Stable scenarios, and scenarios with a controlled drift of known date and size. Monitoring cannot read the answers
- The seeds, the commit of the generator, the settings and the checksums are versioned
- **The original test split stays frozen.** It is not opened, replayed, used as history or as a reference
- **Every result can be traced** to its commit, run, data, seeds and version of the label policy

## Consequences

- An official loss is seen at least 60 days after it happens. A bad model can be in use for that long
- An estimate assumes that the relation between inputs and fraud did not change. A new kind of fraud breaks that, so it
  can miss the worst case
- The new period comes from the same simulator. It shows if the platform reacts well, not how a model gets old with real
  customers
- Finding a drift that we put there does not show that a real one would be found
- The simulator knows every label. In a real company a declined transaction rarely gets one

## Evidence

Nothing was measured yet. In the code of the generator, at commit `b5eb45c`, the seed does not reach the transactions, the
work is divided by the number of CPUs, and each run gives a card at most one episode of fraud. So a command of this
project has to fix the seeds, and the period has the length of the first dataset. These tasks of the plan prove each rule:

- Task 21, the new period, its seeds and the frozen test split
- Task 7, the delays and the three states
- Task 14, false alarms on the stable scenarios, and the drift that is found
- Task 15, official, provisional and estimated results
- Task 16, requests, the new gate and the limits of ADR-012
- Task 20, that every number leads to its run, data and commit
