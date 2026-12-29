# Phase 4: serving and Kubernetes

Goal: the service rejects invalid requests, survives pod replacement and scales under a reproducible load test.
The design and its limits are in [ADR-014](../adr/014-online-serving.md). The owner approved them on 2026-12-28, and
task 10 confirms or changes them with the results.
Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [x] **1. Model package.** `registry/package.py`, `registry/pack.py`, `registry/policy.py`, `pyproject.toml`. A command
  takes a version and its digest, downloads it from MLflow and writes a folder with the model, digest, run, commit,
  columns and thresholds. The package is read without MLflow.
  Check: the scores are equal to the champion on validation rows. Another digest, a changed file, a missing threshold and
  a version that is not the champion are refused. Reading the package never imports MLflow.
  Evidence: `tests/unit/test_package.py`, `tests/unit/test_policy.py` and `tests/unit/test_champion.py`. On 2026-12-28 the
  champion was packed from the real store. On the 277,859 validation rows its scores were exactly equal to the ones of
  the registry, and every decision was the one of `evaluation`. Another digest and another version were refused.
- [x] **2. Prediction.** `serving/prediction.py`. From a transaction, the history of its card and the package to a score and
  a decision. The features come from the code of the batch, and the model is called as in training. This is the
  reference for every faster version.
  Check: scores and decisions are equal to the batch on validation rows, also at each threshold, one step of a float
  around it, and with a decision turned off. Columns in another order or type are refused.
  Evidence: `tests/unit/test_prediction.py`. On 2026-12-28 the packed champion predicted the 277,859 validation rows one by
  one, each with the history of its card. Every feature, score and decision was exactly the one of the batch, also on the
  two rows whose scores are the thresholds. This was on Windows and without the store, which is task 7. A logistic
  regression rounds one row and many rows differently, by up to 2e-16 in the test, so a score equal to a threshold could
  get another decision. It matters only if one becomes the champion.
- [x] **3. HTTP API.** `serving/`, `registry/reference.py`, `registry/package.py`, `registry/pack.py`, `pyproject.toml`,
  `docs/prediction-api.md`. The prediction,
  `/healthz` and `/readyz`, with the key, limits and errors of ADR-014. The service loads the model and warms up before it
  is ready, and on a stop it finishes what it accepted. The OpenAPI file is committed for F2 of the
  [console](console.md).
  Check: real requests against the running service, one for each kind of error, and 429 and 503 each with its own cause.
  No answer or log has a value of the request. `/readyz` fails until the warm-up ends. The times of loading and warm-up are
  logged. A stop during a request still answers it.
  Evidence: `tests/unit/test_api.py` sends real requests to the running service, with a small server in the place of
  Feast. On 2026-12-28 the packed champion also answered with the real Feast and the histories of Phase 3, for a known
  card, a new one, a conflict and each invalid request. It was ready 3.8 s after the start, 1.4 of them to load and 1.1
  to warm up. This was on Windows with one client, and the times under load belong to tasks 6 and 9. The package now also
  has the score of a made-up transaction, because `/readyz` needs an expected one. The time limit does not cover slow
  headers, and a request that is not valid HTTP gets a plain 400 from the server.
- [x] **4. Image.** `serving/Dockerfile`, `pyproject.toml`, `tests/stack/test_image.py`. Only what serving needs, from the
  same lock file, with a user that is not root and a read-only disk. The build receives the digest of the model and
  compares it with the package. CI uses a small model trained on made-up rows, because the real one is never committed.
  Check: a build with another digest fails. The image has no MLflow, training code or data, and answers a prediction.
  Evidence: `tests/stack/test_image.py` builds the image with a small model and runs it in front of the real Feast. It is in
  the CI job of the stack, so the workflow did not change. On 2026-12-28 the image with the packed champion answered from
  a read-only disk, without root or any capability, and stopped with exit code 0. It was ready 2.3 s after the start. On
  1,500 validation rows, each with its earlier transactions of that split, it made the same decisions as this Windows
  machine. Scores differed by at most 3e-20 and features by 2e-13 of their value. The rest of the rows belongs to task 7.
