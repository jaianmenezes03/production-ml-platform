import copy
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
from fraud_platform.registry.reference import reference_score, reference_transactions
from fraud_platform.serving.prediction import (
    NativeXGBoost,
    Prediction,
    Predictor,
    ScoringRequest,
)
from fraud_platform.training.dataset import Examples
from fraud_platform.training.models import calibrate, fit_model

NAMES = {0: Decision.APPROVE, 1: Decision.REVIEW, 2: Decision.DECLINE}
NOW = datetime(2019, 6, 1, 12)
# The last validation rows, so that every card has a history.
VALIDATION = slice(ROWS["train"] + ROWS["validation"] - 60, ROWS["train"] + ROWS["validation"])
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
    return ModelPackage(ORIGIN, OFF, reference_score(model), MappingProxyType(columns), model)


def batch_scores(package: ModelPackage, inputs: pd.DataFrame) -> np.ndarray:
    scores: np.ndarray = package.model.predict_proba(inputs)[:, 1].astype(np.float64)
    return scores


def assert_same_decisions(
    package: ModelPackage, transactions: pd.DataFrame, policies: list[DecisionPolicy]
) -> list[float]:
    """The decisions of the batch for each policy. Gives back the scores of the predictions."""
    expected = batch_scores(package, build_model_inputs(transactions))[VALIDATION]
    pairs = with_histories(transactions)[VALIDATION]
    scores = []
    for policy in policies:
        predictor = Predictor(replace(package, policy=policy))
        predictions = [predictor.predict(*pair) for pair in pairs]
        batch = DecisionThresholds(review=policy.review, decline=policy.decline).decide(expected)
        assert [prediction.decision for prediction in predictions] == [
            NAMES[int(decision)] for decision in batch
        ]
        scores = [prediction.score for prediction in predictions]
    return scores


def test_predictions_are_the_ones_of_the_batch(
    package: ModelPackage, transactions: pd.DataFrame
) -> None:
    expected = batch_scores(package, build_model_inputs(transactions))[VALIDATION]
    ranked = np.sort(expected)
    # Between two scores, because a linear model rounds one row and many rows differently.
    middle, high = ((ranked[[30, 50]] + ranked[[31, 51]]) / 2).tolist()
    policies = [
        DecisionPolicy(review=middle, decline=high),
        DecisionPolicy(review=middle, decline=math.inf),
        OFF,
    ]
    scores = assert_same_decisions(package, transactions, policies)
    np.testing.assert_allclose(scores, expected, rtol=0, atol=1e-6)


@pytest.mark.parametrize("package", ["xgboost"], indirect=True)
def test_xgboost_decides_as_the_batch_even_at_the_thresholds(
    package: ModelPackage, transactions: pd.DataFrame
) -> None:
    expected = batch_scores(package, build_model_inputs(transactions))[VALIDATION]
    # Each limit is the score of a row, as in the champion, and then one step to each side.
    middle, high = np.sort(expected)[[30, 50]].tolist()
    policies = [
        DecisionPolicy(review=middle, decline=high),
        *(
            DecisionPolicy(review=math.nextafter(middle, side), decline=math.nextafter(high, side))
            for side in (0, 1)
        ),
    ]
    assert assert_same_decisions(package, transactions, policies) == expected.tolist()


def test_reference_score_is_the_one_of_the_same_transaction_online(package: ModelPackage) -> None:
    request, history = with_histories(reference_transactions())[-1]
    assert len(history.transactions) == 2
    assert Predictor(package).predict(request, history).score == package.reference_score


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


@pytest.fixture
def xgboost_package(package: ModelPackage) -> ModelPackage:
    """One that a test can change."""
    return replace(package, model=copy.deepcopy(package.model))


only_xgboost = pytest.mark.parametrize("package", ["xgboost"], indirect=True)


