# Runbooks

What to do in an incident. Each one has an exercise that causes the failure, and follows the text as it is written.

- [The online store is down](store-down.md)
- [A pod was killed](pod-killed.md)
- [A wrong version was released](wrong-version.md)
- [The broker is down](broker-down.md)
- [The store lost a history](history-lost.md)

## Format

Every runbook has these sections, in this order:

1. **Symptom.** What a caller sees, before anyone knows the cause
2. **How to confirm.** Commands that change nothing, and what they show if this is the right runbook
3. **Effect on the answers.** Which answers are missing, late or wrong while it lasts
4. **Steps.** What to do, in order
5. **How to know that it ended.** A check from outside, and not only that a command worked
6. **What never to do.** What would lose data or hide the problem

In the sections 2, 4 and 5, an item that starts with a command is run by the exercise. Any other item is for the
person who reads. They run from the root of the repository, and start with `docker compose` or, for the cluster, with the
`kubectl` of its node or `helm`, always with `--namespace fraud`. An exercise puts its own namespace there.
The replay, `uv run python -m fraud_platform.streaming.parity`, can only have the option `--topic`.

## Exercises

`uv run python tools/exercise.py store-down` causes the failure of that runbook and recovers from it. It needs Docker, and
takes a few minutes the first time.

- It works in a private copy of Redis and Feast, with its own volumes and ports. It refuses any place that it did not make,
  such as the shared stack or the namespace `fraud`
- The copy is deleted at the end, also when the exercise fails or is stopped. If the process is killed, the next exercise
  deletes what was left
- Only one runs at a time

The record goes to `artifacts/exercises/`, or to the folder in `--records`. It has the commit and the times of the
failure, of the detection by a client and of the recovery. The first one is from just before the command that causes the
failure, so the others include the time that this command took. `finished` is false, with the reason, if it did not get to the end.
`cause_was_known` is true, because the command that causes the failure also follows the steps. So the times are better
than in a real incident.

### Incidents of the service

`uv run python tools/exercise_service.py <name> <folder> <digest>` needs the [cluster](../prediction-api.md#cluster) and a
package from `registry.pack`, with its `.expected.json` beside it. The names are `service-store-down`, `pod-killed` and
`wrong-version`.

- The pods have a namespace of their own, on port 8081, and read from a private copy of Redis and Feast. So it does not run
  together with `poe test-cluster`
- A client asks for 50 predictions per second, the normal load of [ADR-014](../adr/014-online-serving.md), from before the
  failure until after the recovery. It knows the right answers, and sees the symptom before the runbook is followed
- `load` in the record counts the right answers, the wrong ones and the errors since the failure. The recovery is the last
  failure before 500 right answers in a row
- At the end the release check has to say `good`
- If it is killed, the next one of the service deletes what was left

### Incidents of the features

`uv run python tools/exercise_features.py <name>` has `broker-down` and `history-lost`. It needs only Docker, like the first one.

- The private copy also has Redpanda, on port 19092. The replay of the runbook goes there, with 12 made-up cards in place
  of the splits
- `detection` is when an updater with events to work on stopped, and the exercise requires the message of the runbook
- `recovery` is when the replay ended with every feature and every final history equal to the batch. With the real
  split that takes over an hour, so this time says nothing about a real recovery
- `history-lost` first takes a step that the runbook forbids, which is to start again on the same store and topic. The
  comparison has to fail, and `wrong_step_noticed` is when it did. The recovery comes after it
- Stopping the service, in `history-lost`, is for the person who reads. The exercise has no service
