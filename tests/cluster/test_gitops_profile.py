"""The GitOps profile in the cluster, with a small model and a branch of its own."""

import json
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_cluster
from test_cluster import (
    KEY,
    KEYS,
    NAMESPACE,
    NODE_PORT,
    PATH,
    SERVICE,
    VALUES,
    Traffic,
    new_card,
    objects,
    pods,
    pods_of,
    transaction,
)

import cluster
import gitops

pytestmark = pytest.mark.cluster

PLACE = gitops.Place(NAMESPACE, "test")
MORE = {**VALUES, "nodePort": NODE_PORT}
package = test_cluster.package


def wait_until(is_done: Callable[[], bool], seconds: int = 120) -> None:
    limit = time.monotonic() + seconds
    while not is_done():
        assert time.monotonic() < limit, "It did not happen in time"
        time.sleep(1)


def deployment() -> dict[str, Any]:
    (found,) = objects("deployments")
    return found


def patch(kind: str, change: dict[str, Any]) -> None:
    cluster.kubectl(
        *("--namespace", NAMESPACE, "patch", kind, cluster.RELEASE, "--type", "merge"),
        *("--patch", json.dumps(change)),
    )


def predict() -> httpx.Response:
    headers = {"X-API-Key": KEY}
    body = transaction(new_card())
    return httpx.post(SERVICE + PATH, json=body, headers=headers, timeout=30, trust_env=False)


@pytest.fixture(scope="module")
def running(package: tuple[Path, str]) -> Iterator[tuple[str, str]]:
    """The digest and the commit. In CI the cluster has nothing of Argo before this."""
    cluster.write_kubeconfig()
    digest = cluster.push_package(*package)
    try:
        yield digest, gitops.bring_up(digest, KEYS, PLACE, MORE)
    finally:
        cluster.kubectl(
            *("--namespace", gitops.ARGO, "delete", "--ignore-not-found"),
            f"applications.argoproj.io/{PLACE.name}",
            f"appprojects.argoproj.io/{PLACE.name}",
        )
        cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")


def test_one_command_brings_the_service_up_from_git(running: tuple[str, str]) -> None:
    digest, _ = running
    assert len(pods_of(digest)) >= 2
    assert pods() == pods_of(digest)
    assert predict().status_code == 200
    # Helm has no release there, so the two never manage the same objects.
    assert cluster.helm("list", "--all", "--short", "--namespace", NAMESPACE) == ""


def test_the_same_version_makes_no_commit_and_keeps_the_pods(running: tuple[str, str]) -> None:
    digest, revision = running
    before = {pod["metadata"]["name"] for pod in pods()}
    assert gitops.bring_up(digest, KEYS, PLACE, MORE) == revision
    assert {pod["metadata"]["name"] for pod in pods()} == before


def test_the_keys_are_not_in_git(running: tuple[str, str]) -> None:
    history = gitops.in_git("git", "log", "--patch", "--format=%B", "refs/heads/test")
    assert running[0] in history
    assert KEY not in history


def test_a_change_by_hand_is_undone_and_the_number_of_pods_is_not(
    running: tuple[str, str],
) -> None:
    # Or the scaling itself would take the third pod away. Git says nothing about this field.
    patch("hpa", {"spec": {"behavior": {"scaleDown": {"selectPolicy": "Disabled"}}}})
    patch("deployment", {"spec": {"replicas": 3}})
    wait_until(lambda: deployment()["status"].get("readyReplicas") == 3)

    patch("deployment", {"spec": {"strategy": {"rollingUpdate": {"maxSurge": 2}}}})
    assert deployment()["spec"]["strategy"]["rollingUpdate"]["maxSurge"] == 2
    wait_until(lambda: deployment()["spec"]["strategy"]["rollingUpdate"]["maxSurge"] == 1)
    gitops.wait_for(running[1], PLACE)
    assert deployment()["spec"]["replicas"] == 3


def test_an_object_deleted_by_hand_comes_back(running: tuple[str, str]) -> None:
    cluster.kubectl("--namespace", NAMESPACE, "delete", "pdb", cluster.RELEASE)
    wait_until(lambda: len(objects("pdb")) == 1)


def test_a_commit_with_a_new_digest_is_deployed_without_another_command(
    running: tuple[str, str],
) -> None:
    base = f"FROM {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{running[0]}"
    digest = cluster.push("-", text=f"{base}\nLABEL version=next\n")
    keys_version = deployment()["spec"]["template"]["metadata"]["annotations"][
        "fraud-platform/keys-version"
    ]
    values = gitops.version_values(digest, keys_version, MORE)
    with Traffic() as traffic:
        revision = gitops.commit(values, "Release the next one", PLACE)
        assert revision != running[1]
        gitops.wait_for(revision, PLACE)
        wait_until(lambda: pods() == pods_of(digest))
    assert len(pods()) >= 2
    assert traffic.answers
    assert set(traffic.answers) == {200}


def test_the_memory_of_the_controllers_is_known(
    running: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    lines: list[str] = []

    def is_measured() -> bool:
        lines.clear()
        for namespace in cluster.read_versions()["argo"]:
            top = ("--namespace", namespace, "top", "pods", "--no-headers")
            try:
                lines.extend(cluster.kubectl(*top).splitlines())
            except cluster.ClusterError:
                # The metrics of a new pod take a minute to arrive.
                return False
        return len(lines) >= 5

    wait_until(is_measured)
    with capsys.disabled():
        sys.stdout.write("\n" + "\n".join(lines) + "\n")
