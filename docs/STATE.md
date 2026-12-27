# Project state

Updated 2026-12-26. Keep under 60 lines, replace stale lines instead of appending.

## Done

- Repo base with architecture contracts, local gates and git hooks
- Bootstrap command, documentation checks, test integrity check, CI and pull request rules
- Phase 1, task 1. Sparkov download with pinned checksums, in `data/raw/sparkov`

## In progress

- Nothing

## Next step

- Phase 1, task 2 in `docs/plans/phase-1.md`, schema and data validation

## Blocked

- Nothing

## Decisions to remember

- Local first, cloud is optional (ADR-008)
- Sparkov replaced ULB as the main dataset (ADR-009). It is simulated, see `data/README.md`
- Training and online inference are separate workloads (ADR-003)
- Split is chronological 70/15/15. Fraud rate falls in each split, so prevalence shift is expected
- 91 cards contain only fraud. Card history features can leak the label through them
- Feast (ADR-010) and Redpanda (ADR-011) are proposed, to be confirmed in Phase 3
- Kaggle serves the file without login through an endpoint that could change
