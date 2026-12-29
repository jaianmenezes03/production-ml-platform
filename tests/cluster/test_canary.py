"""The versions that the canary of the GitOps profile refuses, with a small model."""

import json
import shutil
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import test_cluster
from test_cluster import KEYS, NAMESPACE, objects, pods, pods_of
from test_gitops_profile import CANARY, MORE, PLACE, keys_version, profile, rollout, wait_until
from test_rollback import Exposure, break_package, image_from

import cluster
import gitops
from fraud_platform.registry.answers import read_expected
from fraud_platform.registry.package import DESCRIPTION, describe, read_package
from fraud_platform.registry.policy import DecisionPolicy

pytestmark = pytest.mark.cluster

BAD_STORE = "http://feast:1"
# Right only in the pod that is checked before the traffic, which has the name of its template.
WRONG_LATER = f"""
import os, socket
from fraud_platform.serving import __main__ as service
if "-first-" not in socket.gethostname():
    os.environ["FRAUD_API_STORE"] = "{BAD_STORE}"
service.main()
"""
package = test_cluster.package
expected = test_cluster.expected


@pytest.fixture(scope="module")
def installed(package: tuple[Path, str], expected: Path) -> Iterator[gitops.Version]:
    with profile(package, expected) as (version, _):
        yield version


def commit(version: gitops.Version, **more: object) -> str:
    values = gitops.version_values(version, keys_version(), {**MORE, **more})
    return gitops.commit(values, "Another version", PLACE)


def ready_pods(version: gitops.Version) -> list[dict[str, Any]]:
    return [pod for pod in pods_of(version.image) if cluster.is_ready(pod)]


def names(found: list[dict[str, Any]]) -> set[str]:
    return {pod["metadata"]["name"] for pod in found}


@pytest.fixture
def running(installed: gitops.Version) -> gitops.Version:
    """The good version, whatever the last test left. Its commit is the way back in Git."""
    gitops.wait_for(commit(installed), PLACE)
    assert pods() == pods_of(installed.image)
    return installed


def wrong_thresholds(package: tuple[Path, str], folder: Path) -> str:
    source, digest = package
    changed = shutil.copytree(source, folder / "changed")
    right = read_package(source, digest)
    policy = DecisionPolicy(review=right.policy.review, decline=0.5)
    text = describe(right.origin, policy, right.reference_score)
    (changed / DESCRIPTION).write_text(text, encoding="utf-8", newline="\n")
    return cluster.push_package(changed, digest)


def report(capsys: pytest.CaptureFixture[str], case: str, exposure: Exposure) -> None:
    with capsys.disabled():
        sys.stdout.write(f"\n{case}: {len(exposure.wrong)} of {exposure.answers} answers wrong\n")


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("store", "store_unavailable"),
        ("thresholds", "the thresholds are not the expected ones"),
        ("package", "do not match the digest"),
    ],
)
def test_a_bad_version_is_refused_before_it_has_traffic(
    running: gitops.Version,
    package: tuple[Path, str],
    expected: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
    reason: str,
) -> None:
    more: dict[str, Any] = {}
    bad = running
    if case == "store":
        more = {"settings": {**MORE["settings"], "STORE": BAD_STORE}}
    elif case == "thresholds":
        bad = replace(running, image=wrong_thresholds(package, tmp_path))
    else:
        bad = replace(running, image=break_package(running.image))
        # It never gets ready, so it takes all the time that it has.
        more = {"canary": {**CANARY, "progressSeconds": 45}}
    before = names(pods())
    with Exposure(read_expected(expected).policy.decline) as exposure:
        revision = commit(bad, **more)
        with pytest.raises(cluster.ClusterError, match="went back to the old version") as error:
            gitops.wait_for(revision, PLACE)
    assert reason in str(error.value)
    # The same pods, because no new one got traffic.
    assert names(pods()) == before
    assert exposure.answers
    assert exposure.wrong == []
    report(capsys, f"Canary, bad {case}", exposure)


def test_a_version_that_gets_wrong_during_a_load_goes_back_with_enough_pods(
    running: gitops.Version, expected: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # So little CPU for each pod that the traffic of the test asks for all of them.
    loaded = {"autoscaling": {"min": 4, "max": 6, "cpu": "10m"}}
    later = image_from(running.image, f"CMD {json.dumps(['python', '-c', WRONG_LATER])}")
    bad = replace(running, image=later)
    with Exposure(read_expected(expected).policy.decline) as exposure:
        gitops.wait_for(commit(running, **loaded), PLACE)
        wait_until(lambda: len(ready_pods(running)) == 6, 180)
        assert exposure.wrong == []
        revision = commit(bad, **loaded)
        old, new = 6, 0

        def is_aborted() -> bool:
            nonlocal old, new
            old = min(old, len(ready_pods(running)))
            new = max(new, len(ready_pods(bad)))
            return gitops.abort_of(rollout()) is not None

        wait_until(is_aborted, 300)
        # Nobody asks for this, and the documentation of Argo Rollouts says that it can be needed.
        wait_until(lambda: len(ready_pods(running)) == 6 and not pods_of(later), 120)
        with pytest.raises(cluster.ClusterError, match="went back to the old version"):
            gitops.wait_for(revision, PLACE)
    # Or it would not show that the pods came back.
    assert old < 6
    assert new >= 1
    (scaler,) = objects("hpa")
    assert scaler["status"]["desiredReplicas"] == 6
    exposure.require_ended(capsys, "Canary, wrong after the first check")


def test_the_check_cannot_read_a_secret(installed: gitops.Version) -> None:
    account = f"system:serviceaccount:{NAMESPACE}:{gitops.ACCOUNT}"
    allowed = ("--namespace", NAMESPACE, "auth", "can-i", "--as", account)
    assert cluster.kubectl(*allowed, "list", "pods") == "yes"
    with pytest.raises(cluster.ClusterError):
        cluster.kubectl(*allowed, "get", "secrets")
    assert KEYS not in gitops.in_git("git", "log", "--patch", "--format=%B", "refs/heads/test")


def test_the_chart_needs_the_answers_and_the_check(tmp_path: Path) -> None:
    chart = str(gitops.CHART)
    digest = f"sha256:{'a' * 64}"
    good = gitops.version_values(gitops.Version(digest, digest, "answers"), "1")
    path = tmp_path / "values.yaml"

    def render(values: dict[str, Any]) -> str:
        path.write_text(json.dumps(values), encoding="utf-8")
        return cluster.helm("template", "fraud-api", chart, "--values", str(path))

    assert "kind: Rollout" in render(good)
    off = render({**good, "canary": {"enabled": False}})
    assert "argoproj.io" not in off
    assert "kind: Deployment" in off
    for bad in ({"expected": ""}, {"canary": {"enabled": True, "digest": ""}}):
        with pytest.raises(cluster.ClusterError, match="don't meet the specifications"):
            render({**good, **bad})
