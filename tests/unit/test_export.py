import json
import logging
import re
import shutil
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from mlflow import MlflowClient
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.registry import export
from fraud_platform.registry.champion import ChampionRefusedError
from fraud_platform.registry.export import (
    ExportRefusedError,
    build_history,
    main,
    read_manifest,
    write_history,
)
from fraud_platform.registry.promotion import (
    REQUIRED_GATES,
    move_champion,
    open_attempt,
    save_report,
)
from fraud_platform.registry.versions import (
    MODEL_NAME,
    ModelVersion,
    VersionRefusedError,
    register_model,
)
from fraud_platform.training import tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import load_training_data
from fraud_platform.training.pipeline import train

COMMIT = "c" * 40
JUDGE = "d" * 40
# Frauds cost nothing here, so both decisions are off.
NEVER_ACT = "missed_fraud_loss_share=0"
DETAILS: dict[str, Any] = {
    "refusal": None,
    "rules": {"confidence": 0.95},
    "cost_premises": {"review_cost": 3.0},
    "comparison": None,
}


@dataclass(frozen=True)
class World:
    """Official runs of two trainings with the same settings, and runs that must stay out."""

    database: Path
    splits: Path
    first: dict[str, str]
    second: dict[str, str]


def describe_splits(folder: Path) -> None:
    """Add what the real manifest also has."""
    path = folder / "manifest.json"
    manifest = json.loads(path.read_bytes())
    for name, entry in manifest.items():
        split = pd.read_parquet(folder / f"{name}.parquet")
        times = split["trans_date_trans_time"]
        entry["rows"] = len(split)
        entry["frauds"] = int(split["is_fraud"].sum())
        entry["first_timestamp"] = times.min().isoformat()
        entry["last_timestamp"] = times.max().isoformat()
    path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    root = tmp_path_factory.mktemp("export")
    database = root / "mlflow.db"
    uri = f"sqlite:///{database.as_posix()}"
    client = MlflowClient(uri, uri)
    for name in ("fraud-training", "fraud-training-dev", "fraud-promotion", "MLflow Demo"):
        client.create_experiment(name, (root / name.replace(" ", "")).as_uri())
    splits = write_synthetic_splits(root / "splits")
    describe_splits(splits)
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
        sensitivity={"missed_fraud_loss_share": [0.0]},
    )
    rows = {"rows": sum(ROWS.values())}
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", uri)
        # The check of the code has its own tests, and would need this code to be on main.
        patch.setattr(tracking, "require_reviewed_code", lambda *_: None)
        known = load_training_data(splits, include_test=False)
        everything = load_training_data(splits, include_test=True)
        first = train(config, known, rows, commit=COMMIT, official=True)
        second = train(config, everything, rows, commit=COMMIT, official=True)
    for name, status, run_type in (
        ("fraud-training", "FAILED", "official"),
        ("fraud-training", "FINISHED", "development"),
        ("fraud-training-dev", "FINISHED", "development"),
        ("MLflow Demo", "FINISHED", "official"),
    ):
        experiment = client.get_experiment_by_name(name)
        assert experiment is not None
        run = client.create_run(experiment.experiment_id, tags={"run_type": run_type})
        client.set_terminated(run.info.run_id, status)
    return World(database, splits, dict(first.run_ids), dict(second.run_ids))


