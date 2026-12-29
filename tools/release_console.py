"""Builds the console and runs it in the cluster, beside the API. See frontend/README.md.

If the new pods never get ready, the old version comes back.
"""

import argparse
import base64
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

import cluster

RELEASE = "fraud-console"
VARIABLE = "FRAUD_CONSOLE_API_KEY"
KEY = "fraud-console-key"
NODE_PORT = 30090
SECONDS = 120


def open_address(node_port: int) -> str:
    """Where this machine reaches the port. It is chosen when the cluster is created."""
    try:
        return cluster.run("docker", "port", cluster.NODE, f"{node_port}/tcp")
    except cluster.ClusterError as error:
        raise cluster.ClusterError(
            f"The cluster is not running, or is older than the port {node_port} of "
            f"deploy/kind.yaml and has to be created again: {error}"
        ) from None


def wait_for_page(node_port: int, seconds: int) -> None:
    """A pod is ready before the node sends the connections of the port to it."""
    address = open_address(node_port)
    limit = time.monotonic() + seconds
    while True:
        try:
            answer = httpx.get(f"http://{address}/", timeout=5, trust_env=False)
            if answer.status_code == httpx.codes.OK:
                return
            found = f"status {answer.status_code}"
        except httpx.TransportError as error:
            found = type(error).__name__
        if time.monotonic() > limit:
            raise cluster.ClusterError(
                f"The pod is ready, but {address} does not give the page: {found}"
            )
        time.sleep(0.1)


def working_revision(namespace: str) -> int | None:
    """Ends what a killed release left. None before the first one that works."""
    try:
        text = cluster.helm("history", RELEASE, "--namespace", namespace, "--output", "json")
    except cluster.ClusterError as error:
        if "release: not found" in str(error):
            return None
        raise
    history: list[dict[str, Any]] = json.loads(text)
    worked = [one["revision"] for one in history if one["status"] in ("deployed", "superseded")]
    revision: int | None = worked[-1] if worked else None
    if history[-1]["status"] != "deployed":
        go_back(revision, namespace, SECONDS)
    return revision


def go_back(revision: int | None, namespace: str, seconds: int) -> None:
    limits = ("--namespace", namespace, "--wait", "--timeout", f"{seconds}s")
    if revision is None:
        cluster.helm("uninstall", RELEASE, *limits)
    else:
        cluster.helm("rollback", RELEASE, str(revision), *limits)


def running_image(namespace: str) -> str:
    path = "jsonpath={.spec.template.spec.containers[0].image}"
    get = ("--namespace", namespace, "get", "deployment", RELEASE)
    return cluster.kubectl(*get, "--output", path)


def saved_key(namespace: str) -> str:
    get = ("--namespace", namespace, "get", "secret", KEY)
    return base64.b64decode(cluster.kubectl(*get, "--output", "jsonpath={.data.key}")).decode()


def state_of_pods(namespace: str) -> str:
    """Helm only says that the time ended. A pod without its image has no log, only a status."""
    pods = ("--namespace", namespace, "--selector", f"app={RELEASE}")
    found = []
    for question in (("get", "pods"), ("logs", "--tail", "10", "--prefix", "--ignore-errors")):
        try:
            found.append(cluster.kubectl(*question, *pods))
        except cluster.ClusterError as error:
            # Not knowing the reason never stops the way back.
            found.append(str(error))
    return "\n".join(found)


def replace_console(
    image: str,
    key: str,
    namespace: str = cluster.NAMESPACE,
    node_port: int = NODE_PORT,
    values: Sequence[Path] = (),
    seconds: int = SECONDS,
) -> None:
    """Needs the lock of `one_at_a_time`."""
    before = working_revision(namespace)
    old = None if before is None else running_image(namespace)
    old_key = None if before is None else saved_key(namespace)
    version = cluster.save_secret(KEY, {"key": key}, namespace)
    files = [argument for path in values for argument in ("--values", str(path.resolve()))]
    try:
        cluster.helm(
            *("upgrade", "--install", RELEASE, str(cluster.DEPLOY / "fraud-console"), *files),
            *("--set-string", f"image.digest={image}", "--set-string", f"key.version={version}"),
            *("--set", f"nodePort={node_port}", "--namespace", namespace),
            *("--wait", "--timeout", f"{seconds}s"),
        )
        wait_for_page(node_port, seconds)
    except cluster.ClusterError as error:
        # Before going back, which deletes the pods that say why.
        problem = f"{error}\n{state_of_pods(namespace)}".replace(key, "[key]")
    else:
        return
    try:
        if old_key is not None:
            # The old pod would read the new one when it restarts.
            cluster.save_secret(KEY, {"key": old_key}, namespace)
        go_back(before, namespace, seconds)
        if old is not None and running_image(namespace) != old:
            raise cluster.ClusterError("another image is running")
    except cluster.ClusterError as error:
        raise cluster.ClusterError(
            f"{problem}\nThe way back failed too, look at the cluster now: {error}"
        ) from None
    raise cluster.ClusterError(
        f"{problem}\nThis was the first release, so there is nothing to go back to"
        if old is None
        else f"{problem}\nWent back to {old}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default=cluster.NAMESPACE, help="The one of the API")
    parser.add_argument("--node-port", type=int, default=NODE_PORT, help="One of deploy/kind.yaml")
    parser.add_argument("--values", type=Path, action="append", default=[], help="More Helm values")
    options = parser.parse_args()
    try:
        cluster.require_tools()
        key = os.environ.get(VARIABLE)
        if not key:
            raise cluster.ClusterError(f"Set {VARIABLE} first, see frontend/README.md")
        with cluster.one_at_a_time():
            # Before the build, which takes longer.
            open_address(options.node_port)
            cluster.write_kubeconfig()
            image = cluster.push("frontend", repository=RELEASE)
            replace_console(image, key, options.namespace, options.node_port, options.values)
    except (cluster.ClusterError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"Running {cluster.REGISTRY_ADDRESS}/{RELEASE}@{image}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
