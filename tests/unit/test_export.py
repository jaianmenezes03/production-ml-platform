import json
import logging
import re
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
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
REPOSITORY = Path(__file__).parents[2]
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
    assert history["champion"] is None
    assert history["versions"] == history["attempts"] == []

    opened_test = 0
    for run_id, run in exported.items():
        stored = client.get_run(run_id)
        metrics = stored.data.metrics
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
    refused = record(other, version, "useful.cost", comparison=comparison)
    with pytest.raises(OSError, match="lost"), open_attempt("unknown", JUDGE) as failed:
        raise OSError("lost")

    history = build_history(manifest)
    assert history["champion"] == {"version": version.number, "attempt_id": approval}
    assert [item["version"] for item in history["versions"]] == [version.number, other.number]
    exported = history["versions"][0]
    assert exported["run_id"] == version.run_id
    assert exported["digest"] == version.digest
    assert exported["review_threshold"] == version.review_threshold
    assert exported["cost_premises"]["review_catch_share"] == 0.8

    first, second, third = history["attempts"]
    assert [item["attempt_id"] for item in (first, second, third)] == [approval, refused, failed]
    assert first["git_commit"] == JUDGE
    assert first["candidate_run_id"] == version.run_id
    assert first["report"]["result"] == "passed"
    assert first["report"]["champion"] is None
    assert first["report"]["candidate"]["decline_threshold"] == version.decline_threshold
    assert second["report"]["result"] == "blocked"
    assert second["report"]["gates"] == gates("useful.cost")
    assert second["report"]["champion"]["version"] == version.number
    assert second["report"]["comparison"] == comparison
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


def change_commit(client: MlflowClient, run_id: str) -> None:
    client.set_tag(run_id, "mlflow.source.git.commit", "e" * 40)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (change_cost, "test.baseline.total_cost"),
        (add_threshold, "decline_threshold"),
        (add_group, "validation_mixed_cards"),
        (change_commit, "differ from its identity file"),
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


@pytest.mark.slow
def test_attempt_with_a_changed_result_is_refused(
    client: MlflowClient, world: World, manifest: dict[str, dict[str, Any]]
) -> None:
    attempt_id = record(register_model(world.second["xgboost"]), None, "useful.cost")
    client.set_tag(attempt_id, "result", "passed")
    with pytest.raises(ExportRefusedError, match="differs from its gates"):
        build_history(manifest)


@pytest.mark.slow
def test_attempt_with_an_incomplete_report_is_refused(
    client: MlflowClient, world: World, manifest: dict[str, dict[str, Any]]
) -> None:
    version = register_model(world.second["xgboost"])
    with open_attempt(version.run_id, JUDGE) as attempt_id:
        save_report(attempt_id, candidate=version, champion=None, gates=gates(), details={})
    with pytest.raises(ExportRefusedError, match="is not complete"):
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


def committed() -> dict[str, Any]:
    path = REPOSITORY / "frontend/src/evidence/history.json"
    history: dict[str, Any] = json.loads(path.read_bytes())
    return history


def card_rows(title: str) -> list[list[str]]:
    """The cells of the first table under a heading of the model card."""
    card = (REPOSITORY / "docs/model-card.md").read_text(encoding="utf-8")
    section = re.split(r"^#+ ", card.partition(f"# {title}\n")[2], maxsplit=1, flags=re.M)[0]
    table = re.search(r"(?:^\|.*\n)+", section, re.M)
    assert table is not None, title
    lines = table.group().splitlines()[2:]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]


def interval(evaluation: dict[str, Any], name: str, digits: int) -> str:
    values = evaluation["metrics"][name]
    estimate, lower, upper = (
        f"{values[part]:.{digits}f}" for part in ("estimate", "lower", "upper")
    )
    return f"{estimate} ({lower} to {upper})"


def test_committed_file_has_the_final_results_of_the_model_card() -> None:
    history = committed()
    [version] = [
        item for item in history["versions"] if item["version"] == history["champion"]["version"]
    ]
    [run] = [item for item in history["runs"] if item["run_id"] == version["run_id"]]
    card = {name: values for name, *values in card_rows("Final results")}
    for column, split in enumerate(("validation", "test")):
        evaluation = run["evaluations"][split]
        baseline = evaluation["scenarios"][0]
        days = [evaluation["split_period"][f"{end}_timestamp"][:10] for end in ("first", "last")]
        assert {name: values[column] for name, values in card.items()} == {
            "Period": " to ".join(days),
            "Transactions": f"{evaluation['rows']:,}",
            "Frauds": f"{evaluation['frauds']:,}",
            "PR-AUC": interval(evaluation, "pr_auc", 3),
            "ROC-AUC": interval(evaluation, "roc_auc", 4),
            "Brier score": interval(evaluation, "brier", 5),
            "Simulated cost": f"{baseline['total_cost']:,.0f}",
            "Cost of approving everything": f"{baseline['approve_all_cost']:,.0f}",
            "Good transactions declined": f"{baseline['false_declines']:,}",
            "Transactions sent to review": f"{baseline['reviews']:,}",
        }
    costs = [
        [
            f"{first['total_cost']:,.0f}",
            f"{second['total_cost']:,.0f}",
            f"{second['false_declines']:,}",
            f"{second['reviews']:,}",
        ]
        for first, second in zip(
            *(run["evaluations"][split]["scenarios"] for split in ("validation", "test")),
            strict=True,
        )
    ]
    assert costs == [values for _, *values in card_rows("Cost assumptions")]


def test_committed_file_has_the_study_of_the_model_card() -> None:
    runs = {run["run_id"][:8]: run for run in committed()["runs"]}
    named = [[cell.strip("`") for cell in row[1:]] for row in card_rows("Runs of this study")]
    assert len(named) == 8
    for title, group in (
        ("All validation cards", "validation"),
        ("Without the validation cards that contain only fraud", "validation_mixed_cards"),
    ):
        shown = [
            [
                text
                for run_id in pair
                for text in (
                    interval(runs[run_id]["evaluations"][group], "pr_auc", 3),
                    f"{runs[run_id]['evaluations'][group]['scenarios'][0]['total_cost']:,.0f}",
                )
            ]
            for pair in named
        ]
        assert shown == [values for _, *values in card_rows(title)]
    # The one run of the study with a decision that is off.
    [off] = [
        run["run_id"][:8]
        for run in runs.values()
        if run["evaluations"]["validation"]["scenarios"][0]["decline_threshold"] == "off"
    ]
    assert off == "392d673d"


def test_committed_file_has_the_attempts_of_the_model_card() -> None:
    passed, blocked = committed()["attempts"]
    assert passed["attempt_id"].startswith("26c4678e")
    assert passed["report"]["result"] == "passed"
    assert blocked["attempt_id"].startswith("e3c297fe")
    stopped = [gate["gate"] for gate in blocked["report"]["gates"] if not gate["passed"]]
    assert stopped == ["useful.cost", "not_worse.cost", "not_worse.interval"]
