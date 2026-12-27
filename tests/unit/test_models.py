import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from training_data import write_synthetic_splits

from fraud_platform.training.config import load_config
from fraud_platform.training.dataset import Examples, hold_out_latest, load_training_data
from fraud_platform.training.models import calibrate, fit_model

pytestmark = pytest.mark.slow

PARAMETERS: dict[str, dict[str, Any]] = {
    "logistic_regression": {"max_iter": 500},
    "xgboost": {"n_estimators": 20, "max_depth": 3, "subsample": 0.8, "n_jobs": 2},
}


@pytest.fixture(scope="module")
def parts(tmp_path_factory: pytest.TempPathFactory) -> tuple[Examples, Examples, Examples]:
    folder: Path = write_synthetic_splits(tmp_path_factory.mktemp("data") / "splits")
    data = load_training_data(folder, include_test=False)
    return *hold_out_latest(data.splits["train"], 25), data.splits["validation"]


@pytest.mark.parametrize("name", PARAMETERS)
def test_calibration_corrects_the_level_and_keeps_the_order(
    name: str, parts: tuple[Examples, Examples, Examples]
) -> None:
    fitting, calibration, validation = parts
    # Fraud is made far more common than the model saw, so its probabilities start too low.
    good = np.flatnonzero(calibration.labels == 0)[::4]
    rows = np.sort(np.concatenate((good, np.flatnonzero(calibration.labels == 1))))
    shifted = Examples(
        features=calibration.features.iloc[rows],
        labels=calibration.labels[rows],
        amounts=calibration.amounts[rows],
        card_ids=calibration.card_ids[rows],
        times=calibration.times.iloc[rows],
    )
    model = fit_model(name, PARAMETERS[name], 1, fitting)
    calibrated = calibrate(model, shifted)
    before = model.predict_proba(shifted.features)[:, 1]
    after = calibrated.predict_proba(shifted.features)[:, 1]
    rate = shifted.labels.mean()
    assert abs(before.mean() - rate) > 0.05
    assert after.mean() == pytest.approx(rate, rel=0.02)

    raw = model.predict_proba(validation.features)[:, 1]
    mapped = calibrated.predict_proba(validation.features)[:, 1]
    assert (np.diff(mapped[np.argsort(raw, kind="stable")]) >= 0).all()


@pytest.mark.parametrize("name", PARAMETERS)
def test_the_same_seed_gives_the_same_scores(
    name: str, parts: tuple[Examples, Examples, Examples]
) -> None:
    fitting, _, validation = parts
    first, second = (
        fit_model(name, PARAMETERS[name], 7, fitting).predict_proba(validation.features)
        for _ in range(2)
    )
    np.testing.assert_array_equal(first, second)


def test_the_seed_reaches_the_model(parts: tuple[Examples, Examples, Examples]) -> None:
    fitting, _, validation = parts
    first, second = (
        fit_model("xgboost", PARAMETERS["xgboost"], seed, fitting).predict_proba(
            validation.features
        )
        for seed in (1, 2)
    )
    assert not np.array_equal(first, second)


def test_the_versioned_settings_use_nothing_deprecated(
    parts: tuple[Examples, Examples, Examples],
) -> None:
    config = load_config(Path(__file__).parents[2] / "configs/training.yaml")
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        warnings.simplefilter("error", DeprecationWarning)
        for name, parameters in config.models.items():
            fit_model(name, parameters, config.seed, parts[0])


def test_an_unknown_model_is_refused(parts: tuple[Examples, Examples, Examples]) -> None:
    with pytest.raises(ValueError, match="Unknown model forest"):
        fit_model("forest", {}, 1, parts[0])