@only_xgboost
def test_xgboost_is_called_without_the_saved_steps(
    xgboost_package: ModelPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    predictor = Predictor(xgboost_package)
    features = predictor.features(a_request(), CardHistory(1))
    expected = batch_scores(xgboost_package, features).item()

    def fail(*_: object) -> None:
        raise AssertionError("the saved model was called")

    monkeypatch.setattr(type(xgboost_package.model), "predict_proba", fail)
    assert predictor.score(features) == expected


@only_xgboost
def test_threads_of_the_saved_model_do_not_change(xgboost_package: ModelPackage) -> None:
    saved = xgboost_package.model.estimator.estimator[-1].get_booster()
    before = saved.save_config()
    trees = NativeXGBoost(xgboost_package, threads=3).trees
    assert '"nthread":"3"' in trees.save_config()
    assert saved.save_config() == before
    assert '"nthread":"1"' in NativeXGBoost(xgboost_package).trees.save_config()


@only_xgboost
def test_scores_at_the_ends_are_the_ones_of_the_saved_model(
    xgboost_package: ModelPackage, monkeypatch: pytest.MonkeyPatch
) -> None:
    # So sure that the logit would be infinite without the limits of scikit-learn.
    calibrator = xgboost_package.model.calibrated_classifiers_[0].calibrators[0]
    native = NativeXGBoost(xgboost_package)
    found = []
    for sure in (0.0, 1.0):
        monkeypatch.setattr(native, "uncalibrated", lambda _, s=sure: np.array([s], np.float32))
        values = Predictor(xgboost_package).features(a_request(), CardHistory(1))
        found.append(native.score(values.to_numpy(dtype=object)[0]))
    eps = float(np.finfo(np.float32).eps)
    margins = [math.log(eps / (1 - eps)), math.log((1 - eps) / eps)]
    expected = [1 / (1 + math.exp(calibrator.a_ * m + calibrator.b_)) for m in margins]
    assert found == pytest.approx(expected, rel=1e-5)


def change_steps(package: ModelPackage, name: str) -> None:
    model = package.model
    calibrated = model.calibrated_classifiers_[0]
    encoder = calibrated.estimator.estimator[0]
    classifier = calibrated.estimator.estimator[-1]
    changes: dict[str, Callable[[], None]] = {
        "another calibration": lambda: setattr(calibrated, "method", "isotonic"),
        "two calibrations": lambda: model.calibrated_classifiers_.append(calibrated),
        "another class": lambda: setattr(model, "classes_", np.array([1, 0])),
        "another objective": lambda: setattr(classifier, "objective", "binary:logitraw"),
        "another missing value": lambda: setattr(classifier, "missing", 0.0),
        "early stopping": lambda: setattr(classifier, "early_stopping_rounds", 5),
        "a dropped category": lambda: setattr(
            encoder.transformers_[0][1], "drop", np.array(["travel"])
        ),
        "rare categories": lambda: setattr(encoder.transformers_[0][1], "min_frequency", 2),
        "few categories": lambda: setattr(encoder.transformers_[0][1], "max_categories", 5),
        "weighted columns": lambda: setattr(encoder, "transformer_weights", {"numeric": 0.5}),
        "scaled numbers": lambda: encoder.transformers.__setitem__(
            1, ("numeric", "a scaler", encoder.transformers[1][2])
        ),
        "kept columns": lambda: setattr(encoder, "remainder", "passthrough"),
        "one more step": lambda: calibrated.estimator.estimator.steps.insert(1, ("more", None)),
        "no calibration": lambda: setattr(calibrated, "calibrators", []),
        "no classifiers": lambda: delattr(model, "calibrated_classifiers_"),
    }
    changes[name]()


@only_xgboost
@pytest.mark.parametrize(
    "name",
    [
        "another calibration",
        "two calibrations",
        "another class",
        "another objective",
        "another missing value",
        "early stopping",
        "a dropped category",
        "rare categories",
        "few categories",
        "weighted columns",
        "scaled numbers",
        "kept columns",
        "one more step",
        "no calibration",
        "no classifiers",
    ],
)
def test_xgboost_with_other_steps_is_refused(xgboost_package: ModelPackage, name: str) -> None:
    change_steps(xgboost_package, name)
    with pytest.raises(ValueError, match="steps of the model"):
        Predictor(xgboost_package)


@only_xgboost
def test_xgboost_with_other_columns_is_refused(xgboost_package: ModelPackage) -> None:
    columns = MappingProxyType({**xgboost_package.columns, "more": "double"})
    with pytest.raises(ValueError, match="exactly the columns"):
        Predictor(replace(xgboost_package, columns=columns))


@only_xgboost
def test_category_that_the_model_does_not_know_is_refused(package: ModelPackage) -> None:
    predictor = Predictor(package)
    features = predictor.features(a_request(), CardHistory(1))
    with pytest.raises(ValueError, match="not one of the model") as error:
        predictor.score(features.assign(category=pd.Series(["SECRET"], dtype="str")))
    assert "SECRET" not in str(error.value)
