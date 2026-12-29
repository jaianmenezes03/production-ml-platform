# Runbooks

What to do in an incident. Each one has an exercise that causes the failure, and follows the text as it is written.

- [The online store is down](store-down.md)

## Format

Every runbook has these sections, in this order:

1. **Symptom.** What a caller sees, before anyone knows the cause
2. **How to confirm.** Commands that change nothing, and what they show if this is the right runbook
3. **Effect on the answers.** Which answers are missing, late or wrong while it lasts
4. **Steps.** What to do, in order
5. **How to know that it ended.** A check from outside, and not only that a command worked
6. **What never to do.** What would lose data or hide the problem

In the sections 2, 4 and 5, an item that starts with a command is run by the exercise. Any other item is for the
person who reads. The commands start with `docker compose` and run from the root of the repository.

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
