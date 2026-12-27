# ADR-012: Model promotion

Status: accepted
Date: 2026-12-27

## Context

Training selects a model, but nothing decides whether it may replace the one in use. The review and decline
thresholds are only metrics of a run, so a model could be used with the wrong ones. `serving` will import
`registry`, and it cannot reach `evaluation` or `training`, not even through another module (ADR-003).

## Options

1. Promote by hand in the MLflow page. Nothing stops a bad model
2. Compare the metrics that training logged. Fast, but it trusts numbers that nobody checked again
3. Load the stored model, score validation again and compare it with the current champion

## Decision

Option 3. The model in use is the version with the alias `champion` in the MLflow registry. A candidate
needs to pass every gate:

- **Origin.** A finished official run, with a commit on `main` and the data checksums of the current split
- **Integrity.** The stored files have the digest saved at registration, and give the logged cost again
- **Useful.** The cost is at most 10% of the cost of approving everything
- **Not worse.** The cost is not above the champion, and the 95% interval of the difference, resampled by
  card, stays below 5% of the champion cost. The first champion has nothing to be compared with

The limits of 10% and 5% are provisional. They are reviewed in Phase 6, with newer data.

Every attempt is a run in the MLflow experiment `fraud-promotion`, blocked or not. It keeps the gate report, with
each value, limit and reason, and the versions of the candidate and of the champion with their thresholds. The order
is fixed:

1. Write the report and finish the run
2. If every gate passed, save the id of that run as a tag of the candidate version
3. Move the alias `champion`

A failure before step 3 leaves the champion as it was. There is no option to skip a gate. The command runs
only from a clean and updated `main`, so nobody can change a limit on their machine and promote with it.
Run `git fetch` first, because it compares with the local copy of `origin/main`. An attempt starts after the code
and the data are checked, so a problem with them leaves no record.

Both models are measured with the cost premises of `configs/training.yaml`. A candidate trained for other
premises is blocked, because its logged cost says nothing about the current ones.

`registry` imports neither `evaluation` nor `training`, and an import contract checks it. `evaluation`
computes the gates, and a command in `training` joins the two. Thresholds are saved with the version.

## Consequences

- Gates use validation data only. The test split was already used and stays closed
- Thresholds are chosen on the same validation rows, and each comparison uses them again. After many
  candidates the winner may just fit these rows, so Phase 6 needs newer data
- A new kind of model must be clearly better to pass, because its difference varies more
- The local MLflow server has no permissions, so anyone can move the alias by hand. Reading the champion
  refuses a version without an approved record. This catches mistakes, not an attacker
- MLflow cannot change an alias only if it still has the expected value. Run one promotion at a time

## Evidence

Measured on validation on 2026-12-27, with 2,000 resamples by card. Four official models loaded from storage
gave the same cost as their runs. Differences are against `fcebf683`, which costs 15,059.

| Model | Difference | 95% interval |
| --- | ---: | ---: |
| XGBoost without the 30 day count | 2.2% | -2.4% to 7.6% |
| XGBoost trained without the cards with only fraud | 12.8% | -5.1% to 30.2% |
| Logistic regression | 474% | 401% to 555% |

The limits of 5% and 10% were proposed after seeing these numbers, which is one more reason to review them.
The gates are in `evaluation/gates.py` and their limits in `configs/promotion.yaml`.
