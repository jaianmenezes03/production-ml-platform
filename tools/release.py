"""Releases the champion in the cluster, and goes back if it does not answer right, see ADR-015.

It takes no option, because what is released comes only from `main` and from the registry.
"""

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

import check_job
import cluster
from fraud_platform.registry.answers import SUFFIX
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
EXPECTED = f"{cluster.RELEASE}-expected"
# On the records of Helm. Helm copies the labels of a revision to the next one, so the value is the
# number of the revision that was checked.
CHECKED = "checked"


@dataclass(frozen=True)
class Version:
    """The answers are not in the image, because a version cannot be the witness of itself."""

    image: str
    expected: Path


@dataclass(frozen=True)
class AnswerCheck:
    image: str
    namespace: str
    request_seconds: float

    def run(self, version: Version, key: str) -> dict[str, Any]:
        new, old = check_job.addresses_of(self.namespace, version.image)
        return check_job.run_check(
            *(self.image, version.expected, key, new, old, self.namespace),
            request_seconds=self.request_seconds,
        )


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
        with packed_champion(commit) as version:
            replace_version(version, keys)
            return version.image


@contextmanager
def packed_champion(commit: str) -> Iterator[Version]:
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
        yield Version(image, package.with_name(package.name + SUFFIX))


def replace_version(
    version: Version,
    keys: str,
    namespace: str = cluster.NAMESPACE,
    node_port: int = cluster.NODE_PORT,
    values: Sequence[Path] = (),
    seconds: int = SECONDS,
    request_seconds: float = 5,
) -> None:
    """Needs the lock of `one_at_a_time`, or it could interrupt a release that is still running."""
    # Built before anything changes, so that a new version never waits for it with traffic.
    check = AnswerCheck(check_job.push_check(), namespace, request_seconds)
    old = recover(namespace, seconds)
    before = manifest_of(namespace, old) if old else None
    old_keys = keys_in(namespace) if old else None
    chart = [
        *cluster.chart_arguments(
            version.image, cluster.save_keys(keys, namespace), node_port, values
        ),
        # Helm reads a backslash as an escape.
        *("--set-file", f"expected={version.expected.as_posix()}"),
    ]
    start = time.monotonic()
    not_ready = upgrade(chart, namespace, seconds)
    problem = not_ready or wrong_answers(check, version, first_key(keys), seconds)
    if problem is None:
        mark_checked(namespace)
        return
    try:
        if not_ready is None:
            undo(old, namespace, seconds)
            exposed = time.monotonic() - start
            problem += f"\nIt could get requests for at most {exposed:.0f} seconds"
            # These pods are new, so they have the new keys.
            old_keys = keys
        if before is None or old_keys is None:
            end = "This was the first release, so there is nothing to go back to. It was removed"
        else:
            end = confirm_old_version(check, before, first_key(old_keys), seconds)
    except (cluster.ClusterError, PackageError) as error:
        raise cluster.ClusterError(
            f"{problem}\nThe way back failed too, look at the cluster now: {error}"
        ) from None
    raise cluster.ClusterError(f"{problem}\n{end}")


def wrong_answers(check: AnswerCheck, version: Version, key: str, seconds: int) -> str | None:
    """Gives back what went wrong. A check that could not run is a problem too."""
    try:
        cluster.wait_for_scaling(check.namespace, seconds)
        report = check.run(version, key)
    except (cluster.ClusterError, PackageError) as error:
        return str(error)
    if report["verdict"] == "good":
        return None
    return f"The release check says {report['verdict']}. {report['reason']}"


def undo(old: int | None, namespace: str, seconds: int) -> None:
    limits = ("--namespace", namespace, "--wait", "--timeout", f"{seconds}s")
    if old is None:
        cluster.helm("uninstall", cluster.RELEASE, *limits)
    else:
        cluster.helm("rollback", cluster.RELEASE, str(old), *limits)


