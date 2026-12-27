"""The candidate models. Every step that learns from data is inside the model that is saved."""

from collections.abc import Callable, Mapping
from importlib import import_module
from typing import Any

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler
from xgboost.sklearn import XGBClassifier

from fraud_platform.features.calendar import HOUR
from fraud_platform.features.schema import CATEGORIES, CATEGORY
from fraud_platform.training.dataset import Examples

# Saving refuses types it does not know. These come from the two libraries used here.
TRUSTED_TYPES = (
    "numpy.dtype",
    "sklearn.calibration._CalibratedClassifier",
    "sklearn.calibration._SigmoidCalibration",
    "xgboost.core.Booster",
    "xgboost.sklearn.XGBClassifier",
)


def _logistic_regression(
    parameters: Mapping[str, Any], seed: int, numbers: list[str], hours: list[str]
) -> Pipeline:
    # Amounts, counts and times have long tails, which a linear model handles badly.
    numeric = make_pipeline(
        FunctionTransformer(np.log1p, feature_names_out="one-to-one"),
        SimpleImputer(add_indicator=True),
        StandardScaler(),
    )
    # The hour is a category here, because 23 and 0 are neighbours.
    values: list[list[Any]] = [list(CATEGORIES), *(list(range(24)) for _ in hours)]
    categories = OneHotEncoder(categories=values, sparse_output=False)
    return make_pipeline(
        ColumnTransformer(
            [("numeric", numeric, numbers), ("categories", categories, [CATEGORY, *hours])]
        ),
        LogisticRegression(**parameters, random_state=seed),
    )


def _xgboost(
    parameters: Mapping[str, Any], seed: int, numbers: list[str], hours: list[str]
) -> Pipeline:
    categories = OneHotEncoder(categories=[list(CATEGORIES)], sparse_output=False)
    # Missing values stay missing, the trees have a branch for them.
    return make_pipeline(
        ColumnTransformer(
            [
                ("categories", categories, [CATEGORY]),
                ("numeric", "passthrough", [*numbers, *hours]),
            ]
        ),
        XGBClassifier(**parameters, random_state=seed),
    )


BUILDERS: dict[str, Callable[[Mapping[str, Any], int, list[str], list[str]], Pipeline]] = {
    "logistic_regression": _logistic_regression,
    "xgboost": _xgboost,
}


def fit_model(name: str, parameters: Mapping[str, Any], seed: int, examples: Examples) -> Pipeline:
    if name not in BUILDERS:
        raise ValueError(f"Unknown model {name}, use one of {', '.join(BUILDERS)}")
    numbers = [str(column) for column in examples.features if column not in (CATEGORY, HOUR)]
    # The study of the simulator artifacts trains without the hour.
    hours = [HOUR] if HOUR in examples.features else []
    model = BUILDERS[name](parameters, seed, numbers, hours)
    model.fit(examples.features, examples.labels)
    return model


def calibrate(model: Pipeline, examples: Examples) -> CalibratedClassifierCV:
    """Map scores to probabilities on rows the model never saw.

    The sigmoid keeps the order of the scores. An isotonic fit joined 278,000 validation rows into
    about 200 scores, which leaves few thresholds to choose from.
    """
    # The type stubs do not have this module yet.
    frozen = import_module("sklearn.frozen").FrozenEstimator(model)
    calibrated = CalibratedClassifierCV(frozen, method="sigmoid")
    calibrated.fit(examples.features, examples.labels)
    return calibrated
