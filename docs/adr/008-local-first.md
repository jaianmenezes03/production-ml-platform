# ADR-008: Local-first architecture

Status: accepted
Date: 2026-12-26

## Context

Reviewers should be able to run the platform without a cloud account, and the project has no cloud
budget.

## Options

1. Managed Databricks and AWS from the start
2. Everything local, with cloud as an optional profile

## Decision

Option 2. Every core feature must work on one machine before a cloud profile is added.

## Consequences

- Benchmarks describe one documented machine, not a production SLA
- Managed identity, networking and multi-node behaviour are not demonstrated by the core platform
- Cloud experiments need a budget alert and a teardown procedure

## Evidence

None yet. The Phase 8 clean checkout run will confirm or refute it.
