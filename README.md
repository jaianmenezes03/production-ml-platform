# production-ml-platform

End-to-end ML platform for real-time fraud risk scoring.

**Status:** early development. The repository has its architecture contracts, quality gates and a
verified dataset download. Training, serving and monitoring are not implemented yet. See the [roadmap](docs/ROADMAP.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run poe check
uv run poe data
```

## Documentation

- [Dataset and limitations](data/README.md)
- [Contributing](CONTRIBUTING.md)
- [Architecture](docs/architecture/overview.md)
- [Decision records](docs/adr/)
- [Model card](docs/model-card.md)
- [Verification rules](docs/VERIFICATION.md)
- [Project state](docs/STATE.md)
