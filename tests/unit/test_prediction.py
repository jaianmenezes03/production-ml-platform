import math
from collections.abc import Callable, Hashable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd
import pytest
from leakage import check_no_leakage
from training_data import ROWS, synthetic_transactions

from fraud_platform.evaluation.thresholds import DecisionThresholds
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry.package import ModelPackage, PackageOrigin
from fraud_platform.registry.policy import Decision, DecisionPolicy
from fraud_platform.serving.prediction import Prediction, Predictor, ScoringRequest
from fraud_platform.training.dataset import Examples
from fraud_platform.training.models import calibrate, fit_model

NAMES = {0: Decision.APPROVE, 1: Decision.REVIEW, 2: Decision.DECLINE}
NOW = datetime(2019, 6, 1, 12)
OFF = DecisionPolicy(review=math.inf, decline=math.inf)
ORIGIN = PackageOrigin(
    model_name="fraud-model", model_version=1, digest="d" * 64, run_id="a" * 32, git_commit="c" * 40
)


def request_of(row: Mapping[Hashable, Any]) -> ScoringRequest:
    time = row["trans_date_trans_time"].to_pydatetime()
    return ScoringRequest(
        transaction=CardTransaction(row["trans_num"], row["card_id"], time, row["amt"]),
        category=row["category"],
        latitude=row["lat"],
        longitude=row["long"],
        merchant_latitude=row["merch_lat"],
        merchant_longitude=row["merch_long"],
    )


def with_histories(transactions: pd.DataFrame) -> list[tuple[ScoringRequest, CardHistory]]:
    """Each request in order of time, with what its card did before it."""
    histories: dict[int, CardHistory] = {}
    pairs = []
    for row in transactions.to_dict("records"):
        request = request_of(row)
        card = request.transaction.card_id
        history = histories.get(card, CardHistory(card))
        pairs.append((request, history))
        histories[card] = history.add(request.transaction)
    return pairs


@pytest.fixture(scope="module")
def transactions() -> pd.DataFrame:
    return synthetic_transactions()


@pytest.fixture(scope="module", params=["xgboost", "logistic_regression"])
def package(request: pytest.FixtureRequest, transactions: pd.DataFrame) -> ModelPackage:
    """Trained and described by the code of the training."""
    parameters = {"xgboost": {"n_estimators": 20}, "logistic_regression": {"max_iter": 500}}
    inputs = build_model_inputs(transactions)
    examples = Examples(
        features=inputs,
        labels=transactions["is_fraud"].to_numpy(),
        amounts=transactions["amt"].to_numpy(),
        card_ids=transactions["card_id"].to_numpy(),
        times=transactions["trans_date_trans_time"],
    )
    fitting, held_out = examples.part(slice(0, 900)), examples.part(slice(900, ROWS["train"]))
    fitted = fit_model(request.param, parameters[request.param], 1, fitting)
    model = calibrate(fitted, held_out)
    # As in the signature of the champion.
    types = {"category": "string", "hour_of_day": "integer"}
    types |= {f"card_count_{window}": "long" for window in ("1h", "1d", "7d", "30d")}
    columns = {name: types.get(name, "double") for name in inputs.columns.astype(str)}
    return ModelPackage(ORIGIN, OFF, MappingProxyType(columns), model)


def batch_scores(package: ModelPackage, inputs: pd.DataFrame) -> np.ndarray:
    scores: np.ndarray = package.model.predict_proba(inputs)[:, 1].astype(np.float64)
    return scores


def step_down(limit: float) -> float:
    return math.nextafter(limit, 0)


def step_up(limit: float) -> float:
    return math.nextafter(limit, 1)


def test_predictions_are_the_ones_of_the_batch(
    package: ModelPackage, transactions: pd.DataFrame
) -> None:
    inputs = build_model_inputs(transactions)
    # The last rows, so that every card has a history.
    chosen = slice(len(transactions) - 60, None)
    expected = batch_scores(package, inputs)[chosen]
    middle, high = np.sort(expected)[[30, 50]].tolist()
    policies = [
        # Each limit is the score of one row, and then one step of a float to each side.
        DecisionPolicy(review=step(middle), decline=step(high))
        for step in (float, step_down, step_up)
    ]
    policies += [replace(policies[0], decline=math.inf), OFF]
    pairs = with_histories(transactions)[chosen]
    for policy in policies:
        predictor = Predictor(replace(package, policy=policy))
        predictions = [predictor.predict(*pair) for pair in pairs]
        scores = [prediction.score for prediction in predictions]
        np.testing.assert_allclose(scores, expected, rtol=0, atol=1e-6)
        batch = DecisionThresholds(review=policy.review, decline=policy.decline).decide(expected)
        assert [prediction.decision for prediction in predictions] == [
            NAMES[int(decision)] for decision in batch
        ]


def build_online(package: ModelPackage, transactions: pd.DataFrame) -> pd.DataFrame:
    ordered = transactions.sort_values("trans_date_trans_time", kind="stable")
    predictor = Predictor(package)
    rows = [predictor.features(*pair) for pair in with_histories(ordered)]
    return pd.concat(rows).set_axis(ordered.index).loc[transactions.index]


def test_features_are_the_ones_of_the_batch(
    package: ModelPackage, transactions: pd.DataFrame
) -> None:
    some = transactions.head(200)
    pd.testing.assert_frame_equal(
        build_online(package, some), build_model_inputs(some), check_exact=False, rtol=1e-9, atol=0
    )


