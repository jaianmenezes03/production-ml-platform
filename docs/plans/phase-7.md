# Phase 7: cost and reliability

Goal: the cost of false positives, false negatives and each prediction is reported from measured runs, and the incident
exercises have runbooks.
Paths start at the root of the repository.

## What is defined and what is proposed

**Defined.** Only the goal above, which is the exit criterion of the [roadmap](../ROADMAP.md). The cost of a wrong decision
comes from the premises of [ADR-004](../adr/004-decision-thresholds-and-costs.md). F4 and F5 of the [console](console.md)
wait for the measured cost and for the exercises.

**Approved.** Everything else in this file: the tasks, the list of incidents, the format of the files and the order. The
owner approved the plan on 2026-12-28. A new premise still needs its own approval.

## Two costs that are never mixed

- **Cost of the decisions.** Missed fraud, declined good transactions and reviews. The decisions are measured, and the price
  of each mistake is a simulated premise. Reviews are a third part, and not a false positive or a false negative
- **Cost of a prediction.** The CPU and memory that it uses are measured. A price for them does not exist here, because the
  platform runs on one machine without a bill ([ADR-008](../adr/008-local-first.md)). Any amount of money needs a new premise

## Tasks

- [x] **1. Decision on the cost of a prediction.** `docs/adr/`, `configs/`. An ADR, with the next free number, that says what
  is counted, for how much load, and if it gets a price. It separates what a pod uses from what it reserves, because two
  pods without traffic still cost, and says which part of Redis, Feast, Redpanda and the updaters enters.
  Check: every value is marked as measured or as a premise, and the owner approved each premise. An example worked out by
  hand gives the same result as the formula. A missing premise is an error, and never a default.
  Evidence: [ADR-016](../adr/016-cost-of-a-prediction.md), `configs/prediction-cost.yaml` and
  `tests/unit/test_prediction_cost.py`, which has the example and each missing premise. On 2026-12-28 the owner approved the
  two prices and the four reservations as provisional hypotheses, without a source. Task 3 reviews them.
- [ ] **2. Cost of the decisions of a run.** `src/fraud_platform/evaluation/`, `src/fraud_platform/monitoring/`. From the
  predictions that the service gave and the labels that Phase 6 joins to them, the cost of false negatives, false positives
  and reviews, in total and for 1,000 transactions, with the scenarios of ADR-004. It uses `decision_cost`, and no second
  formula.
  Check: with every label known, the result is the one of the batch on the same rows. A label is not used before its
  confirmation time, and the share still unknown is next to the cost. Without labels there is no cost, and not zero. A
  prediction repeated or without a decision is refused. The test split stays closed.
- [ ] **3. Resources of a prediction.** `tools/`, `benchmarks/`. From the result of task 9 of [Phase 4](phase-4.md), the CPU
  and memory of 1,000 predictions, used and reserved, at the normal load and at the peak of
  [ADR-014](../adr/014-online-serving.md). If that file does not have the services of the stack, a new run measures them.
  It also compares the reservations of [ADR-016](../adr/016-cost-of-a-prediction.md) with the measured use, Feast first.
  Check: the numbers can be calculated again from the file. Every run is kept, with its spread. The reserved cost at the
  normal load is higher than at the peak, or the report explains why.
  So far: `tools/prediction_resources.py` and `tests/unit/test_prediction_resources.py`, with made-up numbers. The load test of
  task 9 of Phase 4 now also records Feast, Redis and the number of pods, so one official run is enough for both. There is no
  result yet. The use of Redpanda and the updater has to be measured apart, because the load test does not run them.
- [ ] **4. Cost report.** `tools/`, `docs/model-card.md`. One command joins tasks 2 and 3 in a JSON file with a version of the
  format, commit, model digest, run, period, load, machine and premises. The model card gets a section with it.
  Check: a test compares each number of the model card with the file. The two costs are never added unless task 1 allows
  it. The file has only aggregates, without a card or a transaction. It is the source that F4 of the console reads.
- [x] **5. Runbooks and exercises.** `docs/runbooks/`, `tools/`, `tests/`. The format of a runbook: symptom, how to confirm,
  effect on the answers, steps, how to know that it ended, and what never to do. An exercise causes the failure on a private
  copy of the stack or in a namespace of its own, and records the times of failure, detection and recovery.
  Check: an exercise refuses to run on the shared stack or on the main namespace. If it stops halfway, what it created
  is removed, and the record says that it did not finish. The first runbook is followed as written, with one real failure.
  Evidence: `tools/exercise.py`, the [runbooks](../runbooks/README.md) and `tests/unit/test_exercise.py`, with a failure at
  each step. In CI, `tests/stack/test_store_exercise.py` kills one exercise halfway, and the next one removes what it left and
  recovers from a Redis that was killed. `tests/cluster/test_own_namespace.py` has the namespace. The API and the load are
  not part of it, and come in task 6.
- [x] **6. Incidents of the service.** `docs/runbooks/`, `tools/`, `tests/cluster/`. Three exercises under the normal load: the store is
  down, a pod is killed by force, and a wrong version is released.
  Check: each symptom is seen from outside, by the client or an alarm, before anyone looks at the cause. Wrong answers and
  errors are counted by the client. After the steps the release check of [Phase 5](phase-5.md) says `good`.
  Evidence: `tools/exercise_service.py` and `tests/cluster/test_service_exercises.py`, in the CI job `incidents` on 2026-12-29,
  with the small model and 50 predictions per second. The release check said `good` after each one. With the store down
  the client had 162 errors and the last one after 4.2 s. The killed pod lost 4 calls, in 0.4 s. Neither gave a wrong answer. The
  wrong version gave 476 wrong answers and no error, until 21.3 s after its release began. The service had 4 seconds for each
  answer there, and not the default of 0.5. This was not run with the packed champion.
