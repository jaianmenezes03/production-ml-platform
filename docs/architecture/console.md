# Console design

Status: the pages of F1 and F2 exist, and the others say what is missing. The design of all of them can be seen with
made-up data in the [design profile](#design-profile). The decision is in
[ADR-013](../adr/013-operations-console.md) and the work in the [plan](../plans/console.md).

```mermaid
flowchart LR
    mlflow[(MLflow)] --> export[registry: export]
    manifest[Manifest of the splits] --> export
    benchmark[benchmarks/model.json] --> exporter[tools: export_benchmark]
    records[artifacts/releases] --> releases[tools: export_releases]
    ci[Release tests of a run of main in CI] --> releases
    releases -->|history-releases.json, committed| console
    exporter -->|history-benchmark.json, committed| console
    export -->|history.json, committed| console[Console, static files]
    console -->|/api| proxy[Same origin proxy]
    proxy --> serving
    monitoring[Monitoring and cost results] -.->|exported file, from F4| console
```

## Folders

```text
frontend/
  src/
    app/          providers, router, layout, error boundary
    routes/       one file per page, only composition
    features/     one folder for each page of the menu
    components/   ui, charts, data, feedback and tremor, shared by the features
    evidence/     the three exported files, their schemas and their reader
    api/          generated types, checks and client
    lib/          format of numbers, units and times
    fixtures/     made-up data, only in the design profile
    test/         helpers of the tests, never imported by the application
  e2e/
```

A feature never imports another feature, and `components` never imports a feature or a route. Lint checks both.

## Pages

| Route | Page | Source |
| --- | --- | --- |
| `/` | Overview, with the frozen test and the champion | F1 |
| `/results` | Final results, by split and premise | F1 |
| `/playground` | Fraud playground | F2 |
| `/reviews`, `/reviews/:id` | Review queue | No approved plan |
| `/models` | Model registry, the champion beside another version | F1 |
| `/models/versions`, `/models/versions/:number` | Versions, and the origin of one | F1 |
| `/models/promotion`, `/models/attempts/:id` | Promotion attempts, and the gates of one | F1 |
| `/models/runs` | Comparison of official runs | F1 |
| `/inference` | Inference lab, with the benchmark of the model | F2.2. Levels 2 and 3 wait for tasks 6 and 9 of Phase 4 |
| `/monitoring` | Model monitoring, with tabs for the database benchmark and the cost | F4 |
| `/incidents`, `/incidents/:id` | Incidents, and the investigation of one | F5 |
| `/evaluations` | Evaluation studio | F6 |
| `/deployments` | Deployment and reliability, from the records of the releases | F3.3 and F3.4. One release of the champion, and tests of CI that say it |

The old addresses under `/registry` go to the new ones.

Filters live in the address, so a view can be shared. Until its step, a page only says what is missing and which phase
brings it. An unknown address, version or attempt has its own not found page.

## Wireframes

```text
+------------------+---------------------------------------------------------+
| fraudops.        | [Search pages, Ctrl K]        (Historical, Frozen Test) |
|                  +---------------------------------------------------------+
| Operations       | Risk intelligence                    newest record, UTC |
|  Overview        | Historical impact: cost, PR-AUC  | Model champion       |
|  Fraud Playground| Replay activity                  | Decision mix         |
|  Review Queue    | Incident activity     | Platform provenance             |
| Machine Learning |                                                         |
|  Model Registry  +---------------------------------------------------------+
|  Inference Lab   | Model registry         [Versions | Compare | Promotion] |
|  Monitoring      | Champion                 | Challenger                   |
| AI Reliability   | Precision and recall             | Comparison summary   |
|  Incidents       | Lineage: data > run > validation | Promotion checks     |
|  Evaluation      |          > registry > promotion  |                      |
| Infrastructure   |                                                         |
|  Deployments     |                                                         |
+------------------+---------------------------------------------------------+
```

The comparison uses validation for both versions. The test result of the champion never stands beside it, because the
other version was not measured on test.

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

## Design profile

`vite --mode design-fixture` shows every page with made-up data, so that the design can be judged before its source
exists. It is a separate build, and the commands are in the [README](../../frontend/README.md#design-profile).

- A notice on every page says that nothing was executed, and each panel with made-up data has its own badge
- `src/fixtures/` is only imported by this profile and by its tests. A browser test builds both and fails if a text of the
  fixtures is in the real one
- A decision in the review queue stays in the tab. The playground answers without asking the service
- When the source of a page arrives, its route moves to the real console and its fixture goes away. The inference lab
  keeps its fixture until levels 2 and 3 exist, because it also shows the stages of a request and batches. The deployments
  page keeps its own because a record has no telemetry of the release

These rules of the design also hold for the real data that comes later.

- Two runs are compared only with the same data, conditions and rubric. The others stay out, with the reason
- A sum of stages comes from one traced request, and never from the p95 of each stage
- Steps that ran together overlap, and their total is the time that passed
- What is serving now is separate from the release that the reader chose
- A label that is late, a judge that did not answer and a step without a record are never zero, and never a pass
- A similarity is not a probability, and a human review is not a confirmed fraud label

## Tokens

Light theme only. They are in `frontend/src/styles/index.css`.

| Token | Value | Use | Contrast on white |
| --- | --- | --- | ---: |
| `ink` | `#201c2b` | Text | 16.63 |
| `ink-secondary` | `#666274` | Labels | 5.89 |
| `grid` | `#e4e1e9` | Borders and lines without meaning | Decorative |
| `control` | `#8b8599` | Border of a control | 3.55 |
| `series` | `#6854b5` | Main series, and the main button | 5.96 |
| `series-other` | `#c77ca5` | Second series | 3.06 |
| `series-third` | `#7d8294` | Third series | 3.82 |
| `link` | `#523797` | Links, focus and current page | 8.93 |
| `rose` | `#a13e73` | Needs attention, and made-up data | 6.08 |
| `passed` | `#187553` | Passed | 5.66 |
| `blocked` | `#a8324a` | Blocked, error | 6.52 |
| `attention` | `#8f5410` | Stale, not finished | 6.10 |

The page is `#fafafc` and the cards are white, with a thin border and a light shadow. Text needs 4.5 and marks need 3. Text
also passes on the page and on the soft background of its badge. `series-other` only passes on white, so charts stay
on white cards, and each one has a legend and a table with its values. A state always has a word, never only a color.
The fonts are Geist and Geist Mono, served by the console. Digits have one width, and numbers in a table stand on the right.

Motion only moves what a selection changed, and stops for a reader who asked for less of it. It never hides text.

## Local use and security

- The development and preview servers listen on `127.0.0.1` and forward `/api` to the prediction API
- They add the API key, only to requests of the page itself. The browser never has it
- The playground sends a request once, and only after a click. It shows the decision of the service and never works one out
- The historical pages work without Docker, MLflow or the dataset
- Every value in the bundle is public, so it has no address with a password, no token and no transaction
- Text from logs or incidents is shown as text, never as HTML
- The image serves the files with Caddy, and does the same as those servers for `/api`. It also sends the content security
  policy and the other headers. Styles can be inline, because an open menu needs one, and scripts cannot
- The image answers only to `localhost` and `127.0.0.1`, so another site cannot point its own name to it
- In the cluster its pod is ready when the page answers, also with the API down, because the records do not need it
- The console never retries an operation that changes something

## Done

A step is done with the proof of [verification](../VERIFICATION.md), and also:

- Its page was tested in each state above, with the keyboard, on a phone width and on a desktop width
- axe-core finds no critical or serious violation
- What was tested with fixtures and what was tested with the real source are reported apart
