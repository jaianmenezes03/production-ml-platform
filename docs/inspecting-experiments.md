# Inspecting experiments

How to follow a number to the run, the commit, the data and the gates behind it. There are two places to look:

- **Our results** are in `frontend/src/evidence/history.json`, the file that the [console](../frontend/README.md) shows.
  Our MLflow store is not published, so this file is all that you get from it
- **Your results** are in your own MLflow, after you [train](../CONTRIBUTING.md#experiment-tracking) and
  [promote](../CONTRIBUTING.md#model-promotion) a model

The data and the costs are simulated, see the [model card](model-card.md).

## What you can check without us

The file is a copy that we exported, and you cannot compare it with our store. These parts do not depend on it:

- **Commit.** Each one is public. `git show <commit>:configs/training.yaml` prints the settings of a training
- **Data.** `uv run poe data` and `uv run poe split` write `data/processed/sparkov/manifest.json` on your machine. Its
  `sha256` values have to be the checksums below
- **Result.** Train from the same data and compare. Your run has other ids, and its model can have another digest

## The final cost

The model card says that the simulated cost on test is **12,628**.

1. In the console, open `/results`. In the file, it is `evaluations.test.scenarios`, scenario `baseline`, `total_cost`
2. Run `fcebf6838ddd4f5abb9b6259e31207e4`
3. Commit [`c4bc769e232c6620136bd81afe19d5d1b35486f3`](https://github.com/jaianmenezes03/production-ml-platform/commit/c4bc769e232c6620136bd81afe19d5d1b35486f3)
4. Data, in `data_checksums` of the run:
   - `train.parquet` `39234935aff62141f2a53c1a311837ecc76cb1cd94308e896b281ef010e10c90`
   - `validation.parquet` `f5d90066ae2e2b2a77b653e1121397a24f1af7576030d26f19cf50c4b4209964`
   - `test.parquet` `a0b7faf111de3af193eba8828c1ec29da0bae2e40387dc449d614fd95edffa0a`
5. The run became version 1 of `fraud-model`, at `/models/versions/1`, and passed its gates in the attempt
   `26c4678e28e047bb87a51d134fdb5b4a`

The gates used validation only. None of them judged the cost on test.

## A blocked promotion

The logistic regression did not become the champion.

1. In the console, open `/models/attempts/e3c297feb1fe4d2d89e9776cbbf32ee2`. In the file, it is in `attempts`
2. Three of the eight gates blocked it:

   | Gate | Value | Limit |
   | --- | ---: | ---: |
   | `useful.cost` | 0.133 | 0.1 |
   | `not_worse.cost` | 86,463 | 15,059 |
   | `not_worse.interval` | 5.527 | 0.05 |

3. The candidate is version 2, from the run `6b341c6147d843cdab6def4c68eaa400`
4. The gates ran from commit [`17a4e0b0f421402b3c6a1170b3ecff656799f5c5`](https://github.com/jaianmenezes03/production-ml-platform/commit/17a4e0b0f421402b3c6a1170b3ecff656799f5c5).
   The candidate was trained earlier, from the same commit and data as the final cost
5. The limit of 15,059 is the cost on validation of the champion, version 1

[ADR-012](adr/012-model-promotion.md) says why each gate exists.

## A benchmark

The README says that XGBoost, called directly with one thread, uses **0.26 ms** of CPU per prediction.

1. In the console, open `/inference`. The source is `benchmarks/model.json`, and not MLflow
2. The number is the mean of `cpu_seconds_per_prediction` over the rounds with `runtime` `xgboost`, one thread and one
   client. The console shows the median of the same rounds
3. The benchmark ran from commit [`711d10dd5206851cfff400bca8ae47ebdff5132a`](https://github.com/jaianmenezes03/production-ml-platform/commit/711d10dd5206851cfff400bca8ae47ebdff5132a)
4. The file has no run. Its `model_digest` is
   `0f1fc5a0e6859a82275abee625afc25428d0e47bd33a07357bf4a022a1367387`, the `digest` of version 1, so the run and the data
   are the ones of the final cost

The file also has the machine and its load. The image in it was never published. To compare your own result, see the
[benchmark of the model](prediction-api.md#benchmark-of-the-model).

## In your own MLflow

With your server running, start from your champion:

`uv run python -m fraud_platform.registry.champion`

It prints the version, digest, run, commit, checksums and the attempt that approved it. Set `MLFLOW_TRACKING_URI` to the
address of your server, such as `http://127.0.0.1:5000`, because the commands of MLflow do not know it. Then, for any run or
attempt:

- `uv run mlflow runs describe --run-id <run id>` prints its metrics, parameters and tags. The simulated cost on
  validation is `validation.baseline.total_cost`, the commit is the tag `mlflow.source.git.commit`, and the checksums are the
  tags `data.sha256.*`. There is no test metric unless you opened the test split
- `uv run mlflow artifacts download --run-id <attempt id> --artifact-path promotion.json --dst-path artifacts/attempt`
  saves the gates of an attempt, with value, limit and reason

The same is on the page of the server. The runs are in the experiment `fraud-training`, and the attempts are in
`fraud-promotion`, where the tag `result` is `passed` or `blocked`.

To get your results in the format of ours, without changing our file:

`uv run python -m fraud_platform.registry.export --output artifacts/history.json`
