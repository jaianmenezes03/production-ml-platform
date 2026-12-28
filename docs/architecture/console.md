# Console design

Status: the pages of F1 exist, and the others only say what is missing. The decision is in
[ADR-013](../adr/013-operations-console.md) and the work in the [plan](../plans/console.md).

```mermaid
flowchart LR
    mlflow[(MLflow)] --> export[registry: export]
    manifest[Manifest of the splits] --> export
    export -->|history.json, committed| console[Console, static files]
    console -->|/api, from Phase 4| proxy[Same origin proxy]
    proxy --> serving
    proxy -->|read only, from Phase 5| later[Release and monitoring contracts]
```

## Folders

```text
frontend/
  src/
    app/          providers, router, layout, error boundary
    routes/       one file per page, only composition
    features/     overview, registry, and one folder for each later page
    components/   ui, charts, data and feedback, shared by the features
    evidence/     history.json, its schema and its reader
    api/          generated types and client, from Phase 4
    lib/          format of numbers, units and times
    test/         fixtures and handlers, never imported by the application
  e2e/
```

A feature never imports another feature, and `components` never imports a feature or a route. Lint checks both.

## Pages

| Route | Page | First step |
| --- | --- | --- |
| `/` | Overview | F1 |
| `/registry` | Model registry | F1 |
| `/registry/versions/:number` | One version, with its origin | F1 |
| `/registry/attempts/:id` | One promotion attempt, with its gates | F1 |
| `/registry/runs` | Comparison of official runs | F1 |
| `/playground` | Fraud playground | F2 |
| `/deployments` | Deployments | F3 |
| `/monitoring` | Monitoring | F4 |
| `/incidents` | Incident intelligence | F5 |
| `/evaluations` | Evaluation studio | F6 |

Filters live in the address, so a view can be shared. Until its step, a page only says what is missing and which phase
brings it. An unknown address, version or attempt has its own not found page.

## Wireframes

```text
+------------+---------------------------------------------------------------+
| Overview   | Overview                    [Historical] newest record, UTC   |
| Playground | Simulated data and simulated costs. Not real fraud.           |
| Registry   +---------------------------------------------------------------+
| Monitoring | Split [Test | Validation]  period, rows, frauds, run          |
| Incidents  | PR-AUC and interval | Simulated cost | Approving everything   |
| Evaluation +---------------------------------------------------------------+
| Deployments| Cost by premise, chart and table                              |
|            | Limitations, link to the model card                           |
|            | Live service: not available, arrives with Phase 4             |
+------------+---------------------------------------------------------------+

+------------+---------------------------------------------------------------+
| (same      | Model registry                              [Historical]      |
|  menu)     | Champion: version, thresholds, run, commit, digest            |
|            | Deployed version: not available, arrives with Phase 5         |
|            +---------------------------------------------------------------+
|            | Attempts: date, candidate, result                             |
|            | Gate | Result | Value | Limit | Reason                        |
|            +---------------------------------------------------------------+
|            | Runs: model, variant, PR-AUC and interval, cost, commit       |
+------------+---------------------------------------------------------------+
```

On a narrow screen the menu becomes a button and tables scroll inside their own area.

## States

Each page handles every state that its source can have.

- **Loading**, **empty**, **error** and **success**
- **Unavailable**: the source does not exist yet, with the phase that brings it
- **Stale**: the last answer is kept with its time, and never shown as current
- **Partial**: one part failed, and the others stay visible
- **Not measured**: a missing value, written in words and different from zero
- **Off** and **not applicable**: a decision that is turned off, or a gate with nothing to compare with. Neither is a
  missing value, and the recorded reason is shown

A historical page does not depend on the live service, and never turns green because of it.

## Tokens

Light theme only. The first four colors are the ones already used in the figures of `training/reports.py`.

| Token | Value | Use | Contrast on white |
| --- | --- | --- | ---: |
| `ink` | `#191919` | Text | 17.58 |
| `ink-secondary` | `#666666` | Labels | 5.74 |
| `grid` | `#efefef` | Lines without meaning | Decorative |
| `series` | `#257de0` | Marks of a chart, never text | 4.13 |
| `link` | `#1b63b8` | Links and focus | 5.96 |
| `passed` | `#1a7f37` | Passed | 5.08 |
| `blocked` | `#b42318` | Blocked, error | 6.57 |
| `attention` | `#8a5a00` | Stale, review | 5.93 |

The page is `#fafafa` and the panels are white. Text needs 4.5 and marks need 3, and all of them also pass on `#fafafa`. A
state always has an icon and a word, never only a color.

## Local use and security

- The development server listens on `127.0.0.1` and forwards `/api`. The port of the service is set in Phase 4
- The historical pages work without Docker, MLflow or the dataset
- Every value in the bundle is public, so it has no address with a password, no token and no transaction
- Text from logs or incidents is shown as text, never as HTML
- The content security policy and the other headers come with the image, in F3
- The console never retries an operation that changes something

## Done

A step is done with the proof of [verification](../VERIFICATION.md), and also:

- Its page was tested in each state above, with the keyboard, on a phone width and on a desktop width
- axe-core finds no critical or serious violation
- What was tested with fixtures and what was tested with the real source are reported apart
