"""The service in the cluster of `tools/cluster.py`, with a small model and beside the real one."""

import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import datetime
from importlib import import_module
from pathlib import Path
from typing import Any

import httpx
import pytest

import check_job
import cluster
from fraud_platform.features.history import CardTransaction
from fraud_platform.features.online_store import OnlineStore
from fraud_platform.registry.answers import describe_expected
from fraud_platform.registry.expected import expected_answers
from fraud_platform.registry.package import DESCRIPTION, describe, read_package
from fraud_platform.registry.policy import DecisionPolicy
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import Predictor

pytestmark = pytest.mark.cluster

FEAST = "http://127.0.0.1:6566"
NAMESPACE = "fraud-test"
NODE_PORT = 30081
SERVICE = "http://127.0.0.1:8081"
KEY = "k" * 32
KEYS = json.dumps({"test": KEY})
PATH = "/v1/predictions"
SLOW_SECONDS = 10
# The first requests to a busy machine are slow, and the time is not what is tested.
VALUES = {"settings": {"STORE_SECONDS": "10", "DEADLINE_SECONDS": "20"}}
# Above the deadline of the service.
REQUEST_SECONDS = 25
# The same service, whose model takes longer to warm up.
SLOW = f"""
import time
from fraud_platform.serving import __main__ as service
from fraud_platform.serving.scorer import Scorer
warm_up = Scorer._warm_up
def slow(self, model):
    time.sleep({SLOW_SECONDS})
    warm_up(self, model)
Scorer._warm_up = slow
service.main()
"""


def objects(kind: str, *arguments: str) -> list[dict[str, Any]]:
    text = cluster.kubectl("--namespace", NAMESPACE, "get", kind, *arguments, "--output", "json")
    found: list[dict[str, Any]] = json.loads(text)["items"]
    return found


def pods() -> list[dict[str, Any]]:
    """Without the ones that are stopping."""
    found = objects("pods", "--selector", f"app={cluster.RELEASE}")
    return [pod for pod in found if "deletionTimestamp" not in pod["metadata"]]


def pods_of(digest: str) -> list[dict[str, Any]]:
    return [pod for pod in pods() if pod["spec"]["containers"][0]["image"].endswith(f"@{digest}")]


def log_of(pod: dict[str, Any], *arguments: str) -> list[dict[str, Any]]:
    name = pod["metadata"]["name"]
    text = cluster.kubectl("--namespace", NAMESPACE, "logs", name, *arguments)
    return [json.loads(line) for line in text.splitlines()]


def positions(log: list[dict[str, Any]], **expected: object) -> list[int]:
    return [at for at, line in enumerate(log) if expected.items() <= line.items()]


def transaction(card: int) -> dict[str, Any]:
    return {
        "transaction_id": "0123456789abcdef",
        "card_id": card,
        "time": "2020-07-01T12:30:00",
        "amount": 12.5,
        "category": "travel",
        "latitude": 40.0,
        "longitude": -75.0,
        "merchant_latitude": 40.5,
        "merchant_longitude": -75.5,
    }


def new_card() -> int:
    # Far above the cards of the dataset, as in the other tests of the store.
    return random.SystemRandom().randrange(10**12, 2**53)


@contextmanager
def pod_beside(image: str, **settings: str) -> Iterator[dict[str, Any]]:
    """One more pod with these settings, that gets no request of the service."""
    template = pods()[0]["spec"]
    container = {
        key: value
        for key, value in template["containers"][0].items()
        if key in ("name", "ports", "readinessProbe", "resources", "securityContext")
    }
    container["image"] = f"{cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{image}"
    changed = [{"name": f"FRAUD_API_{name}", "value": value} for name, value in settings.items()]
    names = {one["name"] for one in changed}
    kept = [one for one in template["containers"][0]["env"] if one["name"] not in names]
    container["env"] = kept + changed
    name = f"beside-{uuid.uuid4().hex[:8]}"
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "spec": {
            "enableServiceLinks": False,
            "securityContext": template["securityContext"],
            "containers": [container],
        },
    }
    get = ("--namespace", NAMESPACE)
    cluster.kubectl("create", "--filename", "-", text=json.dumps(pod))
    try:
        cluster.kubectl(*get, "wait", f"pod/{name}", "--for=condition=Ready", "--timeout=120s")
        yield json.loads(cluster.kubectl(*get, "get", "pod", name, "--output", "json"))
    finally:
        cluster.kubectl(*get, "delete", "pod", name, "--grace-period=0", "--force")


def address_of(pod: dict[str, Any]) -> str:
    return f"{pod['status']['podIP']}:{check_job.PORT}"


