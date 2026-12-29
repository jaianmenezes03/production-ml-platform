"""Stops the broker, or loses a history, while an updater runs, and follows the runbook as written.

Everything is in a private copy of Redis, Redpanda and Feast, with made-up cards. The recovery only
counts if every feature and every final history is equal to the batch. See docs/runbooks/README.md.
"""

import argparse
import json
import signal
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from confluent_kafka import KafkaException

import cluster
import exercise
from exercise import PARITY, Command, ExerciseError, Moment, Record, Runbook, Stack
from fraud_platform.features import schema
from fraud_platform.features.online_store import OnlineStoreError
from fraud_platform.ingestion.download import file_sha256
from fraud_platform.ingestion.split import MANIFEST
from fraud_platform.ingestion.splits import TRAIN, VALIDATION
from fraud_platform.streaming.parity import DEFAULT_SETTINGS
from fraud_platform.streaming.replay import default_topic
from fraud_platform.streaming.updater import UpdateError, Updater

SERVICES = ("redis", "redpanda", "feast")
# The one of exercise-ports.yaml.
BROKER = "127.0.0.1:19092"
TOPIC = default_topic(VALIDATION)
CARDS = 12
TRAIN_ROWS, VALIDATION_ROWS = 120, 240
# This card loses its history. The load writes it once, and the updater has to save it too, because
# it only notices a loss on the cards that it saved.
LOST_CARD, SAVED_VERSION = 1, 3
# Prints how many histories it deleted.
DELETE_HISTORY = """
for _, key in ipairs(redis.call('KEYS', '*')) do
  for _, value in ipairs(redis.call('HVALS', key)) do
    if string.find(value, ARGV[1], 1, true) then return redis.call('DEL', key) end
  end
end
return 0
"""
NOT_EQUAL = "The online features are not the ones of the batch"
PROGRAM_SECONDS = 300
NOTICE_SECONDS = 60


@dataclass(frozen=True)
class FeatureExercise:
    """`symptom` is what the updater says when it stops. `cause` and `ended` are what the commands
    of the runbook have to show. `wrong_step` is one that the runbook forbids."""

    fail: Callable[[Stack], object]
    symptom: str
    cause: str
    ended: str
    wrong_step: Command | None = None


def lose_history(stack: Stack) -> None:
    owner = f'{{"card_id":{LOST_CARD},'
    script = ("redis-cli", "EVAL", DELETE_HISTORY, "0", owner)
    if (deleted := stack.compose("exec", "-T", "redis", *script)) != "1":
        raise ExerciseError(f"One history had to be deleted, and it was {deleted}")


# Each one has a runbook with the same name.
EXERCISES: Mapping[str, FeatureExercise] = {
    "broker-down": FeatureExercise(
        fail=lambda stack: stack.compose("kill", "redpanda"),
        symptom=f"The broker at {BROKER}",
        cause="Exited",
        ended="(healthy)",
    ),
    "history-lost": FeatureExercise(
        fail=lose_history,
        symptom="The store lost a history",
        cause=str(CARDS - 1),
        ended=str(CARDS),
        # The same topic on the same store, as if nothing had happened.
        wrong_step=PARITY,
    ),
}


def made_up_rows() -> pd.DataFrame:
    """In 15 days, so every transaction counts in the features of the later ones of its card."""
    rows = TRAIN_ROWS + VALIDATION_ROWS
    random = np.random.default_rng(11)
    start = pd.Timestamp("2020-06-01")
    return pd.DataFrame(
        {
            schema.TRANSACTION_ID: [f"{number:032x}" for number in range(rows)],
            schema.TRANSACTION_TIME: pd.Series(
                start + pd.to_timedelta(np.arange(rows), unit="h")
            ).astype("datetime64[us]"),
            schema.CARD_ID: np.arange(rows, dtype="int64") % CARDS + LOST_CARD,
            schema.MERCHANT: "Made-up Shop",
            schema.CATEGORY: random.choice(schema.CATEGORIES, rows),
            schema.AMOUNT: random.lognormal(3, 1, rows),
            schema.LATITUDE: random.uniform(30, 45, rows),
            schema.LONGITUDE: random.uniform(-120, -75, rows),
            schema.MERCHANT_LATITUDE: random.uniform(30, 45, rows),
            schema.MERCHANT_LONGITUDE: random.uniform(-120, -75, rows),
            schema.IS_FRAUD: 0,
        }
    )


