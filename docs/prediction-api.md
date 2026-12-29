# Prediction API

Scores one transaction with the history of its card. The design is in [ADR-014](adr/014-online-serving.md), and the
requests, answers and errors are in [openapi.json](../src/fraud_platform/serving/openapi.json).

## Run it

It needs the stack and a package of the champion, written by `fraud_platform.registry.pack`
([contributing](../CONTRIBUTING.md)). Then set three variables:

- `FRAUD_API_PACKAGE`, the folder of the package
- `FRAUD_API_DIGEST`, the digest of its model
- `FRAUD_API_KEYS`, a JSON object with the name and the key of each caller, such as `{"console": "<key>"}`. A key has 32
  characters or more. Never commit one

`uv run python -m fraud_platform.serving` starts it on `127.0.0.1:8000`. The other settings and their limits are in
`src/fraud_platform/serving/settings.py`, each with the prefix `FRAUD_API_`. A name that does not exist is refused.

- `POST /v1/predictions` needs the key in the header `X-API-Key`
- `GET /v1/model` says which model and thresholds this process loaded. It needs the key too, and never uses the store
- `GET /healthz` says that the process answers
- `GET /readyz` says that the model is loaded, warm and gives the expected score

## Image

The image has one model, only the packages that serving needs, and a user that is not root. From the root of the
repository, with the folder of the package and its digest:

`docker build -f src/fraud_platform/serving/Dockerfile --build-context package=<folder> --build-arg MODEL_DIGEST=<digest> -t fraud-platform/serving:local .`

The build fails if the package has another model. With `FRAUD_API_KEYS` set in the shell and the stack running:

`docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges --stop-timeout 15 --network fraud-platform_default -p 127.0.0.1:8000:8000 -e FRAUD_API_STORE=http://feast:6566 -e FRAUD_API_KEYS fraud-platform/serving:local`

Keep the stop timeout above `FRAUD_API_DRAIN_SECONDS` plus 6. Some versions of Docker wait only one second, and then the
requests that were accepted are lost. Never push the image outside this machine, because the model is in it.

## Cluster

A local Kubernetes with two pods or more. It needs kind 0.33.0 and Helm 4.3.3, and the commands refuse any other version. On
Windows, `winget install --id Kubernetes.kind -e --version 0.33.0` and `winget install --id Helm.Helm -e --version 4.3.3`.
On Linux, the job `cluster` of `ci.yml` has the addresses and checksums. With `FRAUD_API_KEYS` set and the stack running:

- `uv run poe cluster` creates the cluster, a registry on this machine and the metrics that scaling needs. It can be repeated
- `uv run poe cluster-deploy <folder> <digest>` builds the image of a package and waits until its pods are ready. The
  service is then on `http://127.0.0.1:8080`. If the new pods never get ready it fails with their logs, and the old ones go on
  answering
