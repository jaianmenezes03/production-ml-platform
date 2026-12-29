"""The incidents of the features with real failures, beside the shared stack."""

import sys
from pathlib import Path

import pytest
from test_store_exercise import left, read, shared_stack

import cluster
import exercise_features

pytestmark = pytest.mark.stack


@pytest.mark.parametrize("name", sorted(exercise_features.EXERCISES))
def test_the_runbook_gives_back_the_histories_of_the_batch(
    tmp_path: Path, name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = shared_stack()
    record = read(exercise_features.run_exercise(name, tmp_path))
    assert record["finished"]
    assert record["commit"] == cluster.run("git", "rev-parse", "HEAD")
    # Also in the log of a run that passes, because it is the only place that keeps them.
    with capsys.disabled():
        sys.stdout.write(f"\n{name}: {record['times']}\n")
    seconds = [event["seconds_after_failure"] for event in record["times"].values()]
    assert seconds[0] == 0
    assert seconds == sorted(set(seconds))
    has_wrong_step = exercise_features.EXERCISES[name].wrong_step is not None
    assert ("wrong_step_noticed" in record["times"]) == has_wrong_step
    assert left() == []
    assert shared_stack() == before
