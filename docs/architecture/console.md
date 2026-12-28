# Console design

Status: the pages of F1 and F2 exist, and the others only say what is missing. The decision is in
[ADR-013](../adr/013-operations-console.md) and the work in the [plan](../plans/console.md).

```mermaid
flowchart LR
    mlflow[(MLflow)] --> export[registry: export]
    manifest[Manifest of the splits] --> export
    export -->|history.json, committed| console[Console, static files]
    console -->|/api| proxy[Same origin proxy]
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
    api/          generated types, checks and client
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
| `/registry/benchmarks` | Inference benchmarks, without a source yet | F2 |
| `/playground` | Fraud playground | F2 |
| `/deployments` | Deployments | F3 |
| `/monitoring` | Monitoring | F4 |
| `/incidents` | Incident intelligence | F5 |
| `/evaluations` | Evaluation studio | F6 |

Filters live in the address, so a view can be shared. Until its step, a page only says what is missing and which phase
brings it. An unknown address, version or attempt has its own not found page.

## Wireframes

```text
+--------------+-------------------------------------------------------------+
| FraudOps     | Results > Overview              (Historical · Frozen Test)  |
|              +-------------------------------------------------------------+
| Results      | Overview                               newest record, UTC   |
|  Overview    | Champion, period, rows, frauds, run     [Test | Validation] |
|  Registry    | PR-AUC and interval | Simulated cost | Approving everything |
| Operations   | Good declined       | ROC-AUC        | Brier score          |
|  Playground  | Cost by premise, chart and table                            |
|  Deployments | Cost premises                                               |
|  Monitoring  | Limitations, link to the model card                         |
| Reliability  | Live service: not available, arrives with Phase 4           |
|  Incidents   |                                                             |
|  Evaluation  |                                                             |
+--------------+-------------------------------------------------------------+

+--------------+-------------------------------------------------------------+
| (same menu)  | Results > Model registry        (Historical · Registry)     |
|              +-------------------------------------------------------------+
|              | Champion: version, thresholds, run, commit, digest          |
|              | Attempts: date, candidate, result, one mark for each gate   |
|              | Versions: model, date, thresholds, commit                   |
|              | Deployed version: not available, arrives with Phase 5       |
+--------------+-------------------------------------------------------------+
```

The top bar says what the page shows: the frozen test, validation, or the registry. A page without a source says so, and is
never called historical.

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

Light theme only. They are in `frontend/src/styles/index.css`.

| Token | Value | Use | Contrast on white |
| --- | --- | --- | ---: |
| `ink` | `#0f172a` | Text | 17.85 |
| `ink-secondary` | `#475569` | Labels | 7.58 |
| `grid` | `#e2e8f0` | Borders and lines without meaning | Decorative |
| `control` | `#74849b` | Border of a control | 3.81 |
| `series` | `#2563eb` | Main bar of a chart | 5.17 |
| `series-other` | `#64748b` | Bars compared with the main one | 4.76 |
| `link` | `#1d4ed8` | Links, focus and current page | 6.70 |
| `passed` | `#15803d` | Passed | 5.02 |
| `blocked` | `#b91c1c` | Blocked, error | 6.47 |
| `attention` | `#92400e` | Stale, not finished | 7.09 |

The page is `#f8fafc` and the cards are white, with a thin border and a light shadow. Text needs 4.5 and marks need 3, and
all of them also pass on the page and on the soft background of their badge. A state always has a word, never only a color.
Numbers, ids and digests use the monospaced font, and numbers in a table stand on the right.

## Local use and security

- The development and preview servers listen on `127.0.0.1` and forward `/api` to the prediction API
- They add the API key, only to requests of the page itself. The browser never has it
- The playground sends a request once, and only after a click. It shows the decision of the service and never works one out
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
