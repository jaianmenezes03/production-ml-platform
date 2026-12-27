# production-ml-platform

End-to-end ML platform for real-time fraud risk scoring.

**Status:** the first phase, data and training, is done. The model registry, serving and monitoring are not
implemented yet. See the [roadmap](docs/ROADMAP.md).

## Results

XGBoost against a logistic regression, on 1,852,394 **simulated** card transactions split by time.

| Test split, opened once | Result |
| --- | ---: |
| PR-AUC, 95% interval | 0.959 (0.942 to 0.972) |
| Simulated cost of the decisions | 12,628 |
| Simulated cost of approving everything | 483,346 |

The data and the costs are simulated, so this does not say how well it would work on real fraud. The
[model card](docs/model-card.md) has the limitations, the cost assumptions and the runs behind each number.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run poe check
uv run poe data
uv run poe split
```

[Contributing](CONTRIBUTING.md#experiment-tracking) shows how to train and track the models.

## Documentation

- [Dataset and limitations](data/README.md)
- [Contributing](CONTRIBUTING.md)
- [Architecture](docs/architecture/overview.md)
- [Decision records](docs/adr/)
- [Model card](docs/model-card.md)
- [Verification rules](docs/VERIFICATION.md)
- [Project state](docs/STATE.md)
