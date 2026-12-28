import json
import os
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import mlflow.sklearn
import numpy as np
import pytest
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry import champion as registry
from fraud_platform.registry import pack
from fraud_platform.registry.champion import (
    Champion,
    ChampionRefusedError,
    current_champion,
    load_champion,
    trace,
)
from fraud_platform.registry.expected import read_expected
from fraud_platform.registry.package import PackageError, read_package
from fraud_platform.registry.promotion import (
    REQUIRED_GATES,
    move_champion,
    open_attempt,
    save_report,
)
from fraud_platform.registry.reference import reference_transactions
from fraud_platform.registry.versions import (
    MODEL_NAME,
    CostPremises,
    ModelVersion,
    register_model,
)
from fraud_platform.training import tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import VALIDATION, Examples, load_training_data
from fraud_platform.training.pipeline import train

pytestmark = pytest.mark.slow

COMMIT = "c" * 40
APPROVAL = "promotion.attempt"
GOOD_GATES: list[dict[str, Any]] = [{"gate": gate, "passed": True} for gate in REQUIRED_GATES]


@dataclass(frozen=True)
class Store:
    uri: str
    splits: Path
    validation: Examples
    first: str
    second: str


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Store:
    """Two official runs with real models."""
    root = tmp_path_factory.mktemp("champion")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    client = MlflowClient(uri, uri)
    for name in ("fraud-training", "fraud-promotion"):
        client.create_experiment(name, (root / name).as_uri())
    splits = write_synthetic_splits(root / "splits")
    config = TrainingConfig(
        seed=3,
        calibration_percent=25,
        models={
            "logistic_regression": {"max_iter": 500},
            "xgboost": {"n_estimators": 5, "max_depth": 2, "n_jobs": 1},
        },
        bootstrap=BootstrapSettings(resamples=5, confidence=0.9),
        costs=CostAssumptions(
            missed_fraud_loss_share=1.0,
            review_cost=3.0,
            declined_good_cost=15.0,
            review_catch_share=0.8,
        ),
        sensitivity={},
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", uri)
        # The check of the code has its own tests, and would need this code to be on main.
        patch.setattr(tracking, "require_reviewed_code", lambda *_: None)
        data = load_training_data(splits, include_test=False)
        result = train(config, data, {"rows": sum(ROWS.values())}, commit=COMMIT, official=True)
    first, second = result.run_ids.values()
    return Store(uri, splits, data.splits[VALIDATION], first, second)


@pytest.fixture(autouse=True)
def client(store: Store, monkeypatch: pytest.MonkeyPatch) -> Iterator[MlflowClient]:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", store.uri)
    client = MlflowClient(store.uri, store.uri)
    yield client
    monkeypatch.undo()
    if not client.search_registered_models(f"name = '{MODEL_NAME}'"):
        return
    if "champion" in client.get_registered_model(MODEL_NAME).aliases:
        client.delete_registered_model_alias(MODEL_NAME, "champion")
    for version in client.search_model_versions(f"name = '{MODEL_NAME}'"):
        if APPROVAL in client.get_model_version(MODEL_NAME, version.version).tags:
            client.delete_model_version_tag(MODEL_NAME, version.version, APPROVAL)


def record(version: ModelVersion, gates: list[dict[str, Any]] = GOOD_GATES) -> str:
    with open_attempt(version.run_id, COMMIT) as attempt_id:
        save_report(attempt_id, candidate=version, champion=None, gates=gates, details={})
    return attempt_id


def approve(run_id: str) -> Champion:
    version = register_model(run_id)
    attempt_id = record(version)
    move_champion(attempt_id, version)
    return Champion(version, attempt_id)


def move_by_hand(client: MlflowClient, version: ModelVersion, attempt_id: str | None) -> None:
    number = str(version.number)
    if attempt_id is not None:
        client.set_model_version_tag(MODEL_NAME, number, APPROVAL, attempt_id)
    client.set_registered_model_alias(MODEL_NAME, "champion", number)


@pytest.mark.parametrize("name", ["first", "second"])
def test_approved_champion_is_loaded_with_its_thresholds(
    client: MlflowClient, store: Store, name: str
) -> None:
    run_id = getattr(store, name)
    approved = approve(run_id)
    loaded = load_champion()
    assert loaded.champion == current_champion() == approved
    assert loaded.champion.version.run_id == run_id

    # The model of the run, loaded without the registry.
    [logged] = client.search_logged_models(
        [client.get_run(run_id).info.experiment_id], f"source_run_id = '{run_id}'"
    )
    original = mlflow.sklearn.load_model(logged.model_uri)
    features = store.validation.features
    assert loaded.columns == tuple(features.columns)
    np.testing.assert_array_equal(
        loaded.model.predict_proba(features[list(loaded.columns)]),
        original.predict_proba(features),
    )
    metrics = client.get_run(run_id).data.metrics
    for decision in ("review", "decline"):
        expected = metrics.get(f"validation.baseline.{decision}_threshold", float("inf"))
        assert getattr(loaded.champion.version, f"{decision}_threshold") == expected


def test_no_champion_is_not_an_error_until_it_has_to_be_loaded(store: Store) -> None:
    register_model(store.first)
    assert current_champion() is None
    with pytest.raises(ChampionRefusedError, match="no champion yet"):
        load_champion()


def test_alias_moved_by_hand_to_a_version_without_a_record_is_refused(
    client: MlflowClient, store: Store
) -> None:
    approve(store.first)
    move_by_hand(client, register_model(store.second), None)
    for read in (current_champion, load_champion):
        with pytest.raises(ChampionRefusedError, match="no promotion approved it"):
            read()


def test_record_that_does_not_approve_the_version_is_refused(
    client: MlflowClient, store: Store
) -> None:
    version = register_model(store.second)
    blocked = record(version, [*GOOD_GATES[:-1], {"gate": REQUIRED_GATES[-1], "passed": False}])
    deleted = record(version)
    client.delete_run(deleted)
    with open_attempt(version.run_id, COMMIT) as empty:
        pass
    # It approves the version, and the attempt still ended as failed.
    failed = record(version)
    client.set_terminated(failed, "FAILED")
    cases = {
        "": "no promotion approved it",
        blocked: "did not pass every gate",
        deleted: "not a promotion attempt",
        empty: r"no promotion\.json",
        failed: "is FAILED",
        # The record of the other model, a training run and an id that was never used.
        record(register_model(store.first)): "about another candidate",
        store.second: "not a promotion attempt",
        # The same model, scored with another threshold.
        record(replace(version, review_threshold=0.0)): "about another candidate",
        "0" * 32: "does not exist",
    }
    assert len(cases) == 9
    for attempt_id, reason in cases.items():
        move_by_hand(client, version, attempt_id)
        with pytest.raises(ChampionRefusedError, match=reason) as refused:
            current_champion()
        assert f"Version {version.number} has the alias champion" in str(refused.value)


def test_approved_version_that_was_edited_is_refused(client: MlflowClient, store: Store) -> None:
    number = str(approve(store.first).version.number)
    original = client.get_model_version(MODEL_NAME, number).tags["threshold.decline"]
    client.set_model_version_tag(MODEL_NAME, number, "threshold.decline", "0.999")
    try:
        with pytest.raises(ChampionRefusedError, match=r"threshold\.decline"):
            load_champion()
    finally:
        client.set_model_version_tag(MODEL_NAME, number, "threshold.decline", original)


def test_files_that_change_after_the_check_are_not_loaded(
    client: MlflowClient, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    number = approve(store.first).version.number
    uri = client.get_model_version_download_uri(MODEL_NAME, str(number))
    description = Path(uri.removeprefix("file:///" if os.name == "nt" else "file://")) / "MLmodel"
    original = description.read_bytes()
    check = current_champion

    def check_and_change_the_files() -> Champion | None:
        found = check()
        description.write_bytes(original + b"\n")
        return found

    monkeypatch.setattr(registry, "current_champion", check_and_change_the_files)
    try:
        with pytest.raises(ChampionRefusedError, match="do not match its digest"):
            load_champion()
    finally:
        description.write_bytes(original)


def test_lost_server_is_not_reported_as_a_refused_champion(
    client: MlflowClient, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempt_id = approve(store.first).attempt_id
    read = MlflowClient.get_run

    def lose_the_record(self: MlflowClient, run_id: str) -> object:
        # The version is read first, and needs its own run.
        if run_id == attempt_id:
            raise MlflowException("the server was lost")
        return read(self, run_id)

    monkeypatch.setattr(MlflowClient, "get_run", lose_the_record)
    with pytest.raises(MlflowException, match="the server was lost"):
        current_champion()


def test_trace_shows_a_decision_that_is_off() -> None:
    version = ModelVersion(
        name=MODEL_NAME,
        number=7,
        digest="d" * 64,
        run_id="r" * 32,
        git_commit=COMMIT,
        data_checksums={"validation.parquet": "b" * 64, "train.parquet": "a" * 64},
        review_threshold=0.1 + 0.2,
        decline_threshold=float("inf"),
        cost_premises=CostPremises(
            missed_fraud_loss_share=1.0,
            review_cost=3.0,
            declined_good_cost=15.0,
            review_catch_share=0.8,
        ),
    )
    lines = [
        "version: fraud-model 7",
        f"digest: {'d' * 64}",
        f"run: {'r' * 32}",
        f"commit: {COMMIT}",
        f"data: train.parquet {'a' * 64}",
        f"data: validation.parquet {'b' * 64}",
        "review threshold: 0.30000000000000004",
        "decline threshold: off",
        "approved by attempt: abc",
    ]
    assert trace(Champion(version, "abc")) == lines
    assert trace(Champion(replace(version, decline_threshold=0.5), "abc"))[7].endswith(" 0.5")


def run_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["champion"])
    registry.main()


def test_command_prints_where_the_champion_came_from(
    client: MlflowClient,
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO")
    approved = approve(store.second)
    run_command(monkeypatch)
    number = str(approved.version.number)
    manifest = json.loads((store.splits / "manifest.json").read_bytes())
    for expected in (
        f"version: fraud-model {number}",
        f"digest: {client.get_model_version(MODEL_NAME, number).tags['model.sha256']}",
        f"run: {store.second}",
        f"commit: {COMMIT}",
        f"data: train.parquet {manifest['train']['sha256']}",
        f"data: validation.parquet {manifest['validation']['sha256']}",
        f"approved by attempt: {approved.attempt_id}",
    ):
        assert expected in caplog.messages


def test_command_fails_without_a_trusted_champion(
    client: MlflowClient,
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    move_by_hand(client, register_model(store.first), None)
    with pytest.raises(SystemExit) as stopped:
        run_command(monkeypatch)
    assert stopped.value.code == 1
    assert "no promotion approved it" in caplog.text
    assert "run:" not in caplog.text


@pytest.mark.parametrize("name", ["first", "second"])
def test_package_is_the_champion(store: Store, tmp_path: Path, name: str) -> None:
    version = approve(getattr(store, name)).version
    pack.write_package(version.number, version.digest, tmp_path / "new" / "champion")
    written = sorted(path.name for path in (tmp_path / "new").iterdir())
    assert written == ["champion", "champion.expected.json"]

    package = read_package(tmp_path / "new" / "champion", version.digest)
    loaded = load_champion()
    assert tuple(package.columns) == loaded.columns
    assert package.origin.model_version == version.number
    assert package.origin.run_id == version.run_id
    assert package.origin.git_commit == COMMIT
    assert package.policy.review == version.review_threshold
    assert package.policy.decline == version.decline_threshold
    features = store.validation.features[list(package.columns)]
    np.testing.assert_array_equal(
        package.model.predict_proba(features), loaded.model.predict_proba(features)
    )
    last = build_model_inputs(reference_transactions()).tail(1)
    assert package.reference_score == loaded.model.predict_proba(last)[0, 1]
    read_expected(tmp_path / "new" / "champion.expected.json").require_same(package)


def test_only_the_champion_with_its_digest_is_packed(store: Store, tmp_path: Path) -> None:
    target = tmp_path / "champion"
    other = register_model(store.second)
    with pytest.raises(ChampionRefusedError, match="no champion yet"):
        pack.write_package(other.number, other.digest, target)
    champion = approve(store.first).version
    for number, digest in (
        (other.number, other.digest),
        (champion.number, other.digest),
        (other.number, champion.digest),
    ):
        with pytest.raises(ChampionRefusedError, match="The champion is version"):
            pack.write_package(number, digest, target)
    assert not list(tmp_path.iterdir())


def test_existing_folder_is_never_replaced(store: Store, tmp_path: Path) -> None:
    version = approve(store.first).version
    with pytest.raises(PackageError, match="already exists"):
        pack.write_package(version.number, version.digest, tmp_path)


def test_existing_answers_are_never_replaced(store: Store, tmp_path: Path) -> None:
    version = approve(store.first).version
    answers = tmp_path / "champion.expected.json"
    answers.write_text("kept", encoding="utf-8")
    with pytest.raises(PackageError, match=r"expected\.json already exists"):
        pack.write_package(version.number, version.digest, tmp_path / "champion")
    assert [path.name for path in tmp_path.iterdir()] == [answers.name]
    assert answers.read_text(encoding="utf-8") == "kept"


def test_folder_that_cannot_appear_leaves_no_answers(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = approve(store.first).version
    rename = Path.rename

    def fail_for_the_folder(path: Path, target: Path) -> Path:
        if path.is_dir():
            raise PermissionError("in use")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_for_the_folder)
    with pytest.raises(PermissionError):
        pack.write_package(version.number, version.digest, tmp_path / "champion")
    assert not list(tmp_path.iterdir())


def test_files_that_change_during_the_packing_leave_nothing(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = approve(store.first).version
    copy = shutil.copytree

    def copy_and_change(source: Path, target: Path) -> None:
        copy(source, target)
        (target / "MLmodel").write_bytes((target / "MLmodel").read_bytes() + b"\n")

    monkeypatch.setattr(shutil, "copytree", copy_and_change)
    with pytest.raises(PackageError, match="do not match the digest"):
        pack.write_package(version.number, version.digest, tmp_path / "champion")
    assert not list(tmp_path.iterdir())


def test_pack_command_writes_or_fails(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    version = approve(store.first).version
    target = tmp_path / "champion"
    arguments = ["pack", str(version.number), version.digest, str(target)]
    monkeypatch.setattr(sys, "argv", arguments)
    pack.main()
    assert read_package(target, version.digest).origin.digest == version.digest
    with pytest.raises(SystemExit) as stopped:
        pack.main()
    assert stopped.value.code == 1
    assert "already exists" in caplog.text