- [x] **5. Model benchmark, level 1.** `tools/`, `benchmarks/`, `serving/prediction.py`, `pyproject.toml`. Inside the image, only the model.
  First make the native XGBoost faster, with `inplace_predict`, controlled threads, fewer conversions and the number of
  predictions at once in each process. Only then compare the reference, the faster XGBoost and ONNX Runtime, each with its
  best number of threads.
  Check: each one passes the parity of ADR-014 before it is timed. ONNX Runtime enters only by the rule of ADR-014.
  Evidence: `benchmarks/model.json`, `tests/unit/test_benchmarks.py` and `tests/unit/test_prediction.py`. On 2026-12-28,
  inside the image, XGBoost and ONNX Runtime gave exactly the scores of the saved model on the 277,859 validation rows and
  on 114 made-up extremes, with one and two threads. With the 1 CPU and 512 MB of a pod and one client, the CPU of a score
  went from 2.7 ms to 0.26 ms with XGBoost called directly, which the service now uses, and to 0.15 ms with ONNX Runtime.
  Both use one thread, by the rule of ADR-014. ONNX Runtime saved from 31% to 46% of the CPU in every run, so it passes
  the first half of its rule and goes on to task 6. It stays out of the service until then. The three rounds were quiet
  and none was thrown away. `benchmarks/model-2-cpus.json` is extra, with 2 CPUs. It names a commit from before a rebase.
- [~] **6. Service benchmark, level 2.** `tools/`, `benchmarks/`. The API with validation, features, prediction and decision,
  and the time of each part. Micro-batching is tried here, and stays out unless it passes the same rule.
  Check: the parts add up to the total within 5%, and the parity passes through the API.
  So far: `tools/benchmark_service.py` and `tests/unit/test_service_benchmark.py`. On 2026-12-28 XGBoost, ONNX Runtime and
  two forms of micro-batching gave the decisions of the batch through the API, on the 1,000 rows of level 1 and the 100
  closest to each threshold. There are no official times yet. The first official run stopped before its first round,
  because one `docker stats` failed for a reason that was not found. A failed reading is now made again. The run with
  the 1 CPU of a pod waits for a time when nothing else uses the machine, and nothing enters the service before it.
- [x] **7. Feature reliability.** `tests/stack/`. The whole path, on a private copy of the stack with the training
  histories.
  Check: the first validation transaction of each card, and every one of a few cards while an updater runs, get the
  features, score and decision of the batch. There is one test for each case: Redis down, Feast down or late, a history
  left behind by a stopped updater, an unknown card, a transaction out of order and every connection busy. None of them
  uses a later transaction or fills a missing history with zero.
  Evidence: `tests/stack/test_feature_reliability.py`, with made-up rows in CI. On 2026-12-28 it also ran with the packed
  champion and the real splits. The first validation transaction of the 919 cards, and the 1,035 of three cards while an
  updater ran, got exactly the features, scores and decisions of the batch. An empty history would have changed 907 of the
  919 scores, and zeros in the place of missing values 828. The other validation rows did not go through the whole path.
  To repeat it, set `FRAUD_TEST_PACKAGE` and `FRAUD_TEST_SPLITS` to the two folders. It runs the service in the
  process of the test, and not from its image.
- [x] **8. Cluster.** `deploy/`, `.github/workflows/ci.yml`. kind and Helm, with their versions in the repository and checked
  by the commands. A Helm chart with two pods or more, the image by digest from a local registry, probes, CPU and memory
  limits, the key in a secret and automatic scaling. `enableServiceLinks` has to be off, because the variables that
  Kubernetes adds for a service called `fraud-api` would be refused as unknown settings. Redis and Feast stay in `compose.yaml`.
  Check: from a clean clone the documented commands bring the service up, in CI too. A pod gets no request before its
  warm-up ends, shown by a slow one, and a pod with a broken package never gets any.
  Evidence: `tests/cluster/test_cluster.py`, which deploys a small model with the documented command and has its own CI
  job. Pods reach Feast because the node joins the network of the stack, so Redis and Feast stay in `compose.yaml`. On
  2026-12-28, on Windows, every prediction made during a change to pods with 10 more seconds of warm-up, and during one to
  a broken package, was answered with 200. The packed champion ran in two pods with the default settings and answered 200
  of 200 predictions, from one client. This is not a load test, and scaling was only seen reading the CPU, not adding pods.
  Both belong to task 9.
