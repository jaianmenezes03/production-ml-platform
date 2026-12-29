# The store lost a history

Redis answers, but the history of a card is gone or went back to an older one. The commands are for the stack of
`compose.yaml`. The histories have to be built again from the splits, as [ADR-010](../adr/010-feast-feature-store.md) says.

## Symptom

An updater stops with `The store lost a history that was already saved`. It only knows the cards that it saved since it
started, so a loss on another card gives no message. The comparison at the end of the replay finds it.

## How to confirm

- `docker compose exec -T redis redis-cli DBSIZE` shows how many cards have a history. The training split alone leaves 983, so fewer means that whole
  histories are gone. One that only went back to an older version does not change the number, and then the message of the
  updater is enough

## Effect on the answers

The service answers 200 and the scores are wrong. A card without its history looks like a new one. Nobody knows which
other cards were affected, so no answer since the loss can be trusted.

## Steps

1. Stop every updater and every replay, and do not start them again on this store
2. Take the service away from its callers until the end. During the next steps every card looks new
3. `docker compose restart feast` drops a write that was still waiting there
4. `docker compose exec -T redis redis-cli FLUSHALL` deletes every history. Do it only if the splits are on this machine, because they are built
   again from there
5. `docker compose up --wait --wait-timeout 120 redis feast` waits until both are healthy
6. `uv run python -m fraud_platform.streaming.parity --topic transactions-validation-2` loads the histories, sends the split to a new topic and compares everything with the
   batch. With the whole split it takes over an hour. The next time, use a name that was never used
7. Give the service back to its callers

## How to know that it ended

- `docker compose exec -T redis redis-cli DBSIZE` shows as many histories as the replay said that are equal
- The replay of step 6 ended without an error
- The [release check](../prediction-api.md#release-check) says `good`

## What never to do

- Start the updater again on the same store and topic. It goes on from the wrong history without an error, and only
  the comparison at the end finds it
- Empty the store and use the same topic. Its events are already confirmed, so they would never come again
- Write the missing history by hand. The other cards may have lost theirs too