- [ ] **7. Incidents of the features.** `docs/runbooks/`, `tests/stack/`. Three exercises: a stopped updater, which leaves old
  histories without any error, the broker down, and a store that lost a history. The last one needs the store built again from
  the splits, because [ADR-010](../adr/010-feast-feature-store.md) forbids starting the updater again on the same data.
  Check: the stopped updater is noticed by the alarm of Phase 6, and not by a person. After each recovery the
  histories of the cards used are equal to the batch. Following the wrong step of the runbook on purpose is noticed too.
- [ ] **8. Incidents of the model.** `docs/runbooks/`, `tests/`. Two exercises: drift found and no candidate that passes the
  gates, and MLflow down.
  Check: in the first, the champion stays and the runbook says who decides and with which numbers. In the second, the
  service goes on answering, a release or a promotion fails with a clear error, and nothing is left halfway.
  Done so far: the second one. `tests/unit/test_mlflow_outage.py` loses a real server at each request of a promotion, a
  package and a release. `tools/exercise_mlflow.py` follows [its runbook](../runbooks/mlflow-down.md) with the service under
  the normal load, in the CI job `incidents`. There, on 2026-12-29 and with a small model, the callers got 855 right answers
  and no error or wrong one. The champion was shown again 13.0 s after the failure, by a command that already knew the cause.
  The first one waits for the drift and the retraining of Phase 6.
- [ ] **9. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. Accept or change the ADR of task 1, and point
  the exit criterion of the roadmap to the report and to the records.
  Check: someone who did not write the runbooks recovers one incident of each group with only the text, and what was
  missing in it is corrected. Every command runs as written from a clean clone.

## Order

1. Task 1 first. It needs only the approval of the owner.
2. Tasks 2 and 3, side by side, then 4. This is the first half of the exit criterion.
3. Task 5, then 6, 7 and 8. They use the same machine and measure times, so they run one at a time.
4. Task 9.

What each one waits for:

- Task 2 waits for the saved predictions and the delayed labels of Phase 6
- Task 3 waits for task 9 of Phase 4
- Task 6 waits for the release and the rollback of Phase 5
- Tasks 7 and 8 wait for the alarms, the drift and the retraining of Phase 6

Tasks that change the tool settings or a workflow wait for the owner to add `gate-change`.

## Decisions for the owner

1. **Price of a prediction.** Proposed: report the resources first, and one amount of money with a simulated price for a CPU
   hour and a GB hour, marked as a premise like the ones of ADR-004. The other options are resources only, which is
   honest but hard to compare with the cost of a fraud, or the price list of a cloud, which has a source but describes
   machines where nothing was measured
2. **Reserved or used.** Proposed: show both, and use the reserved one for the amount of money, because an idle pod is paid
   too. The price is that the result depends on the load, so it always comes with it
3. **Which run is measured.** Proposed: a replay of the validation split through the service. Its thresholds were chosen on
   the same rows, so the cost looks lower than it would be on new data, and the report says it. The test split was used once
   and stays closed. If Phase 6 brings newer data, it is used in its place
4. **List of incidents.** Proposed: the eight of tasks 6 to 8. Each one can already happen with the design of today or of
   the open phases. An exercise without a runbook does not count, and neither does a runbook without an exercise

## Risks

- **Simulated premises look like results.** A cost with two decimals seems precise. Each report shows the premises next to
  the total, and the scenarios
- **One machine.** The resources of a prediction describe a Ryzen 5 7535HS with Docker Desktop, and not a server
- **The one who causes the failure knows the cause.** Times of detection and recovery are better than in a real incident.
  Task 9 uses another person, and the records say who knew
- **Phase 6 can change this plan.** Its plan was not on `main` when this one was written, so nothing here names its
  files or its alarms

## What was checked for this plan

On 2026-12-28, by reading the code and the documents. Nothing was run:

- `decision_cost` in `evaluation/cost.py` already gives false negatives, false positives and reviews apart. Its false
  negatives include the frauds that a review is expected to miss, so the report has to say it
- `src/fraud_platform/monitoring/` is empty, and the API saves no prediction. Its log has the route, status, caller and time,
  and no score or decision. So today no cost can come from what the service answered
- `benchmarks/model.json` has the CPU seconds of a prediction and the peak of memory, for the model alone with 1 CPU. It has
  neither the API nor the pods
- The chart reserves 250m of CPU and 384 Mi for each pod, with two to four pods
- There are tests, but no runbook, for some of these failures. `tests/stack/test_store_outage.py` stops Redis and Feast,
  `tests/stack/test_feature_reliability.py` has the stopped updater, and `tests/cluster/test_cluster.py` has the wrong store
  address and the wrong thresholds. Tasks 6 and 7 start from them

## Not in this phase

- The reliability extension that F5 and F6 of the console wait for. It is not in this repository and has no approved plan
- The pages of cost and incidents, which are F4 and F5 of the console
- New premises for the cost of a wrong decision, or other thresholds. Both belong to ADR-004
- A bill, a budget or a price of a real cloud. The cloud profiles are after Phase 8
- People on call, paging and a promised level of service. One local machine has none of them