@pytest.fixture
def client(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MlflowClient:
    """A copy of the records for each test, so that one can damage them."""
    copy = tmp_path / "mlflow.db"
    shutil.copy(world.database, copy)
    uri = f"sqlite:///{copy.as_posix()}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    return MlflowClient(uri, uri)


@pytest.fixture
def manifest(world: World) -> dict[str, dict[str, Any]]:
    return read_manifest(world.splits / "manifest.json")


def gates(*blocked: str) -> list[dict[str, Any]]:
    return [
        {"gate": name, "passed": name not in blocked, "value": 1.5, "limit": None, "reason": "why"}
        for name in REQUIRED_GATES
    ]


def record(
    candidate: ModelVersion, champion: ModelVersion | None = None, *blocked: str, **details: object
) -> str:
    with open_attempt(candidate.run_id, JUDGE) as attempt_id:
        save_report(
            attempt_id,
            candidate=candidate,
            champion=champion,
            gates=gates(*blocked),
            details={**DETAILS, **details},
        )
    return attempt_id


def approve(run_id: str) -> tuple[ModelVersion, str]:
    version = register_model(run_id)
    attempt_id = record(version)
    move_champion(attempt_id, version)
    return version, attempt_id


@pytest.mark.slow
def test_only_finished_official_runs_are_exported(
    client: MlflowClient,
    world: World,
    manifest: dict[str, dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Smaller than the number of runs, so that they come in several pages.
    monkeypatch.setattr(export, "PAGE", 2)
    history = build_history(manifest)
    exported = {run["run_id"]: run for run in history["runs"]}
    assert list(exported) == [*world.first.values(), *world.second.values()]
    assert history["kind"] == "fraud-platform-history"
    assert history["schema_version"] == export.SCHEMA_VERSION
    assert history["model_name"] == MODEL_NAME
    assert history["experiments"] == {"training": "fraud-training", "promotion": "fraud-promotion"}
    assert history["champion"] is None
    assert history["versions"] == history["attempts"] == []

    opened_test = 0
    for run_id, run in exported.items():
        stored = client.get_run(run_id)
        metrics = stored.data.metrics
        assert run["started_at"] == export._time(stored.info.start_time)
        assert run["model"] == stored.data.params["model"]
        assert run["variant"] is None
        assert run["selected"] is (metrics["selected"] == 1)
        assert run["git_commit"] == COMMIT
        assert run["seed"] == 3
        assert run["features"][0] == "amt"
        assert {f"data.sha256.{name}": sha for name, sha in run["data_checksums"].items()} == {
            key: value for key, value in stored.data.tags.items() if key.startswith("data.")
        }
        assert ("test" in run["evaluations"]) is ("test.pr_auc" in metrics)
        opened_test += "test" in run["evaluations"]
        for split, evaluation in run["evaluations"].items():
            assert evaluation["rows"] == int(stored.data.params[f"rows.{split}"])
            assert evaluation["frauds"] == int(stored.data.params[f"frauds.{split}"])
            assert evaluation["split_period"] == {
                name: manifest[split][name] for name in ("first_timestamp", "last_timestamp")
            }
            assert evaluation["metrics"].keys() == {"pr_auc", "roc_auc", "brier"}
            for name, interval in evaluation["metrics"].items():
                assert interval == {
                    "estimate": metrics[f"{split}.{name}"],
                    "lower": metrics[f"{split}.{name}_lower"],
                    "upper": metrics[f"{split}.{name}_upper"],
                }
            baseline, never = evaluation["scenarios"]
            assert baseline["scenario"] == "baseline"
            assert baseline["total_cost"] == metrics[f"{split}.baseline.total_cost"]
            assert baseline["review_threshold"] == metrics[f"{split}.baseline.review_threshold"]
            assert never["scenario"] == NEVER_ACT
            # Missed fraud costs nothing here, so there is no cost to reduce.
            assert never["approve_all_cost"] == 0
            assert never["cost_reduction"] is None
            assert never["review_threshold"] == never["decline_threshold"] == "off"
            assert never["false_declines"] == never["reviews"] == 0
    # Only the selected model of the training that received the test split.
    assert opened_test == 1


@pytest.mark.slow
def test_run_points_to_the_later_one_with_the_same_settings(
    client: MlflowClient, world: World, manifest: dict[str, dict[str, Any]]
) -> None:
    repeated = {run["run_id"]: run["repeated_by"] for run in build_history(manifest)["runs"]}
    assert repeated == {
        **{run_id: world.second[name] for name, run_id in world.first.items()},
        **dict.fromkeys(world.second.values()),
    }


@pytest.mark.slow
def test_versions_champion_and_attempts_are_exported(
    client: MlflowClient, world: World, manifest: dict[str, dict[str, Any]], tmp_path: Path
) -> None:
    version, approval = approve(world.second["xgboost"])
    other = register_model(world.second["logistic_regression"])
    comparison = {"difference": {"estimate": 2.0, "lower": 1.0, "upper": 3.0}}
    refused = record(other, version, "useful.cost", comparison=comparison, refusal="too dear")
    with pytest.raises(OSError, match="lost"), open_attempt("unknown", JUDGE) as failed:
        raise OSError("lost")

    history = build_history(manifest)
    assert history["champion"] == {"version": version.number, "attempt_id": approval}
    assert [item["version"] for item in history["versions"]] == [version.number, other.number]
    exported = history["versions"][0]
    assert exported["run_id"] == version.run_id
    assert exported["digest"] == version.digest
    assert exported["git_commit"] == version.git_commit
    assert exported["data_checksums"] == dict(version.data_checksums)
    assert exported["review_threshold"] == version.review_threshold
    assert exported["decline_threshold"] == version.decline_threshold
    assert exported["cost_premises"]["review_catch_share"] == 0.8

    first, second, third = history["attempts"]
    assert [item["attempt_id"] for item in (first, second, third)] == [approval, refused, failed]
    assert first["started_at"] == export._time(client.get_run(approval).info.start_time)
    assert first["git_commit"] == JUDGE
    assert first["candidate_run_id"] == version.run_id
    assert first["report"]["result"] == "passed"
    assert first["report"]["champion"] is None
    assert {name: first["report"][name] for name in DETAILS} == DETAILS
    assert first["report"]["candidate"]["decline_threshold"] == version.decline_threshold
    assert second["report"]["result"] == "blocked"
    assert second["report"]["gates"] == gates("useful.cost")
    assert second["report"]["champion"]["version"] == version.number
    assert second["report"]["comparison"] == comparison
    assert second["report"]["refusal"] == "too dear"
    # It stopped before the report, and must not look like a blocked candidate.
    assert (third["status"], third["report"]) == ("FAILED", None)

    ended = client.get_run(failed).info.end_time
    assert history["newest_record_at"] == third["ended_at"]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", third["ended_at"])
    assert third["ended_at"].endswith(f".{ended % 1000:03d}Z")

    # The same records give the same file.
    for name in ("one.json", "two.json"):
        write_history(build_history(manifest), tmp_path / name)
    assert (tmp_path / "one.json").read_bytes() == (tmp_path / "two.json").read_bytes()


@pytest.mark.slow
def test_threshold_of_a_version_that_is_off_is_written_as_off() -> None:
    described = {"review_threshold": "0.008757670816967301", "decline_threshold": "inf"}
    assert export._described(described) == {
        "review_threshold": 0.008757670816967301,
        "decline_threshold": "off",
    }


@pytest.mark.slow
def test_champion_without_an_approved_record_is_refused(
    client: MlflowClient, world: World, manifest: dict[str, dict[str, Any]]
) -> None:
    version = register_model(world.second["xgboost"])
    client.set_registered_model_alias(MODEL_NAME, "champion", str(version.number))
    with pytest.raises(ChampionRefusedError, match="no promotion approved it"):
        build_history(manifest)


def change_cost(client: MlflowClient, run_id: str) -> None:
    client.log_metric(run_id, "test.baseline.total_cost", 1.0)


def add_threshold(client: MlflowClient, run_id: str) -> None:
    client.log_metric(run_id, "test.missed_fraud_loss_share_0.decline_threshold", 0.5)


def add_group(client: MlflowClient, run_id: str) -> None:
    client.log_metric(run_id, "validation_mixed_cards.pr_auc", 0.5)


def add_setting(client: MlflowClient, run_id: str) -> None:
    client.log_param(run_id, "bootstrap.method", "other")


def change_commit(client: MlflowClient, run_id: str) -> None:
    client.set_tag(run_id, "mlflow.source.git.commit", "e" * 40)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (change_cost, "test.baseline.total_cost"),
        (add_threshold, "decline_threshold"),
        (add_group, "validation_mixed_cards"),
        (add_setting, "The settings of run"),
        (change_commit, "The commit or the checksums"),
    ],
)
def test_run_that_differs_from_its_files_is_refused(
    client: MlflowClient,
    world: World,
    manifest: dict[str, dict[str, Any]],
    damage: Callable[[MlflowClient, str], None],
    message: str,
) -> None:
    damage(client, world.second["xgboost"])
    with pytest.raises((ExportRefusedError, VersionRefusedError), match=message):
        build_history(manifest)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("names", "message"),
    [
        ("validation.%", "has no validation results"),
        ("validation.pr_auc_lower", r"has no validation\.pr_auc_lower"),
    ],
)
def test_run_without_a_result_is_refused(
    client: MlflowClient,
    world: World,
    manifest: dict[str, dict[str, Any]],
    tmp_path: Path,
    names: str,
    message: str,
) -> None:
    # MLflow has no command that removes a metric.
    with closing(sqlite3.connect(tmp_path / "mlflow.db")) as database, database:
        damaged = (world.second["xgboost"], names)
        database.execute("DELETE FROM metrics WHERE run_uuid = ? AND key LIKE ?", damaged)
        database.execute("DELETE FROM latest_metrics WHERE run_uuid = ? AND key LIKE ?", damaged)
    with pytest.raises(ExportRefusedError, match=message):
        build_history(manifest)


