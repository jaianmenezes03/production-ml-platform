# Contributing

## Commands

- `uv sync` installs the locked environment
- `uv run pre-commit install` enables the git hooks
- `uv run poe bootstrap` shows where the project stands and checks this machine
- `uv run poe data` downloads and verifies the dataset, and `uv run poe split` writes its three files
- `uv run poe check` runs every local gate. Run it before you push, because commits skip the slow tests
- `uv run poe integrity` compares tests and gates with `main`
- `uv run poe fix` applies safe lint fixes and formatting

## Local stack

Needs Docker Engine 28 and Compose 2.23.1, or newer. The ports are open only to this machine, and most services
have no password. Before version 28, Docker on Linux let others on the same network reach them.

- `uv run poe stack` starts Redis, Redpanda and the Feast server, and waits until they are healthy
- `uv run poe test-stack` tests them. `check` leaves these tests out, and CI runs them in its own job
- `uv run poe monitoring` starts PostgreSQL, ClickHouse and Prometheus, with new passwords in `.secrets/`.
  `uv run poe test-monitoring` tests them. Then create their [tables](docs/monitoring-stores.md)
- `docker compose --profile monitoring down` stops everything and keeps the data. With `--volumes` it deletes the data
- `uv run python -m fraud_platform.streaming.histories` loads the training histories, so that the API knows the cards. With
  another history in the store it writes nothing. Stop the updaters first. The settings are in `configs/streaming.yaml`
- `uv run python -m fraud_platform.streaming.parity` is the whole replay. It loads them too, replays the validation split,
  compares it with the batch and times the reads. It takes over an hour, goes on if you stop it, and needs a new store
- `uv run python -m fraud_platform.streaming.replay validation` only sends the split. With the histories loaded,
  `uv run python -m fraud_platform.streaming.updater transactions-validation` is one updater. Run one topic at a time
- `feature_store/` has the definitions and the locked environment of Feast. Run `uv run poe stack` again after changing it

## Experiment tracking

Start the server from the repository root and keep it running. On Windows, more than one worker loses requests:

`uv run mlflow server --host 127.0.0.1 --port 5000 --workers 1`

- `uv run python -m fraud_platform.training.pipeline` trains with `configs/training.yaml`. `--official` makes the run official
- `uv run python -m fraud_platform.training.artifacts` trains both models again without each simulator
  artifact. It also accepts `--official`, and never opens the test split.
- `uv run python -m fraud_platform.training.compare` compares your export with ours, as in the [journey](docs/journey.md)
- `--final-test` opens the test split. It was used once, for the final report. Do not choose anything with it.
- Set `MLFLOW_TRACKING_URI` to use another server. If it needs a user and a password, prefer
  `MLFLOW_TRACKING_USERNAME` and `MLFLOW_TRACKING_PASSWORD`. In the address, percent-encode both.
- Training turns MLflow usage statistics off. Set `MLFLOW_DISABLE_TELEMETRY=true` for the server too.
- Official runs need a clean `main` equal to `origin/main`, so run `git fetch` first. Any other run
  goes to `fraud-training-dev`.

## Model promotion

With the server running, and from a clean `main` equal to `origin/main`:

- `uv run python -m fraud_platform.training.promotion <run id>` tries to make the model of an official run the
  champion. Use the full run id. It exits with 1 if a gate blocks it. Every attempt is in the experiment `fraud-promotion`.
- `uv run python -m fraud_platform.registry.champion` prints the version, digest, run, commit, data and thresholds
  of the champion. It works from any branch.
- `uv run python -m fraud_platform.registry.pack <version> <digest> <new folder>` writes the champion for the
  [API](docs/prediction-api.md), and the answers that it has to give in `<new folder>.expected.json`
  ([ADR-015](docs/adr/015-release-and-rollback.md)). Both values come from the command above. Never commit them.
- Run one promotion at a time, see [ADR-012](docs/adr/012-model-promotion.md). Then [release](docs/prediction-api.md) it.

## Console

The commands are in [its page](frontend/README.md). It has its own CI job, and `check` never needs Node. After a new
official run or promotion, `uv run python -m fraud_platform.registry.export` updates the file it shows.

## Workflow

1. Run `uv run poe bootstrap`, then open the active plan in `docs/plans/`.
2. Work on one task at a time, on a branch from an updated `main`. Mark it `[~]` in the plan.
3. Run `uv run poe check` and get the proof listed in [verification](docs/VERIFICATION.md).
4. Mark it `[x]` with its evidence and update [the project state](docs/STATE.md). Replace stale
   lines, do not append a log.
5. If something failed for a non-obvious reason, add the rule to [lessons](docs/LESSONS.md).

## Standards

- Python 3.12, typed under `mypy --strict`. Code, docs and commits in English.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org), such as `feat: add schema checks`.
- Module boundaries are enforced by `import-linter`. Change the ADR before changing a contract.
- Decisions that are costly to reverse get an ADR, from `docs/adr/template.md`.
- Split by time and fit preprocessing on training data only.
- A feature uses only events strictly earlier than the transaction. Fraud labels count as known only
  after their confirmation time.
- Never report a metric that was not produced by a run in this repo. Label synthetic data as such.
- Never commit data, model artifacts or secrets. Never log raw transaction features.
- Never remove or weaken a test or a gate to make a change pass. When a gate really has to change,
  the repository owner adds the `gate-change` label to the pull request.
- Add a dependency only when the code that uses it lands.
- No dead code. Comments explain why, never what.

## Delivery updates

- Before a meaningful task, state the goal, expected deliverable and affected modules.
- During work, report only meaningful milestones, blockers, architectural decisions or plan
  deviations; do not narrate individual commands.
- Use explicit task states: `Planned`, `In Progress`, `Implemented`, `Verified` and `Blocked`.
- Never mark a task `Verified` without fresh evidence from this commit (see
  [verification](docs/VERIFICATION.md)).
- Distinguish verified facts from assumptions or proposals, and close each task with modified
  files, verification output and the next concrete step.
