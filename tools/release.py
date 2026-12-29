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
import release_record
from fraud_platform.registry.answers import SUFFIX
from fraud_platform.registry.champion import ChampionRefusedError, current_champion
from fraud_platform.registry.pack import write_package
from fraud_platform.registry.package import DESCRIPTION, PackageError
from fraud_platform.registry.server import TrackingUnavailableError
from fraud_platform.registry.versions import VersionRefusedError
from fraud_platform.serving.settings import PREFIX, SettingsError, read_settings
from fraud_platform.training.tracking import OfficialRunError, require_reviewed_code
from release_record import Record, Result, Step

KEYS = f"{PREFIX}KEYS"
# Of each step of Helm. A failed release has two, the new pods and the way back.
SECONDS = 180
WATCH_SECONDS = 2
EXPECTED = f"{cluster.RELEASE}-expected"
# On the records of Helm. Helm copies the labels of a revision to the next one, so the value is the
# number of the revision that was checked.
CHECKED = "checked"
PROBLEMS = (
    cluster.ClusterError,
    httpx.HTTPError,
    OfficialRunError,
    PackageError,
    SettingsError,
    TrackingUnavailableError,
    VersionRefusedError,
)


@dataclass(frozen=True)
class Version:
    """The answers are not in the image, because a version cannot be the witness of itself."""

    image: str
    expected: Path
    # In the registry of models. None for an old one, which is only known by its answers.
    number: int | None = None


@dataclass(frozen=True)
class AnswerCheck:
    image: str
    namespace: str
    request_seconds: float
    record: Record

    def run(self, version: Version, key: str) -> dict[str, Any]:
        new, old = check_job.addresses_of(self.namespace, version.image)
        report = check_job.run_check(
            *(self.image, version.expected, key, new, old, self.namespace),
            request_seconds=self.request_seconds,
        )
        self.record.add_check(version.image, report)
        return report


def require_keys() -> str:
    """The old pods would not start again with keys that the service refuses."""
    keys = os.environ.get(KEYS)
    if not keys:
        raise cluster.ClusterError(f"Set {KEYS} first, see docs/prediction-api.md")
    read_settings({f"{PREFIX}PACKAGE": "/package", f"{PREFIX}DIGEST": "0" * 64, KEYS: keys})
    return keys


def release_champion(record: Record) -> str:
    """Gives back the digest of the image that is running."""
    cluster.require_tools()
    keys = require_keys()
    record.secrets.update(release_record.keys_of(keys))
    commit = cluster.run("git", "rev-parse", "HEAD")
    record.commit = commit
    require_reviewed_code(cluster.ROOT, commit)
    with cluster.one_at_a_time():
        cluster.write_kubeconfig()
        with packed_champion(commit) as version:
            replace_version(version, keys, record)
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
        yield Version(image, package.with_name(package.name + SUFFIX), version.number)


def replace_version(
    version: Version,
    keys: str,
    record: Record,
    namespace: str = cluster.NAMESPACE,
    node_port: int = cluster.NODE_PORT,
    values: Sequence[Path] = (),
    seconds: int = SECONDS,
    request_seconds: float = 5,
) -> None:
    """Needs the lock of `one_at_a_time`, or it could interrupt a release that is still running."""
    record.tried = release_record.version_of(version.image, version.expected, version.number)
    record.add_event(Step.PACKED)
    # Built before anything changes, so that a new version never waits for it with traffic.
    check = AnswerCheck(check_job.push_check(), namespace, request_seconds, record)
    record.add_event(Step.CHECK_BUILT)
    pod_keys = [first_key(keys)]
    try:
        _replace(version, keys, check, pod_keys, node_port, values, seconds)
    finally:
        # The release has already ended. This only says how, so no error of it can take its place.
        with suppress(Exception):
            record.pods = release_record.serving_pods(namespace, pod_keys)


def _replace(
    version: Version,
    keys: str,
    check: AnswerCheck,
    pod_keys: list[str],
    node_port: int,
    values: Sequence[Path],
    seconds: int,
) -> None:
    """Adds to `pod_keys` the ones of the old pods."""
    namespace, record = check.namespace, check.record
    record.add_event(Step.RECOVERING)
    old = recover(namespace, seconds)
    before = manifest_of(namespace, old) if old else None
    old_keys = keys_in(namespace) if old else None
    if old_keys is not None:
        # They can be broken. The old pods go on with the ones that they had when they started.
        found = release_record.keys_of(old_keys)
        record.secrets.update(found)
        pod_keys.extend(found[:1])
    chart = [
        *cluster.chart_arguments(
            version.image, cluster.save_keys(keys, namespace), node_port, values
        ),
        # Helm reads a backslash as an escape.
        *("--set-file", f"expected={version.expected.as_posix()}"),
    ]
    start = time.monotonic()
    record.add_event(Step.UPGRADING)
    not_ready = upgrade(chart, namespace, seconds)
    record.add_event(Step.NOT_READY if not_ready else Step.READY)
    problem = not_ready or wrong_answers(check, version, first_key(keys), seconds)
    if not_ready is None:
        record.add_event(Step.WRONG if problem else Step.RIGHT)
    if problem is None:
        mark_checked(namespace)
        record.result = Result.RELEASED
        return
    try:
        if not_ready is None:
            record.add_event(Step.GOING_BACK)
            undo(old, namespace, seconds)
            exposed = time.monotonic() - start
            problem += f"\nIt could get requests for at most {exposed:.0f} seconds"
            # These pods are new, so they have the new keys.
            old_keys = keys
        if before is None or old_keys is None:
            if history_of(namespace):
                raise cluster.ClusterError("the first release is still there")
            end = "This was the first release, so there is nothing to go back to. It was removed"
            record.result = Result.REMOVED
        else:
            end = confirm_old_version(check, before, first_key(old_keys), seconds)
            record.result = Result.WENT_BACK
            record.add_event(Step.BACK)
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
    problems: dict[str, cluster.Problem] = {}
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
                cluster.add_problems(problems, namespace)
    if helm.returncode == 0:
        return None
    return f"helm failed: {error.strip()}\n{cluster.text_of(problems)}"


def image_in(manifest: str) -> str:
    return next(
        line.partition("image:")[2].strip()
        for line in manifest.splitlines()
        if line.strip().startswith("image:")
    )


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    record = Record(release_record.FOLDER)
    try:
        # Before anything else, so that a killed release leaves a record too.
        record.save()
    except OSError as error:
        sys.stderr.write(f"The record could not be written, so nothing was released: {error}\n")
        return 1
    try:
        image = release_champion(record)
    except PROBLEMS as error:
        sys.stderr.write(f"{error}\n")
        end_record(record, str(error))
        return 1
    except BaseException as error:
        # Ctrl-C too. Nobody knows what the text of the others has, so it stays out of the file.
        end_record(record, type(error).__name__)
        raise
    end_record(record)
    sys.stdout.write(f"Running {cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{image}\n")
    return 0


def end_record(record: Record, reason: str | None = None) -> None:
    """A record that cannot be written does not change how the release ended."""
    try:
        record.end(reason)
    except OSError as error:
        sys.stderr.write(f"The record could not be written: {error}\n")
        return
    sys.stderr.write(f"The record is in {record.path}\n")


if __name__ == "__main__":
    raise SystemExit(main())
