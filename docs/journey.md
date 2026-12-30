# From a new clone to a prediction

The whole path in order: run the platform, inspect an experiment, call the API and repeat one benchmark. The data and the
costs are simulated, see the [model card](model-card.md).

Each step has the time of the [first attempt](#first-attempt), and the pages that it links to have the details.

## What you need

- Git, [uv](https://docs.astral.sh/uv/) and Docker Engine 28 with Compose 2.23.1, or newer
- For the cluster, kind and Helm in the [versions that it asks for](prediction-api.md#cluster)
- For the console without the cluster, Node 24 and pnpm 11
- These ports free on this machine: 5000, 5001, 5002, 6379, 6566, 8000, 8080, 8090, 9092 and 4173
- Bash. On Windows, use Git Bash

Only one copy of the platform runs on a machine, because its containers, network and ports have fixed names. Windows and
Linux on x86 are the systems that CI runs. macOS and ARM were never tried.

## 1. Run the platform

### Data

```bash
git clone https://github.com/jaianmenezes03/production-ml-platform.git
cd production-ml-platform
uv sync
uv run poe check
uv run poe data
uv run poe split
```

It worked if `data/processed/sparkov/manifest.json` has the three checksums of
[the final cost](inspecting-experiments.md#the-final-cost).

### Model

No model is published, so you train yours. Keep the server running in another terminal until the end of part 2. With
more than one worker, which is the default, it leaves some requests without an answer on Windows:

```bash
uv run mlflow server --host 127.0.0.1 --port 5000 --workers 1
```

Then train both models. The last lines have the cost and the run id of each one:

```bash
git fetch
uv run python -m fraud_platform.training.pipeline --official
```

Promote XGBoost first, and then try the logistic regression, with their full run ids:

```bash
uv run python -m fraud_platform.training.promotion <run id of xgboost>
uv run python -m fraud_platform.training.promotion <run id of logistic_regression>
```

It worked if the first is the champion and the second is blocked by three gates and exits with 1. The first has no champion
to beat, so fewer gates can stop it. Now compare your training with ours:

```bash
uv run python -m fraud_platform.registry.export --output artifacts/history.json
uv run python -m fraud_platform.training.compare
```

It worked if the last line is `It agrees with the committed results, within 1%`. The checksums of the training and validation
splits, the settings and the choice of XGBoost have to be equal. The simulated cost, the PR-AUC and the Brier score of each
model can be 1% away, because another processor can round in another way. The test split stays closed.

Your digest is not ours, and this is right. It covers every file of the model, and MLflow writes the run and the time in
one of them, so each training has another one. Always use yours.

Now write the package. The version and the digest come from the first command:

```bash
uv run python -m fraud_platform.registry.champion
uv run python -m fraud_platform.registry.pack <version> <digest> artifacts/champion
```

### Services

```bash
uv run poe stack
uv run python -m fraud_platform.streaming.histories
```

It worked if it says `983 histories loaded`. Choose a key and keep it in the shell for the next steps:

```bash
export KEY=$(uv run python -c "import secrets; print(secrets.token_hex(24))")
export FRAUD_API_KEYS="{\"me\": \"$KEY\"}"
uv run poe cluster
uv run poe release
```

It worked if the last line starts with `Running`. The service is then on `http://127.0.0.1:8080`, with two pods.

Without kind and Helm, run the API alone, and skip the console below. It is on port 8000, so change the address in part 3:

```bash
export FRAUD_API_DIGEST=<digest>
export FRAUD_API_PACKAGE=./artifacts/champion
uv run python -m fraud_platform.serving
```

### Console

It runs beside your service, and only its proxy has the key. The image is built in Docker, so it does not need Node:

```bash
export FRAUD_CONSOLE_API_KEY=$KEY
uv run poe cluster-console
```

It worked if the last line starts with `Running`. Open `http://127.0.0.1:8090/playground` and run two examples:

- The example `Groceries at noon` has `None` in `Latest known transaction`, because nobody has seen that card
- The example `Card with history` has a time there, from the histories that you loaded

In both, `Digest of the files` is your digest, because your model answered. **The other pages show our results and not
yours**, from the files in the repository. They stay the same with your services stopped.

## 2. Inspect an experiment

[Inspecting experiments](inspecting-experiments.md) follows three of our numbers, and then
[yours](inspecting-experiments.md#in-your-own-mlflow). It worked if your run has our checksums and your commit, and the blocked
attempt has the three gates. Our numbers are also in the [console](../frontend/README.md), which shows them without any service.

## 3. Call the API

A known card. It is the first transaction of card 621 after the training period:

```bash
cat > artifacts/request.json <<'JSON'
{"transaction_id": "journey-1", "card_id": 621, "time": "2020-06-21T12:14:25", "amount": 2.86,
 "category": "personal_care", "latitude": 33.9659, "longitude": -80.9355,
 "merchant_latitude": 33.986391, "merchant_longitude": -81.200714}
JSON
ask() { curl -s -w '\n%{http_code}\n' -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  --data-binary @- http://127.0.0.1:8080/v1/predictions; }
ask < artifacts/request.json
```

The same transaction on a card that nobody has seen, and then with an amount that is not valid:

```bash
sed 's/621/999999999999/' artifacts/request.json | ask
sed 's/2.86/-1/' artifacts/request.json | ask
```

| Request | Status | Answer |
| --- | ---: | --- |
| Known card | 200 | `approve`, with a score of about 0.00003 |
| New card | 200 | `approve`, with a score of about 0.00026. It is higher because there is no history |
| Invalid amount | 422 | `invalid_request`, about the field `amount` |

`artifacts/champion.expected.json` has 12 more requests for new cards with the right answers, some of them `review` and `decline`.

## 4. Repeat the benchmark

It needs a quiet machine, so stop the server of MLflow and the services first. The stack keeps its data:

```bash
uv run poe cluster-down
docker compose down
uv run python tools/benchmark_model.py artifacts/champion <digest>
uv run python tools/compare_benchmark.py
```

It worked if the last line is `It agrees with the committed result`. The [rules](prediction-api.md#benchmark-of-the-model) say
what is judged.

## First attempt

On 2026-12-29, by someone who works on the project, in a new clone of commit `6f6aa23` with empty stores. The machine was a
Ryzen 5 7535HS with 16 GB and Windows 11. Nothing was corrected on the way. The times are in seconds.

| Step | Time | Result |
| --- | ---: | --- |
| `uv sync` | 56 | Worked, with an empty cache |
| `poe check` | | Not run. CI takes 2 to 7 minutes for it |
| `poe data` | 15 | Worked |
| `poe split` | 53 | Worked, with our three checksums |
| Training | 207 | Worked. XGBoost costs 15,059 and the logistic regression 86,463, as in the model card |
| Promotion of XGBoost | 116 | Worked, after three requests to MLflow without an answer |
| Promotion of the logistic regression | 110 | Blocked by three gates, as expected |
| Package | 37 | **Failed.** MLflow did not answer in 30 seconds |
| Package, again | 72 | Worked |
| `poe stack` | 37 | Worked, with the images already on the machine |
| Histories | 27 | Worked, 983 cards |
| `poe cluster` | 74 | Worked, with the images already on the machine |
| `poe release` | 100 | **Failed.** MLflow did not answer in 30 seconds |
| `poe release`, again | 234 | Worked |
| Run and blocked attempt in MLflow | 56 | Worked |
| Console, install and build | 81 | Worked. The page was not opened |
| Requests | | Three known cards gave the score of the batch, and the 12 new ones the expected answers |
| Benchmark of the model | 1,500 | **Failed.** Other programs used the machine, and too many rounds were thrown away |
| Comparison of the benchmark | 2 | **Failed**, because there was no result |

- **MLflow.** On Windows, its server with the default of 4 workers left 6 of 808 requests without an answer. With
  `--workers 1` there were none in 2,448, so the command above has it now
- **Benchmark.** It refused a busy machine, as it should. This part is still not proven from a new clone
- **Your digest is not ours.** The metrics are the same, but the files of the model are not
- **What was different.** Another copy of the platform was running, so the stack had other ports and volumes of its own. The
  cluster read the store of the other copy after the release, and the right one after a second deploy with
  `cluster-deploy --values`. The known cards were asked there, and to the API alone. Part 3 was run as written, except for the port
- **Disk.** The clone ended with 1.7 GB, without the images of Docker. The memory of the whole path was not measured
