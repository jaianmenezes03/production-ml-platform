"""Runs the release check in the cluster, against the pods of one image, see ADR-015."""

import json
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cluster
from fraud_platform.registry.answers import read_expected

DOCKERFILE = "deploy/release-check/Dockerfile"
PORT = 8000
# To start the pod of the check, whose image may not be in the node yet.
START_SECONDS = 120


def push_check() -> str:
    """Gives back the digest of its image."""
    return cluster.push("--file", DOCKERFILE, ".")


def addresses_of(namespace: str, image_digest: str) -> tuple[list[str], list[str]]:
    """The pods that get requests now, of this image and of any other one."""
    new: list[str] = []
    old: list[str] = []
    for pod in pods_with_traffic(namespace):
        side = new if image_of(pod).endswith(f"@{image_digest}") else old
        side.append(f"{pod['status']['podIP']}:{PORT}")
    return new, old


def pods_with_traffic(namespace: str, seconds: float = 600) -> list[dict[str, Any]]:
    text = cluster.kubectl(
        *("--namespace", namespace, "get", "pods", "--selector", f"app={cluster.RELEASE}"),
        *("--output", "json"),
        seconds=seconds,
    )
    return [
        pod
        for pod in json.loads(text)["items"]
        if "deletionTimestamp" not in pod["metadata"] and cluster.is_ready(pod)
    ]


def image_of(pod: dict[str, Any]) -> str:
    image: str = pod["spec"]["containers"][0]["image"]
    return image


def run_check(
    check_digest: str,
    expected: Path,
    key: str,
    new: Sequence[str],
    old: Sequence[str] = (),
    namespace: str = cluster.NAMESPACE,
    seconds: int = 60,
    request_seconds: float = 5,
) -> dict[str, Any]:
    """The report of tools/release_check.py, for any verdict. The Job is deleted at the end."""
    if not new:
        raise cluster.ClusterError("There is no new pod to check")
    # Here too, because it says what is wrong before anything starts.
    read_expected(expected)
    name = f"release-check-{uuid.uuid4().hex[:8]}"
    arguments = ["/check/expected.json", "--seconds", str(seconds)]
    arguments += ["--request-seconds", str(request_seconds)]
    arguments += [part for address in new for part in ("--new", address)]
    arguments += [part for address in old for part in ("--old", address)]
    limit = seconds + START_SECONDS
    job = _create(_job(name, namespace, check_digest, arguments, limit))
    try:
        # They belong to the Job, so Kubernetes deletes them with it.
        owner = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "name": name,
            "uid": job["metadata"]["uid"],
        }
        metadata = {"name": name, "namespace": namespace, "ownerReferences": [owner]}
        for kind, values in (
            ("ConfigMap", {"data": {"expected.json": expected.read_text(encoding="utf-8")}}),
            ("Secret", {"stringData": {"key": key}}),
        ):
            _create({"apiVersion": "v1", "kind": kind, "metadata": metadata, **values})
        _wait(name, namespace, limit)
        return _report(name, namespace)
    finally:
        cluster.kubectl("--namespace", namespace, "delete", "job", name, "--ignore-not-found")


def _create(item: dict[str, Any]) -> dict[str, Any]:
    text = cluster.kubectl("create", "--filename", "-", "--output", "json", text=json.dumps(item))
    created: dict[str, Any] = json.loads(text)
    return created


def _job(
    name: str, namespace: str, digest: str, arguments: list[str], limit: int
) -> dict[str, Any]:
    container = {
        "name": "check",
        "image": f"{cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{digest}",
        "args": arguments,
        "env": [
            {
                "name": "RELEASE_CHECK_KEY",
                "valueFrom": {"secretKeyRef": {"name": name, "key": "key"}},
            }
        ],
        "volumeMounts": [{"name": "expected", "mountPath": "/check", "readOnly": True}],
        "resources": {
            "requests": {"cpu": "50m", "memory": "64Mi"},
            "limits": {"cpu": "500m", "memory": "128Mi"},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
    }
    pod = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [container],
        "volumes": [{"name": "expected", "configMap": {"name": name}}],
    }
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": namespace},
        "spec": {
            # A second try could hide the first answer.
            "backoffLimit": 0,
            "activeDeadlineSeconds": limit,
            # When this command is killed, nobody else deletes it.
            "ttlSecondsAfterFinished": 600,
            "template": {"spec": pod},
        },
    }


def _wait(name: str, namespace: str, seconds: int) -> None:
    # Kubernetes ends the Job at its limit, so the margin is only for the answer to arrive.
    limit = time.monotonic() + seconds + 30
    while time.monotonic() < limit:
        text = cluster.kubectl("--namespace", namespace, "get", "job", name, "--output", "json")
        for condition in json.loads(text)["status"].get("conditions", []):
            if condition["type"] in ("Complete", "Failed") and condition["status"] == "True":
                return
        time.sleep(0.5)
    raise cluster.ClusterError("The release check did not end")


def _report(name: str, namespace: str) -> dict[str, Any]:
    try:
        log = cluster.kubectl("--namespace", namespace, "logs", f"job/{name}")
        report: dict[str, Any] = json.loads(log.splitlines()[-1])
    except (cluster.ClusterError, ValueError, IndexError) as error:
        raise cluster.ClusterError(f"The release check left no report: {error}") from None
    return report