@pytest.mark.parametrize(
    ("total", "approve_all", "expected"),
    [(25.0, 100.0, 0.75), (100.0, 100.0, 0.0), (150.0, 100.0, -0.5), (0.0, 0.0, None)],
)
def test_reduction_is_the_share_of_approving_everything(
    total: float, approve_all: float, expected: float | None
) -> None:
    row = {name: 1.0 for name in export.SCENARIO_FIELDS - {"scenario"}}
    row |= {"total_cost": total, "approve_all_cost": approve_all}
    metrics = {f"test.baseline.{name}": value for name, value in row.items()}
    run: Any = SimpleNamespace(
        info=SimpleNamespace(run_id="1"), data=SimpleNamespace(metrics=metrics)
    )
    [scenario] = export._scenarios(run, "test", [{"scenario": "baseline", **row}])
    assert scenario == {"scenario": "baseline", **row, "cost_reduction": expected}


@pytest.mark.parametrize("report", [None, [], ["baseline"], [{"scenario": "baseline"}]])
def test_costs_that_are_not_complete_are_refused(report: object) -> None:
    run: Any = SimpleNamespace(info=SimpleNamespace(run_id="1"), data=SimpleNamespace(metrics={}))
    with pytest.raises(ExportRefusedError, match="The test costs of run 1 are not complete"):
        export._scenarios(run, "test", report)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("split", "field", "value", "message"),
    [
        ("validation", "sha256", "f" * 64, "are not the ones in the manifest"),
        ("test", "sha256", "f" * 64, "are not the ones in the manifest"),
        ("test", "rows", 1, "counts"),
        ("validation", "frauds", 0, "counts"),
    ],
)
def test_manifest_of_other_data_is_refused(
    client: MlflowClient,
    manifest: dict[str, dict[str, Any]],
    split: str,
    field: str,
    value: object,
    message: str,
) -> None:
    manifest[split][field] = value
    with pytest.raises(ExportRefusedError, match=message):
        build_history(manifest)


