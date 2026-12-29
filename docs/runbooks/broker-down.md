# The broker is down

Redpanda stopped, so no transaction gets to the updaters. The commands are for the stack of `compose.yaml`.

## Symptom

An updater that has events to work on stops with `The broker at 127.0.0.1:9092 failed`, and so does a replay. One without events says
nothing, and goes on alone when the broker is back. Whoever asks for predictions gets no error.

## How to confirm

- `docker compose ps --all redpanda` shows `Exited`. If it is `healthy`, this is not the right runbook, and the address of the broker may
  be wrong

## Effect on the answers

The service never talks to the broker, so it goes on answering. But the histories stop where they were, and the scores are
the ones of an old history, without an error. The answer has the time of the last transaction that it knows.

Nothing is lost. An event is confirmed together with its features, so the one that was halfway is done again.

## Steps

1. `docker compose logs --tail 50 redpanda` says why it stopped. If the disk is full, solve that first
2. `docker compose up --wait --wait-timeout 120 redpanda` starts it with the same data, and waits until it is healthy
3. `uv run python -m fraud_platform.streaming.parity` goes on from the last confirmed event, and compares everything with the batch. With the whole
   split it can take over an hour. If you had started the updaters one by one, start them again with the same topic instead

An event that was halfway holds its partition for up to 30 seconds. That is normal.

## How to know that it ended

- `docker compose ps redpanda` shows `healthy`
- The replay of step 3 ended without an error. It fails if one feature or one final history is not the one of the batch

## What never to do

- `docker compose down --volumes`. It deletes the events, the confirmed places and the history of every card
- Delete only the data of the broker. The confirmed places would be gone while the histories stay, and the updaters
  would start from the first event again
- Create the topic again with the same name to go faster. It has the same effect
