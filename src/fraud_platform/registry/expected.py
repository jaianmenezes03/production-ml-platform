"""The right answers of one packed model to made-up transactions, see ADR-015.

They stay outside the package, because a version cannot be the witness of itself.
"""

from itertools import product
from typing import Any

import numpy as np
import pandas as pd

from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORIES,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers
from fraud_platform.registry.package import ModelPackage, PackageError
from fraud_platform.registry.policy import Decision

# The split numbers about a thousand cards from zero, so the store never has these.
FIRST_CARD = 10**11
# Close to each other, because a model can give one of the decisions only in a narrow range.
AMOUNTS = tuple(np.geomspace(1, 2000, 60).round(2).tolist())
HOURS = range(24)
# Of each decision, from its lowest score to its highest.
PER_DECISION = 4
# Ten times the parity of ADR-014. A score closer to a threshold could rightly get either decision.
MARGIN = 1e-5
# The name of each column in the API.
FIELDS = {
    TRANSACTION_ID: "transaction_id",
    CARD_ID: "card_id",
    TRANSACTION_TIME: "time",
    AMOUNT: "amount",
    CATEGORY: "category",
    LATITUDE: "latitude",
    LONGITUDE: "longitude",
    MERCHANT_LATITUDE: "merchant_latitude",
    MERCHANT_LONGITUDE: "merchant_longitude",
}


def made_up_transactions() -> pd.DataFrame:
    """Always the same. Each one is the first of its card."""
    rows = list(product(CATEGORIES, AMOUNTS, HOURS))
    numbers = np.arange(len(rows))
    start = pd.Timestamp("2020-07-01")
    return pd.DataFrame(
        {
            TRANSACTION_ID: [f"expected-{number}" for number in numbers],
            CARD_ID: FIRST_CARD + numbers,
            TRANSACTION_TIME: pd.Series(
                [start + pd.Timedelta(hours=hour) for _, _, hour in rows]
            ).astype("datetime64[us]"),
            AMOUNT: [amount for _, amount, _ in rows],
            CATEGORY: pd.Series([category for category, _, _ in rows], dtype="str"),
            LATITUDE: 40.0,
            LONGITUDE: -75.0,
            # From near the customer to far away.
            MERCHANT_LATITUDE: 40.0 + numbers % 7 / 8,
            MERCHANT_LONGITUDE: -75.0 - numbers % 5 / 8,
        }
    )


def expected_answers(package: ModelPackage) -> ExpectedAnswers:
    """From the features and the model of the batch, without any code of the service."""
    transactions = made_up_transactions()
    inputs = build_model_inputs(transactions)[list(package.columns)]
    scores = package.model.predict_proba(inputs)[:, 1].astype(float).tolist()
    policy = package.policy
    found: dict[Decision, list[tuple[float, int]]] = {}
    for position, score in enumerate(scores):
        if all(abs(score - limit) > MARGIN for limit in (policy.review, policy.decline)):
            found.setdefault(policy.decide(score), []).append((score, position))
    answers = [
        ExpectedAnswer(_request(transactions, position), score, decision)
        for decision in Decision
        for score, position in _spread(sorted(found.get(decision, [])))
    ]
    try:
        return ExpectedAnswers(package.origin.digest, policy, tuple(answers))
    except ValueError as error:
        raise PackageError(f"There are no expected answers for this model: {error}") from error


def _spread(ranked: list[tuple[float, int]]) -> list[tuple[float, int]]:
    """The first, the last and some between them, without repeating any."""
    places = {round(part * (len(ranked) - 1) / (PER_DECISION - 1)) for part in range(PER_DECISION)}
    return [ranked[place] for place in sorted(places)] if ranked else []


def _request(transactions: pd.DataFrame, position: int) -> dict[str, Any]:
    row = transactions.iloc[[position]].to_dict("records")[0]
    values = {field: row[column] for column, field in FIELDS.items()}
    return {**values, "time": values["time"].isoformat()}
