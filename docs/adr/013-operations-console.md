# ADR-013: Operations console

Status: accepted
Date: 2026-12-27

## Context

The results, the champion and the promotion attempts can only be seen in MLflow and in the model card. A reviewer
needs one place to follow a number back to its run. Phases 1 and 2 are done, but no HTTP API of the platform exists
before Phase 4. The console must be useful now without inventing data or a second backend.

## Options

For the application:

1. Links to MLflow and Grafana only. No code, but nothing connects the result, the gates and the limitations
2. A static single page application, built with Vite
3. Next.js. It adds a Node server that nothing here needs

For the results that exist today:

1. The browser calls MLflow. The local server has no permissions, so the page could also change the registry
2. A new read API now. It would come before the serving design of Phase 4
3. A JSON file written from MLflow by a command and committed with the console

## Decision

Option 2 for the application and option 3 for the results.

- **Stack.** React, strict TypeScript, Vite, Tailwind CSS, shadcn/ui, React Router, TanStack Query and Table,
  Recharts and Zod. Vitest, Testing Library, MSW, Playwright and axe-core for tests. Each package is added with the
  code that uses it. Icons are Lucide. They were Phosphor until 2026-12-28, when the owner changed them. React Hook Form and `openapi-fetch` came
  with the playground, MSW was not needed, and browser tracing waits for a service to trace
- **Place.** `frontend/`, with its own lock file and its own CI job. `uv run poe check` never needs Node
- **Image.** Caddy serves the built files and forwards `/api`, so page and API have one origin. The image has only its
  program, its settings and the files, without a shell. Nginx would need another program to read the key from the environment
- **Boundary.** The browser talks only to `/api` on its own origin. It never reaches MLflow, Redis, Redpanda, Feast or
  a provider. Python does not import the console, and the console reads no Python file
- **Historical results.** A command in `registry` reads MLflow and writes one file of aggregates, with full run ids,
  commits, checksums and periods. It never opens a split. It reads the manifest of the
  splits as plain JSON, so `registry` still imports neither `ingestion`, `training` nor `evaluation`
- **Contracts.** Zod checks the file when it is loaded, and the types come from that schema. The API types and
  checks are generated from the OpenAPI of the real service. Pages import `zod/mini`, because the full one adds 27 KB
- **No calculations.** Costs, thresholds, metrics and gates are shown as recorded. The page only formats them.
  The export works out how much lower the simulated cost is than approving everything, 97.4% on test
- **Honest states.** Every value says if it is historical, live or sandbox. What does not exist is shown as not
  available, with the phase that brings it. Fixtures never reach the build that people use
- **Design profile.** Added on 2026-12-28, with the redesign that the owner approved. A second build, chosen by the mode of
  Vite, has made-up data for the pages without a source. It says so on every page, and a test proves that the real build
  has none of it
- **Packages of the redesign.** React Flow draws the graph of an incident, and only that page loads it. Motion moves what a
  selection changed. Geist is served by the console, so no font comes from another address. Tremor is used as its copyable
  components, in `components/tremor` with their license, because its package needs React 18 and Recharts 2
- **Access.** Read only and bound to this machine. Remote access needs login and permissions on the server, in another
  ADR. Promotion and rollback stay in their commands. No external analytics

## Consequences

- The file can be older than MLflow, so the page shows the date of its newest record and never calls it live
- Committing the file is an exception for aggregates that the model card already publishes. The rule against committing
  data and model artifacts does not change
- There is a second toolchain to update and audit
- `tools/check_test_integrity.py` only sees Python tests, so it has to learn the TypeScript ones. That is a gate change
- TypeScript stays on 5.9, because `openapi-typescript` 7.13 does not accept 6 or 7. ESLint is version 10, which
  `eslint-plugin-jsx-a11y` does not accept yet, so axe-core checks accessibility in the browser

## Evidence

On 2026-12-27 every value that F1 needs was found in the MLflow store or in the manifest of the splits. See the matrix in
the [plan](../plans/console.md). The package set was resolved by pnpm 11.3 with strict peer dependencies. With the
newest TypeScript and `eslint-plugin-jsx-a11y` it was refused. The owner accepted this record on the same day, with the
committed file of aggregates and without Sentry or any other external analytics.
