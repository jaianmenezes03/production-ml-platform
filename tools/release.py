"""Releases the champion in the cluster, and goes back if its pods never get ready, see ADR-015.

It takes no option, because what is released comes only from `main` and from the registry.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx

import cluster
from fraud_platform.registry.champion import ChampionRefusedError, current_champion
from fraud_platform.registry.pack import write_package
from fraud_platform.registry.package import DESCRIPTION, PackageError
from fraud_platform.registry.server import TrackingUnavailableError
from fraud_platform.registry.versions import VersionRefusedError
from fraud_platform.serving.settings import PREFIX, SettingsError, read_settings
from fraud_platform.training.tracking import OfficialRunError, require_reviewed_code

KEYS = f"{PREFIX}KEYS"
# Of each step of Helm. A failed release has two, the new pods and the way back.
SECONDS = 180
WATCH_SECONDS = 2


def require_keys() -> str:
    """The old pods would not start again with keys that the service refuses."""
    keys = os.environ.get(KEYS)
    if not keys:
        raise cluster.ClusterError(f"Set {KEYS} first, see docs/prediction-api.md")
    read_settings({f"{PREFIX}PACKAGE": "/package", f"{PREFIX}DIGEST": "0" * 64, KEYS: keys})
    return keys


def release_champion() -> str:
    """Gives back the digest of the image that is running."""
    cluster.require_tools()
    keys = require_keys()
    commit = cluster.run("git", "rev-parse", "HEAD")
    require_reviewed_code(cluster.ROOT, commit)
    with cluster.one_at_a_time():
        cluster.write_kubeconfig()
        image = image_of_champion(commit)
        replace_version(image, keys)
    return image


def image_of_champion(commit: str) -> str:
    champion = current_champion()
    if champion is None:
        raise ChampionRefusedError("There is no champion yet")
    version = champion.version
    with tempfile.TemporaryDirectory() as folder:
        package = Path(folder) / "package"
        write_package(version.number, version.digest, package)
        # Two builds of the same files have different digests, and that would replace the pods.
        described = hashlib.sha256((package / DESCRIPTION).read_bytes()).hexdigest()
        tag = f"{commit}-{described}"
        image = cluster.digest_in_registry(tag)
        if image is None:
            image = cluster.push_package(package, version.digest)
            # The build reads the folder, which could have changed in the meantime.
            require_reviewed_code(cluster.ROOT, commit)
            cluster.add_tag(image, tag)
    return image


def replace_version(
    image: str,
    keys: str,
    namespace: str = cluster.NAMESPACE,
    node_port: int = cluster.NODE_PORT,
    values: Sequence[Path] = (),
    seconds: int = SECONDS,
) -> None:
    """Needs the lock of `one_at_a_time`, or it could interrupt a release that is still running."""
    old = recover(namespace, seconds)
    before = manifest_of(namespace) if old else None
    keys_version = cluster.save_keys(keys, namespace)
    chart = cluster.chart_arguments(image, keys_version, node_port, values)
    problem = upgrade(chart, namespace, seconds)
    if problem is None:
        cluster.wait_for_scaling(namespace, seconds)
        return
    if before is None:
        raise cluster.ClusterError(
            f"{problem}\nThis was the first release, so there is nothing to go back to"
        )
    require_old_version(before, namespace, seconds, problem)
    raise cluster.ClusterError(f"{problem}\nWent back to {image_in(before)}")


def history_of(namespace: str) -> list[dict[str, Any]]:
    try:
        text = cluster.helm(
            "history", cluster.RELEASE, "--namespace", namespace, "--output", "json"
        )
    except cluster.ClusterError as error:
        if "release: not found" in str(error):
            return []
        raise
    history: list[dict[str, Any]] = json.loads(text)
    return history


def recover(namespace: str, seconds: int) -> int | None:
    """Gives back the revision that works, or None before the first one.

    After a release that was killed, Helm refuses any other until someone ends it.
    """
    history = history_of(namespace)
    if not history:
        return None
    # The same rule of Helm. One that was killed at the end can leave no revision as deployed.
    worked = [one["revision"] for one in history if one["status"] in ("deployed", "superseded")]
    limits = ("--namespace", namespace, "--wait", "--timeout", f"{seconds}s")
    if not worked:
        cluster.helm("uninstall", cluster.RELEASE, *limits)
        return None
    revision: int = worked[-1]
    if history[-1]["status"].startswith("pending"):
        cluster.helm("rollback", cluster.RELEASE, str(revision), *limits)
    return revision


def manifest_of(namespace: str) -> str:
    return cluster.helm("get", "manifest", cluster.RELEASE, "--namespace", namespace)


def upgrade(chart: Sequence[str], namespace: str, seconds: int) -> str | None:
    """Gives back what went wrong.

    Helm goes back by itself. That deletes the pods that say why, so their logs are read before.
    """
    command = [
        *("helm", "upgrade", "--install", *chart, "--namespace", namespace),
        *("--rollback-on-failure", "--wait", "--timeout", f"{seconds}s"),
        *("--kubeconfig", str(cluster.KUBECONFIG)),
    ]
    limit = time.monotonic() + 2 * seconds + 60
    reasons: dict[str, str] = {}
    with subprocess.Popen(
        command,
        cwd=cluster.ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        # So that Helm holds the lock too, see `one_at_a_time`.
        close_fds=False,
    ) as helm:
        while True:
            try:
                _, error = helm.communicate(timeout=WATCH_SECONDS)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() > limit:
                    helm.kill()
            with suppress(cluster.ClusterError):
                reasons.update(cluster.problems_by_pod(namespace))
    if helm.returncode == 0:
        return None
    logs = [f"{name}:\n{log}" for name, log in reasons.items()]
    return "\n".join([f"helm failed: {error.strip()}", *logs])


def require_old_version(before: str, namespace: str, seconds: int, problem: str) -> None:
    """The word of Helm is not enough to say that the old version is back."""
    try:
        cluster.kubectl(
            *("--namespace", namespace, "rollout", "status", f"deployment/{cluster.RELEASE}"),
            *("--timeout", f"{seconds}s"),
        )
        status = history_of(namespace)[-1]["status"]
        if status != "deployed" or manifest_of(namespace) != before:
            raise cluster.ClusterError(f"the last revision of Helm is {status}")
    except cluster.ClusterError as error:
        raise cluster.ClusterError(
            f"{problem}\nThe way back failed too, look at the cluster now: {error}"
        ) from None


def image_in(manifest: str) -> str:
    return next(
        line.partition("image:")[2].strip()
        for line in manifest.splitlines()
        if line.strip().startswith("image:")
    )


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        image = release_champion()
    except (
        cluster.ClusterError,
        httpx.HTTPError,
        OfficialRunError,
        PackageError,
        SettingsError,
        TrackingUnavailableError,
        VersionRefusedError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"Running {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{image}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