@pytest.fixture(scope="module")
def registered(world: World, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, ModelVersion]:
    """The records with one version, made once because registering it takes long."""
    copy = tmp_path_factory.mktemp("registered") / "mlflow.db"
    shutil.copy(world.database, copy)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{copy.as_posix()}")
        return copy, register_model(world.second["xgboost"])


@pytest.fixture
def candidate(
    client: MlflowClient, registered: tuple[Path, ModelVersion], tmp_path: Path
) -> ModelVersion:
    """Its records replace the ones of the client."""
    database, version = registered
    with (
        closing(sqlite3.connect(database)) as source,
        closing(sqlite3.connect(tmp_path / "mlflow.db")) as target,
    ):
        source.backup(target)
    return version


@pytest.mark.slow
def test_attempt_with_a_changed_result_is_refused(
    client: MlflowClient, candidate: ModelVersion, manifest: dict[str, dict[str, Any]]
) -> None:
    attempt_id = record(candidate, None, "useful.cost")
    client.set_tag(attempt_id, "result", "passed")
    with pytest.raises(ExportRefusedError, match="differs from its gates"):
        build_history(manifest)


@pytest.mark.slow
@pytest.mark.parametrize("tag", ["candidate.run_id", "candidate.version", "champion.version"])
def test_attempt_with_another_version_is_refused(
    client: MlflowClient, candidate: ModelVersion, manifest: dict[str, dict[str, Any]], tag: str
) -> None:
    attempt_id = record(candidate)
    client.set_tag(attempt_id, tag, "7")
    with pytest.raises(ExportRefusedError, match="differs from its report"):
        build_history(manifest)


