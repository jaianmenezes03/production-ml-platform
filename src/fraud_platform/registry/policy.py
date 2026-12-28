"""The decision for one score. The same rule as `evaluation`, which serving cannot import."""

import math
from dataclasses import dataclass
from enum import StrEnum


class Decision(StrEnum):
    APPROVE = "approve"
    REVIEW = "review"
    DECLINE = "decline"


@dataclass(frozen=True, kw_only=True)
class DecisionPolicy:
    """A score equal to a threshold gets the stricter decision. Infinity turns a decision off."""

    review: float
    decline: float

    def __post_init__(self) -> None:
        for limit in (self.review, self.decline):
            # Written so that NaN is refused.
            if type(limit) is not float or not (0 <= limit <= 1 or limit == math.inf):
                raise ValueError("A threshold must be a float from 0 to 1, or infinity")
        if self.review > self.decline:
            raise ValueError("review must not be above decline")

    def decide(self, score: float) -> Decision:
        # The exact type also refuses float32, where close thresholds would become equal.
        if type(score) is not float or not 0 <= score <= 1:
            raise ValueError("The score must be a float from 0 to 1")
        if score >= self.decline:
            return Decision.DECLINE
        return Decision.REVIEW if score >= self.review else Decision.APPROVE
