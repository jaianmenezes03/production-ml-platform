"""The answers that a release is compared with."""

import json
import math
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from small_package import POLICY, write_small_package

from fraud_platform.features.history import CardHistory
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry import expected as answers
from fraud_platform.registry.answers import ExpectedAnswers, describe_expected, read_expected
from fraud_platform.registry.expected import expected_answers, made_up_transactions
from fraud_platform.registry.package import ModelPackage, PackageError, read_package
from fraud_platform.registry.policy import Decision, DecisionPolicy
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import Predictor

# They train a model.
pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> ModelPackage:
    folder = tmp_path_factory.mktemp("package") / "small"
    return read_package(folder, write_small_package(folder))


@pytest.fixture(scope="module")
def expected(package: ModelPackage) -> ExpectedAnswers:
    return expected_answers(package)


class Fixed:
    """A model whose scores are chosen by the test."""

    def __init__(self, scores: list[float]) -> None:
        self._scores = scores

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        scores = np.resize(self._scores, len(features))
        return np.column_stack((1 - scores, scores))


def with_scores(package: ModelPackage, policy: DecisionPolicy, *scores: float) -> ModelPackage:
    return replace(package, policy=policy, model=Fixed(list(scores)))


def test_answers_are_the_ones_of_the_service(
    package: ModelPackage, expected: ExpectedAnswers
) -> None:
    """The same body, through the code that reads and scores a request of a new card."""
    assert {answer.decision for answer in expected.answers} == set(Decision)
    predictor = Predictor(package)
    for answer in expected.answers:
        request = parse_request(json.dumps(answer.request).encode())
        given = predictor.predict(request, CardHistory(request.transaction.card_id))
        assert given.score == pytest.approx(answer.score, rel=0, abs=1e-6)
        assert given.decision == answer.decision


def test_every_transaction_can_be_sent_to_the_service() -> None:
    """A model can choose any of them, and one at midnight is written in another way by pandas."""
    rows = made_up_transactions()
    for position in range(24):
        request = answers._request(rows, position)
        read = parse_request(json.dumps(request).encode()).transaction
        assert read.time == rows["trans_date_trans_time"][position].to_pydatetime()
        assert (read.card_id, read.amount) == (rows["card_id"][position], rows["amt"][position])


def test_transactions_are_made_up_and_of_different_new_cards() -> None:
    rows = made_up_transactions()
    pd.testing.assert_frame_equal(rows, made_up_transactions())
    # The dataset has 999 cards, numbered from zero, and ids of 32 hexadecimal digits.
    assert rows["card_id"].min() > 10**6
    assert rows["card_id"].is_unique
    assert not rows["trans_num"].str.fullmatch("[0-9a-f]{32}").any()
    assert build_model_inputs(rows)["distance_to_merchant_km"].nunique() > 10


def test_each_decision_has_its_lowest_and_highest_score(package: ModelPackage) -> None:
    policy = DecisionPolicy(review=0.3, decline=0.6)
    scores = [0.0, 0.1, 0.2, 0.25, 0.29, 0.3, 0.30002, 0.5, 0.599995, 0.7, 1.0]
    found = expected_answers(with_scores(package, policy, *scores))
    chosen: dict[str, set[float]] = {}
    for answer in found.answers:
        chosen.setdefault(answer.decision.value, set()).add(answer.score)
    # The ones at a threshold, or almost, are left out.
    assert min(chosen["approve"]) == 0.0
    assert max(chosen["approve"]) == 0.29
    assert chosen["review"] == {0.30002, 0.5}
    assert chosen["decline"] == {0.7, 1.0}


@pytest.mark.parametrize(
    ("review", "decline", "scores", "decisions"),
    [
        (0.3, math.inf, (0.1, 0.9), {"approve", "review"}),
        (0.5, 0.5, (0.1, 0.9), {"approve", "decline"}),
        (0.0, 0.5, (0.1, 0.9), {"review", "decline"}),
        (math.inf, math.inf, (0.1, 0.9), {"approve"}),
        (0.0, 0.0, (0.1, 0.9), {"decline"}),
    ],
)
def test_decision_that_is_off_is_not_needed(
    package: ModelPackage,
    tmp_path: Path,
    review: float,
    decline: float,
    scores: tuple[float, ...],
    decisions: set[str],
) -> None:
    policy = DecisionPolicy(review=review, decline=decline)
    found = expected_answers(with_scores(package, policy, *scores))
    assert {answer.decision.value for answer in found.answers} == decisions
    path = tmp_path / "expected.json"
    path.write_text(describe_expected(found), encoding="utf-8", newline="\n")
    assert read_expected(path) == found


def test_model_without_one_of_its_decisions_is_refused(package: ModelPackage) -> None:
    policy = DecisionPolicy(review=0.3, decline=0.6)
    with pytest.raises(PackageError, match="gets the decision review"):
        expected_answers(with_scores(package, policy, 0.1, 0.9))


def test_file_gives_back_the_same_answers(expected: ExpectedAnswers, tmp_path: Path) -> None:
    path = tmp_path / "expected.json"
    path.write_text(describe_expected(expected), encoding="utf-8", newline="\n")
    assert read_expected(path) == expected


def test_answers_match_only_their_model_and_thresholds(
    package: ModelPackage, expected: ExpectedAnswers
) -> None:
    expected.require_same(package)
    other = replace(package.origin, digest="e" * 64)
    with pytest.raises(PackageError, match="of another model"):
        expected.require_same(replace(package, origin=other))
    for name in ("review", "decline"):
        moved: dict[str, float] = {name: float(np.nextafter(getattr(POLICY, name), 1))}
        with pytest.raises(PackageError, match="of other thresholds"):
            expected.require_same(replace(package, policy=replace(POLICY, **moved)))


def change_score(content: dict[str, Any]) -> None:
    content["answers"][0]["score"] += 1e-9


def swap_decision(content: dict[str, Any]) -> None:
    content["answers"][0]["decision"] = "decline"


@pytest.mark.parametrize(
    "change",
    [
        change_score,
        swap_decision,
        lambda content: content["answers"][0]["request"].update(amount=5.0),
        lambda content: content["answers"][0].update(more=1),
        lambda content: content["answers"].pop(),
        lambda content: content.pop("answers"),
        lambda content: content.update(answers=[]),
        lambda content: content.update(digest="e" * 64),
        lambda content: content.update(digest="short"),
        lambda content: content.update(review_threshold=0.06),
        lambda content: content.update(decline_threshold=None),
        lambda content: content.update(kind="fraud-platform-model"),
        lambda content: content.update(format=2),
        lambda content: content.update(more=1),
    ],
)
def test_edited_file_is_refused(
    expected: ExpectedAnswers, tmp_path: Path, change: Callable[[dict[str, Any]], object]
) -> None:
    content = json.loads(describe_expected(expected))
    change(content)
    path = tmp_path / "expected.json"
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8", newline="\n")
    with pytest.raises(PackageError, match=r"expected\.json is missing or is not valid"):
        read_expected(path)


@pytest.mark.parametrize("text", [None, "", "[]", "{"])
def test_file_that_is_not_there_or_not_one_is_refused(tmp_path: Path, text: str | None) -> None:
    path = tmp_path / "expected.json"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    with pytest.raises(PackageError, match=r"expected\.json is missing or is not valid"):
        read_expected(path)
