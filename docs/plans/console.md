# Operations console

Goal: a reviewer uses the platform and follows every number back to its run, commit and data.
The decision is in [ADR-013](../adr/013-operations-console.md) and the design in [the console](../architecture/console.md).
Steps F0 to F7 do not renumber the [roadmap](../ROADMAP.md). Each one starts only when the phase it shows is done.

## Tasks

- [x] **F0. Discovery.** `docs/adr/013-operations-console.md`, `docs/architecture/console.md`, `docs/plans/console.md`,
  `docs/ROADMAP.md`, `docs/STATE.md`. Find the real source of each page, the gaps, and propose the architecture.
  Check: each source marked as available was read, no path of a missing API is written, and no gate changes.
  Evidence: on 2026-12-27 the MLflow store was read without changing it. The 11 cost scenarios, the 16 runs of the study,
  the periods, the checksums and both attempts agree with `docs/model-card.md`. An independent review found nine
  problems in these documents, and all were corrected.
- [x] **F1.1. Export.** `registry/export.py`, `tests/unit/test_export.py`, `frontend/src/evidence/history.json`. Write the
  official runs, versions, champion and attempts from MLflow to one file.
  Check: on a temporary store, development, demo and failed training runs stay out, and a champion without an approved
  record is refused. A failed attempt stays in, also without a report. A threshold that is off is written as off, as in
  run `392d673d`. Two exports are equal, and each value matches MLflow and the model card.
  Evidence: on 2026-12-27, two exports of a copy of the real store gave the same bytes, with 20 runs, 2 versions and 2
  attempts. `tests/unit/test_committed_history.py` compares the file with every table of results in the model card.
- [x] **F1.2. Toolchain.** `frontend/`, `.gitignore`, `.github/workflows/ci.yml`, `tools/check_test_integrity.py`,
  `tests/unit/test_check_test_integrity.py`. Lint, format, types, tests, build and audit, in their own CI job.
  Check: a clean install works on Linux and Windows. A type error, a failing test, a removed test and a new suppression
  each fail, and so does a looser setting of TypeScript, ESLint, Vitest or the package scripts. The Python tests prove the
  integrity rules, because the pull request is judged by the version on `main`. Needs the `gate-change` label.
  Evidence: a type error, a failing test and imports across features or from test code were each refused.
  `tests/unit/test_check_test_integrity.py` has one case for each rule. Linux and Windows run it in the CI of the pull
  request.
- [x] **F1.3. Shell.** `frontend/src/app/`, `frontend/src/components/`, `frontend/src/routes/`. Navigation, design tokens
  and the states of a page.
  Check: each route opens by its address and after a refresh, works with the keyboard and at 360 px, and axe-core finds no
  serious violation. Pages without a source say which phase brings them.
  Evidence: 14 addresses opened, refreshed and checked with axe-core at 1280 and 360 px, with no serious violation. The
  first run found tables that made the whole page wider, now fixed. The menu and the content work with the keyboard.
- [x] **F1.4. Overview.** `frontend/src/features/overview/`. Final results, cost premises and limitations.
  Check: the numbers on the page are the ones in the file, with split, period, interval and run. A missing value is never
  shown as zero, and a broken file gives an error.
  Evidence: the tests expect the numbers of the model card. A run without test results, a cost of zero, a damaged file and
  a failed reload were tested with changed copies of the file.
- [x] **F1.5. Model registry.** `frontend/src/features/registry/`. Versions, champion, attempts with each gate, and the
  comparison of runs.
  Check: both attempts show all eight gates with value, limit and reason. Three are blocked in `e3c297fe`, and in
  `26c4678e` the two without a champion to compare with say so. The champion is never called deployed.
  Evidence: both real attempts show eight gates, with three blocked in `e3c297fe` and two without a champion in `26c4678e`.
  Attempts that failed before and after their report were tested with changed copies.
