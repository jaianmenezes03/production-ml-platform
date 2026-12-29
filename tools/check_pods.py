"""The pods that a check of the canary asks. Argo Rollouts gives only the hash of their template."""

import asyncio
import ssl
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
KUBERNETES = "https://kubernetes.default.svc"
HASH = "rollouts-pod-template-hash"
PORT = 8000
# The scaling can add a pod at any time, and it gets traffic too.
READY_SECONDS = 60.0
PAUSE_SECONDS = 1.0


class PodsError(RuntimeError):
    """The pods to check are not known, so nothing can be said about the version."""


def open_kubernetes(account: Path = ACCOUNT) -> httpx.AsyncClient:
    namespace = (account / "namespace").read_text(encoding="utf-8")
    token = (account / "token").read_text(encoding="utf-8")
    return httpx.AsyncClient(
        base_url=f"{KUBERNETES}/api/v1/namespaces/{namespace}/",
        headers={"Authorization": f"Bearer {token}"},
        verify=ssl.create_default_context(cafile=str(account / "ca.crt")),
        timeout=10,
        trust_env=False,
    )


async def new_addresses(
    client: httpx.AsyncClient,
    pod_hash: str,
    seconds: float = READY_SECONDS,
    pause_seconds: float = PAUSE_SECONDS,
) -> list[str]:
    """Waits for all of them, because one that is not ready could be the bad one."""
    limit = time.monotonic() + seconds
    while True:
        pods = await _pods_of(client, pod_hash)
        ready = _addresses(pods)
        if pods and len(ready) == len(pods):
            return ready
        if time.monotonic() > limit:
            raise PodsError(f"Only {len(ready)} of {len(pods)} new pods are ready")
        await asyncio.sleep(pause_seconds)


async def old_addresses(client: httpx.AsyncClient, pod_hash: str) -> list[str]:
    return _addresses(await _pods_of(client, pod_hash))


async def _pods_of(client: httpx.AsyncClient, pod_hash: str) -> list[dict[str, Any]]:
    """Without the ones that are stopping or that ended."""
    if not pod_hash:
        # The selector would then find the pods without a hash.
        raise PodsError("The hash of the pods is empty")
    try:
        response = await client.get("pods", params={"labelSelector": f"{HASH}={pod_hash}"})
        items = response.raise_for_status().json()["items"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise PodsError(f"Kubernetes did not give the pods: {type(error).__name__}") from error
    return [
        pod
        for pod in items
        if "deletionTimestamp" not in pod["metadata"]
        and pod["status"].get("phase") not in ("Failed", "Succeeded")
    ]


def _addresses(pods: Sequence[dict[str, Any]]) -> list[str]:
    return [f"{pod['status']['podIP']}:{PORT}" for pod in pods if _is_ready(pod)]


def _is_ready(pod: dict[str, Any]) -> bool:
    conditions = pod["status"].get("conditions", [])
    return any(one["type"] == "Ready" and one["status"] == "True" for one in conditions)
