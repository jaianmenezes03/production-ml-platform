# The online store is down

Redis or Feast stopped, so nobody can read the history of a card. The commands are for the stack of `compose.yaml`.

## Symptom

`POST /v1/predictions` answers 503 with the code `store_unavailable`. `/healthz` and `/readyz` still say that all is well,
because the store is not part of them. With many calls, most get
`service_full`, because the ones before them are still waiting for the store. Look for `store_unavailable` among them.

## How to confirm

- `docker compose ps --all redis feast` shows `Exited` in one of them. If both are `healthy`, this is not the right runbook,
  and the address of the store in the service may be wrong

If only Redis stopped, Feast is running and soon `unhealthy`.

## Effect on the answers

There are no predictions, and none is wrong. The service never takes a store that is down for a card without history.
The updaters try the same event again until the store is back, so the histories stay behind but lose nothing.

## Steps

1. `docker compose logs --tail 50 redis feast` says why it stopped. If the disk is full or a file is damaged, solve that first
2. `docker compose start redis feast` starts what stopped, with the same data
3. If one of them is `Paused`, the command above does not help. Use `docker compose unpause` with its name

## How to know that it ended

- `docker compose exec -T feast python healthcheck.py` ends without an error. It reads from Redis through Feast
- Ask for a prediction. It answers 200, and `store_unavailable` is gone from the log of the service

## What never to do

- `docker compose down --volumes`. It deletes the history of every card
- Start with an empty store to get answers sooner. Every card would look new, and the scores would be wrong without an error
- Start an updater again after "The store lost a history". That is another incident, see
  [ADR-010](../adr/010-feast-feature-store.md)
