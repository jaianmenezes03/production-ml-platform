# production-ml-platform

End-to-end ML platform for real-time fraud risk scoring.

[![CI](https://github.com/jaianmenezes03/production-ml-platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jaianmenezes03/production-ml-platform/actions/workflows/ci.yml)
[![Pull request rules](https://github.com/jaianmenezes03/production-ml-platform/actions/workflows/pull-request.yml/badge.svg?branch=main)](https://github.com/jaianmenezes03/production-ml-platform/actions/workflows/pull-request.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![mypy strict](https://img.shields.io/badge/mypy-strict-blue)

**Status:** data, training, the model lifecycle, streaming features, the prediction API and the local Kubernetes
cluster are done. The serving benchmarks, the deployment automation and monitoring are not finished yet. See the
[roadmap](docs/ROADMAP.md).

The platform was built with coding agents working in parallel, under a harness of rules, hooks and gates that the
agents cannot switch off. [How this repo is built](#how-this-repo-is-built) shows how that works.

## Results

XGBoost against a logistic regression, on 1,852,394 **simulated** card transactions split by time.

| Test split, opened once | Result |
| --- | ---: |
| PR-AUC, 95% interval | 0.959 (0.942 to 0.972) |
| Simulated cost of the decisions | 12,628 |
| Simulated cost of approving everything | 483,346 |

The data and the costs are simulated, so this does not say how well it would work on real fraud. The
[model card](docs/model-card.md) has the limitations, the cost assumptions and the runs behind each number.

### Serving the model

The model alone, inside the image of the service, in a container limited to 1 CPU and 512 MB. Each value is the mean
of 3 rounds with one client. Before it was timed, each runtime had to give the same scores as the saved model.

| Runtime, one thread | CPU per prediction | Median latency | Predictions per second |
| --- | ---: | ---: | ---: |
| Saved model, as in training | 2.69 ms | 2.62 ms | 372 |
| XGBoost called directly, used by the service | 0.26 ms | 0.25 ms | 3,795 |
| ONNX Runtime, still under test in the API | 0.15 ms | 0.14 ms | 6,841 |

On the 277,973 rows of the parity check, every runtime gave exactly the scores of the saved model, and no decision
changed. The numbers, the machine and the load during each round are in
[`benchmarks/model.json`](benchmarks/model.json), and the rules are in
[ADR-014](docs/adr/014-online-serving.md). They measure the model, not the whole API.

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

## How this repo is built

### The platform

```mermaid
flowchart LR
    data[Simulated transactions] --> ingestion[ingestion: download and time split]
    ingestion --> features[features: point-in-time]
    features --> training[training]
    training --> mlflow[(MLflow runs)]
    training --> evaluation[evaluation: metrics, cost, thresholds]
    evaluation -->|every gate of ADR-012| registry[registry: champion]
    registry -->|packed model, checked digest| api[serving: prediction API]
    ingestion -->|history| replay[streaming: replay]
    replay --> redpanda[[Redpanda]]
    redpanda --> updater[streaming: feature updates]
    updater --> feast[(Feast on Redis)]
    feast -->|card history| api
    api --> cluster[kind and Helm]
    registry -->|exported file| console[FraudOps Console]
    console -->|playground| api
```

The arrows show data flow. The import rules between modules are enforced by `import-linter`, see the
[architecture](docs/architecture/overview.md).

### The agents

Three Claude Code sessions work at the same time in [Orca](https://www.onorca.dev/docs/model/worktrees), a desktop
environment for coding agents. Each session has its own git worktree and branch, so the sessions never edit the same
files. An orchestrator agent outside Orca follows the sessions and decides what comes next.

```mermaid
flowchart TD
    owner[Owner: goals, approvals, merges that change gates] --> orch[Orchestrator agent: checks every 5 minutes]
    orch -->|reads the terminals, assigns the next independent task| orca[Orca]
    subgraph orca_box [Orca: one worktree and branch per session]
        t1[Terminal 1: backend core, serving benchmarks]
        t2[Terminal 2: FraudOps Console]
        t3[Terminal 3: cluster, release and rollback]
    end
    orca --> t1
    orca --> t2
    orca --> t3
    t1 --> pr[Pull request, one task each]
    t2 --> pr
    t3 --> pr
    pr --> gates{Every CI check green?}
    gates -->|yes| merge[Merge pinned to the checked commit]
    gates -->|no| fix[Back to the session that owns the branch]
    fix --> pr
    merge --> main[(main)]
    orch -.->|pauses work that would disturb a measurement| t3
```

The orchestrator merges only when every check is `SUCCESS`, and it pins the merge to the commit that was checked
with `--match-head-commit`. When two sessions would disturb each other, it separates them in time. For example, the
cluster tests pause while an official benchmark is measured. The [harness](docs/harness/README.md) explains the
design and its limits.

### The gates

```mermaid
flowchart LR
    edit[Change in a worktree] --> commit[Commit]
    commit --> local[pre-commit: ruff, mypy strict, import-linter, docs checks, fast tests, gitleaks]
    local --> msg[commit-msg: Conventional Commits]
    msg --> push[Push and pull request]
    push --> rules[Pull request rules, run from main: title, commit messages, tests and gates not weakened]
    push --> ci[CI: checks on Ubuntu and Windows, console and Playwright, stack, cluster, audits, gitleaks]
    rules --> green{All green?}
    ci --> green
    green -->|yes| merge[Merge]
    green -->|no| edit
```

| Gate | Where it runs | What it stops |
| --- | --- | --- |
| ruff, `mypy --strict`, `import-linter` | commit, CI on Ubuntu and Windows | Lint, typing and module boundary breaks |
| pytest, including slow tests in CI | commit without slow tests, CI | Regressions in the platform |
| Documentation checks | commit, CI | Broken links, oversized state files, plans and ADRs out of form |
| Console: API contract, ESLint, Prettier, TypeScript, Vitest, build, bundle size | CI on Ubuntu and Windows | A console that drifts from the API or grows past its size limit |
| Playwright end-to-end tests | CI on Ubuntu and Windows | Broken pages and flows |
| Docker Compose stack tests | CI | Failures with Redis, Redpanda and Feast running |
| kind and Helm cluster tests | CI | A service that does not run or answer in Kubernetes |
| pip-audit, pnpm audit | CI | Known vulnerabilities in locked dependencies |
| gitleaks | commit, CI over the full history | Committed secrets |
| Conventional Commits, test integrity | commit message, pull request rules from `main` | Malformed messages, removed tests, loosened gates |

The pull request rules run the workflow and the scripts from `main`, so a pull request cannot change its own judge.
Weakening a test or a gate fails unless the owner adds the `gate-change` label. Pull request #3 was opened only to
confirm that the rules block a change that loosens the type checks, and it was closed without merging.

### Evidence

Counted on `main` at commit `5b59eab`, after pull request #58, on 2026-12-28.

| Evidence | Count |
| --- | ---: |
| Merged pull requests | 56 |
| Commits on `main`, including 71 merges | 245 |
| Decision records in [`docs/adr`](docs/adr/) | 10 |
| Checks on the merged pull request #58, all green | 10 |
| Python test functions: unit, stack and cluster | 649, 66 and 13 |
| Console tests: Vitest and Playwright | 141 and 27 |

Test counts are the test functions written in the files. A parametrized test runs more than once.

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
- [Agent harness](docs/harness/README.md)
- [Model card](docs/model-card.md)
- [Inspecting experiments](docs/inspecting-experiments.md)
- [Prediction API](docs/prediction-api.md)
- [Verification rules](docs/VERIFICATION.md)
- [Project state](docs/STATE.md)
- [Roadmap](docs/ROADMAP.md)
