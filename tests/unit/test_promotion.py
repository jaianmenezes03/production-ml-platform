import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import pytest
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.evaluation.gates import PromotionRules
from fraud_platform.registry import promotion as records
from fraud_platform.registry.champion import Champion, ChampionRefusedError, current_champion
from fraud_platform.registry.promotion import (
    PromotionRefusedError,
    move_champion,
    open_attempt,
    save_report,
)
from fraud_platform.registry.versions import (
    MODEL_NAME,
    ModelVersion,
    VersionRefusedError,
    _read_json,
    register_model,
)
from fraud_platform.training import promotion, tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import TrainingDataError, load_training_data
from fraud_platform.training.pipeline import train
from fraud_platform.training.promotion import PromotionResult, promote
from fraud_platform.training.tracking import OfficialRunError

pytestmark = pytest.mark.slow

EXPERIMENT = "fraud-promotion"
COSTS = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.8
)
# The synthetic data is harder than the real one and has 12 cards, so the limits are loose.
RULES = PromotionRules(
    max_share_of_approve_all=0.9,
    max_interval_share_of_champion=0.5,
    confidence=0.95,
    resamples=50,
    seed=1,
)
GATES = [
    "origin.official_run",
    "origin.commit_on_main",
    "origin.data",
    "integrity.files",
    "integrity.cost",
    "useful.cost",
    "not_worse.cost",
    "not_worse.interval",
]
GOOD_GATES: list[dict[str, Any]] = [{"gate": gate, "passed": True} for gate in GATES]


@dataclass(frozen=True)
class World:
    """One store with two official runs. The commit of both is on main."""

    uri: str
    splits: Path
    repository: Path
    commit: str
    better: str
    worse: str
    development: str


