# ADR-009: Sparkov as the main dataset

Status: accepted
Date: 2026-12-26

## Context

The first choice, the ULB credit card dataset, has 48 hours of anonymized components and no card or
merchant identifier. Behavioural features, a feature store and event replay need entities and time.

## Options

1. ULB, real but anonymized
2. Sparkov, simulated with cards, merchants, locations and two years of history
3. Feedzai Bank Account Fraud Suite

## Decision

Option 2. Option 3 stays as a possible second use case, to be planned after the first one works.
The split is chronological, 70% training, 15% validation and 15% test.

## Consequences

- Features and the API contract use interpretable attributes
- Model quality cannot be claimed for real fraud, and simulator artifacts must be tested for
- Card number, names, street and birth date never become model inputs. Age may be derived
- A feature uses only events strictly earlier than the transaction, so ties are excluded
- Fraud labels can feed a feature only after their simulated confirmation time

## Evidence

Profile of the pinned files on 2026-12-26. Frauds per split are 7,506, 1,221 and 924, and the fraud
rate falls from 0.579% to 0.439% and 0.333%. Limitations are listed in `data/README.md`.
