"""The file with the right answers of one packed model, see ADR-015.

It is read by the release check, whose image has no pandas and no model.
"""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fraud_platform.registry.package import (
    SHA256,
    ModelPackage,
    PackageError,
    checksum_of,
    read_threshold,
    write_threshold,
)
from fraud_platform.registry.policy import Decision, DecisionPolicy

SUFFIX = ".expected.json"
KIND = "fraud-platform-expected-answers"
FORMAT = 1


@dataclass(frozen=True)
class ExpectedAnswer:
    """The request is the body that the API receives."""

    request: Mapping[str, Any]
    score: float
    decision: Decision


@dataclass(frozen=True)
class ExpectedAnswers:
    digest: str
    policy: DecisionPolicy
    answers: tuple[ExpectedAnswer, ...]

    def __post_init__(self) -> None:
        if not SHA256.fullmatch(self.digest):
            raise ValueError("digest is not valid")
        if any(self.policy.decide(answer.score) != answer.decision for answer in self.answers):
            raise ValueError("a decision is not the one of its score")
        missing = _possible(self.policy) - {answer.decision for answer in self.answers}
        if missing:
            raise ValueError(f"no transaction gets the decision {', '.join(sorted(missing))}")

    def require_same(self, package: ModelPackage) -> None:
        """The digest covers only the files of the model, so the thresholds are compared too."""
        if self.digest != package.origin.digest:
            raise PackageError("The expected answers are of another model")
        if self.policy != package.policy:
            raise PackageError("The expected answers are of other thresholds")


def describe_expected(expected: ExpectedAnswers) -> str:
    """The text of the file. Its own checksum finds a value that was edited later."""
    content = {
        "kind": KIND,
        "format": FORMAT,
        "digest": expected.digest,
        "review_threshold": write_threshold(expected.policy.review),
        "decline_threshold": write_threshold(expected.policy.decline),
        "answers": [
            {
                "request": dict(answer.request),
                "score": answer.score,
                "decision": answer.decision.value,
            }
            for answer in expected.answers
        ],
    }
    return json.dumps({**content, "sha256": checksum_of(content)}, indent=2) + "\n"


def read_expected(path: Path) -> ExpectedAnswers:
    try:
        return _parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise PackageError(f"{path.name} is missing or is not valid: {error}") from error


def _parse(text: str) -> ExpectedAnswers:
    content = json.loads(text)
    if not isinstance(content, dict) or content.get("kind") != KIND:
        raise ValueError("it does not have expected answers")
    if content.get("format") != FORMAT:
        raise ValueError(f"the format must be {FORMAT}")
    policy = DecisionPolicy(
        review=read_threshold(content, "review_threshold"),
        decline=read_threshold(content, "decline_threshold"),
    )
    answers = tuple(
        ExpectedAnswer(answer["request"], answer["score"], Decision(answer["decision"]))
        for answer in content["answers"]
    )
    expected = ExpectedAnswers(content["digest"], policy, answers)
    # Anything extra, repeated or edited makes the text different.
    if describe_expected(expected) != text:
        raise ValueError("it was changed after it was written")
    return expected


def _possible(policy: DecisionPolicy) -> set[Decision]:
    """A decision between two equal limits never happens."""
    starts = (0.0, policy.review, policy.decline)
    ends = (policy.review, policy.decline, math.inf)
    return {
        decision
        for decision, start, end in zip(Decision, starts, ends, strict=True)
        if start < end and start <= 1
    }