def confirm_old_version(check: AnswerCheck, before: str, key: str, seconds: int) -> str:
    """The word of Helm is not enough to say that the old version is back."""
    namespace = check.namespace
    cluster.kubectl(
        *("--namespace", namespace, "rollout", "status", f"deployment/{cluster.RELEASE}"),
        *("--timeout", f"{seconds}s"),
    )
    status = history_of(namespace)[-1]["status"]
    if status != "deployed" or manifest_of(namespace) != before:
        raise cluster.ClusterError(f"the last revision of Helm is {status}")
    back = f"Went back to {image_in(before)}"
    text = expected_in(namespace)
    if not text:
        return f"{back}\nIt was released without expected answers, so they were not checked"
    with tempfile.TemporaryDirectory() as folder:
        expected = Path(folder) / "expected.json"
        expected.write_text(text, encoding="utf-8", newline="\n")
        image = image_in(before).rpartition("@")[2]
        report = check.run(Version(image, expected), key)
    if report["verdict"] == "good":
        mark_checked(namespace)
        return f"{back}\nIt gives its expected answers"
    if report["verdict"] == "bad":
        raise cluster.ClusterError(f"the old version is back and answers wrong. {report['reason']}")
    # Nothing accuses a version when none can read the store.
    return f"{back}\nIt cannot answer either, so the new version may be good. {report['reason']}"


def expected_in(namespace: str) -> str:
    text = cluster.kubectl(
        *("--namespace", namespace, "get", "configmap", EXPECTED, "--ignore-not-found"),
        *("--output", "json"),
    )
    found: str = json.loads(text)["data"]["expected.json"] if text else ""
    return found


def keys_in(namespace: str) -> str:
    data = cluster.kubectl(
        *("--namespace", namespace, "get", "secret", cluster.KEYS),
        *("--output", "jsonpath={.data.keys}"),
    )
    return base64.b64decode(data).decode()


def first_key(keys: str) -> str:
    key: str = next(iter(json.loads(keys).values()))
    return key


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
    """Gives back the revision to go back to, or None before the first one.

    A release can be killed before Helm ends, and Helm then refuses any other. It can also be killed
    before its answers are checked, and then it is not a version to go back to.
    """
    history = history_of(namespace)
    if not history:
        return None
    checked = checked_revisions(namespace)
    # The same rule of Helm. One that was killed at the end can leave no revision as deployed.
    worked = [one["revision"] for one in history if one["status"] in ("deployed", "superseded")]
    good = [revision for revision in worked if revision in checked]
    if not worked:
        undo(None, namespace, seconds)
        return None
    last = history[-1]
    revision: int = (good or worked)[-1]
    if last["status"].startswith("pending") or (good and revision != last["revision"]):
        undo(revision, namespace, seconds)
        if good:
            # The same objects, with another number.
            return mark_checked(namespace)
    return revision


def checked_revisions(namespace: str) -> set[int]:
    columns = "{.metadata.labels.version} {.metadata.labels." + CHECKED + "}"
    text = cluster.kubectl(
        *("--namespace", namespace, "get", "secrets"),
        *("--selector", f"owner=helm,name={cluster.RELEASE}"),
        *("--output", "jsonpath={range .items[*]}" + columns + '{"\\n"}{end}'),
    )
    pairs = [line.split() for line in text.splitlines()]
    return {int(pair[0]) for pair in pairs if len(pair) == 2 and pair[0] == pair[1]}


def mark_checked(namespace: str) -> int:
    """Gives back the revision that is running."""
    revision: int = history_of(namespace)[-1]["revision"]
    record = f"sh.helm.release.v1.{cluster.RELEASE}.v{revision}"
    cluster.kubectl(
        *("--namespace", namespace, "label", "secret", record, f"{CHECKED}={revision}"),
        "--overwrite",
    )
    return revision


def manifest_of(namespace: str, revision: int | None = None) -> str:
    which = ("--revision", str(revision)) if revision else ()
    return cluster.helm("get", "manifest", cluster.RELEASE, "--namespace", namespace, *which)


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
