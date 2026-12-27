import importlib
import io
import json
import math
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mlflow
import mlflow.sklearn
import numpy as np
import pytest
from matplotlib.figure import Figure
from mlflow import MlflowClient
from mlflow.entities import Run

import fraud_platform
from fraud_platform.registry.server import OFFICIAL_EXPERIMENT, TrackingUnavailableError
from fraud_platform.training.tracking import (
    DEVELOPMENT_EXPERIMENT,
    Classifier,
    IncompleteRunError,
    OfficialRunError,
    RunIdentity,
    Table,
    TrackedRun,
    track_run,
)

pytestmark = pytest.mark.slow

FEATURES = ("amount", "hour")
# Recognisable values, so a row that leaks into the store can be found by searching for it.
SENTINEL = 918273.25
IDENTITY = RunIdentity(
    data_checksums={"train.parquet": "a" * 64, "test.parquet": "b" * 64},
    git_commit="c" * 40,
    validation_report={"rows": 10, "rules": {"amount_positive": "passed"}},
    rows={"train": 7, "validation": 2, "test": 1},
    frauds={"train": 2, "validation": 1, "test": 0},
    feature_names=FEATURES,
    parameters={"C": 0.5, "solver": "lbfgs"},
    seed=42,
)


def git(root: Path, *arguments: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    result = subprocess.run(
        ["git", *identity, *arguments], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def import_package_from(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = folder / "fraud_platform/__init__.py"
    package.parent.mkdir(parents=True)
    package.touch()
    monkeypatch.setattr(fraud_platform, "__file__", str(package))


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repository"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "code.py").write_text("A = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    import_package_from(root / "src", monkeypatch)
    git(root, "add", "-A")
    git(root, "commit", "-m", "first")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> str:
    root = tmp_path_factory.mktemp("mlflow")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    client = MlflowClient(uri)
    for name in (OFFICIAL_EXPERIMENT, DEVELOPMENT_EXPERIMENT):
        client.create_experiment(name, (root / name).as_uri())
    return uri


@pytest.fixture(autouse=True)
def client(store: str, monkeypatch: pytest.MonkeyPatch) -> MlflowClient:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", store)
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    return MlflowClient(store)


def runs(client: MlflowClient, experiment_name: str) -> list[Run]:
    experiment = client.get_experiment_by_name(experiment_name)
    assert experiment is not None
    return list(client.search_runs([experiment.experiment_id]))


def training_frame(names: tuple[str, str] = FEATURES) -> Table:
    pandas = importlib.import_module("pandas")
    amounts = [1.0, 2.0, 3.0, 50.0, 60.0, SENTINEL]
    hours = [9.0, 10.0, 11.0, 1.0, 2.0, 3.0]
    frame: Table = pandas.DataFrame(dict(zip(names, (amounts, hours), strict=True)))
    return frame


def fitted_model(frame: Table) -> Classifier:
    linear = importlib.import_module("sklearn.linear_model")
    model: Classifier = linear.LogisticRegression().fit(frame, [0, 0, 0, 1, 1, 1])
    return model


def test_run_can_be_traced_from_the_store(client: MlflowClient, tmp_path: Path) -> None:
    frame = training_frame()
    model = fitted_model(frame)
    notes = tmp_path / "thresholds.json"
    notes.write_text('{"threshold": 0.3}', encoding="utf-8")

    with track_run(IDENTITY) as run:
        run.log_metric("pr_auc", 0.8, lower=0.7, upper=0.9)
        run.log_metric("brier", 0.1)
        run.log_figure("calibration", Figure())
        run.log_file(notes)
        model_uri = run.log_model(model, frame)

    stored = client.get_run(run.run_id)
    assert stored.info.status == "FINISHED"
    assert client.get_experiment(stored.info.experiment_id).name == DEVELOPMENT_EXPERIMENT
    assert stored.data.params == {
        "C": "0.5",
        "solver": "lbfgs",
        "seed": "42",
        "rows.train": "7",
        "rows.validation": "2",
        "rows.test": "1",
        "frauds.train": "2",
        "frauds.validation": "1",
        "frauds.test": "0",
    }
    assert stored.data.metrics == {
        "pr_auc": 0.8,
        "pr_auc_lower": 0.7,
        "pr_auc_upper": 0.9,
        "brier": 0.1,
    }
    assert stored.data.tags["run_type"] == "development"
    assert stored.data.tags["mlflow.source.git.commit"] == IDENTITY.git_commit
    assert stored.data.tags["data.sha256.train.parquet"] == "a" * 64
    assert stored.data.tags["data.sha256.test.parquet"] == "b" * 64

    local = Path(client.download_artifacts(run.run_id, ""))
    assert json.loads((local / "identity.json").read_text(encoding="utf-8")) == {
        "data_checksums": dict(IDENTITY.data_checksums),
        "git_commit": IDENTITY.git_commit,
        "validation_report": dict(IDENTITY.validation_report),
        "rows": dict(IDENTITY.rows),
        "frauds": dict(IDENTITY.frauds),
        "feature_names": list(FEATURES),
        "parameters": dict(IDENTITY.parameters),
        "seed": 42,
    }
    assert (local / "figures/calibration.png").is_file()
    assert (local / "files/thresholds.json").is_file()

    signature = mlflow.models.get_model_info(model_uri).signature
    assert signature is not None
    assert signature.inputs.input_names() == list(FEATURES)
    expected = model.predict_proba(frame)
    np.testing.assert_array_equal(
        mlflow.sklearn.load_model(model_uri).predict_proba(frame), expected
    )
    np.testing.assert_array_equal(mlflow.pyfunc.load_model(model_uri).predict(frame), expected)


def test_model_carries_no_rows_and_no_local_user(client: MlflowClient) -> None:
    frame = training_frame()
    with track_run(IDENTITY) as run:
        model_uri = run.log_model(fitted_model(frame), frame)

    info = mlflow.models.get_model_info(model_uri)
    assert info.saved_input_example_info is None
    files = [
        path
        for path in Path(mlflow.artifacts.download_artifacts(model_uri)).rglob("*")
        if path.is_file()
    ]
    assert files
    assert not [path for path in files if "example" in path.name]
    assert not [path for path in files if str(SENTINEL).encode() in path.read_bytes()]

    logged_model = client.get_logged_model(info.model_id)
    for tags in (client.get_run(run.run_id).data.tags, logged_model.tags):
        assert tags["mlflow.user"] == "not recorded"
        assert tags["mlflow.source.name"] == "fraud_platform.training"


def test_model_inputs_must_be_the_declared_features() -> None:
    frame = training_frame(("amount", "zip"))
    with (
        pytest.raises(ValueError, match="do not match the declared features"),
        track_run(IDENTITY) as run,
    ):
        run.log_model(fitted_model(frame), frame)


@pytest.mark.parametrize(
    "name", ["card_id", "cc_num", "first", "last", "street", "dob", "trans_num", "zip", "ZIP"]
)
def test_personal_features_are_rejected(name: str) -> None:
    with pytest.raises(ValueError, match=f"cannot be features: .*{name}"):
        replace(IDENTITY, feature_names=("amount", name))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"frauds": {"train": 2}}, "same splits"),
        ({"frauds": {"train": 8, "validation": 1, "test": 0}}, "between 0 and the rows"),
        ({"data_checksums": {}}, "checksum"),
        ({"feature_names": ()}, "feature"),
        ({"feature_names": ("amount", "amount")}, "feature"),
        ({"parameters": {"seed": 1}}, "reserved"),
        ({"parameters": {"rows.train": 1}}, "reserved"),
    ],
)
def test_incomplete_identity_is_rejected(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(IDENTITY, **change)


@pytest.mark.parametrize(
    ("value", "lower", "upper"),
    [(math.nan, None, None), (0.5, math.inf, None), (0.5, 0.9, 0.1)],
)
def test_unusable_metrics_are_rejected(
    value: float, lower: float | None, upper: float | None
) -> None:
    with pytest.raises(ValueError, match="pr_auc"), track_run(IDENTITY) as run:
        run.log_metric("pr_auc", value, lower=lower, upper=upper)


def test_files_that_can_hold_rows_are_rejected(tmp_path: Path) -> None:
    rows = tmp_path / "rows.csv"
    rows.write_text("cc_num\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"rows\.csv"), track_run(IDENTITY) as run:
        run.log_file(rows)


def test_failure_marks_the_run_and_is_raised_again(client: MlflowClient) -> None:
    with pytest.raises(RuntimeError, match="diverged"), track_run(IDENTITY) as run:
        raise RuntimeError("diverged")
    assert client.get_run(run.run_id).info.status == "FAILED"
    assert mlflow.active_run() is None


def test_training_error_survives_a_lost_server(monkeypatch: pytest.MonkeyPatch) -> None:
    end_run = mlflow.end_run

    def lose_server(status: str) -> None:
        end_run(status)
        raise OSError("connection lost")

    def train() -> None:
        monkeypatch.setattr(mlflow, "end_run", lose_server)
        raise RuntimeError("diverged")

    with pytest.raises(RuntimeError, match="diverged"), track_run(IDENTITY):
        train()


def test_official_run_from_main_uses_the_official_experiment(
    client: MlflowClient, repository: Path
) -> None:
    identity = replace(IDENTITY, git_commit=git(repository, "rev-parse", "HEAD"))
    frame = training_frame()
    with track_run(identity, official=True, repository=repository) as run:
        run.log_metric("pr_auc", 0.8)
        run.log_model(fitted_model(frame), frame)
    assert client.get_run(run.run_id).info.status == "FINISHED"
    assert [stored.info.run_id for stored in runs(client, OFFICIAL_EXPERIMENT)] == [run.run_id]
    assert client.get_run(run.run_id).data.tags["run_type"] == "official"


def edit_file(root: Path) -> None:
    (root / "code.py").write_text("A = 2\n", encoding="utf-8")


def add_untracked_file(root: Path) -> None:
    (root / "new.py").write_text("B = 1\n", encoding="utf-8")


def switch_branch(root: Path) -> None:
    git(root, "checkout", "-b", "work")


def detach_head(root: Path) -> None:
    git(root, "checkout", "--detach")


def commit_without_push(root: Path) -> None:
    git(root, "commit", "--allow-empty", "-m", "second")


def forget_origin(root: Path) -> None:
    git(root, "update-ref", "-d", "refs/remotes/origin/main")


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (edit_file, "uncommitted changes"),
        (add_untracked_file, "uncommitted changes"),
        (switch_branch, "not on main"),
        (detach_head, "not on main"),
        (commit_without_push, "differs from origin/main"),
        (forget_origin, "differs from origin/main"),
    ],
)
def test_official_run_is_refused(
    client: MlflowClient, repository: Path, spoil: Callable[[Path], None], message: str
) -> None:
    before = len(runs(client, OFFICIAL_EXPERIMENT))
    spoil(repository)
    identity = replace(IDENTITY, git_commit=git(repository, "rev-parse", "HEAD"))
    with (
        pytest.raises(OfficialRunError, match=message),
        track_run(identity, official=True, repository=repository),
    ):
        pass
    assert len(runs(client, OFFICIAL_EXPERIMENT)) == before


