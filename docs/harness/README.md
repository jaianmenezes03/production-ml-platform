# Agent harness

How coding agents work on this repository, and why the rules are built this way. The harness is the set of
instructions, permissions, hooks, worktrees and gates around the agents. It decides what an agent sees when it
starts, what it may not do, and what has to pass before its work reaches `main`.

The working files of the harness stay on the machine of the owner and are not committed. This page describes them,
and [`settings.example.json`](settings.example.json) is a sanitized copy of the project settings of Claude Code.

## Pieces

| Piece | Role |
| --- | --- |
| `AGENTS.md`, `CLAUDE.md` | Local instructions. `CLAUDE.md` loads the shared rules and the project state, and lists what a compacted session must keep: the active work, branches, worktrees, file ownership, open review findings and the decisions of the owner |
| `.claude/settings.json` | Deny rules and hooks, see [below](#permissions-and-hooks) |
| `.claude/parallel.md` | Rules for parallel work: one task, one branch, one worktree, declared files per task, and who may edit shared files |
| `.claude/agents/` | Worker roles such as backend, data, frontend, ML, platform and QA. Each runs in its own worktree, edits only the files of its task, and never pushes or merges |
| `.claude/skills/` | Repeatable procedures: recall the lessons that apply before a task, show the evidence before saying a task is done, turn confirmed defects into lessons, and replace repeated mistakes with automatic checks |
| `.claude/learning/` | A log of review findings and lessons. An independent review by another model runs read-only on a copy of the branch, and each finding is judged in the code before it counts |
| `.claude/observability/` | Records of agent runs and tasks, collected when a subagent stops, with a report of review findings, corrections and token use |
| `orca.yaml`, `.worktreeinclude` | Orca setup for a new worktree: install the locked environment before the agent starts, and copy the local instruction files into it |
| [`CONTRIBUTING.md`](../../CONTRIBUTING.md), [`docs/VERIFICATION.md`](../VERIFICATION.md), [`docs/STATE.md`](../STATE.md), [`docs/LESSONS.md`](../LESSONS.md) | Committed rules, the proof each kind of change needs, the current state and the lessons learned |

## Permissions and hooks

The deny list blocks reading `.env` files, force pushes, commits and pushes that skip the hooks, `terraform apply`
and `terraform destroy`, and deleting the repository. The same rules are written for Bash and for PowerShell,
because the agents run on Windows.

Hooks bring the context back without relying on the memory of the model:

- **Session start.** On a new or cleared session, the bootstrap shows where the project stands and checks the
  machine. On a resumed or compacted session, the hook prints the branch, the worktrees, the last commits and
  `docs/STATE.md`, so the session continues from the files and not from a summary.
- **Subagent stop.** When a subagent finishes, a hook records its run for the observability report.

More hooks exist in the user settings of the machine. They are personal and are not described here.

## Parallel work

```mermaid
flowchart LR
    plan[Plan: independent tasks, files declared] --> split{Same files?}
    split -->|yes| seq[Run one after the other]
    split -->|no| par[One worktree and branch per task]
    par --> work[Session works, runs the gates, reports evidence]
    seq --> work
    work --> audit[Scope check, pairwise merge check, gates again, independent review]
    audit --> pr[One pull request per task]
    pr --> ci[CI and pull request rules]
    ci --> merge[Merge when every check is green]
```

Today three sessions run in parallel in Orca: the backend core with the serving benchmarks, the operations console,
and the cluster with release and rollback. An orchestrator agent checks them every 5 minutes, reads the terminals,
gives a free session the next independent task, and settles conflicts between sessions.

## Design decisions

**Worktree isolation instead of one checkout.** Each session has its own files, branch and virtual environment. A
session cannot overwrite the uncommitted work of another, and a broken environment in one worktree does not stop the
others. The cost is disk space and one environment per worktree, and merges still need a conflict check.

**A deny list instead of trusting instructions.** Instructions can be forgotten after a long session or a
compaction. A deny rule is enforced by the tool, so a force push or a skipped hook fails even when the agent tries
it. The list is short on purpose. It covers actions that lose history, leak secrets or change infrastructure, and
leaves normal work alone. It is not a sandbox: a deny rule matches the start of a command, and a determined process
could find another way. The gates in CI are the second line.

**Gates that the pull request cannot change.** The pull request workflow runs from `main` and only reads the
proposed commits. Removing a test or loosening a gate fails unless the owner adds the `gate-change` label.

**The orchestrator never bypasses a gate.** It merges only when every check is `SUCCESS`, and it uses
`--match-head-commit`, so a commit pushed after the checks ran is not merged by mistake. It does not push with
force, skip hooks or add the `gate-change` label. Loosening a gate, changing the architecture, costs, paid cloud,
deploys and deleting data stay with the owner.

**Lessons become checks.** A confirmed defect becomes a lesson, and a lesson that repeats should become a test, a
type rule, a lint rule or a CI step. [`docs/LESSONS.md`](../LESSONS.md) keeps the rules that are still written text.

## Limitations

- The harness files are local, so a fresh clone gets the committed gates but not the agent instructions, hooks or
  deny rules. The sanitized settings here show the design, not a drop-in setup.
- Deny rules and hooks reduce mistakes. They do not prove that an agent did the right thing. Only the tests, the
  review and CI do that.
- Independent review by another model finds real defects, and it also reports false alarms. Every finding is checked
  in the code before a change is made.
- Parallel work helps only when tasks touch different files. Tasks that share files run one after the other, and
  measurements that need a quiet machine wait for the other sessions to pause.
- There is no measurement yet that compares this workflow with the same work done one task at a time, so no speed
  gain is claimed here.
