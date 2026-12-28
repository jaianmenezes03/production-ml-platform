# production-ml-platform

End-to-end ML platform for real-time fraud risk scoring.

**Status:** data, training, the model lifecycle and the streaming of features are done. Serving and monitoring are
not implemented yet. See the [roadmap](docs/ROADMAP.md).

## Results

XGBoost against a logistic regression, on 1,852,394 **simulated** card transactions split by time.

| Test split, opened once | Result |
| --- | ---: |
| PR-AUC, 95% interval | 0.959 (0.942 to 0.972) |
| Simulated cost of the decisions | 12,628 |
| Simulated cost of approving everything | 483,346 |

The data and the costs are simulated, so this does not say how well it would work on real fraud. The
[model card](docs/model-card.md) has the limitations, the cost assumptions and the runs behind each number.

## Model promotion

A model replaces the one in use only if it passes every gate of [ADR-012](docs/adr/012-model-promotion.md). XGBoost
passed and is the champion. The logistic regression was blocked, because it costs almost six times as much on
validation. The [model card](docs/model-card.md#champion) has both attempts.

## Streaming features

A replay sends the validation split through Redpanda in time order, and the updaters keep the history of each card in
Feast. The 277,859 rows had exactly the same features online and in batch. See
[how to run it](CONTRIBUTING.md#local-stack), and why [Feast](docs/adr/010-feast-feature-store.md) and
[Redpanda](docs/adr/011-redpanda-event-streaming.md) were kept.

## Console

A web page shows the results, the versions and the promotion attempts, each with its run and commit. It reads a file
exported from MLflow, so it works without any service. Its playground sends made-up transactions to the
[prediction API](docs/prediction-api.md), when one is running. See [how to run it](frontend/README.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run poe check
uv run poe data
uv run poe split
```

[Contributing](CONTRIBUTING.md#experiment-tracking) shows how to train, track and promote the models.

## Documentation

- [Dataset and limitations](data/README.md)
- [Contributing](CONTRIBUTING.md)
- [Architecture](docs/architecture/overview.md)
- [Decision records](docs/adr/)
- [Model card](docs/model-card.md)
- [Verification rules](docs/VERIFICATION.md)
- [Project state](docs/STATE.md)
