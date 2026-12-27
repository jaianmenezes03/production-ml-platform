import pytest

from check_commit_message import find_problem


@pytest.mark.parametrize(
    "message",
    ["feat: add schema checks", "fix(serving)!: reject empty amount\n\nLonger explanation."],
)
def test_accepts_conventional_commits(message: str) -> None:
    assert find_problem(message) is None


@pytest.mark.parametrize(
    "message", ["", "add schema checks", "feat:", "feature: add checks", "feat: " + "a" * 70]
)
def test_rejects_other_subjects(message: str) -> None:
    assert find_problem(message)
