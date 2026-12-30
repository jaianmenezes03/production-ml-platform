# Operations console

Shows the recorded results of the platform, and asks the prediction API about made-up transactions. The design is in [the console](../docs/architecture/console.md) and the
decision in [ADR-013](../docs/adr/013-operations-console.md).

## Run it

Needs Node 24 and pnpm 11. Only the playground needs another service.

```bash
pnpm install --frozen-lockfile
pnpm build
pnpm preview
```

Then open <http://127.0.0.1:4173>. While you change the code, use `pnpm dev`, on port 5173.

## Playground

It needs the [prediction API](../docs/prediction-api.md) running. The console forwards `/api` to it and adds the key, so
the browser never has one. Set these where you run `pnpm preview` or `pnpm dev`:

- `FRAUD_CONSOLE_API_KEY`, one of the keys in `FRAUD_API_KEYS`. Never commit it, and never give it the prefix `VITE_`
- `FRAUD_CONSOLE_API_URL`, only if the API is not on `http://127.0.0.1:8000`

The types and the checks of the form come from `openapi.json`. After it changes, run `pnpm api`. The files in
`src/api/generated` are never edited by hand, and `pnpm check` fails when they are behind.

## Image

One container with the built page and the proxy. From this folder, with both variables set as above:

```bash
docker build --tag fraud-platform/console .
docker run --rm --read-only --cap-drop ALL --publish 127.0.0.1:4173:8080 --env FRAUD_CONSOLE_API_URL --env FRAUD_CONSOLE_API_KEY fraud-platform/console
```

Inside a container `127.0.0.1` is the container itself, so the address of the API has to be one that it reaches. With
Docker Desktop, an API on this machine is `http://host.docker.internal:8000`. Open the page as `localhost` or `127.0.0.1`,
because any other name is refused.

## Cluster

Runs this image beside the API of the local [cluster](../docs/prediction-api.md#cluster), which has to be deployed first. With
`FRAUD_CONSOLE_API_KEY` set as above, from the repository root:

```bash
uv run poe cluster-console
```

The console is then on <http://127.0.0.1:8090>. If the new pod never gets ready, the command shows its log, goes back to
the old version and exits with 1. The chart is in `deploy/fraud-console`. A cluster created before this port existed has to
be created again, with `uv run poe cluster-down` and `uv run poe cluster`. The key has to be one of the API, or the
playground answers 401.

## Design profile

Shows every page with made-up data, also the ones that have no source yet. Nothing in it was executed, and each page says
so. It needs no other service.

```bash
pnpm exec vite --mode design-fixture
```

The data is in `src/fixtures/`, and is not in the files of `pnpm build`.

## Check it

- `pnpm check` runs the comparison with the contract, lint, format, types, tests, build and the size limits
- `pnpm test:e2e` opens the built page in a browser, so run `pnpm build` first. The first time also needs
  `pnpm exec playwright install chromium`
  It also builds the design profile, in a temporary folder
- `pnpm test:live` tests the playground against the real API, without replacing anything. It needs the local stack with the
  training histories, a build, and `FRAUD_API_PACKAGE` and `FRAUD_API_DIGEST`. It starts the API itself. CI does not run it
- `pnpm format` formats the files

The browser tests use the committed file and no API, except the groups that replace an answer. The other tests change copies of it.

## Size and speed

`pnpm size` stops a build that passes 330 KB of compressed JavaScript on the first page, 370 KB on all of them, or 40 KB
of results. The first build had 303, 321 and 11 KB, the one with the playground 303, 350 and 11 KB, and the
redesign 191, 368 and 11 KB. With the benchmark of the model it has 190, 369 and 15 KB. A browser test also stops an overview that takes 2 seconds.

Before the redesign, the table of the overview was ready in 283 ms, or 1,427 ms with the processor slowed down 4 times. These are medians of 7
loads without cache on 2026-12-27, from `pnpm preview` to headless Chromium on the same machine, a Ryzen 5 7535HS with Windows 11.

## Where the numbers come from

`src/evidence/history.json` has aggregates of the official runs, the versions and the promotion attempts. No one edits it
by hand. With MLflow running and the manifest of the splits in `data/`, this writes it again from the repository root:

```bash
uv run python -m fraud_platform.registry.export
```

`src/evidence/history-benchmark.json` has the benchmark of the model, from `benchmarks/model.json`. This writes it again:

```bash
uv run python tools/export_benchmark.py
```

`src/evidence/history-releases.json` has the releases, from the records in `artifacts/releases`. Run it in the machine that
made them, after a release. It stops if a release that is already in the file has no record there:

```bash
uv run python tools/export_releases.py
```

The full reason of a record stays out, because it can have the logs of a broken pod. Only a wrong setting, a wrong package or
the first wrong answer is copied from it. A version that is not in `history.json` is refused, so export that one first.

The releases there today are one of the champion, in a local cluster, and tests of CI, with a small model trained on made-up
rows. This adds every release of a finished run of `main`, with its address and its test. It needs `gh` with a login, and the
artifact is kept for 90 days. The number that a test gives to its model is left out, because the registry does not have it:

```bash
uv run python tools/export_releases.py --ci-run 52562459052
```

The first command only reads MLflow, and stops if a run differs from its own files. The same records always give the same file.
The page calculates no result. The export works out how much lower the cost is than approving everything. The file is a record, so nothing in it says that a service is running.