@pytest.mark.slow
def test_attempt_with_an_incomplete_report_is_refused(
    client: MlflowClient, candidate: ModelVersion, manifest: dict[str, dict[str, Any]]
) -> None:
    with open_attempt(candidate.run_id, JUDGE) as attempt_id:
        save_report(attempt_id, candidate=candidate, champion=None, gates=gates(), details={})
    with pytest.raises(ExportRefusedError, match="is not complete"):
        build_history(manifest)


@pytest.mark.slow
@pytest.mark.parametrize(
    "incomplete",
    [[], gates()[:-1], [{"gate": name, "passed": True} for name in REQUIRED_GATES]],
)
def test_attempt_with_incomplete_gates_is_refused(
    client: MlflowClient,
    candidate: ModelVersion,
    manifest: dict[str, dict[str, Any]],
    incomplete: list[dict[str, Any]],
) -> None:
    with open_attempt(candidate.run_id, JUDGE) as attempt_id:
        save_report(
            attempt_id, candidate=candidate, champion=None, gates=incomplete, details=DETAILS
        )
    with pytest.raises(ExportRefusedError, match="The gates of attempt"):
        build_history(manifest)


@pytest.mark.slow
def test_command_reports_a_server_without_official_runs(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty server must not replace a good file with an empty one."""
    output = tmp_path / "history.json"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'new.db').as_posix()}")
    arguments = ["--manifest", str(world.splits / "manifest.json"), "--output", str(output)]
    monkeypatch.setattr(sys, "argv", ["export", *arguments])
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 1
    assert "no finished official run" in caplog.text
    assert not output.exists()


@pytest.mark.slow
def test_command_writes_the_file(
    client: MlflowClient,
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    output = tmp_path / "new" / "history.json"
    arguments = ["--manifest", str(world.splits / "manifest.json"), "--output", str(output)]
    monkeypatch.setattr(sys, "argv", ["export", *arguments])
    main()
    assert len(json.loads(output.read_bytes())["runs"]) == 4
    assert "4 runs, 0 versions and 0 attempts" in caplog.text


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"validation": {"rows": 1}, "test": {}}'])
def test_file_that_is_not_a_manifest_is_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ExportRefusedError, match=r"manifest\.json"):
        read_manifest(path)
    with pytest.raises(ExportRefusedError, match=r"missing\.json"):
        read_manifest(tmp_path / "missing.json")


@pytest.mark.parametrize("content", ["notes", "[1]", '{"kind": "other"}'])
def test_file_of_someone_else_is_never_replaced(tmp_path: Path, content: str) -> None:
    path = tmp_path / "history.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ExportRefusedError, match="stays as it is"):
        write_history({"kind": export.KIND}, path)
    assert path.read_text(encoding="utf-8") == content


def test_older_export_is_replaced_and_kept_after_a_failure(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    write_history({"kind": export.KIND, "value": 1}, path)
    write_history({"kind": export.KIND, "value": 2}, path)
    kept = path.read_bytes()
    assert json.loads(kept)["value"] == 2
    assert b"\r" not in kept
    with pytest.raises(ValueError, match="JSON"):
        write_history({"kind": export.KIND, "value": float("nan")}, path)
    assert path.read_bytes() == kept
    assert list(tmp_path.iterdir()) == [path]
