"""The commands of the journey that break in silence when they change."""

import re
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).parents[2]


@pytest.mark.parametrize("page", ["CONTRIBUTING.md", "docs/journey.md"])
def test_mlflow_starts_with_one_worker(page: str) -> None:
    """On Windows, the server with more than one leaves some requests without an answer."""
    commands = re.findall(r"uv run mlflow server .*", (REPOSITORY / page).read_text("utf-8"))
    assert len(commands) == 1
    assert re.search(r"--workers 1\b", commands[0])
