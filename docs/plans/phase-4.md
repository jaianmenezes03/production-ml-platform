# Phase 4: serving and Kubernetes

Goal: the service rejects invalid requests, survives pod replacement and scales under a reproducible load test.
The design is proposed in [ADR-014](../adr/014-online-serving.md), and task 8 accepts or changes it.
Paths are relative to `src/fraud_platform/` unless they start with another root folder.

- [ ] **1. Model package.** `registry/package.py`, `registry/champion.py`, `pyproject.toml`. A command writes the champion
  to a folder with its version, digest, run, commit, columns and thresholds. The package is read without MLflow.
  Check: the scores of the package are equal to the champion on validation rows. A changed file, a missing threshold and
  a version that is not the champion are refused, and reading it never imports MLflow.
- [ ] **2. Prediction.** `serving/prediction.py`. From a transaction, the history of its card and the package to a score and
  a decision. The features come from the code of the batch.
  Check: score and decision are equal to the batch on validation rows, also at a score equal to a threshold and with a
  decision turned off. A new card works, and a transaction older than the history is refused.
- [ ] **3. HTTP API.** `serving/api.py`, `serving/contract.py`, `serving/settings.py`, `pyproject.toml`. One endpoint for a
  prediction and two for health, with an API key, a limit of size, time and requests at once, and one format of error.
  The OpenAPI file is committed for F2 of the [console](console.md).
  Check: real requests against the running service, one for each kind of error in ADR-014. No answer or log has a value
  of the request. With the store stopped or late the answer is an error inside the time limit, never a score.
- [ ] **4. Image.** `serving/Dockerfile`, `pyproject.toml`, `.github/workflows/ci.yml`. Only the packages that serving needs,
  from the same lock file, with a user that is not root and a read-only disk. CI uses a small model trained on made-up
  rows, because the real one is never committed.
  Check: the image has no MLflow, training code or data, answers a prediction, and refuses to start with a broken package.
- [ ] **5. Score parity.** `tests/stack/`. The whole path, on a private copy of the stack with the training histories.
  Check: the first validation transaction of each card, and every one of a few cards while an updater runs, get the
  score and decision of the batch. One transaction taken out of a history makes the comparison fail.
- [ ] **6. Kubernetes.** `deploy/`, `.github/workflows/ci.yml`. A local kind cluster with two pods or more, probes, limits,
  the key in a secret and automatic scaling by CPU. Redis and Feast stay in `compose.yaml`.
  Check: from a clean clone the documented commands bring the service up and a prediction is answered, in CI too. A pod
  with a broken package never receives a request, and the others go on.
- [ ] **7. Load and replacement.** `tests/load/`, `configs/serving.yaml`. k6 from a pinned image, always with the same
  requests. The same load runs with one fixed pod and with automatic scaling, and pods are removed during it.
  Check: the limits of ADR-014 hold with scaling and fail with one pod. Removing a pod normally loses no request.
  Killing one by force is measured, and the service is whole again without help.
- [ ] **8. Decision and demonstration.** `docs/`, `README.md`, `CONTRIBUTING.md`. Accept or change ADR-014 with the results,
  and review ADR-003 and ADR-010 with them.
  Check: every command runs as written from a clean clone, and each decision points to its measurement.

## Order

1. Task 1, then 2, then 3. Each one uses the one before.
2. Tasks 4 and 5, side by side.
3. Tasks 6, 7 and 8, one after the other.

Tasks 3, 4 and 6 change the tool settings or the workflow, so their pull requests wait for the owner to add `gate-change`.

## What was checked for this plan

On 2026-12-28, on a Ryzen 5 7535HS with Windows, with the real champion and the histories left by the replay of Phase 3.
There was no HTTP service or container yet, so the numbers of the API will be higher:

- With one client, 2,000 predictions had a median of 13.8 ms and a p99 of 18.4 ms. The medians were 5.7 ms for the read
  through Feast, 4.4 ms for the features and 3.8 ms for the score. The longest prediction took 163 ms, 152 of them in
  the score, and the cause is not known.
- With four threads in one process it made 77 predictions per second, about the same as one client, and the p99 went
  to 92 ms. More threads do not help, so the service has to grow by processes.
- 2,000 validation rows scored one at a time gave exactly the score of the batch.
- The model is one skops file of under 1 MB, and neither it nor the features need MLflow to load.
- `DecisionThresholds` is in `evaluation`, which `serving` cannot import. Task 1 needs the rule in `registry`, with a
  test that compares both.
- By default FastAPI repeats the value received in its validation errors. Task 3 has to replace that answer.
- `kubectl` is on this machine, and `kind` is not. Docker has 12 processors and 15 GB.

Not checked: whether pods of kind reach the services of `compose.yaml` on Windows and on Linux. Task 6 starts with it. If
they cannot, Redis and Feast also go to the cluster.

## Not in this phase

- Release of a new version and rollback belong to Phase 5
- Saving predictions, metrics over time and delayed labels belong to Phase 6
- The API only reads the history. Asking for a prediction does not add the transaction to it, only the updater does
- No access from outside this machine, no cloud and no TLS
- The test split stays closed. The load uses validation cards, with made-up times after their last transaction