- [x] **F1.6. Demonstration.** `frontend/README.md`, `README.md`, `docs/architecture/overview.md`. Browser tests on the
  built page with the real file, bundle size and render time measured, and a limit set from them.
  Check: every command of the console runs as written from a clean clone, with MLflow stopped. The export is checked
  apart, because it needs MLflow and the manifest.
  Evidence: a clean clone was installed, checked and opened in a browser with no MLflow running. The first page needs
  303 KB of compressed JavaScript, with a limit of 330 KB. The times are in `frontend/README.md`.
- [x] **F1.7. Interface design.** `frontend/src/`, `frontend/e2e/`, `docs/architecture/console.md`. Menu by sections, top bar
  with the place and the source of the page, result cards, tables, chart and pages without a source.
  Check: every number and state stays the same, no earlier test is removed or loosened, and axe-core finds no violation of
  any level at 1280 and 360 px.
  Evidence: the tests of F1 pass without a change in what they expect. The stricter axe-core found repeated names of
  regions and an error page without a title, both fixed. The bars of the chart can be read with the keyboard.
- [x] **F2. Playground.** `frontend/src/api/`, `frontend/src/features/playground/`, `frontend/e2e/`, `frontend/vite.config.ts`.
  Form from the real schema, answer, version and errors. The registry also gets the view of the inference benchmarks, which
  has no source before task 5 of Phase 4.
  Check: against the running service, one valid, one invalid and one late request, without mocks.
  Evidence: on 2026-12-28 `pnpm test:live` ran against the API with the packed champion and the histories of Phase 3. A
  new card and a known one were answered, and the page showed the score, decision and version received. An invalid day,
  a conflict, a late store and a wrong key gave 422, 409, 503 and 401. The key was in nothing that the browser received.
- [x] **F2.1. Redesign.** `frontend/`, `docs/architecture/console.md`, `docs/adr/013-operations-console.md`. New shell,
  overview, registry and playground, and the design profile with the six pages that have no source.
  Check: the numbers of the real console stay the ones of the file, no earlier test is removed, and the real build has no
  text of the fixtures. Every page of both builds passes axe-core and fits at 1440, 1280, 768, 390 and 360 px.
  Evidence: on 2026-12-28 `pnpm check` and 96 browser tests passed, on desktop and phone. JavaScript has 191 KB on the
  first page and 368 KB on all of them. The test on the real API did not run again.
- [x] **F2.2. Inference benchmarks.** `tools/export_benchmark.py`, `frontend/src/features/inference/`, `frontend/src/evidence/`.
  The inference lab with level 1 of the benchmarks, from `benchmarks/model.json`.
  Check: every number comes from that file, the page does not present it as the time of the API, and the levels without
  a result say so. The JavaScript stays under the limit that already exists.
  Evidence: `tests/unit/test_export_benchmark.py` writes the file again and compares it with the committed one.
  `src/routes/benchmarks.test.tsx` expects medians taken by hand from the rounds.
- [x] **F3.1. Image.** `frontend/Dockerfile`, `frontend/Caddyfile`, `tests/stack/test_console_image.py`,
  `frontend/e2e/policy.spec.ts`. The built files and the proxy to the API in one image, without a shell or root.
  Check: page and API answer on the same origin, and only the page gets the key. A stopped API is visible and leaves no key
  in the log. Every answer has the security headers, also an error, and the pages work in a browser with the policy.
  Evidence: `tests/stack/test_console_image.py` and `frontend/e2e/policy.spec.ts`, in the jobs `stack` and `frontend` of CI.
- [x] **F3.2. Chart.** `deploy/fraud-console/`, `deploy/kind.yaml`, `tools/release_console.py`, `tools/cluster.py`,
  `tests/cluster/test_console.py`. The console in the local cluster, beside the API.
  Check: page and API answer on the same origin in the cluster, and the image is rolled back once.
  Evidence: `tests/cluster/test_console.py` in the job `cluster` of CI. A prediction through the page came from the model of
  the API, and a request without the page got 401. A new image replaced the old one without a failed request. A broken one
  went back to the same pod and the same key.
