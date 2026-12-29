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

import cluster
import gitops

DIGEST = f"sha256:{'a' * 64}"
REVISION = "b" * 40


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
    files = gitops.files_of(gitops.version_values(DIGEST, "42", more))
    written = yaml.safe_load(files.pop("deploy/gitops/values.yaml"))
    assert written == {
        "image": {"digest": DIGEST},
        "keys": {"version": "42"},
        "nodePort": 30081,
        "settings": {"BURST": "7"},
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
        gitops.bring_up(DIGEST, "keys", gitops.Place("other"))


def test_the_port_of_the_profile_is_open_and_is_not_one_of_another_release() -> None:
    port = gitops.version_values(DIGEST, "1")["nodePort"]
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