class Traffic:
    """Predictions one after the other. Each has its own connection, so any pod can get it."""

    def __init__(self) -> None:
        self.answers: list[int | str] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self) -> None:
        body = transaction(new_card())
        while not self._stop.wait(0.05):
            try:
                response = httpx.post(
                    SERVICE + PATH,
                    json=body,
                    headers={"X-API-Key": KEY},
                    timeout=30,
                    trust_env=False,
                )
                self.answers.append(response.status_code)
            except httpx.TransportError as error:
                self.answers.append(type(error).__name__)

    def __enter__(self) -> "Traffic":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    folder = tmp_path_factory.mktemp("package") / "small"
    with pytest.MonkeyPatch.context() as patch:
        # The helper is beside the unit tests, which may not be part of this run.
        patch.syspath_prepend(cluster.ROOT / "tests" / "unit")
        digest: str = import_module("small_package").write_small_package(folder)
    return folder, digest


@pytest.fixture(scope="module")
def values(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("values") / "values.yaml"
    path.write_text(json.dumps(VALUES), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def image(package: tuple[Path, str], values: Path) -> Iterator[str]:
    """The digest of the image, deployed by the documented command."""
    result = subprocess.run(
        [
            *(sys.executable, "tools/cluster.py", "deploy", str(package[0]), package[1]),
            *("--namespace", NAMESPACE, "--node-port", str(NODE_PORT), "--values", str(values)),
        ],
        cwd=cluster.ROOT,
        env={**os.environ, "FRAUD_API_KEYS": KEYS},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    try:
        assert result.returncode == 0, result.stderr
        yield result.stdout.strip().rpartition("@")[2]
    finally:
        cluster.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found")


@pytest.fixture
def service(image: str, values: Path) -> Iterator[str]:
    """Goes back to the first image after a test that changed it."""
    yield image
    cluster.release(image, KEYS, NAMESPACE, NODE_PORT, [values])


def test_the_service_predicts_with_the_history_of_the_stack(
    image: str, package: tuple[Path, str]
) -> None:
    card = new_card()
    known = CardTransaction("before", card, datetime(2020, 6, 30, 8), 20.5)
    with OnlineStore(FEAST, 15.0) as store:
        empty = store.read(card)
        history = store.save(empty, empty.history.add(known)).history
    body = transaction(card)
    expected = Predictor(read_package(*package)).predict(
        parse_request(json.dumps(body).encode()), history
    )
    with httpx.Client(base_url=SERVICE, timeout=30, trust_env=False) as client:
        assert client.post(PATH, json=body).status_code == 401
        response = client.post(PATH, json=body, headers={"X-API-Key": KEY})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["score"] == pytest.approx(expected.score, rel=0, abs=1e-6)
    assert answer["decision"] == expected.decision.value
    assert answer["model"]["digest"] == package[1]
    assert answer["card_known"] is True
    assert answer["latest_known_transaction"] == "2020-06-30T08:00:00"


def test_there_are_two_pods_with_the_image_by_digest_and_few_permissions(image: str) -> None:
    found = pods()
    assert len(found) >= 2
    assert found == pods_of(image)
    assert all(cluster.is_ready(pod) for pod in found)
    for pod in found:
        assert pod["spec"]["enableServiceLinks"] is False
        assert pod["spec"]["automountServiceAccountToken"] is False
        container = pod["spec"]["containers"][0]
        assert set(container["resources"]["limits"]) == {"cpu", "memory"}
        assert container["securityContext"]["readOnlyRootFilesystem"] is True
        # The keys are only in the secret.
        assert KEY not in json.dumps(pod)


@pytest.mark.parametrize(
    "bad",
    [
        # The service ignores the case, so these would show the keys to who can read a pod.
        {"settings": {"KEYS": KEYS}},
        {"settings": {"keys": KEYS}},
        {"resources": {"limits": {"memory": None}}},
        {"resources": {"limits": {"cpu": None}}},
        {"image": {"digest": "latest"}},
    ],
)
def test_the_chart_refuses_unsafe_values(tmp_path: Path, bad: dict[str, Any]) -> None:
    chart = str(cluster.DEPLOY / "fraud-api")
    good = ("--set-string", f"image.digest=sha256:{'a' * 64}", "--set-string", "keys.version=1")
    assert "enableServiceLinks: false" in cluster.helm("template", "fraud-api", chart, *good)
    path = tmp_path / "bad.yaml"
    path.write_text(json.dumps(bad), encoding="utf-8")
    # The values of a file lose to the ones of the command, so the digest has to come from it.
    wrong = good[2:] if "image" in bad else good
    with pytest.raises(cluster.ClusterError, match="don't meet the specifications of the schema"):
        cluster.helm("template", "fraud-api", chart, *wrong, "--values", str(path))


def test_the_variables_of_kubernetes_would_stop_the_service(image: str) -> None:
    """Without this the setting of the chart could look useless and be removed."""
    name = "with-service-links"
    template = pods()[0]["spec"]
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "spec": {
            "enableServiceLinks": True,
            "restartPolicy": "Never",
            "securityContext": template["securityContext"],
            "containers": [
                {
                    key: template["containers"][0][key]
                    for key in ("name", "image", "env", "securityContext")
                }
            ],
        },
    }
    cluster.kubectl("apply", "--server-side", "--filename", "-", text=json.dumps(pod))
    try:
        cluster.kubectl(
            *("--namespace", NAMESPACE, "wait", f"pod/{name}", "--timeout", "60s"),
            "--for=jsonpath={.status.phase}=Failed",
        )
        log = cluster.kubectl("--namespace", NAMESPACE, "logs", name)
        assert "FRAUD_API_SERVICE_HOST: Extra inputs are not permitted" in log
    finally:
        cluster.kubectl("--namespace", NAMESPACE, "delete", "pod", name)


def test_the_scaling_reads_the_cpu_of_the_pods(image: str) -> None:
    limit = time.monotonic() + 120
    while True:
        (scaler,) = objects("hpa")
        assert scaler["spec"]["minReplicas"] == 2
        assert scaler["spec"]["maxReplicas"] > 2
        conditions = {one["type"]: one for one in scaler["status"].get("conditions", [])}
        if conditions.get("ScalingActive", {}).get("status") == "True":
            break
        assert time.monotonic() < limit, conditions
        time.sleep(2)
    assert scaler["status"]["currentMetrics"][0]["resource"]["current"]["averageValue"]


def test_a_pod_gets_no_request_before_its_warm_up_ends(service: str, values: Path) -> None:
    text = f"FROM {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{service}\n"
    slow = cluster.push("-", text=f"{text}CMD {json.dumps(['python', '-c', SLOW])}\n")
    with Traffic() as traffic:
        cluster.release(slow, KEYS, NAMESPACE, NODE_PORT, [values])
        # Until both had the chance to answer.
        time.sleep(5)
    # A failure here would be of the change of pods, and one 503 would be of a cold pod.
    assert set(traffic.answers) == {200}
    new = pods_of(slow)
    assert len(new) >= 2
    for pod in new:
        log = log_of(pod)
        (ready,) = positions(log, message="The model is ready")
        assert log[ready]["warm_up_seconds"] > SLOW_SECONDS
        predictions = positions(log, route=PATH)
        assert predictions
        assert min(predictions) > ready
        # Kubernetes asked in the meantime, and was told to wait.
        assert min(positions(log, route="/readyz", status=503)) < ready


def test_a_pod_with_a_broken_package_gets_no_request(service: str, values: Path) -> None:
    text = f"FROM {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{service}\n"
    # The build of the real image would refuse it.
    text += "USER 0\nRUN printf x >> /package/model/model.skops\nUSER 65534:65534\n"
    broken = cluster.push("-", text=text)
    with Traffic() as traffic:
        with pytest.raises(cluster.ClusterError, match="do not match the digest"):
            cluster.release(broken, KEYS, NAMESPACE, NODE_PORT, [values], seconds=30)
        before = len(traffic.answers)
        time.sleep(3)
        assert len(traffic.answers) > before
    assert set(traffic.answers) == {200}
    assert len([pod for pod in pods_of(service) if cluster.is_ready(pod)]) >= 2
    (pod,) = pods_of(broken)
    assert not cluster.is_ready(pod)
    assert pod["status"]["containerStatuses"][0]["restartCount"] >= 1
    logs = [log_of(pod, "--previous")]
    # The container of now may not have started yet.
    with suppress(cluster.ClusterError):
        logs.append(log_of(pod))
    assert any("do not match the digest" in line["message"] for line in logs[0])
    for log in logs:
        assert positions(log, route=PATH) == []
        assert positions(log, message="The model is ready") == []


@pytest.fixture(scope="module")
def expected(package: tuple[Path, str], tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("expected") / "small.expected.json"
    text = describe_expected(expected_answers(read_package(*package)))
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture(scope="module")
def check_image(image: str) -> str:
    return check_job.push_check()


def wait_for_store(addresses: list[str]) -> None:
    """After a network is back, the pods can go on without the store for some seconds.

    One good answer is not enough, because each server of names can remember the failure.
    """
    body = json.dumps(transaction(new_card()))
    limit = time.monotonic() + 90
    good = 0
    while good < 5:
        codes = [
            cluster.run(
                *("docker", "exec", cluster.NODE, "curl", "--silent", "--max-time", "25"),
                *("--output", "/dev/null", "--write-out", "%{http_code}"),
                *("--header", f"X-API-Key: {KEY}", "--header", "Content-Type: application/json"),
                *("--data", body, f"http://{address}{PATH}"),
            )
            for address in addresses
        ]
        good = good + 1 if set(codes) == {"200"} else 0
        assert time.monotonic() < limit, codes
        time.sleep(1)


def run_check(
    check_image: str,
    expected: Path,
    new: list[str],
    old: list[str],
    request_seconds: float = REQUEST_SECONDS,
) -> dict[str, Any]:
    return check_job.run_check(
        check_image, expected, KEY, new, old, NAMESPACE, 120, request_seconds
    )


def test_the_check_passes_on_a_good_version(image: str, check_image: str, expected: Path) -> None:
    new, old = check_job.addresses_of(NAMESPACE, image)
    assert (len(new), old) == (len(pods()), [])
    assert check_job.addresses_of(NAMESPACE, f"sha256:{'a' * 64}") == ([], new)
    report = run_check(check_image, expected, new, old)
    assert report["verdict"] == "good", report
    answers = len(json.loads(expected.read_text(encoding="utf-8"))["answers"])
    assert [(pod["address"], pod["right"]) for pod in report["pods"]] == [
        (address, answers) for address in new
    ]
    assert objects("jobs") == []


def test_the_check_finds_a_wrong_store_address(
    image: str, check_image: str, expected: Path
) -> None:
    old, _ = check_job.addresses_of(NAMESPACE, image)
    with pod_beside(image, STORE="http://feast:1") as pod:
        # Kubernetes sees nothing wrong with it.
        assert cluster.is_ready(pod)
        report = run_check(check_image, expected, [address_of(pod)], old)
    assert report["verdict"] == "bad", report
    assert "store_unavailable, and the old version answers" in report["reason"]


def test_the_check_finds_wrong_thresholds(
    image: str, package: tuple[Path, str], check_image: str, expected: Path, tmp_path: Path
) -> None:
    folder, digest = package
    # The same files of the model, because training again gives another digest.
    changed = shutil.copytree(folder, tmp_path / "changed")
    right = read_package(folder, digest)
    policy = DecisionPolicy(review=right.policy.review, decline=0.5)
    text = describe(right.origin, policy, right.reference_score)
    (changed / DESCRIPTION).write_text(text, encoding="utf-8", newline="\n")
    other = cluster.push_package(changed, digest)
    with pod_beside(other) as pod:
        assert cluster.is_ready(pod)
        report = run_check(check_image, expected, [address_of(pod)], [])
    assert report["verdict"] == "bad", report
    assert "the thresholds are not the expected ones" in report["reason"]


def test_the_check_finds_a_pod_of_another_version(
    image: str, package: tuple[Path, str], check_image: str, tmp_path: Path
) -> None:
    new, _ = check_job.addresses_of(NAMESPACE, image)
    answers = expected_answers(read_package(*package))
    path = tmp_path / "expected.json"
    text = describe_expected(replace(answers, digest="e" * 64))
    path.write_text(text, encoding="utf-8", newline="\n")
    report = run_check(check_image, path, new, [])
    assert report["verdict"] == "bad", report
    assert "of another model" in report["reason"]


def test_the_check_finds_a_pod_that_stopped_answering(
    image: str, check_image: str, expected: Path
) -> None:
    old, _ = check_job.addresses_of(NAMESPACE, image)
    with pod_beside(image) as pod:
        container = pod["status"]["containerStatuses"][0]["containerID"].rpartition("/")[2]
        pid = cluster.run(
            *("docker", "exec", cluster.NODE, "crictl", "inspect", "--output", "go-template"),
            *("--template", "{{.info.pid}}", container),
        )
        cluster.run("docker", "exec", cluster.NODE, "kill", "-STOP", pid)
        report = run_check(check_image, expected, [address_of(pod)], old, request_seconds=2)
    assert report["verdict"] == "bad", report
    assert "no answer in 2 seconds" in report["reason"]


def test_the_check_does_not_blame_the_version_for_the_store(
    image: str, check_image: str, expected: Path
) -> None:
    old, _ = check_job.addresses_of(NAMESPACE, image)
    with pod_beside(image) as pod:
        # The stack goes on for everybody else.
        cluster.run("docker", "network", "disconnect", cluster.STACK_NETWORK, cluster.NODE)
        try:
            report = run_check(check_image, expected, [address_of(pod)], old)
        finally:
            cluster.connect(cluster.NODE, cluster.STACK_NETWORK)
        assert report["verdict"] == "shared", report
        assert "The store is down for the old version too" in report["reason"]
        wait_for_store([address_of(pod), *old])
        report = run_check(check_image, expected, [address_of(pod)], old)
        assert report["verdict"] == "good", report
