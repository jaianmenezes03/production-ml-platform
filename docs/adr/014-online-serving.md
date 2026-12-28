# ADR-014: Online serving

Status: proposed
Date: 2026-12-28

## Context

The champion has to answer one transaction at a time, with the thresholds it was approved with. MLflow runs on one machine
and has no permissions. The history of a card comes from Feast, which can be late or down.

## Options

For the model:

1. Read the champion from MLflow when a pod starts. A pod could not start with MLflow down, and two pods could have
   different models after a promotion
2. Put the champion inside the image. A new model needs a new image, and each image has exactly one model

When the history cannot be read:

1. Give a score without the history. It looks normal and is wrong
2. Answer with an error, and the caller decides

For the cluster:

1. The Kubernetes of Docker Desktop. Nothing to install, but it does not run in CI
2. kind. One more tool, and the same cluster here and in CI

## Decision

Option 2 in the three.

- **Request.** Transaction id, card, time without time zone, amount, category and both positions. Unknown fields are refused
- **Answer.** Score, decision, both thresholds, model version and digest, request id, and if the card is known
- **Errors.** One format, with a code and a request id, and never a value of the request. 401 without a valid key, 409 for
  a transaction that conflicts with the history, 413 and 422 for invalid input, 429 over the limit of requests at once,
  503 when the store is down and 504 when it is late
- **Access.** An API key from a secret, and ports open only to this machine
- **Time.** 95% of the predictions within 50 ms and 99% within 100 ms, measured by the client. After 500 ms it is an error
- **Load.** 50 predictions per second as the normal load and 150 as the peak. Under 0.1% may fail
- **Health.** A pod is ready when its model gives the expected score. The store is not part of it, because every pod would
  leave at once and the caller would lose the clear error
- **Growth.** One process in each pod, and more pods by CPU

The limits of time and load are premises for one documented machine. They do not come from a real business.

## Consequences

- A promotion changes nothing in production until a new image is released, which is Phase 5
- The image holds the model, so it is never published to a public registry
- The limit of requests at once is for each pod, not for each caller
- An updater that is behind gives an old history without an error. The API cannot see that, so it belongs to Phase 6
- The limit of Phase 3 for Feast stays, under 1% of the reads over 50 ms, and is measured again under this load

## Evidence

Only the measurements in the [plan of Phase 4](../plans/phase-4.md), made without HTTP or containers. Tasks 5 to 7 will
confirm or refute the rest.