- `uv run poe release` puts the champion there, as described below
- `uv run poe test-cluster` tests it with a small model, in a namespace of its own on port 8081. In CI the records of its
  releases are in the artifact `release-records`. `uv run poe test-incidents` uses the same port for the
  [exercises of the service](runbooks/README.md#incidents-of-the-service)
- `uv run poe cluster-down` deletes the cluster and the registry. Do it before `docker compose down`, because the
  cluster uses the network of the stack

The chart is in `deploy/fraud-api`, and `--values <file>` changes its values. The commands never touch your kubeconfig. For
your own `kubectl`, use the one in `artifacts/cluster/kubeconfig`.

### From Git

An optional profile, with Argo CD and Argo Rollouts at fixed versions. With the cluster and the keys above:

- `uv run poe gitops <folder> <digest>` installs them, builds the image of a package and commits the chart with its digest to a
  small Git server inside the cluster. Argo CD applies the commit, and the service is on `http://127.0.0.1:8083`
- Run it again with another package for a new version. The same package makes no commit
- It has the namespace `fraud-gitops`, so it runs beside `poe release`, which stays the default and never touches it
- Argo CD undoes a change made by hand to a field that is in Git. The others stay as they are, such as the number of pods, which
  belongs to the scaling
- Each run commits the tracked files of the chart as they are here. An edit made only in the Git of the cluster is replaced, and
  stays in its history
- The keys go straight to the cluster. Git only has the version of their secret
- The expected answers have to be in `<folder>.expected.json`, where `registry.pack` writes them
- A new version is first checked in one pod that gets no traffic. Then it gets 25, 50 and 75% of the pods, and is checked again at
  each step, before it replaces the rest. There are four pods or more, so a step is about one pod in four
- If an answer is wrong or a pod never gets ready, Argo Rollouts goes back to the old version by itself. The command fails and
  says why. **Git still asks for the bad version**, so run the command again with a good package
- The first version has no old one to go back to, and its answers are not checked
- The checks have the first key of `FRAUD_API_KEYS`, in the secret `release-check`, and an account that can only list the pods
- It only works with the Git server of the cluster. Reading from GitHub is not done yet
- A cluster from before the port 8083 has to be created again, with `cluster-down` and `cluster`

### Release and rollback

`uv run poe release` packs the champion, builds its image, and upgrades the chart by digest. It takes no option. It needs the
MLflow server running, `FRAUD_API_KEYS` set, and a clean `main` equal to `origin/main`, so run `git fetch` first.

- If the new pods are not ready in 3 minutes, Helm goes back to the last version that worked. The command shows the logs of
  the bad pods and the version that is running, and exits with 1. The old pods answer all the time
- The first release has nothing to go back to. It is removed, and the command says so
- The same commit and champion use the same image, so running it again keeps the pods
- Only one release or `cluster-deploy` runs at a time. If one is killed, run it again. It may be refused while the Helm of the
  killed one is still working. A release that Helm did not finish goes back first
- Going back does not bring back keys that were replaced. The pods that are running keep the old ones until they restart
- Ready pods are then asked for the expected answers, as described below. If one is wrong, the command goes back too. The
  wrong version has traffic until then, and the command says for how long at most
- After going back, the old version is asked for its own expected answers. If the way back failed, the command says so. If
  neither version can read the store, it says that the new one may be good
- A version that was never checked, because its release was killed, is not one to go back to while an older checked one exists

### Record of a release

Each `poe release` leaves a JSON file in `artifacts/releases`, also when it fails, and shows its path. It is written during
the release, so one that was killed is there as `unfinished`. The fields are:

- `result` and `reason`. `released`, `went_back` to the old version, `removed` when there was none, `refused` before the
  cluster changed, `failed` when the way back failed or something else stopped it halfway, such as Ctrl-C, or `unfinished`
- `tried`, the version that the command wanted, with its image, model and thresholds. A null threshold is a decision that is
  off
- `pods`, every ready pod at the end, with the image that Kubernetes gives and what the pod answers in `/v1/model`. Null means
  that they could not be listed. A null `model_digest` means that the pod did not answer, as one of an older image
- `served`, the version of all of them, or null when they do not agree or there is none. It is never the champion of the registry
- `commit`, `started`, `seconds`, the reports of the release `checks`, and the `events` with their seconds since the start

It never has a key or a value of a request. It says what was running when the release ended, and a later `cluster-deploy` does
not change it.

### Release check

A pod can be ready and answer wrong. `tools/release_check.py` asks each new pod for the predictions of the
`.expected.json` file that `registry.pack` wrote, and `run_check` in `tools/check_job.py` runs it in the cluster as a Job.
`poe release` calls it. Its report has a verdict and the reason:

- `good`, every new pod gave the right status, score, decision, thresholds and digest
- `bad`, a new pod answered wrong or stopped answering, or only the old version can read the store
- `shared`, the old version cannot answer either, for example with the store down
- `unknown`, the time ended, or there was no old version to tell a wrong store address from a store that is down

A wrong answer is final. A pod that does not answer is asked again, at most twice in the whole check.

## Benchmark of the model

`uv run python tools/benchmark_model.py <folder> <digest>` builds the image, compares every validation row with the saved
model and then times the saved model, XGBoost and ONNX Runtime. It takes some minutes, and writes
`artifacts/benchmark-model.json`, which stays out of Git. Only `--official` replaces our result, `benchmarks/model.json`.

It needs committed changes and a quiet machine. A round with too much load around or during it is made again, up to the limits
of [ADR-014](adr/014-online-serving.md), and the file has what was thrown away and why. With `--draft` it keeps every round,
prints the result and writes nothing. `benchmarks/model-2-cpus.json` is an older result, with 2 CPUs and the load read only
between the rounds.

`uv run python tools/compare_benchmark.py` compares your result with ours, and exits with 1 if they do not agree. The
limits were written before the first run on another machine:

- Each runtime was compared with the saved model on the same number of rows as ours. No decision changed, and the scores
  are within 1e-6
- With its best number of threads, each runtime uses at most half of the CPU of the saved model, in every round and with
  every number of clients. Ours use at most 12%
- The machine was quiet, by the same rules as ours

The latency, the machine, the CPU limit, the model and the commit are shown and not judged. A model that you trained has
another digest.

## Benchmark of the API

`uv run python tools/benchmark_service.py <folder> <digest>` times the whole API in its image, in front of a private copy of
Redis and Feast that is deleted at the end. It compares XGBoost with ONNX Runtime and with micro-batching, and writes
`benchmarks/service.json`. It takes about 15 minutes, and the same rules of load and `--draft` apply.

The rows are the ones of the benchmark of the model. Each one has a card of its own, with the history that its card had at
that moment. The file has the time of each part of a request, seen by the service, beside what the caller saw.

## Load test in the cluster

`uv run python tools/benchmark_cluster.py <folder> <digest>` needs the cluster above. k6 sends predictions to one pod, to
more pods and to automatic scaling, and pods are updated, removed and killed during the load. The cases are in
`configs/serving.yaml`. It has a namespace and a private copy of Redis and Feast, deletes both at the end, and writes
`benchmarks/cluster.json` with what the callers saw. It takes about an hour, and the same rules of load and `--draft` apply.

- Each prediction has a connection of its own. Kubernetes chooses a pod for each connection, so a caller that keeps one
  open stays with one pod and never uses the ones that scaling adds
- A failure is anything but the right score and decision within 500 ms, also a request that was never sent
- `uv run poe test-cluster` runs a short version with a small model. Its times mean nothing

## Good to know

- Asking for a prediction does not add the transaction to the history. Only the updater does
- The time has no time zone, as in the training data
- A stop first turns `/readyz` off, and goes on answering for `FRAUD_API_DRAIN_SECONDS`
- The time limit starts when the headers of a request end. The server does not limit how long they take
- A request that is not valid HTTP gets a plain 400 from the server, before the API and its error format
- The logs are one JSON object in each line, with the request id and never a value of the request

After changing the contract, `uv run python -m fraud_platform.serving.openapi` updates `openapi.json`.
