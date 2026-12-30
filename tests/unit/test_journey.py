"""The commands of the journey that break in silence when they change."""

import re
from pathlib import Path

import pytest

import release_console
from journey import part, read_journey

REPOSITORY = Path(__file__).parents[2]


@pytest.mark.parametrize("page", ["CONTRIBUTING.md", "docs/journey.md"])
def test_mlflow_starts_with_one_worker(page: str) -> None:
    """On Windows, the server with more than one leaves some requests without an answer."""
    commands = re.findall(r"uv run mlflow server .*", (REPOSITORY / page).read_text("utf-8"))
    assert len(commands) == 1
    assert re.search(r"--workers 1\b", commands[0])


def test_the_console_starts_beside_the_service_of_the_reader() -> None:
    commands, _ = read_journey(REPOSITORY)
    order = [
        "uv run poe release",
        "export FRAUD_CONSOLE_API_KEY=$KEY",
        "uv run poe cluster-console",
        "uv run poe cluster-down",
    ]
    assert [command for command in commands if command in order] == order


def test_what_the_reader_opens_in_the_console_exists() -> None:
    page = part((REPOSITORY / "docs/journey.md").read_text("utf-8"), "1. Run the platform")
    console = page.partition("### Console\n")[2]
    [port] = re.findall(r"http://127\.0\.0\.1:(\d+)", console)
    ports = (REPOSITORY / "deploy/kind.yaml").read_text("utf-8")
    assert f"containerPort: {release_console.NODE_PORT}, hostPort: {port}," in ports
    playground = REPOSITORY / "frontend/src/features/playground"
    presets = (playground / "presets.ts").read_text("utf-8")
    examples = re.findall(r"example `([^`]+)`", console)
    assert len(examples) == 2
    for example in examples:
        assert f'name: "{example}"' in presets
    answer = "".join(path.read_text("utf-8") for path in playground.glob("*.tsx"))
    for label in ("Latest known transaction", "Digest of the files"):
        assert f"`{label}`" in console
        assert label in answer
