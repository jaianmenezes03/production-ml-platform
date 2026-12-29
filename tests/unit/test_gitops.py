"""What `tools/gitops.py` writes in Git and asks of Argo CD. The rest is in `tests/cluster`."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from small_package import write_small_package

import cluster
import gitops
from fraud_platform.registry.answers import describe_expected
from fraud_platform.registry.expected import expected_answers
from fraud_platform.registry.package import DESCRIPTION, PackageError, describe, read_package
from fraud_platform.registry.policy import DecisionPolicy

DIGEST = f"sha256:{'a' * 64}"
REVISION = "b" * 40
CHECK_DIGEST = f"sha256:{'c' * 64}"
VERSION = gitops.Version(DIGEST, CHECK_DIGEST, "the answers")


def git(folder: Path, *arguments: str, content: bytes | None = None) -> str:
    # The hooks of this repository set variables that point to it.
    environment = {name: value for name, value in os.environ.items() if name[:4] != "GIT_"}
    result = subprocess.run(
        ["git", "--git-dir", str(folder), *arguments],
        input=content,
        env=environment,
        capture_output=True,
        check=True,
    )
    return result.stdout.decode().strip()


def test_a_commit_has_exactly_the_given_files(tmp_path: Path) -> None:
    folder = tmp_path / "platform"
    git(folder, "init", "--bare")
    first = gitops.commit_stream({"a/b.yaml": "é: 1\n", "old": ""}, "main", "", "First", 1)
    git(folder, "fast-import", "--quiet", "--force", content=first)
    parent = git(folder, "rev-parse", "refs/next/main")
    # Without a new line in the end, which must not join the next file.
    second = gitops.commit_stream({"a/b.yaml": "é: 2", "c": "3\n"}, "main", parent, "Second", 2)
    git(folder, "fast-import", "--quiet", "--force", content=second)

    assert git(folder, "log", "--format=%s", "refs/next/main") == "Second\nFirst"
    names = git(folder, "ls-tree", "-r", "--name-only", "refs/next/main")
    assert names.splitlines() == ["a/b.yaml", "c"]
    assert git(folder, "show", "refs/next/main:a/b.yaml") == "é: 2"
    assert git(folder, "show", "refs/next/main:c") == "3"


def test_git_gets_the_chart_as_it_is_and_the_lines_of_the_version() -> None:
    more = {"nodePort": 30081, "settings": {"BURST": "7"}}
    files = gitops.files_of(gitops.version_values(VERSION, "42", more))
    written = yaml.safe_load(files.pop("deploy/gitops/values.yaml"))
    assert written == {
        "image": {"digest": DIGEST},
        "keys": {"version": "42"},
        "nodePort": 30081,
        "settings": {"BURST": "7"},
        "autoscaling": {"min": 4, "max": 6},
        "expected": "the answers",
        "canary": {"enabled": True, "digest": CHECK_DIGEST},
    }
    chart = cluster.DEPLOY / "fraud-api"
    assert {(cluster.ROOT / name).name for name in files} >= {
        path.name for path in (chart / "templates").iterdir()
    } | {"Chart.yaml", "values.yaml", "values.schema.json"}
    for name, text in files.items():
        assert text == (cluster.ROOT / name).read_text(encoding="utf-8")


def test_a_file_that_is_not_tracked_never_goes_to_git() -> None:
    left = cluster.DEPLOY / "fraud-api" / "left-by-a-test.yaml"
    left.write_text("a key", encoding="utf-8")
    try:
        assert left.relative_to(cluster.ROOT).as_posix() not in gitops.files_of({})
    finally:
        left.unlink()


def test_a_namespace_of_helm_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cluster, "write_kubeconfig", lambda: None)
    monkeypatch.setattr(gitops, "history_of", lambda _: [{"revision": 1}])
    monkeypatch.setattr(gitops, "install", lambda: pytest.fail("It went on"))
    with pytest.raises(cluster.ClusterError, match="Helm already has a release in other"):
        gitops.bring_up(VERSION, "keys", gitops.Place("other"))


def test_the_port_of_the_profile_is_open_and_is_not_one_of_another_release() -> None:
    port = gitops.version_values(VERSION, "1")["nodePort"]
    assert port == gitops.NODE_PORT != cluster.NODE_PORT
    (node,) = yaml.safe_load((cluster.DEPLOY / "kind.yaml").read_text(encoding="utf-8"))["nodes"]
    assert port in [mapping["containerPort"] for mapping in node["extraPortMappings"]]


def test_argo_reads_the_files_that_are_committed() -> None:
    project, app = yaml.safe_load_all(gitops.application(gitops.Place()))
    source = app["spec"]["source"]
    assert project["spec"]["sourceRepos"] == [source["repoURL"]]
    files = gitops.files_of({})
    assert f"{source['path']}/Chart.yaml" in files
    (values,) = source["helm"]["valueFiles"]
    path = os.path.normpath(f"{source['path']}/{values}")
    assert Path(path).as_posix() in files
    # Other tools look for the pods with this name.
    assert source["helm"]["releaseName"] == cluster.RELEASE


def test_the_project_allows_only_the_kinds_of_the_chart() -> None:
    project, _ = yaml.safe_load_all(gitops.application(gitops.Place()))
    templates = (cluster.DEPLOY / "fraud-api" / "templates").iterdir()
    found = {
        kind
        for path in templates
        for kind in re.findall(r"^kind: (\w+)$", path.read_text(encoding="utf-8"), re.M)
    }
    assert {one["kind"] for one in project["spec"]["namespaceResourceWhitelist"]} == found
    assert project["spec"]["clusterResourceWhitelist"] == []


def test_another_place_shares_nothing_with_the_real_one() -> None:
    real = gitops.Place()
    text = gitops.application(gitops.Place("other", "try"))
    assert real.name not in text
    project, app = yaml.safe_load_all(text)
    assert project["metadata"]["name"] == app["metadata"]["name"] == app["spec"]["project"]
    assert app["spec"]["source"]["targetRevision"] == "try"
    assert app["spec"]["destination"]["namespace"] == "other"
    assert project["spec"]["destinations"][0]["namespace"] == "other"


def test_every_image_gets_its_digest() -> None:
    manifest = "a:\n- image: one:v1\n  b: 1\n  image: one:v10\n"
    images = [f"one:v1@{DIGEST}", f"one:v10@{DIGEST}"]
    pinned = gitops.pin_images(manifest, images)
    assert pinned == f"a:\n- image: one:v1@{DIGEST}\n  b: 1\n  image: one:v10@{DIGEST}\n"


def test_an_image_without_a_digest_is_refused() -> None:
    with pytest.raises(cluster.ClusterError, match=r"without a digest.*two:v1"):
        gitops.pin_images("  image: one:v1\n  image: two:v1\n", [f"one:v1@{DIGEST}"])


def test_an_image_can_come_from_another_registry() -> None:
    manifest = "- image: first/redis:v1\n  image: first/redis-other:v1\n"
    moved = gitops.change_sources(manifest, {"first/redis": "second/redis"})
    assert moved == "- image: second/redis:v1\n  image: first/redis-other:v1\n"


def test_a_source_that_nothing_uses_is_refused() -> None:
    with pytest.raises(cluster.ClusterError, match="No image comes from first/redis"):
        gitops.change_sources("image: second/redis:v1\n", {"first/redis": "third/redis"})


def test_the_git_server_uses_the_image_of_argo() -> None:
    text = (gitops.FOLDER / "git-server.yaml").read_text(encoding="utf-8")
    images = cluster.read_versions()["argo"]["argocd"]["images"]
    pods = [one for one in yaml.safe_load_all(text) if one["kind"] == "Deployment"]
    spec = pods[0]["spec"]["template"]["spec"]
    used = {one["image"] for one in spec["initContainers"] + spec["containers"]}
    assert len(used) == 1
    assert used <= set(images)


def test_a_file_that_changed_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    def get(address: str, **_: object) -> httpx.Response:
        return httpx.Response(200, content=b"file", request=httpx.Request("GET", address))

    monkeypatch.setattr(httpx, "get", get)
    address = "https://example.com/file"
    assert cluster.download(address, hashlib.sha256(b"file").hexdigest()) == b"file"
    with pytest.raises(cluster.ClusterError, match="is not the expected file"):
        cluster.download(address, "0" * 64)


def state(
    sync: str = "Synced", revision: str = REVISION, health: str = "Healthy"
) -> dict[str, Any]:
    return {
        "status": {"sync": {"status": sync, "revision": revision}, "health": {"status": health}}
    }


def test_only_the_asked_commit_and_healthy_counts_as_running() -> None:
    assert gitops.is_running(state(), REVISION)
    bad = [
        {},
        state(sync="OutOfSync"),
        state(revision="c" * 40),
        state(health="Degraded"),
        state(health="Progressing"),
    ]
    assert not any(gitops.is_running(app, REVISION) for app in bad)


def test_a_commit_that_never_runs_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    app = state(sync="Unknown", health="Degraded")
    app["status"]["conditions"] = [{"message": "the chart is broken"}]
    monkeypatch.setattr(gitops, "kubectl", lambda *_: json.dumps(app))
    monkeypatch.setattr(gitops, "failed_checks", lambda _: [])
    monkeypatch.setattr(cluster, "add_problems", lambda *_: None)
    monkeypatch.setattr(cluster, "problems_of", lambda _: "the log of the pod")
    with pytest.raises(cluster.ClusterError) as error:
        gitops.wait_for(REVISION, gitops.Place(), seconds=-1)
    for text in ("Unknown and Degraded", "the chart is broken", "the log of the pod"):
        assert text in str(error.value)


def test_it_does_not_start_without_keys(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["gitops.py", "package", "a" * 64])
    monkeypatch.delenv("FRAUD_API_KEYS", raising=False)
    monkeypatch.setattr(cluster, "require_tools", lambda: pytest.fail("It went on"))
    assert gitops.main() == 1
    assert "Set FRAUD_API_KEYS first" in capsys.readouterr().err


def test_a_test_can_change_the_canary_without_turning_it_off() -> None:
    more = {"canary": {"enabled": True, "progressSeconds": 45}}
    values = gitops.version_values(VERSION, "1", more)
    assert values["canary"] == {"enabled": True, "progressSeconds": 45, "digest": CHECK_DIGEST}


def rollout(abort: bool = True, seen: str = "3", stable: str = "old") -> dict[str, Any]:
    # Argo Rollouts writes the generation as a text.
    status = {
        "abort": abort,
        "observedGeneration": seen,
        "message": "the reason of Argo",
        "stableRS": stable,
    }
    return {"metadata": {"generation": 3}, "status": status}


def test_only_an_abort_of_the_objects_of_now_counts() -> None:
    assert gitops.abort_of(rollout()) == "the reason of Argo"
    for other in (rollout(abort=False), rollout(seen="2"), {"metadata": {"generation": 1}}):
        assert gitops.abort_of(other) is None


def failed_job(name: str, created: str, failed: int = 1) -> dict[str, Any]:
    return {
        "metadata": {"name": name, "creationTimestamp": created},
        "status": {"failed": failed} if failed else {"succeeded": 1},
    }


class Cluster:
    """What `kubectl` says while a version is being replaced."""

    def __init__(self, found: dict[str, Any], jobs: list[dict[str, Any]], log: str) -> None:
        self.rollout = found
        self.jobs = jobs
        self.log = log
        self.revision = REVISION

    def __call__(self, *arguments: str) -> str:
        if "applications.argoproj.io" in arguments:
            app = state(health="Progressing", revision=self.revision)
            return json.dumps(app)
        if gitops.ROLLOUT in arguments:
            return json.dumps(self.rollout)
        if "jobs" in arguments:
            found = {"items": list(self.jobs)}
            # The next ones are of this update.
            self.jobs.append(failed_job("new-check", "2026-12-29T10:00:02Z"))
            return json.dumps(found)
        assert arguments[-2:] == ("logs", "job/new-check")
        return self.log


def went_back(monkeypatch: pytest.MonkeyPatch, there: Cluster) -> str:
    monkeypatch.setattr(gitops, "kubectl", there)
    problems = cluster.Problem("the log of the first pod", ended=True)
    monkeypatch.setattr(
        cluster, "add_problems", lambda known, _, app: known.update({app: problems})
    )
    with pytest.raises(cluster.ClusterError) as error:
        gitops.wait_for(REVISION, gitops.Place(), seconds=0)
    return str(error.value)


def test_a_version_that_is_refused_ends_the_wait_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = failed_job("old-check", "2026-12-29T10:00:01Z")
    report = json.dumps({"verdict": "bad", "reason": "the score is not the expected one"})
    text = went_back(monkeypatch, Cluster(rollout(), [old], f"a line\n{report}"))
    assert "went back to the old version. the reason of Argo" in text
    assert "The release check says bad. the score is not the expected one" in text
    assert "fraud-api-first:\nthe log of the first pod" in text
    assert "Git still asks for the bad version" in text


@pytest.mark.parametrize("log", ["", "not json", "[]", "{}"])
def test_a_check_without_a_report_does_not_hide_the_abort(
    monkeypatch: pytest.MonkeyPatch, log: str
) -> None:
    text = went_back(monkeypatch, Cluster(rollout(), [], log))
    assert "the reason of Argo\nThe release check left no report" in text


def test_the_first_version_has_nothing_to_go_back_to(monkeypatch: pytest.MonkeyPatch) -> None:
    text = went_back(monkeypatch, Cluster(rollout(stable=""), [], "{}"))
    assert "there is no old version to go back to" in text


def test_an_abort_before_the_commit_arrives_says_nothing_about_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    there = Cluster(rollout(), [], "{}")
    there.revision = "c" * 40
    monkeypatch.setattr(cluster, "problems_of", lambda _: "")
    text = went_back(monkeypatch, there)
    assert "did not bring the commit" in text
    assert "went back" not in text


def test_only_the_checks_that_failed_are_found_and_the_last_one_is_in_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs = [
        failed_job("second", "2026-12-29T10:00:02Z"),
        failed_job("good", "2026-12-29T10:00:03Z", failed=0),
        failed_job("first", "2026-12-29T10:00:01Z"),
    ]
    monkeypatch.setattr(gitops, "kubectl", lambda *_: json.dumps({"items": jobs}))
    assert gitops.failed_checks("fraud") == ["first", "second"]


def test_a_check_may_only_list_the_pods_of_its_namespace(monkeypatch: pytest.MonkeyPatch) -> None:
    applied: list[Any] = []
    secrets = []
    monkeypatch.setattr(
        gitops,
        "apply",
        lambda text, *where: applied.append((list(yaml.safe_load_all(text)), where)),
    )
    monkeypatch.setattr(cluster, "save_secret", lambda *given: secrets.append(given))
    gitops.allow_check("the key", "other")
    assert secrets == [("release-check", {"key": "the key"}, "other")]
    ((objects, where),) = applied
    assert where == ("--namespace", "other")
    account, role, binding = objects
    assert role["rules"] == [{"apiGroups": [""], "resources": ["pods"], "verbs": ["list"]}]
    assert binding["roleRef"]["name"] == role["metadata"]["name"]
    subject = {"kind": "ServiceAccount", "name": account["metadata"]["name"], "namespace": "other"}
    assert binding["subjects"] == [subject]
    chart = yaml.safe_load((gitops.CHART / "values.yaml").read_text(encoding="utf-8"))["canary"]
    assert (chart["account"], chart["secret"]) == (subject["name"], secrets[0][0])


def test_the_answers_have_to_be_of_the_package(tmp_path: Path) -> None:
    folder = tmp_path / "small"
    digest = write_small_package(folder)
    package = read_package(folder, digest)
    path = tmp_path / "small.expected.json"
    text = describe_expected(expected_answers(package))
    path.write_text(text, encoding="utf-8", newline="\n")
    assert gitops.read_answers(folder, digest) == text

    policy = DecisionPolicy(review=package.policy.review, decline=0.5)
    description = describe(package.origin, policy, package.reference_score)
    (folder / DESCRIPTION).write_text(description, encoding="utf-8", newline="\n")
    with pytest.raises(PackageError, match="other thresholds"):
        gitops.read_answers(folder, digest)
