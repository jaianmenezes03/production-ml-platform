"""The console in the cluster, beside the API with a small model."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_cluster
from test_cluster import KEY, NAMESPACE, PATH, Traffic, new_card, objects, transaction

import cluster
import release_console

pytestmark = pytest.mark.cluster

NODE_PORT = 30091
CONSOLE = "http://127.0.0.1:8091"
BAD_SECONDS = 30
SAME_PAGE = {"Sec-Fetch-Site": "same-origin"}
package = test_cluster.package
values = test_cluster.values
image = test_cluster.image


class Reader(Traffic):
    """Opens the page again and again, each time with a new connection."""

    def _run(self) -> None:
        start = time.monotonic()
        while not self._stop.wait(0.05):
            try:
                answer = httpx.get(CONSOLE, timeout=30, trust_env=False)
                self.answers.append(answer.status_code)
            except httpx.TransportError as error:
                # The moment says if it was the start, or the change of pods.
                self.answers.append(f"{type(error).__name__} at {time.monotonic() - start:.1f} s")


def console_pods() -> dict[str, dict[str, Any]]:
    """Without the ones that are stopping."""
    found = objects("pods", "--selector", f"app={release_console.RELEASE}")
    return {
        pod["metadata"]["name"]: pod for pod in found if "deletionTimestamp" not in pod["metadata"]
    }


def image_from(digest: str, *lines: str) -> str:
    base = f"FROM {cluster.REGISTRY_ADDRESS}/{release_console.RELEASE}@{digest}"
    text = "\n".join([base, *lines]) + "\n"
    return cluster.push("-", text=text, repository=release_console.RELEASE)


@pytest.fixture(scope="module")
def first(image: str) -> str:
    """The digest of the console, deployed by the documented command. It goes with the namespace."""
    result = subprocess.run(
        [
            *(sys.executable, "tools/release_console.py"),
            *("--namespace", NAMESPACE, "--node-port", str(NODE_PORT)),
        ],
        cwd=cluster.ROOT,
        env={**os.environ, release_console.VARIABLE: KEY},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().rpartition("@")[2]


@pytest.fixture
def console(first: str) -> Iterator[str]:
    """Goes back to the first image after a test that changed it."""
    yield first
    release_console.replace_console(first, KEY, NAMESPACE, NODE_PORT)


def test_the_page_and_the_api_answer_on_the_same_origin(
    first: str, package: tuple[Path, str]
) -> None:
    body = transaction(new_card())
    with httpx.Client(base_url=CONSOLE, timeout=30, trust_env=False) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert '<div id="root">' in page.text
        response = client.post(f"/api{PATH}", json=body, headers=SAME_PAGE)
        assert response.status_code == 200, response.text
        assert response.json()["model"]["digest"] == package[1]
        # Only the page has the key.
        assert client.post(f"/api{PATH}", json=body).status_code == 401
        assert client.get("/", headers={"Host": "attacker.example"}).status_code == 421


def test_the_pod_of_the_console_has_few_permissions(first: str) -> None:
    (pod,) = console_pods().values()
    assert cluster.is_ready(pod)
    assert pod["spec"]["automountServiceAccountToken"] is False
    container = pod["spec"]["containers"][0]
    assert container["image"].endswith(f"/fraud-console@{first}")
    assert set(container["resources"]["limits"]) == {"cpu", "memory"}
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert KEY not in json.dumps(pod)
    history = ("get", "all", release_console.RELEASE, "--namespace", NAMESPACE)
    assert KEY not in cluster.helm(*history)


def test_a_new_console_replaces_the_old_one_without_a_failure(console: str) -> None:
    before = set(console_pods())
    with Reader() as reader:
        release_console.replace_console(
            image_from(console, "LABEL version=next"), KEY, NAMESPACE, NODE_PORT
        )
        # Until the old pod is gone.
        for name in before:
            cluster.kubectl(
                *("--namespace", NAMESPACE, "wait", f"pod/{name}", "--for=delete"),
                *("--timeout", "60s"),
            )
    assert not before & set(console_pods())
    assert set(reader.answers) == {200}


def test_a_broken_console_goes_back(console: str) -> None:
    before = set(console_pods())
    broken = image_from(
        console, "COPY <<END /Caddyfile", ":8080 {", "no_such_directive", "}", "END"
    )
    with (
        Reader() as reader,
        pytest.raises(cluster.ClusterError, match="no_such_directive") as caught,
    ):
        release_console.replace_console(
            broken, "another-key", NAMESPACE, NODE_PORT, seconds=BAD_SECONDS
        )
    assert str(caught.value).endswith(f"Went back to localhost:5001/fraud-console@{console}")
    assert release_console.saved_key(NAMESPACE) == KEY
    # The same pod, and not only the same version.
    assert set(console_pods()) == before
    assert reader.answers
    assert set(reader.answers) == {200}


@pytest.mark.parametrize(
    "bad",
    [
        {"image": {"digest": "latest"}},
        # The address is not a secret, and who can read a pod sees it.
        {"api": "http://user:password@fraud-api"},
        {"resources": {"limits": {"memory": None}}},
        # Helm would keep it in its records.
        {"apiKey": KEY},
        {"global": {"apiKey": KEY}},
    ],
)
def test_the_chart_of_the_console_refuses_unsafe_values(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    chart = str(cluster.DEPLOY / "fraud-console")
    good = ("--set-string", f"image.digest=sha256:{'a' * 64}", "--set-string", "key.version=1")
    assert "enableServiceLinks: false" in cluster.helm("template", "fraud-console", chart, *good)
    path = tmp_path / "bad.yaml"
    path.write_text(json.dumps(bad), encoding="utf-8")
    # The values of a file lose to the ones of the command, so the digest has to come from it.
    wrong = good[2:] if "image" in bad else good
    with pytest.raises(cluster.ClusterError, match="don't meet the specifications of the schema"):
        cluster.helm("template", "fraud-console", chart, *wrong, "--values", str(path))