def test_features_do_not_leak(package: ModelPackage) -> None:
    check_no_leakage(partial(build_online, package))


def a_request(**changes: object) -> ScoringRequest:
    values: dict[str, Any] = {
        "transaction": CardTransaction("a", 1, NOW, 5.0),
        "category": "travel",
        "latitude": 40.0,
        "longitude": -75.0,
        "merchant_latitude": 40.5,
        "merchant_longitude": -75.5,
    }
    values.update(changes)
    return ScoringRequest(**values)


def test_each_position_goes_to_its_own_column(package: ModelPackage) -> None:
    # Any two positions swapped give another distance.
    request = a_request(
        latitude=0.0, longitude=0.0, merchant_latitude=60.0, merchant_longitude=90.0
    )
    features = Predictor(package).features(request, CardHistory(1))
    # A quarter of the way around the Earth.
    assert features.loc[0, "distance_to_merchant_km"] == pytest.approx(6371.0088 * math.pi / 2)


@pytest.mark.parametrize(
    "changes",
    [
        {"latitude": 90.0, "longitude": 180.0},
        {"latitude": -90.0, "longitude": -180.0},
        {"merchant_latitude": 90.0, "merchant_longitude": 180.0},
        {"transaction": CardTransaction("a", 1, datetime.min, 5e-324)},
        {"transaction": CardTransaction("a", 1, datetime.max, 1e300)},
    ],
)
def test_valid_extremes_get_the_score_of_the_batch(
    package: ModelPackage, changes: dict[str, Any]
) -> None:
    request = a_request(**changes)
    kept = request.transaction
    batch = pd.DataFrame(
        {
            "trans_num": ["a"],
            "trans_date_trans_time": pd.Series([kept.time], dtype="datetime64[us]"),
            "card_id": [1],
            "amt": [kept.amount],
            "category": ["travel"],
            "lat": [request.latitude],
            "long": [request.longitude],
            "merch_lat": [request.merchant_latitude],
            "merch_long": [request.merchant_longitude],
        }
    )
    expected = batch_scores(package, build_model_inputs(batch)).item()
    assert Predictor(package).predict(request, CardHistory(1)) == Prediction(
        expected, Decision.APPROVE
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"category": "SECRET"}, "category is not a known one"),
        ({"category": None}, "category is not a known one"),
        ({"category": ["travel"]}, "category is not a known one"),
        *(
            ({name: value}, f"^{name} must be a float within")
            for name, limit in (
                ("latitude", 90.0),
                ("longitude", 180.0),
                ("merchant_latitude", 90.0),
                ("merchant_longitude", 180.0),
            )
            for value in (
                math.nextafter(limit, math.inf),
                math.nextafter(-limit, -math.inf),
                math.nan,
                math.inf,
                12,
                "12.5",
                None,
                True,
                np.float32(12.5),
            )
        ),
    ],
)
def test_bad_request_is_refused(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        a_request(**changes)
    assert "SECRET" not in str(error.value)
    assert "12" not in str(error.value)


@pytest.mark.parametrize(
    ("history", "message"),
    [
        (CardHistory(2), "another card"),
        (CardHistory(1, (CardTransaction("a", 1, NOW, 9.0),)), "other values"),
        (CardHistory(1, (CardTransaction("b", 1, NOW + timedelta(1), 9.0),)), "older than"),
    ],
)
def test_conflict_with_the_history_is_refused(
    package: ModelPackage, history: CardHistory, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        Predictor(package).predict(a_request(), history)


@pytest.mark.parametrize(
    "change",
    [
        lambda row: row[row.columns[::-1]],
        lambda row: row.drop(columns="amt"),
        lambda row: row.assign(more=1.0),
        lambda row: row.rename(columns={"amt": "amount"}),
        lambda row: row[[*row.columns, "amt"]],
        lambda row: row.astype({"amt": "float32"}),
        lambda row: row.astype({"amt": "object"}),
        lambda row: row.astype({"card_count_1h": "int32"}),
        lambda row: row.astype({"card_count_1h": "float64"}),
        lambda row: row.astype({"hour_of_day": "int64"}),
        lambda row: row.astype({"category": "category"}),
        lambda row: row.astype({"category": "object"}),
    ],
)
def test_columns_that_are_not_the_ones_of_the_model_are_refused(
    package: ModelPackage, change: Callable[[pd.DataFrame], pd.DataFrame]
) -> None:
    predictor = Predictor(package)
    features = predictor.features(a_request(), CardHistory(1))
    assert 0 <= predictor.score(features) <= 1
    with pytest.raises(ValueError, match="columns, order and types"):
        predictor.score(change(features))


@pytest.mark.parametrize("rows", [0, 2])
def test_a_score_is_for_exactly_one_row(package: ModelPackage, rows: int) -> None:
    predictor = Predictor(package)
    features = predictor.features(a_request(), CardHistory(1))
    with pytest.raises(ValueError, match="exactly one row"):
        predictor.score(pd.concat([features] * 2).head(rows))


def test_model_with_a_column_of_another_type_is_refused(package: ModelPackage) -> None:
    columns = MappingProxyType({**package.columns, "amt": "float"})
    with pytest.raises(ValueError, match="not supported"):
        Predictor(replace(package, columns=columns))
