# ADR-016: Cost of a prediction

Status: proposed
Date: 2026-12-28

## Context

The cost of a wrong decision has its premises in [ADR-004](004-decision-thresholds-and-costs.md). A prediction also uses CPU
and memory, but the platform runs on one machine without a bill ([ADR-008](008-local-first.md)), so no price exists here.
Two pods without traffic use almost nothing and are still reserved.

## Options

For the money:

1. Only the resources. Honest, but hard to compare with the cost of a fraud
2. The resources, and one amount of money with a simulated price
3. The price list of a cloud. It has a source, but describes machines where nothing was measured

For the resources:

1. Only what is used. It hides the pods that wait for traffic
2. Used and reserved, side by side, with the money from the reserved

For the services around the API:

1. Leave them out. Every prediction reads a history that they keep, so the cost would look lower than it is
2. Count all of them, in two groups

## Decision

Option 2 in the three.

- **Unit.** 1,000 predictions answered in time and correctly. The ones that failed used resources too, so their cost falls on
  the others. Without any answer there is no cost, and not zero
- **Groups.** *Answer* has the pods of the API, Feast and Redis. *History* has Redpanda and the updater, which work for each
  new transaction, and not for each prediction. Both are shown, and the money is the sum of the two
- **Left out.** The client of the benchmark, Kubernetes, MLflow, training, the console, disk, network and people
- **Load.** Every result comes with its load, at least the normal one and the peak of [ADR-014](014-online-serving.md)
- **Never added.** This cost and the one of the decisions are shown side by side, and never as one total

For each group, with the time in hours:

    CPU hours of 1,000 = CPUs of all its pods and services x hours / predictions x 1,000
    GiB hours of 1,000 = the same with the memory
    money of 1,000     = CPU hours x price of a CPU hour + GiB hours x price of a GiB hour

With automatic scaling, the CPUs and the memory are the average over the time. Used memory is the peak, because the benchmark
records only that, so it is an upper limit.

### Where each value comes from

| Value | Origin |
| --- | --- |
| Predictions, time, CPU and memory used | Measured, by task 3 of the [plan](../plans/phase-7.md) |
| 250m of CPU and 384 Mi for each pod | Setting of the chart, not a premise |
| 0.05 for a CPU hour | **Premise.** A round number, without a source |
| 0.005 for a GiB hour | **Premise.** A tenth of the CPU, without a source |
| Feast, 2 CPUs and 1 GiB | **Premise.** Its limits in the benchmarks. `compose.yaml` reserves nothing |
| Redis, 0.5 CPU and 0.5 GiB | **Premise.** The same |
| Redpanda, 1 CPU and 1 GiB | **Premise.** The size that `compose.yaml` gives to the broker |
| Updater, 0.25 CPU and 0.375 GiB | **Premise.** The same as one pod of the API. It runs outside a container |

The premises are in `configs/prediction-cost.yaml`, and the code has no default for them. The prices use the currency of the
dataset. The owner approved the prices and the reservations on 2026-12-28 as **provisional hypotheses of the simulation. They
have no source, and are not market prices or measured use.** Where a reservation repeats a setting of this repository, that
setting was also a choice. Every report that uses them says so.

Task 3 of the [plan](../plans/phase-7.md) reviews the reservations with the measured use, Feast first. Its 2 CPUs are the
limit of a benchmark, and almost half of the CPU in the example below. A change needs the approval of the owner again.

### Example

An hour at 50 predictions per second has 180,000 predictions. The two pods reserve 0.5 CPU and 0.75 GiB:

| | CPUs | GiB |
| --- | --- | --- |
| Answer | 0.5 + 2 + 0.5 = 3 | 0.75 + 1 + 0.5 = 2.25 |
| History | 1 + 0.25 = 1.25 | 1 + 0.375 = 1.375 |
| Total | 4.25 | 3.625 |

The hour costs 4.25 x 0.05 + 3.625 x 0.005 = 0.230625, and 1,000 predictions cost 0.230625 / 180 = 0.00128125.

At 150 per second with four pods, the total is 4.75 CPUs and 4.375 GiB. The hour costs 0.259375, and 1,000 predictions cost
0.259375 / 540 = 0.00048. The load is assumed here. This is an example of the formula, and not a result.

## Consequences

- The load changes the cost more than the code does. A quiet service is the most expensive one for each prediction
- Feast reserves more CPU than any other service, so the total depends on a value that was not measured
- The amounts are far below one cent, so the report cannot round them to two decimals
- Other prices or reservations change the money, and never the measured resources next to it
- On one machine the services share the CPUs, so what is reserved says what it would keep, and not what it blocked

## Evidence

`tests/unit/test_prediction_cost.py` compares the formula with the example, refuses each missing premise and checks that the
reservations still agree with the files they come from. `tools/prediction_resources.py` applies it to the load test in the
cluster. Nothing was measured yet.
Tasks 3 and 9 of the [plan](../plans/phase-7.md) will confirm or change this record.
