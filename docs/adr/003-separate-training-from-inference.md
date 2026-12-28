# ADR-003: Separate batch training from online inference

Status: accepted
Date: 2026-12-26

## Context

Training is slow, bursty and depends on historical data. Inference must stay small and predictable.
Both need exactly the same feature logic.

## Options

1. One application that trains and serves
2. Separate workloads that share only the feature module and the model artifact
3. Separate repositories with a published feature package

## Decision

Option 2. `serving` cannot import `ingestion`, `training`, `evaluation`, `monitoring` or
`streaming`, and none of those modules can import `serving`. `features` imports no other platform module.

`streaming` cannot import `training` or `evaluation` either (added on 2026-12-27). It keeps the online
features current while models are trained and replaced, so it must not depend on how that is done.

## Consequences

- A training failure cannot take inference down
- Preprocessing ships inside the model artifact, which limits training-serving skew
- Code needed by both sides has to live in `features` or `registry`

## Evidence

The contracts live in `pyproject.toml` and run in `uv run poe check`.
Runtime isolation is still unproven and will be tested when the serving image exists.