def git(folder: Path, *arguments: str) -> str:
    # Hooks export variables that would point these commands at the real repository.
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    result = subprocess.run(
        ["git", "-C", str(folder), *identity, *arguments],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    root = tmp_path_factory.mktemp("promotion")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    client = MlflowClient(uri, uri)
    for name in ("fraud-training", "fraud-training-dev", EXPERIMENT):
        client.create_experiment(name, (root / name).as_uri())

    repository = root / "repository"
    repository.mkdir()
    shutil.copytree(Path(__file__).parents[2] / "configs", repository / "configs")
    git(repository, "init", "-b", "main")
    git(repository, "commit", "--allow-empty", "-m", "first")
    commit = git(repository, "rev-parse", "HEAD")
    # Main went on after the training.
    git(repository, "commit", "--allow-empty", "-m", "second")
    git(repository, "update-ref", "refs/remotes/origin/main", "HEAD")

    splits = write_synthetic_splits(root / "splits")
    # Nothing here may open it.
    (splits / "test.parquet").unlink()
    config = TrainingConfig(
        seed=3,
        calibration_percent=25,
        models={
            "logistic_regression": {"max_iter": 500},
            "xgboost": {"n_estimators": 20, "max_depth": 2, "n_jobs": 1},
        },
        bootstrap=BootstrapSettings(resamples=5, confidence=0.9),
        costs=COSTS,
        sensitivity={},
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", uri)
        # The check of the code has its own tests, and would need this code to be on main.
        patch.setattr(tracking, "require_reviewed_code", lambda *_: None)
        data = load_training_data(splits, include_test=False)
        rows = {"rows": sum(ROWS.values())}
        result = train(config, data, rows, commit=commit, official=True)
        other = replace(config, models={"logistic_regression": {"max_iter": 500}})
        development = train(other, data, rows, commit=commit)
    [worse] = set(result.run_ids.values()) - {result.run_ids[result.selected]}
    return World(
        uri=uri,
        splits=splits,
        repository=repository,
        commit=commit,
        better=result.run_ids[result.selected],
        worse=worse,
        development=next(iter(development.run_ids.values())),
    )


@pytest.fixture(autouse=True)
def client(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[MlflowClient]:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", world.uri)
    monkeypatch.setattr(promotion, "require_reviewed_code", lambda *_: None)
    client = MlflowClient(world.uri, world.uri)
    yield client
    monkeypatch.undo()
    if champion(client) is not None:
        client.delete_registered_model_alias(MODEL_NAME, "champion")


def attempt(world: World, run_id: str, **changes: object) -> PromotionResult:
    options: dict[str, Any] = {
        "splits": world.splits,
        "costs": COSTS,
        "rules": RULES,
        "repository": world.repository,
        **changes,
    }
    return promote(run_id, **options)


def champion(client: MlflowClient) -> str | None:
    """The run of the champion, read without the code under test."""
    if not client.search_registered_models(f"name = '{MODEL_NAME}'"):
        return None
    aliases = client.get_registered_model(MODEL_NAME).aliases
    if "champion" not in aliases:
        return None
    return str(client.get_model_version(MODEL_NAME, str(aliases["champion"])).run_id)


def attempts(client: MlflowClient) -> list[Any]:
    experiment = client.get_experiment_by_name(EXPERIMENT)
    assert experiment is not None
    return list(client.search_runs([experiment.experiment_id]))


def stored_report(client: MlflowClient, attempt_id: str, folder: Path) -> dict[str, Any]:
    path = client.download_artifacts(attempt_id, "promotion.json", str(folder))
    content: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    return content


def blocked(result: PromotionResult) -> set[str]:
    return {gate.gate for gate in result.report.results if not gate.passed}


def test_first_good_candidate_becomes_the_champion(
    client: MlflowClient, world: World, tmp_path: Path
) -> None:
    result = attempt(world, world.better)
    assert result.promoted is True
    assert result.refusal is None
    assert champion(client) == world.better

    run = client.get_run(result.attempt_id)
    assert run.info.status == "FINISHED"
    head = git(world.repository, "rev-parse", "HEAD")
    assert result.candidate is not None
    tags = {key: value for key, value in run.data.tags.items() if key != "mlflow.runName"}
    assert tags == {
        "candidate.run_id": world.better,
        "candidate.version": str(result.candidate.number),
        "champion.version": "none",
        "result": "passed",
        # The code that decided, and not the code that trained.
        "mlflow.source.git.commit": head,
        "mlflow.user": "not recorded",
        "mlflow.source.name": "fraud_platform.training.promotion",
    }
    version = client.get_model_version(MODEL_NAME, str(result.candidate.number))
    assert version.tags["promotion.attempt"] == result.attempt_id

    report = stored_report(client, result.attempt_id, tmp_path)
    manifest = json.loads((world.splits / "manifest.json").read_bytes())
    checksums = {f"{name}.parquet": manifest[name]["sha256"] for name in ROWS}
    assert report["champion"] is None
    assert report["candidate"] == {
        "version": result.candidate.number,
        "digest": version.tags["model.sha256"],
        "run_id": world.better,
        "git_commit": world.commit,
        "data_checksums": {
            name: checksums[name] for name in ("train.parquet", "validation.parquet")
        },
        "review_threshold": version.tags["threshold.review"],
        "decline_threshold": version.tags["threshold.decline"],
    }
    gates = {gate["gate"]: gate for gate in report["gates"]}
    assert len(gates) == 8
    assert all(gate["passed"] and gate["reason"] for gate in gates.values())
    # The whole manifest, although the test file does not exist.
    assert gates["origin.data"]["limit"] == checksums
    logged = client.get_run(world.better).data.metrics
    assert gates["integrity.cost"]["value"] == logged["validation.baseline.total_cost"]
    share = (
        logged["validation.baseline.total_cost"] / logged["validation.baseline.approve_all_cost"]
    )
    assert gates["useful.cost"]["value"] == pytest.approx(share)
    assert report["details"]["rules"]["resamples"] == 50
    assert report["details"]["cost_premises"]["review_cost"] == 3.0


def test_worse_candidate_is_recorded_and_the_champion_stays(
    client: MlflowClient, world: World, tmp_path: Path
) -> None:
    first = attempt(world, world.better)
    result = attempt(world, world.worse)
    assert result.promoted is False
    assert "not_worse.cost" in blocked(result) <= {"not_worse.cost", "not_worse.interval"}
    assert champion(client) == world.better
    run = client.get_run(result.attempt_id)
    assert (run.info.status, run.data.tags["result"]) == ("FINISHED", "blocked")
    report = stored_report(client, result.attempt_id, tmp_path)
    assert first.candidate is not None
    assert report["champion"]["version"] == first.candidate.number
    costs = {
        role: client.get_run(run_id).data.metrics["validation.baseline.total_cost"]
        for role, run_id in (("candidate", world.worse), ("champion", world.better))
    }
    difference = report["details"]["comparison"]["difference"]["estimate"]
    assert difference == pytest.approx(costs["candidate"] - costs["champion"])
    assert difference > 0


def test_better_candidate_replaces_the_champion_and_can_be_repeated(
    client: MlflowClient, world: World
) -> None:
    assert attempt(world, world.worse).promoted
    assert champion(client) == world.worse
    assert attempt(world, world.better).promoted
    assert champion(client) == world.better
    assert attempt(world, world.better).promoted
    assert champion(client) == world.better


def fail(*_: object, **__: object) -> None:
    raise MlflowException("the server was lost")


@pytest.mark.parametrize(
    ("owner", "step"),
    [
        (MlflowClient, "create_run"),
        (promotion, "register_model"),
        (promotion, "stored_files"),
        (promotion, "evaluate_gates"),
        (MlflowClient, "log_text"),
        (MlflowClient, "set_tag"),
        (MlflowClient, "set_terminated"),
        # The record of the champion.
        (records, "_read_json"),
        (MlflowClient, "set_model_version_tag"),
        (MlflowClient, "set_registered_model_alias"),
    ],
)
def test_a_failure_at_any_step_keeps_the_champion(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch, owner: object, step: str
) -> None:
    assert attempt(world, world.worse).promoted
    register_model(world.better)
    with monkeypatch.context() as patch:
        patch.setattr(owner, step, fail)
        with pytest.raises(MlflowException, match="the server was lost"):
            attempt(world, world.better)
    assert champion(client) == world.worse
    assert attempt(world, world.better).promoted
    assert champion(client) == world.better


def test_a_failure_in_the_second_reading_of_the_record_keeps_the_champion(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = attempt(world, world.worse)
    assert first.promoted
    failed = []

    def lose_the_new_record(client: MlflowClient, run_id: str, path: str) -> object:
        if run_id == first.attempt_id:
            return _read_json(client, run_id, path)
        failed.append(client.get_run(run_id).info.status)
        raise MlflowException("the server was lost")

    monkeypatch.setattr(records, "_read_json", lose_the_new_record)
    with pytest.raises(MlflowException, match="the server was lost"):
        attempt(world, world.better)
    # After the attempt ended, and before the alias moved.
    assert failed == ["FINISHED"]
    assert champion(client) == world.worse


def test_the_alias_moves_after_the_record_and_the_tag(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []

    def watch(name: str) -> None:
        original: Callable[..., object] = getattr(MlflowClient, name)

        def call(*arguments: object, **options: object) -> object:
            steps.append(name)
            return original(*arguments, **options)

        monkeypatch.setattr(MlflowClient, name, call)

    register_model(world.better)
    order = ["log_text", "set_terminated", "set_model_version_tag", "set_registered_model_alias"]
    for name in order:
        watch(name)
    assert attempt(world, world.better).promoted
    assert steps == order


def test_an_error_while_measuring_marks_the_attempt_as_failed(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = {run.info.run_id for run in attempts(client)}
    monkeypatch.setattr(promotion, "evaluate_gates", fail)
    with pytest.raises(MlflowException):
        attempt(world, world.better)
    [new] = [run for run in attempts(client) if run.info.run_id not in before]
    assert new.info.status == "FAILED"


def test_attempt_ends_when_the_console_is_not_unicode(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The same case as in test_tracking.py. Set first, so that it is removed after the test.
    monkeypatch.setenv("MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT", "")
    monkeypatch.delenv("MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT")
    service = "mlflow.tracking._tracking_service.client"
    monkeypatch.setattr(f"{service}.RestStore", object)
    monkeypatch.setattr(f"{service}.get_workspace_url", lambda: "http://127.0.0.1")
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    with open_attempt(world.better, world.commit) as attempt_id:
        pass
    assert client.get_run(attempt_id).info.status == "FINISHED"


def test_run_that_cannot_be_a_version_is_recorded_as_blocked(
    client: MlflowClient, world: World, tmp_path: Path
) -> None:
    assert attempt(world, world.worse).promoted
    result = attempt(world, world.development)
    assert result.promoted is False
    assert result.candidate is None
    assert champion(client) == world.worse
    report = stored_report(client, result.attempt_id, tmp_path)
    assert report["candidate"] is None
    assert "fraud-training-dev" in report["details"]["refusal"]
    assert blocked(result) == {gate.gate for gate in result.report.results}
    assert client.get_run(result.attempt_id).data.tags["candidate.version"] == "none"


def test_files_that_change_after_the_registration_block(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = replace(register_model(world.better), digest="d" * 64)
    monkeypatch.setattr(promotion, "register_model", lambda _: version)
    result = attempt(world, world.better)
    assert {"integrity.files", "integrity.cost"} <= blocked(result)
    assert champion(client) is None


@pytest.mark.parametrize("known", [True, False])
def test_commit_outside_main_blocks(client: MlflowClient, world: World, known: bool) -> None:
    # Main without the commit of the run, which git either still has or never had.
    repository = world.repository
    head = git(repository, "rev-parse", "HEAD")
    tree = git(repository, "rev-parse", "HEAD^{tree}")
    other = git(repository, "commit-tree", tree, "-m", "unrelated")
    if known:
        git(repository, "update-ref", "refs/remotes/origin/main", other)
    else:
        git(repository, "update-ref", "-d", "refs/remotes/origin/main")
    try:
        result = attempt(world, world.better)
    finally:
        git(repository, "update-ref", "refs/remotes/origin/main", head)
    assert blocked(result) == {"origin.commit_on_main"}
    gate = next(gate for gate in result.report.results if not gate.passed)
    assert gate.value is (False if known else None)
    assert champion(client) is None


def test_other_cost_premises_block(client: MlflowClient, world: World) -> None:
    # This candidate sends nothing to review, so its total cost does not even change.
    result = attempt(world, world.better, costs=replace(COSTS, review_cost=4.0))
    assert blocked(result) == {"integrity.cost"}
    assert result.refusal == "The run was trained for other cost premises"
    assert champion(client) is None


def test_limits_of_the_rules_are_used(client: MlflowClient, world: World) -> None:
    result = attempt(world, world.better, rules=replace(RULES, max_share_of_approve_all=0.001))
    assert blocked(result) == {"useful.cost"}
    assert champion(client) is None


def test_champion_that_cannot_be_trusted_stops_the_attempt(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert attempt(world, world.worse).promoted
    number = register_model(world.worse).number
    key = "threshold.review"
    value = client.get_model_version(MODEL_NAME, str(number)).tags[key]
    client.set_model_version_tag(MODEL_NAME, str(number), key, "0.0")
    try:
        with pytest.raises(VersionRefusedError, match=key):
            attempt(world, world.better)
    finally:
        client.set_model_version_tag(MODEL_NAME, str(number), key, value)
    assert champion(client) == world.worse

    # The same if its files change between the first check and the scoring.
    changed = replace(register_model(world.worse), digest="d" * 64)
    monkeypatch.setattr(promotion, "current_champion", lambda: Champion(changed, "attempt"))
    with pytest.raises(VersionRefusedError, match="do not match its digest"):
        attempt(world, world.better)
    assert champion(client) == world.worse


def test_champion_without_an_approved_record_stops_the_attempt(
    client: MlflowClient, world: World
) -> None:
    number = str(register_model(world.worse).number)
    # Earlier tests may have promoted it.
    if "promotion.attempt" in client.get_model_version(MODEL_NAME, number).tags:
        client.delete_model_version_tag(MODEL_NAME, number, "promotion.attempt")
    client.set_registered_model_alias(MODEL_NAME, "champion", number)
    before = {run.info.run_id for run in attempts(client)}
    with pytest.raises(ChampionRefusedError, match="no promotion approved it"):
        attempt(world, world.better)
    assert champion(client) == world.worse
    [new] = [run for run in attempts(client) if run.info.run_id not in before]
    assert new.info.status == "FAILED"


def test_an_error_is_not_taken_for_a_missing_champion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(MlflowClient, "get_registered_model", fail)
    with pytest.raises(MlflowException, match="the server was lost"):
        current_champion()


def test_champion_that_changes_during_the_attempt_is_kept(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = register_model(world.worse)
    save = save_report

    def save_while_another_promotion_ends(attempt_id: str, **options: object) -> None:
        save(attempt_id, **cast("dict[str, Any]", options))
        client.set_registered_model_alias(MODEL_NAME, "champion", str(other.number))

    monkeypatch.setattr(promotion, "save_report", save_while_another_promotion_ends)
    with pytest.raises(PromotionRefusedError, match="changed from version None"):
        attempt(world, world.better)
    assert champion(client) == world.worse


def saved(
    world: World,
    candidate: ModelVersion | None,
    gates: list[dict[str, Any]],
) -> str:
    with open_attempt(world.better, world.commit) as attempt_id:
        save_report(attempt_id, candidate=candidate, champion=None, gates=gates, details={})
    return attempt_id


def test_a_lost_answer_does_not_hide_that_the_champion_moved(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    move = MlflowClient.set_registered_model_alias

    def move_and_lose_the_answer(*arguments: str) -> None:
        cast("Callable[..., None]", move)(*arguments)
        fail()

    with monkeypatch.context() as patch:
        patch.setattr(MlflowClient, "set_registered_model_alias", move_and_lose_the_answer)
        assert attempt(world, world.better).promoted
    assert champion(client) == world.better


def test_files_that_change_after_the_scoring_stop_the_promotion(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    number = register_model(world.better).number
    uri = client.get_model_version_download_uri(MODEL_NAME, str(number))
    description = Path(uri.removeprefix("file:///" if os.name == "nt" else "file://")) / "MLmodel"
    original = description.read_bytes()

    def save_and_change_the_files(attempt_id: str, **options: object) -> None:
        save_report(attempt_id, **cast("dict[str, Any]", options))
        description.write_bytes(original + b"\n")

    monkeypatch.setattr(promotion, "save_report", save_and_change_the_files)
    try:
        with pytest.raises(VersionRefusedError, match="digest"):
            attempt(world, world.better)
    finally:
        description.write_bytes(original)
    assert champion(client) is None


def test_version_that_is_not_the_scored_one_is_refused(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Files and digest changed together, so the version is valid and still another model.
    version = register_model(world.better)
    attempt_id = saved(world, version, GOOD_GATES)
    other = replace(version, digest="d" * 64)
    monkeypatch.setattr("fraud_platform.registry.promotion.read_version", lambda _: other)
    with pytest.raises(PromotionRefusedError, match="changed during the attempt"):
        move_champion(attempt_id, version)
    assert champion(client) is None


def test_a_record_that_approves_is_accepted(client: MlflowClient, world: World) -> None:
    version = register_model(world.better)
    move_champion(saved(world, version, GOOD_GATES), version)
    assert champion(client) == world.better


@pytest.mark.parametrize(
    "gates",
    [
        [],
        [*GOOD_GATES[:-1], {"gate": GATES[-1], "passed": False}],
        [*GOOD_GATES[:-1], {"gate": GATES[-1]}],
        [*GOOD_GATES[:-1], {"gate": GATES[-1], "passed": "true"}],
        # One is missing, or another one takes its place.
        GOOD_GATES[:-1],
        [*GOOD_GATES[:-1], {"gate": "other", "passed": True}],
    ],
)
def test_record_with_a_gate_that_did_not_pass_is_refused(
    client: MlflowClient, world: World, gates: list[dict[str, Any]]
) -> None:
    version = register_model(world.better)
    attempt_id = saved(world, version, gates)
    assert client.get_run(attempt_id).data.tags["result"] == "blocked"
    with pytest.raises(PromotionRefusedError, match="did not pass"):
        move_champion(attempt_id, version)
    assert champion(client) is None


def test_record_of_something_else_is_refused(client: MlflowClient, world: World) -> None:
    version = register_model(world.better)
    other = saved(world, register_model(world.worse), GOOD_GATES)
    with pytest.raises(PromotionRefusedError, match="another candidate"):
        move_champion(other, version)
    with pytest.raises(PromotionRefusedError, match="not a promotion attempt"):
        move_champion(world.better, version)
    deleted = saved(world, version, GOOD_GATES)
    client.delete_run(deleted)
    with pytest.raises(PromotionRefusedError, match="not a promotion attempt"):
        move_champion(deleted, version)
    with open_attempt(world.better, world.commit) as open_id:
        save_report(open_id, candidate=version, champion=None, gates=GOOD_GATES, details={})
        with pytest.raises(PromotionRefusedError, match="RUNNING"):
            move_champion(open_id, version)
    assert champion(client) is None


def test_attempt_without_a_report_is_refused(client: MlflowClient, world: World) -> None:
    with open_attempt(world.better, world.commit) as attempt_id:
        pass
    with pytest.raises(VersionRefusedError, match=r"promotion\.json"):
        move_champion(attempt_id, register_model(world.better))
    assert champion(client) is None


def test_code_that_was_not_reviewed_cannot_promote(
    client: MlflowClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = len(attempts(client))
    monkeypatch.setattr(promotion, "require_reviewed_code", tracking.require_reviewed_code)
    # The running code is not the one of that repository.
    with pytest.raises(OfficialRunError, match="not tracked"):
        attempt(world, world.better)
    assert len(attempts(client)) == before


def test_data_that_changes_while_it_is_read_is_refused(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = {f"{name}.parquet": "d" * 64 for name in ROWS}
    monkeypatch.setattr(promotion, "declared_checksums", lambda _: other)
    with pytest.raises(TrainingDataError, match="changed while"):
        attempt(world, world.better)


def call_main(monkeypatch: pytest.MonkeyPatch, world: World, run_id: str) -> None:
    def in_the_test_repository(
        run_id: str, *, splits: Path, costs: CostAssumptions, rules: PromotionRules
    ) -> PromotionResult:
        assert rules.max_share_of_approve_all == 0.10
        assert costs == COSTS
        return attempt(world, run_id, splits=splits)

    monkeypatch.setattr(promotion, "promote", in_the_test_repository)
    monkeypatch.setattr(sys, "argv", ["promotion", run_id, "--splits", str(world.splits)])
    monkeypatch.chdir(world.repository)
    promotion.main()


def test_command_ignores_the_settings_of_the_current_folder(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    repository = tmp_path / "repository"
    inner = repository / "ignored"
    project = Path(__file__).parents[2]
    for folder in (repository, inner):
        (folder / "configs").mkdir(parents=True)
        for name in ("promotion.yaml", "training.yaml"):
            shutil.copy(project / "configs" / name, folder / "configs")
    loose = inner / "configs/promotion.yaml"
    text = loose.read_text(encoding="utf-8")
    loose.write_text(text.replace("0.10", "0.30"), encoding="utf-8")
    assert loose.read_text(encoding="utf-8") != text
    git(repository, "init", "-b", "main")
    limits = []

    def keep_the_limit(*_: object, rules: PromotionRules, **__: object) -> None:
        limits.append(rules.max_share_of_approve_all)
        raise OfficialRunError("enough")

    monkeypatch.setattr(promotion, "promote", keep_the_limit)
    monkeypatch.setattr(sys, "argv", ["promotion", world.better])
    monkeypatch.chdir(inner)
    with pytest.raises(SystemExit):
        promotion.main()
    assert limits == [0.10]


def test_command_says_what_happened(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    call_main(monkeypatch, world, world.better)
    assert "is the champion" in caplog.text
    assert "BLOCK" not in caplog.text


@pytest.mark.parametrize("name", ["worse", "development"])
def test_command_fails_when_the_candidate_is_blocked(
    client: MlflowClient,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
) -> None:
    caplog.set_level("INFO")
    assert attempt(world, world.better).promoted
    with pytest.raises(SystemExit) as stopped:
        call_main(monkeypatch, world, getattr(world, name))
    assert stopped.value.code == 1
    assert "BLOCK not_worse.cost" in caplog.text
    assert "the champion did not change" in caplog.text
    assert ("Not measured" in caplog.text) is (name == "development")
    assert champion(client) == world.better


def test_command_reports_a_known_error(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*_: object) -> None:
        raise OfficialRunError("not reviewed")

    monkeypatch.setattr(promotion, "require_reviewed_code", refuse)
    with pytest.raises(SystemExit) as stopped:
        call_main(monkeypatch, world, world.better)
    assert stopped.value.code == 1
    assert "not reviewed" in caplog.text