- [x] **F3.3. Deployments page.** `tools/export_releases.py`, `frontend/src/features/deployments/`, `frontend/src/evidence/`.
  Needs task 5 of Phase 5, which writes its source.
  Check: the served version comes from the record and never from the champion, and a rollback says which version was tried.
  Evidence: on 2026-12-29 the owner accepted the records of CI, if each one says that it is a test. The file has the 17
  releases of [run 52562459052](https://github.com/jaianmenezes03/production-ml-platform/actions/runs/52562459052) of `main`, at
  commit `0115612`, good and bad. Each one shows its run, its test and that the model is a small one trained on made-up rows.
  No version number is shown, because the registry does not have that model. A wrong setting says which one it was.
  `tests/unit/test_export_releases.py`, `frontend/src/routes/releases.test.tsx` and `frontend/e2e/console.spec.ts` check it.
- [x] **F3.4. Release of the champion.** `frontend/src/evidence/`. Run `poe release` with the champion in the local cluster, and
  export its record beside the ones of CI.
  Check: the page shows the version that the pods said, which is in the registry, and the tests still say that they are tests.
  Evidence: on 2026-12-29 `poe release` put version 1 in the local cluster, from commit `2647d4f`, in 74 seconds. Both pods gave
  the 12 expected answers, and `/v1/model` gave the same version and digest. The cluster was deleted after it. The 17 releases of
  CI did not change. `frontend/src/routes/releases.test.tsx` and `frontend/e2e/console.spec.ts` check both kinds.
- [ ] **F4.1. Database benchmark.** `tools/export_benchmark.py`, `frontend/src/evidence/`, `frontend/src/features/monitoring/`.
  PostgreSQL against ClickHouse, by query and by size. Needs task 5 of Phase 6.
  Check: every number comes from the file of that task. A tie is shown as a tie, no database is called the winner, and the
  page says so if this volume does not need ClickHouse. The parts without a source still say what is missing.
- [ ] **F4.2. Export of the monitoring.** `src/fraud_platform/monitoring/export.py`, `tests/`, `frontend/src/evidence/`. Periods,
  drift, freshness, skew and performance, in one file with run, commit, data and label policy. Needs tasks 14 and 15 of
  Phase 6.
  Check: two exports are equal, and each number is the one of its source. A card, a transaction, an official result with a
  `pending` label and a provisional one without its coverage are each refused. Official, provisional and estimated values
  have different fields.
- [ ] **F4.3. Drift.** `frontend/src/features/monitoring/`, `frontend/src/routes/`, `frontend/src/fixtures/`. The page moves to
  the real console and its made-up data goes away. Needs F4.2.
  Check: a stable period and a drifted one, each with its reference, method and limit. A stopped updater shows as skew and
  freshness, and not as drift. The page says that the period is synthetic and that drift is not a loss of performance.
- [ ] **F4.4. Performance and labels.** `frontend/src/features/monitoring/`. The three states of a label, and the official,
  provisional and estimated results apart. Needs F4.3.
  Check: a period without labels shows no performance, and never zero. An open cohort shows its coverage, and no precision,
  PR-AUC or total cost. A slice with few frauds has no verdict. A corrected result stands next to its earlier version, and
  the delays of the labels are called hypotheses.
- [ ] **F4.5. Alerts, requests and failures.** `src/fraud_platform/monitoring/export.py`, `frontend/src/evidence/`,
  `frontend/src/features/monitoring/`. Each alert, each retraining request with its evidence and its gates, and the times of
  each failure. Needs F4.2, and tasks 13, 16 and 17 of Phase 6.
  Check: a drift without a request says why. Of the three candidates of task 16, the two blocked ones show the gate that
  stopped them, and the third shows the result it got. Text of an alert with HTML is shown as text. Following an incident
  to its cause stays in F5.
- [ ] **F4.6. Cost.** `tools/`, `frontend/src/evidence/`, `frontend/src/features/monitoring/`. The report of task 4 of Phase 7,
  which it needs. Its command only copies the file, and calculates nothing.
  Check: the cost of the decisions and the cost of a prediction are never added. Each value says if it is measured or a
  premise, and each cost of a prediction has its load, used and reserved. An amount below one cent is not shown as zero, and
  a period without labels has no cost of decisions.
- [ ] **F5. Incidents.** Needs the exercises of Phase 7 and an approved plan for the reliability extension.
  Check: one real incident followed to its sources, and hostile text shown as text.
- [ ] **F6. Evaluations.** Needs an approved plan for the reliability extension.
  Check: passed, failed, not evaluated and needs review are all different on the page.
- [x] **F7.1. Console in the journey.** `docs/journey.md`, `tests/unit/test_journey.py`. The first attempt of the journey built the
  console and never opened it. Now it is a step, beside the service and the model of the reader.
  Check: the workflow `journey` runs the step in a new clone. The page says which numbers are of the reader and which are ours.
  Evidence: on 2026-12-29 the whole page [passed](https://github.com/jaianmenezes03/production-ml-platform/actions/runs/52622559978)
  in a new clone, and the console started beside the service of that clone. `tests/unit/test_journey.py` compares the address,
  the examples and the labels of the page with the code. Nobody followed the step in a browser, which is part of task 8 of Phase 8.
- [ ] **F7.2. Portfolio.** Needs F1 to F6 and Phase 8.
  Check: an independent engineer follows the documented journey from a clean clone.

F1.1 and F1.2 share no files and can go side by side. F1.3 comes after F1.2, then F1.4 and F1.5 side by side, then F1.6.
F2 and later are divided into small tasks when they start. F4 was divided earlier, on 2026-12-29, and waits for its sources.

### Rules of F4

F4.1 to F4.5 are task 19 of [Phase 6](phase-6.md), whose criteria do not change. It comes after its tasks 17 and 18, apart from F4.1.

- **Order.** F4.2, F4.3 and F4.4, each one after the one before. Then F4.5. F4.1 and F4.6 need none of
  them, but they change the same folder, so no two run side by side
- **No format before its source.** The schema of a file is written from the first real result. The made-up report of the
  design profile is not a contract. It counts labels only as confirmed or pending, and Phase 6 has three states
- **Size.** On 2026-12-29 all the pages had 345 KB of JavaScript, with a limit of 370, and the results 16 KB of 40. The
  monitoring view of the design, added to the real build only to measure it, brings the pages to 366 KB. So F4.3 alone almost
  fills the limit, and F4.1, F4.4, F4.5 and F4.6 are not in that number. Before the first of them, the owner decides between
  a smaller bundle and a higher limit, which needs `gate-change`. The first page went from 167.1 to 167.3 KB, with a limit of
  330, because the charts only load with the pages that use them
- **Everything stopped.** Each page is tested with no service running, and in each state of [the console](../architecture/console.md#states)

Decided by the owner on 2026-12-29:

1. **F4.1 comes earlier**, right after task 5 of Phase 6, because the owner stops there to see that result
2. **The cost and the database benchmark are tabs of `/monitoring`**, and not pages of their own in the menu

## Integration matrix

Only the prediction has an HTTP address, described in [openapi.json](../../src/fraud_platform/serving/openapi.json). `monitoring` is empty.

| Capability | Source today | Schema | Access | Owner | State |
| --- | --- | --- | --- | --- | --- |
| Final results | MLflow, experiment `fraud-training`, run `fcebf683`, metrics `test.*` and `validation.*` | `evaluate` and `log_evaluation` in `training/pipeline.py` | Export | Phase 1 | Available |
| Cost premises and scenarios | `files/validation_sensitivity.json` and `files/test_sensitivity.json` of the run | `ScenarioResult` | Export | Phase 1 | Available |
| Simulator study | 16 runs of commit `638ee4f`, parameter `variant` | Metrics `validation.*` and `validation_mixed_cards.*` | Export | Phase 1 | Available |
| Rows, frauds, features, commit, checksums | `identity.json` of each run | `RunIdentity` | Export | Phase 1 | Available |
| Period of each split | `manifest.json` of the splits, joined by checksum | `ingestion/split.py` | Export | Phase 1 | Available, local file |
| Versions and thresholds | MLflow model `fraud-model`, tags of each version | `ModelVersion` | Export | Phase 2 | Available |
| Champion | Alias `champion`, read by `current_champion()` | `Champion` | Export | Phase 2 | Available |
| Attempts and gates | Experiment `fraud-promotion`, `promotion.json` | `save_report` in `registry/promotion.py` | Export | Phase 2 | Available |
| Limitations | `docs/model-card.md` | Text | Link | Phase 1 | Available |
| Prediction | `POST /v1/predictions` of `serving` | `serving/openapi.json` | API key, added by the proxy | Phase 4 | Available, local |
| Inference benchmarks | `benchmarks/model.json` | `Report` in `tools/benchmark_report.py` | Export | Phase 4, tasks 5, 6 and 9 | Level 1 available |
| Feature provenance | None. The features come from `features/history.py` | None | Not decided | Phases 3 and 4 | Missing |
| Explanation of a score | None | None | Not decided | No phase has it | Missing |
| Served version, pods, steps and checks of a release | `artifacts/releases` | `Release` in `tools/export_releases.py` | Export | Phase 5, task 5 | One release of the champion, in the local cluster, and tests of CI |
| Telemetry of a release | None | None | Not decided | Phases 5 and 6 | Missing |
| Database benchmark | None | None | Export | Phase 6, task 5 | Missing |
| Drift, delayed labels, performance | None | None | Export | Phase 6, tasks 14 and 15 | Missing |
| Alerts, retraining requests, failures | None | None | Export | Phase 6, tasks 13, 16 and 17 | Missing |
| Measured cost | None | None | Export | Phase 7, task 4 | Missing |
| Incidents | None | None | Not decided | Phase 7 | Missing |
| Retrieval and evaluations | None | None | Not decided | No approved plan | Missing |

The export is a command and not an endpoint. Only someone with access to the MLflow server can run it.

## Gaps

For F1:

- **The curves are images.** The calibration table is only in a PNG of the run, so there is no interactive chart of it.
  Logging it as JSON needs a new official run, which belongs to `training`
- **The cost of a run has no interval.** Only its ranking metrics and Brier score do, and the page must say it. An attempt
  with a champion has the interval of the cost difference, in `details.comparison`
- **Two official runs were replaced.** `8fd02b8a` and `f570aa33`, from commit `24a424e`, are older trainings of the same
  settings. The page lists them, but the results come from the runs named in the model card
- **MLflow also has its own demo data**, with an experiment and three prompt models. The export chooses by name
- **A threshold can be off.** Versions and `promotion.json` save the text `inf`, the scenario files save `null`, and the
  metric is not logged. In a gate, `null` means missing or nothing to compare with, and the reason says which
- **The repository is public**, so a link to a commit works for anyone

For the backend phases, to be decided there and not here:

- **Phase 4, prediction.** The model uses amount, category, hour, distance and card history. A request then needs at least
  card, time, amount, category and both positions. The answer should bring the score, decision, thresholds, model version
  and a request id. Times in the dataset have no time zone
- **Phase 4, errors.** One format for invalid input, limits, timeouts and a store that is down
- **Phase 4, history.** The API does not say which cards it knows. The playground has an example with card 1, which is in the
  training split, and the answer says if the card was known
- **Phase 4, time.** The API does not give its own time, so the playground shows only how long the browser waited
- **Phase 5, release.** A record says what the pods served when the release ended. Nothing says it live
- **Phase 6, monitoring.** Totals come ready in the exported file, with period, sample size and share of known labels
- **Explanations.** SHAP is in no phase. The owner decides if it enters the roadmap

The reliability extension, called R1 to R7 in the frontend request, is not in this repository. F5 and F6 wait for it.

## Rules that F1 has to respect

- `artifacts/` and `dist/` are ignored at any depth, so no source folder can have those names
- Only one task in all of `docs/plans/` can be marked as active. While the backend uses that mark, the console does not
- A change in `tools/` or in a workflow waits for the owner to add `gate-change`