def test_official_run_must_declare_the_checked_out_commit(repository: Path) -> None:
    with (
        pytest.raises(OfficialRunError, match="is not HEAD"),
        track_run(IDENTITY, official=True, repository=repository),
    ):
        pass


def test_official_run_needs_a_repository(tmp_path: Path) -> None:
    with (
        pytest.raises(OfficialRunError, match="not a git repository"),
        track_run(IDENTITY, official=True, repository=tmp_path),
    ):
        pass


def test_unreachable_server_fails_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"http://user:hidden@127.0.0.1:{port}")
    start = time.monotonic()
    with pytest.raises(TrackingUnavailableError, match=str(port)) as error, track_run(IDENTITY):
        pass
    assert time.monotonic() - start < 10
    assert "hidden" not in str(error.value)


def test_run_ends_when_the_console_is_not_unicode(
    client: MlflowClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Redirected output on Windows uses cp1252, which cannot encode the emoji MLflow prints when a
    # run ends on a server. The store stays local and is only made to look like a server.
    service = "mlflow.tracking._tracking_service.client"
    monkeypatch.setattr(f"{service}.RestStore", object)
    monkeypatch.setattr(f"{service}.get_workspace_url", lambda: "http://127.0.0.1")
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    with track_run(IDENTITY) as run:
        pass
    assert client.get_run(run.run_id).info.status == "FINISHED"


@pytest.mark.parametrize(
    ("entry", "place"),
    [
        ({"sample": [SENTINEL]}, "sample"),
        ({"sample": (SENTINEL,)}, "sample"),
        ({"sample": {SENTINEL}}, "sample"),
        ({"rules": {"amount": [{"amount": SENTINEL}]}}, "rules.amount"),
        ({"sample": np.array([SENTINEL])}, "sample"),
        ({"amount": {0: SENTINEL}}, "amount"),
        ({"amount": {SENTINEL: 1}}, "amount"),
    ],
)
def test_validation_report_cannot_carry_rows(entry: dict[str, Any], place: str) -> None:
    with pytest.raises(ValueError, match=f"Validation report entry '{place}'") as error:
        replace(IDENTITY, validation_report=entry)
    assert str(SENTINEL) not in str(error.value)


def test_validation_report_accepts_nested_aggregates() -> None:
    report = {
        "checked_at": datetime(2026, 1, 1, tzinfo=UTC),
        "passed": True,
        "note": None,
        "missing": {"amount": {"count": 0, "share": 0.0}},
    }
    assert replace(IDENTITY, validation_report=report).validation_report == report


@pytest.mark.parametrize("folder", ["other/src", "repository/.venv/site-packages"])
def test_official_run_must_use_the_code_it_declares(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder: str
) -> None:
    import_package_from(tmp_path / folder, monkeypatch)
    identity = replace(IDENTITY, git_commit=git(repository, "rev-parse", "HEAD"))
    with (
        pytest.raises(OfficialRunError, match="is not tracked by"),
        track_run(identity, official=True, repository=repository),
    ):
        pass


@pytest.mark.parametrize(
    ("metric", "model", "missing"),
    [(False, False, "metric and model"), (True, False, "model"), (False, True, "metric")],
)
def test_official_run_needs_a_metric_and_a_model(
    client: MlflowClient, repository: Path, metric: bool, model: bool, missing: str
) -> None:
    identity = replace(IDENTITY, git_commit=git(repository, "rev-parse", "HEAD"))
    frame = training_frame()

    def log_results(run: TrackedRun) -> None:
        if metric:
            run.log_metric("pr_auc", 0.8)
        if model:
            run.log_model(fitted_model(frame), frame)

    with (
        pytest.raises(IncompleteRunError, match=f"without {missing}$"),
        track_run(identity, official=True, repository=repository) as run,
    ):
        log_results(run)
    assert client.get_run(run.run_id).info.status == "FAILED"


@pytest.mark.parametrize(("chosen", "expected"), [(None, "30"), ("90", "90")])
def test_silent_server_is_not_waited_for_two_minutes(
    monkeypatch: pytest.MonkeyPatch, chosen: str | None, expected: str
) -> None:
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", chosen or "")
    if chosen is None:
        monkeypatch.delenv("MLFLOW_HTTP_REQUEST_TIMEOUT")
    with track_run(IDENTITY):
        assert os.environ["MLFLOW_HTTP_REQUEST_TIMEOUT"] == expected


@pytest.mark.parametrize(("chosen", "expected"), [(None, "true"), ("false", "false")])
def test_usage_statistics_are_off_before_mlflow_loads(chosen: str | None, expected: str) -> None:
    # MLflow creates its telemetry client while it is imported, so the order is what matters.
    script = """
import os, sys

class Watcher:
    def find_spec(self, name, path=None, target=None):
        if name == "mlflow":
            print(os.environ.get("MLFLOW_DISABLE_TELEMETRY"))
            sys.exit()

sys.meta_path.insert(0, Watcher())
import fraud_platform.training.tracking
"""
    environment = {k: v for k, v in os.environ.items() if k != "MLFLOW_DISABLE_TELEMETRY"}
    if chosen is not None:
        environment["MLFLOW_DISABLE_TELEMETRY"] = chosen
    result = subprocess.run(
        [sys.executable, "-c", script], env=environment, capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == expected
