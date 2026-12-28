# ADR-014: Online serving

Status: proposed
Date: 2026-12-28

## Context

The champion has to answer one transaction at a time, with the thresholds it was approved with. MLflow runs on one machine
and has no permissions. The history of a card comes from Feast, which can be late or down.

## Options

For the model:

1. Read the champion from MLflow when a pod starts. A pod could not start with MLflow down, and two pods could have
   different models after a promotion
2. Put the champion inside the image. A new model needs a new image, and each image has exactly one model

When the history cannot be read:

1. Give a score without the history. It looks normal and is wrong
2. Answer with an error, and the caller decides

For the cluster:

1. The Kubernetes of Docker Desktop. Nothing to install, but it does not run in CI
2. kind with a Helm chart. Two more tools, and the same cluster here and in CI

To run the model:

1. The saved scikit-learn model, as in training
2. The same XGBoost called directly, without the conversions
3. ONNX Runtime, which needs a conversion of the model

## Decision

The owner approved option 2 of the first three on 2026-12-28. This record stays proposed until the tasks of the
[plan](../plans/phase-4.md) measure it.

- **Artifact.** The model comes from MLflow by version and digest, and the build of the image checks the digest. The image is
  always used by its own digest, never by a tag
- **Request.** Transaction id, card, time without time zone, amount, category and both positions. Unknown fields are refused
- **Answer.** Score, decision, both thresholds, model version and digest, request id, if the card is known and the time of
  its latest known transaction
- **Errors.** One format, with a code and a request id, and never a value of the request. 401 without a valid key, 409 for
  a transaction that conflicts with the history, 408 for a request that does not arrive in time, 413 and 422 for
  invalid input
- **429 or 503.** 429 when the caller passes its own limit, and it should slow down. 503 when the service cannot answer,
  because the store is down or late, every connection is busy or the pod is full. A missing history is never
  filled with zero. An unknown card is not an error, it has the features of a new card, as in training
- **Access.** An API key from a secret, and ports open only to this machine
- **Health.** `/healthz` says that the process answers. `/readyz` says that the model is loaded and warm and gives the
  expected score, and fails again when a stop begins. The expected score is the one that a made-up transaction got when
  the model was packed, and it is in the package. The store is not part of it, because every pod would leave at once
  and the caller would lose the clear error
- **Growth.** One process in each pod, and more pods by CPU
- **Runtime.** XGBoost called directly, with one thread. ONNX Runtime passed the first half of its rule, and the benchmark of
  the API decides

### Limits

They are provisional premises for one documented machine, and do not come from a real business.

- **Time.** 95% of the predictions within 50 ms and 99% within 100 ms, measured by the client. After 500 ms it is an error
- **Load.** 50 predictions per second as the normal load and 150 as the peak. Under 0.1% may fail
- **Replacement.** At the normal load, at most 0.1% of the requests fail during a rolling update or a normal removal of a
  pod. After a kill by force at most 1% fail in the next 60 seconds. Lost connections, timeouts and 5xx all count

### Parity

Fixed before any benchmark. A version that fails is not timed.

- The same decision in 100% of the validation rows, and in cases made on purpose: scores around each threshold, missing
  features, valid extremes, and columns in another order or type, which must be refused or give the same result
- Scores within 1e-6 of the saved model, from the raw transaction to the calibrated score
- Numeric features within 1e-9 of their value, and counts, hour, category and missing values equal

### Rule for ONNX Runtime and micro-batching

Each one has to beat the faster XGBoost without it, in every run: at least 20% less CPU for each prediction in its first
benchmark, and at least 10% less P95 in the API. Otherwise it stays out, and the numbers are written here.

### Number of threads

The fewest threads win, unless more of them save at least 5% of the CPU. This was added after the result with 1 CPU, where
two threads of XGBoost looked 1.5% better than one. XGBoost starts no more threads than the CPUs of its container, so
there both are the same work. With 2 CPUs the second thread took from 2 to 4.5 times the CPU.

### Load of the machine during a benchmark

Changed on 2026-12-28 with the approval of the owner. At first the load was read only between the rounds, and one high
reading threw away all of them. The limits are the same, and now each round is judged alone:

- Everything else can use at most a quarter of the CPUs of the machine, 3 of 12 here, and the other containers half of one
- The load is read before and after each round, and every 5 seconds during it. One reading over the limit is enough to throw
  the round away and make it again
- During a round the reading includes the benchmark, so the CPUs that its container can use are taken off. When it uses
  less, the rest of the machine can look up to 1 CPU quieter than it is. The file has the readings as they were
- All the cases of a round run in one container that is ready before the first reading, each in its own process. Starting
  one for each case used 4 to 5 CPUs of the machine, and the benchmark failed because of itself
- Only the load decides, and never the times. A round can be thrown away 3 times, and all of them together 6. After that the
  benchmark fails and writes nothing
- The file has the rounds that were thrown away, with the reason and their readings, but not their times

## Consequences

- A promotion changes nothing in the service until a new image is released, which is Phase 5
- The image holds the model, so it only goes to a registry on this machine
- The limit of each caller is counted by each pod, so with more pods the total is higher
- An updater that is behind gives an old history without an error. The API cannot tell it from a card without new
  transactions. It shows the time of the latest one it knows, and the alarm belongs to Phase 6
- Calling XGBoost directly means repeating the preparation and the calibration, and the parity protects it
- The limit of Phase 3 for Feast stays, under 1% of the reads over 50 ms, and is measured again under this load

## Evidence

The measurements in the [plan of Phase 4](../plans/phase-4.md), and `benchmarks/model.json` for the model alone:

- With the 1 CPU of a pod, XGBoost called directly uses 10% of the CPU of the saved model, with exactly the same scores
- ONNX Runtime saves from 31% to 46% of that. The usual converter changed the decision of one validation row, because it adds
  the base score after the trees and XGBoost starts from it. The one in `tools/onnx_trees.py` keeps the order

Tasks 6 to 9 will confirm or refute the rest.
