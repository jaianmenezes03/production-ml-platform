"""MLflow is lost before a command or in the middle of it, with a real server."""

import json
import logging
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from lost_mlflow import Door, mlflow_server
from mlflow import MlflowClient
from test_promotion import COSTS, RULES, git
from training_data import write_synthetic_splits

import cluster
import release
import release_record
from fraud_platform.registry import champion, pack
from fraud_platform.registry.answers import SUFFIX
from fraud_platform.registry.server import known_loss
from fraud_platform.registry.versions import MODEL_NAME, VersionRefusedError
from fraud_platform.training import promotion, tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import load_training_data
from fraud_platform.training.pipeline import train

pytestmark = pytest.mark.slow

CLEAR = ("MLflow stopped answering", "No MLflow server answered")


@dataclass(frozen=True)
class World:
    """The champion is the logistic regression, and XGBoost would replace it."""

    door: Door
    root: Path
    splits: Path
    digest: str
    number: int
    better: str


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    root = tmp_path_factory.mktemp("outage")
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
    with mlflow_server(root) as door, pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", door.address)
        patch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
        # The check of the code has its own tests, and would need this code to be on main.
        for module in (tracking, promotion, release):
            patch.setattr(module, "require_reviewed_code", lambda *_: None)
        patch.setattr(promotion, "load_rules", lambda _: RULES)
        patch.chdir(repository)
        data = load_training_data(splits, include_test=False)
        result = train(config, data, {"rows": 1}, commit=commit, official=True)
        better = result.run_ids[result.selected]
        [worse] = set(result.run_ids.values()) - {better}
        first = promotion.promote(worse, splits=splits, costs=COSTS, rules=RULES)
        assert first.promoted
        assert first.candidate is not None
        yield World(door, root, splits, first.candidate.digest, first.candidate.number, better)


@pytest.fixture(autouse=True)
def opened(world: World) -> Iterator[None]:
    world.door.open()
    yield
    world.door.open()


def champion_now(world: World) -> int:
    """Read without the code under test."""
    world.door.open()
    client = MlflowClient(world.door.address, world.door.address)
    return int(client.get_registered_model(MODEL_NAME).aliases["champion"])


def run(
    main: Callable[[], object], caplog: pytest.LogCaptureFixture, *arguments: object
) -> tuple[object, str]:
    """The exit code and the last line that the person sees."""
    caplog.clear()
    caplog.set_level(logging.INFO)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["command", *map(str, arguments)])
        with pytest.raises(SystemExit) as ended:
            main()
    return ended.value.code, caplog.records[-1].getMessage()


# What was asked of MLflow when it was lost. None is before the first request.
READING = [
    None,
    "registered-models/get",
    "artifacts/identity.json",
    "validation_sensitivity.json",
    "model.skops",
    "promotion.json",
]


def lose(door: Door, moment: str | None) -> None:
    if moment is None:
        door.close()
    else:
        door.open(until=moment)


@pytest.mark.parametrize("moment", READING)
def test_the_champion_command_says_that_mlflow_was_lost(
    world: World, caplog: pytest.LogCaptureFixture, moment: str | None
) -> None:
    lose(world.door, moment)
    code, said = run(champion.main, caplog)
    assert world.door.is_closed
    assert code == 1
    assert said.startswith(CLEAR)


@pytest.mark.parametrize("moment", READING)
def test_no_package_is_left_when_mlflow_is_lost(
    world: World, tmp_path: Path, caplog: pytest.LogCaptureFixture, moment: str | None
) -> None:
    target = tmp_path / "package"
    lose(world.door, moment)
    code, said = run(pack.main, caplog, world.number, world.digest, target)
    assert world.door.is_closed
    assert code == 1
    assert said.startswith(CLEAR)
    assert list(tmp_path.iterdir()) == []

    world.door.open()
    pack.write_package(world.number, world.digest, target)
    assert {path.name for path in tmp_path.iterdir()} == {"package", f"package{SUFFIX}"}


@pytest.mark.parametrize(
    "moment",
    [
        *READING,
        "runs/create",
        "model-versions/create",
        "PUT /api/2.0/mlflow-artifacts/artifacts",
        "runs/set-tag",
        "runs/update",
        "model-versions/set-tag",
        "POST /api/2.0/mlflow/registered-models/alias",
    ],
)
def test_a_promotion_that_loses_mlflow_keeps_the_champion(
    world: World, caplog: pytest.LogCaptureFixture, moment: str | None
) -> None:
    lose(world.door, moment)
    code, said = run(promotion.main, caplog, world.better, "--splits", world.splits)
    assert world.door.is_closed
    assert code == 1
    assert said.startswith(CLEAR)
    assert champion_now(world) == world.number


@pytest.mark.parametrize("moment", [None, "registered-models/get", "model.skops"])
def test_a_release_that_loses_mlflow_changes_nothing(
    world: World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    moment: str | None,
) -> None:
    def never(*_: object, **__: object) -> None:
        raise AssertionError("The cluster was reached")

    monkeypatch.setattr(sys, "argv", ["release"])
    monkeypatch.setenv("FRAUD_API_KEYS", json.dumps({"test": "k" * 40}))
    monkeypatch.setattr(release_record, "FOLDER", tmp_path)
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.setattr(cluster, "write_kubeconfig", lambda: None)
    monkeypatch.setattr(cluster, "one_at_a_time", nullcontext)
    for name in ("digest_in_registry", "push_package", "kubectl", "helm"):
        monkeypatch.setattr(cluster, name, never)
    lose(world.door, moment)
    assert release.main() == 1
    assert world.door.is_closed
    assert capsys.readouterr().err.startswith(CLEAR)
    [path] = tmp_path.glob("*.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["result"] == "refused"
    assert record["reason"].startswith(CLEAR)


def test_an_error_that_is_not_a_lost_server_stays_as_it_is(world: World) -> None:
    client = MlflowClient(world.door.address, world.door.address)
    with pytest.raises(Exception, match="RESOURCE_DOES_NOT_EXIST"), known_loss():
        client.get_run("a" * 32)
    with pytest.raises(VersionRefusedError, match="not it"), known_loss():
        raise VersionRefusedError("not it")


def test_the_same_promotion_works_after_mlflow_is_back(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    promotion_of = (world.better, "--splits", world.splits)
    lose(world.door, "POST /api/2.0/mlflow/registered-models/alias")
    assert run(promotion.main, caplog, *promotion_of)[0] == 1
    world.door.open()
    result = promotion.promote(world.better, splits=world.splits, costs=COSTS, rules=RULES)
    assert result.promoted
    assert result.candidate is not None
    now = champion_now(world)
    # The other tests need the first one.
    client = MlflowClient(world.door.address, world.door.address)
    client.set_registered_model_alias(MODEL_NAME, "champion", str(world.number))
    assert now == result.candidate.number != world.number
