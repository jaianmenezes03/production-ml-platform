from pathlib import Path

STATE = Path(__file__).parents[2] / "docs" / "STATE.md"
MAX_LINES = 60


def test_state_stays_short_enough_to_load_every_session() -> None:
    assert len(STATE.read_text(encoding="utf-8").splitlines()) <= MAX_LINES


def test_state_answers_where_the_project_stands() -> None:
    lines = STATE.read_text(encoding="utf-8").splitlines()
    sections = [line.removeprefix("## ") for line in lines if line.startswith("## ")]
    assert sections == ["Done", "In progress", "Next step", "Blocked", "Decisions to remember"]
