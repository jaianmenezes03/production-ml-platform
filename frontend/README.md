# Operations console

Shows the recorded results of the platform. The design is in [the console](../docs/architecture/console.md) and the
decision in [ADR-013](../docs/adr/013-operations-console.md).

## Run it

Needs Node 24 and pnpm 11. No other service, dataset or account is needed.

```bash
pnpm install --frozen-lockfile
pnpm build
pnpm preview
```

Then open <http://127.0.0.1:4173>. While you change the code, use `pnpm dev`, on port 5173.

## Check it

- `pnpm check` runs lint, format, types, tests, build and the size limits
- `pnpm test:e2e` opens the built page in a browser, so run `pnpm build` first. The first time also needs
  `pnpm exec playwright install chromium`
- `pnpm format` formats the files

The browser tests use the committed file, except the group that makes it fail. The other tests change copies of it.

## Size and speed

`pnpm size` stops a build that passes 330 KB of compressed JavaScript on the first page, 370 KB on all of them, or 40 KB
of results. The first build had 303, 321 and 11 KB. A browser test also stops an overview that takes 2 seconds.

The table of the overview was ready in 283 ms, or 1,427 ms with the processor slowed down 4 times. These are medians of 7
loads without cache on 2026-12-27, from `pnpm preview` to headless Chromium on the same machine, a Ryzen 5 7535HS with Windows 11.

## Where the numbers come from

`src/evidence/history.json` has aggregates of the official runs, the versions and the promotion attempts. No one edits it
by hand. With MLflow running and the manifest of the splits in `data/`, this writes it again from the repository root:

```bash
uv run python -m fraud_platform.registry.export
```

The command only reads MLflow, and stops if a run differs from its own files. The same records always give the same file.
The page does no calculations. It is a record, so nothing in it says that a service is running.