- [~] **9. Load and replacement, level 3.** `tests/load/`, `benchmarks/`, `configs/serving.yaml`. k6 from a pinned image
  against the cluster, with one fixed pod, with more pods and with automatic scaling. A rolling update and the removal of
  pods happen during the load.
  Check: the limits of ADR-014 hold with scaling and fail with one pod. The errors of a rolling update, of a normal
  removal and of a kill by force are counted by the client and stay under their limits.
  So far: `tools/benchmark_cluster.py`, `configs/serving.yaml` and `tests/load/`. The test in CI updates, removes and kills
  pods of a small model during a load of 10 predictions per second. There are no official times yet, so no limit was
  confirmed. The run waits for the same quiet machine as task 6.
- [ ] **10. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. Confirm or change ADR-014, and review
  ADR-003 and ADR-010.
  Check: every command runs as written from a clean clone, and each decision points to its measurement.

## Rules of the benchmarks

- The three levels use the same machine, CPU limit, rows and profile of load. The rows come from validation, never from
  the test split
- Each result has P50, P95, P99, requests per second, CPU, memory, CPU seconds for each prediction, timeouts, errors and
  rejections. Level 3 adds the requests per second of each pod and the resources for 1,000 predictions
- Results are JSON files in `benchmarks/`, with a version of the format, commit, digests, machine, limits and load. A test
  checks the format, and the console reads them later
- Each case runs at least three times in alternating order, and the file keeps every run

## Order

1. Tasks 1 to 4, one after the other. Each one uses the one before.
2. Tasks 5 and 7, side by side, then 6.
3. Tasks 8, 9 and 10, one after the other.

Tasks that change the tool settings or a workflow wait for the owner to add `gate-change`.

## What was checked for this plan

On 2026-12-28, on a Ryzen 5 7535HS with Windows, with the real champion and the histories left by the replay of Phase 3.
There was no HTTP service or container yet:

- With one client, 2,000 predictions had a median of 13.8 ms and a p99 of 18.4 ms. The medians were 5.7 ms for the read
  through Feast, 4.4 ms for the features and 3.8 ms for the score.
- Four threads in one process made 77 predictions per second, about the same as one client, and the p99 went to 92 ms.
- One prediction took 163 ms, 152 of them in the score. In a new run of 4,000 scores the longest took 138 ms, and 134 of
  them were a full garbage collection of Python. After `gc.freeze()` the longest was 7.3 ms. The warm-up of task 3 has
  to do it, and tasks 5 and 6 confirm it in the service.
- The first score of a process took 46 ms, against a median of 3 ms, so a warm-up is needed.
- `inplace_predict` alone had a median of 0.2 ms, against 3 ms of the whole saved model. It leaves out the preparation of
  the columns and the calibration, so this is not the final gain.
- The calibration works on the logit. Giving it the probability changed scores by up to 0.53.
- Each threshold is the score of one validation row. On the 277,859 rows, two native versions differed from the saved
  model by at most 3e-7 and changed no decision. A third one, just as close, changed one. So a small difference in the
  score is not enough, and the parity also compares every decision.
- `DecisionThresholds` is in `evaluation`, which `serving` cannot import. Task 1 needs the rule in `registry`, with a
  test that compares both.
- By default FastAPI repeats the value received in its validation errors. Task 3 has to replace that answer.

Whether pods of kind reach the services of `compose.yaml` was checked later, in task 8.

## Not in this phase

- Release of a new version and rollback belong to Phase 5
- Saving predictions, metrics over time and delayed labels belong to Phase 6
- Explanations such as SHAP never run inside a prediction. If they enter the roadmap, they are a separate path
- The API only reads the history. Asking for a prediction does not add the transaction to it, only the updater does
- Triton, Ray Serve, BentoML and KServe. One small model does not need them
- No access from outside this machine, no cloud and no TLS
