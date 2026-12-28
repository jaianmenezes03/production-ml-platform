# Console design

Status: the pages of F1 and F2 exist, and the others only say what is missing. The visual direction of
2026-12-28 is the light FraudOps shell. The decision is in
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
| `/playground` | Fraud Playground | F2 |
| `/reviews` | Review Queue, without a source yet | Design, then an approved review contract |
| `/models` | Model Registry | F1 |
| `/models/versions/:number` | One version, with its origin | F1 |
| `/models/attempts/:id` | One promotion attempt, with its gates | F1 |
| `/models/runs` | Comparison of official runs | F1 |
| `/registry` | Same registry pages, kept for old addresses | F1 |
| `/registry/benchmarks` | Inference benchmarks, without a source yet | F2 |
| `/inference` | Inference Lab, without a source yet | F2, after measured benchmarks |
| `/monitoring` | Monitoring | F4 |
| `/incidents` | Incidents | F5 |
| `/evaluations` | Evaluation Studio | F6 |
| `/deployments` | Deployments | F3 |

Filters live in the address, so a view can be shared. Until its step, a page only says what is missing and which phase
brings it. An unknown address, version or attempt has its own not found page.

## Wireframes

```text
+------------------+---------------------------------------------------------+
| fraudops.        | Operations > Overview     Search…     Sandbox preview   |
| Local workspace  +---------------------------------------------------------+
| OPERATIONS       | Overview                         newest record, UTC     |
|  Overview        | Historical impact, compact PR-AUC and simulated costs   |
|  Fraud Playground| Champion results, cost chart and table                  |
|  Review Queue    | Replay, mix, incidents: not available until their phase |
| MACHINE LEARNING | Platform provenance                                     |
|  Model Registry  |                                                         |
|  Inference Lab   |                                                         |
|  Monitoring      |                                                         |
| AI RELIABILITY   |                                                         |
|  Incidents       |                                                         |
|  Evaluation Studio                                                         |
| INFRASTRUCTURE   |                                                         |
|  Deployments     |                                                         |
+------------------+---------------------------------------------------------+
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
| `ink` | `#201c2b` | Text | 16.63 |
| `ink-secondary` | `#666274` | Labels | 5.89 |
| `grid` | `#e4e1e9` | Borders and lines without meaning | Decorative |
| `control` | `#746e7e` | Border of a control | 4.91 |
| `series` | `#6854b5` | Main bar of a chart | 5.96 |
| `series-other` | `#c77ca5` | Secondary series | Decorative fill |
| `link` | `#523797` | Links, focus and current page | 8.93 |
| `passed` | `#187553` | Passed | 5.66 |
| `blocked` | `#a8324a` | Blocked, error | 6.52 |
| `attention` | `#9a5c12` | Stale, not finished | 5.37 |

The page is `#fafafc` and the cards are white, with a thin border and a light shadow. Text needs 4.5 and marks need 3.
A state always has a word, never only a color. The type is Geist Sans and Geist Mono, served from the build.
Numbers, ids and digests use the monospaced font, and numbers in a table stand on the right. Headings stay at 24 px,
and a primary number stays between 28 and 36 px.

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