def write_splits(folder: Path) -> None:
    """There is no test split, so opening it would fail."""
    rows = made_up_rows()
    manifest = {}
    for name, part in ((TRAIN, rows[:TRAIN_ROWS]), (VALIDATION, rows[TRAIN_ROWS:])):
        path = folder / f"{name}.parquet"
        part.reset_index(drop=True).to_parquet(path)
        manifest[name] = {"sha256": file_sha256(path)}
    (folder / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")


class Platform:
    """The commands of the runbook go to the private copy, with the made-up splits."""

    def __init__(self, stack: Stack, folder: Path) -> None:
        self.stack = stack
        self._folder = folder
        write_splits(folder)

    def prepare(self) -> None:
        settings = ("--settings", str(self._write_settings()))
        self._run("fraud_platform.streaming.histories", *settings)
        self._run("fraud_platform.streaming.replay", VALIDATION, "--broker", BROKER)

    def follow(self, commands: tuple[Command, ...]) -> str:
        return "\n".join(self._follow(command) for command in commands)

    def _follow(self, command: Command) -> str:
        if not exercise.is_parity(command):
            return self.stack.follow((command,))
        options = command[len(PARITY) :]
        return self._run(PARITY[-1], *options, "--settings", str(self._write_settings()))

    def _run(self, module: str, *options: str) -> str:
        program = (sys.executable, "-m", module, *options, "--splits", str(self._folder))
        # One that outlives a killed exercise keeps the next one waiting.
        return cluster.run(*program, seconds=PROGRAM_SECONDS, keeps_lock=True)

    def _write_settings(self) -> Path:
        """Each time, because Docker can give another port to a container that starts again."""
        settings = yaml.safe_load((cluster.ROOT / DEFAULT_SETTINGS).read_text(encoding="utf-8"))
        settings |= {
            "broker": BROKER,
            "store": f"http://{self.stack.compose('port', 'feast', '6566')}",
            "redis": f"redis://{self.stack.compose('port', 'redis', '6379')}",
            "updaters": 2,
            # The times of the reads are not part of the exercise.
            "latency": {"reads": 10, "clients": [1], "limit_ms": 50.0},
        }
        path = self._folder / "streaming.yaml"
        path.write_text(yaml.safe_dump(settings), encoding="utf-8")
        return path


def update_until_saved(updater: Updater, stack: Stack) -> None:
    """The rest of the events of the card are still to come."""
    limit = time.monotonic() + NOTICE_SECONDS
    with exercise.store_of(stack) as store:
        while store.read(LOST_CARD).version < SAVED_VERSION:
            if time.monotonic() > limit:
                raise ExerciseError("The updater did not save the card before the failure")
            updater.update_next(1.0)


def wait_for_symptom(updater: Updater, symptom: str) -> None:
    limit = time.monotonic() + NOTICE_SECONDS
    while time.monotonic() < limit:
        try:
            updater.update_next(1.0)
        except UpdateError as error:
            if symptom not in str(error):
                raise ExerciseError(f"The updater stopped for another reason: {error}") from None
            return
    raise ExerciseError(f"The updater did not notice the failure in {NOTICE_SECONDS:g} seconds")


def require_noticed(platform: Platform, wrong_step: Command) -> None:
    try:
        platform.follow((wrong_step,))
    except cluster.ClusterError as error:
        if NOT_EQUAL not in str(error):
            raise
        return
    raise ExerciseError("Nothing noticed the wrong step")


def require_shown(platform: Platform, title: str, commands: tuple[Command, ...], text: str) -> None:
    if text not in platform.follow(commands):
        raise ExerciseError(f"'{title}' did not show '{text}'")


def carry_out(one: FeatureExercise, runbook: Runbook, record: Record, platform: Platform) -> None:
    platform.prepare()
    store = f"http://{platform.stack.compose('port', 'feast', '6566')}"
    with Updater(TOPIC, broker=BROKER, store=store) as updater:
        update_until_saved(updater, platform.stack)
        # From before the command, so that no time looks shorter than it was.
        start = Moment.now()
        one.fail(platform.stack)
        record.mark("failure", start)
        wait_for_symptom(updater, one.symptom)
        record.mark("detection")
    require_shown(platform, exercise.CONFIRM, runbook.confirm, one.cause)
    if one.wrong_step is not None:
        require_noticed(platform, one.wrong_step)
        record.mark("wrong_step_noticed")
    # The replay in the steps fails if one feature or one history is not the one of the batch.
    platform.follow(runbook.steps)
    record.mark("recovery")
    require_shown(platform, exercise.ENDED, runbook.ended, one.ended)


def run_exercise(name: str, folder: Path) -> Path:
    """Gives back the record. It says that the exercise finished only after the copy is gone."""
    runbook = exercise.read_runbook(exercise.RUNBOOKS / f"{name}.md")
    if not any(map(exercise.is_parity, runbook.steps)):
        raise ExerciseError(f"The steps of {name}.md never compare the histories with the batch")
    with (
        exercise.recorded(name, folder) as record,
        tempfile.TemporaryDirectory() as splits,
        exercise.private_stack(*SERVICES) as stack,
    ):
        carry_out(EXERCISES[name], runbook, record, Platform(stack, Path(splits)))
    return record.path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(EXERCISES))
    parser.add_argument(
        "--records", type=Path, default=exercise.RECORDS, help="The folder of the record"
    )
    arguments = parser.parse_args()
    # Without this the process would end at once and leave the copy running.
    signal.signal(signal.SIGTERM, exercise.stop)
    try:
        path = run_exercise(arguments.name, arguments.records)
    except (
        ExerciseError,
        KafkaException,
        OnlineStoreError,
        UpdateError,
        cluster.ClusterError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{path.read_text(encoding='utf-8')}{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
