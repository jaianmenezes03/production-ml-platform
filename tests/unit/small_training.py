"""Small models in a real MLflow server, trained and promoted by the code of the project."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from test_promotion import COSTS, RULES, git
from training_data import write_synthetic_splits

from exercise_mlflow import FILES, Server
from fraud_platform.registry import pack
from fraud_platform.training import promotion, tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import load_training_data
from fraud_platform.training.pipeline import TrainingResult, train


def train_small_models(
    root: Path, address: str, patch: pytest.MonkeyPatch
) -> tuple[Path, TrainingResult]:
    """Gives back the splits too. The patch has to last until the promotion ends."""
    repository = root / "repository"
    repository.mkdir()
    shutil.copytree(Path(__file__).parents[2] / "configs", repository / "configs")
    git(repository, "init", "-b", "main")
    git(repository, "commit", "--allow-empty", "-m", "first")
    git(repository, "update-ref", "refs/remotes/origin/main", "HEAD")
    commit = git(repository, "rev-parse", "HEAD")
    splits = write_synthetic_splits(root / "splits")
    models: dict[str, dict[str, Any]] = {
        "logistic_regression": {"max_iter": 500},
        "xgboost": {"n_estimators": 20, "max_depth": 2, "n_jobs": 1},
    }
    config = TrainingConfig(
        seed=3,
        calibration_percent=25,
        models=models,
        bootstrap=BootstrapSettings(resamples=5, confidence=0.9),
        costs=COSTS,
        sensitivity={},
    )
    patch.setenv("MLFLOW_TRACKING_URI", address)
    # The check of the code has its own tests, and would need this code to be on main.
    for module in (tracking, promotion):
        patch.setattr(module, "require_reviewed_code", lambda *_: None)
    patch.chdir(repository)
    data = load_training_data(splits, include_test=False)
    return splits, train(config, data, {"rows": 1}, commit=commit, official=True)


def write_small_champion(root: Path, store: Path, package: Path) -> str:
    """A store as MLflow leaves it, and the package of its champion. Gives back the digest."""
    (store / FILES).mkdir(parents=True)
    server = Server(store)
    with pytest.MonkeyPatch.context() as patch:
        try:
            server.start()
            splits, trained = train_small_models(root, server.address, patch)
            best = trained.run_ids[trained.selected]
            result = promotion.promote(best, splits=splits, costs=COSTS, rules=RULES)
            assert result.promoted
            assert result.candidate is not None
            version = result.candidate
            pack.write_package(version.number, version.digest, package)
        finally:
            server.lose()
    return version.digest
