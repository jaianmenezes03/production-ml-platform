"""The releases for the console, from the records that `poe release` leaves in this machine.

With `--ci-run` they are all the ones that the tests of a run of CI made, and each one says it. The
full reason of a record can have the logs of a broken pod, so only what failed enters this file.
"""

import argparse
import json
import logging
import re
import sys
import tempfile
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

import ci_releases
from fraud_platform.registry.export import ExportRefusedError, write_history

ROOT = Path(__file__).parents[1]
KIND = "fraud-platform-releases"
SCHEMA_VERSION = 2
SOURCE = ROOT / "artifacts/releases"
OUTPUT = ROOT / "frontend/src/evidence/history-releases.json"
REGISTRY = OUTPUT.with_name("history.json")
OF_POE_RELEASE = {"kind": "release"}
TEST_MODEL = "Small test model, trained on made-up rows"
# The service writes these without any value that it received.
SETTING = re.compile(r"FRAUD_API_[A-Z_]+: [^\n]{1,200}")
WRONG_PACKAGE = "The model files do not match the digest of the package"

Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Threshold = Annotated[float, Field(ge=0, le=1)]
Image = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]

logger = logging.getLogger(__name__)

Numbers = Collection[tuple[int, str | None]]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Version(_Strict):
    image: Image
    model_version: Annotated[int, Field(gt=0)] | None
    model_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None
    review_threshold: Threshold | None
    decline_threshold: Threshold | None


class Pod(_Strict):
    name: str
    version: Version


class CheckedPod(_Strict):
    address: str
    right: Annotated[int, Field(ge=0)]
    tried_again: Annotated[int, Field(ge=0)]
    slowest_milliseconds: Seconds


class Check(_Strict):
    image: Image
    verdict: Literal["good", "bad", "shared", "unknown"]
    reason: str
    seconds: Seconds
    digest: str | None
    pods: list[CheckedPod]


class Event(_Strict):
    step: Literal[
        "packed",
        "check_built",
        "recovering",
        "upgrading",
        "ready",
        "not_ready",
        "answers_right",
        "answers_wrong",
        "going_back",
        "back",
    ]
    seconds: Seconds


class Release(_Strict):
    """The format is described in docs/prediction-api.md."""

    format: Literal[1]
    id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    started: AwareDatetime
    seconds: Seconds
    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")] | None
    result: Literal["unfinished", "refused", "released", "went_back", "removed", "failed"]
    reason: str | None
    tried: Version | None
    served: Version | None
    pods: list[Pod] | None
    checks: list[Check]
    events: list[Event]

    @model_validator(mode="after")
    def _served_is_what_every_pod_says(self) -> Self:
        versions = {pod.version for pod in self.pods or ()}
        if self.served != (versions.pop() if len(versions) == 1 else None):
            raise ValueError("the served version is not the one of its pods")
        return self


def read_releases(folder: Path, names: str = "*.json") -> list[Release]:
    releases = []
    for path in sorted(folder.glob(names)):
        try:
            releases.append(Release.model_validate_json(path.read_bytes()))
        except ValidationError as error:
            # Without the values, because one of them can be the text that stays out.
            problems = "; ".join(
                f"{'.'.join(map(str, one['loc'])) or 'record'}: {one['msg']}"
                for one in error.errors(include_input=False, include_url=False)
            )
            raise ExportRefusedError(f"{path.name} is not a record. {problems}") from None
    if not releases:
        raise ExportRefusedError(f"There is no record of a release in {folder}")
    return releases


def read_ci_releases(number: int, registered: Numbers) -> list[dict[str, Any]]:
    """Every release of the run, also the ones that only prepare a test."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        run = ci_releases.download(number, folder)
        found = []
        for path in sorted(folder.rglob("*.json")):
            (release,) = read_releases(path.parent, path.name)
            # A release that was killed can have no commit yet.
            if release.commit not in (run.commit, None):
                raise ExportRefusedError(f"{path.name} is not from the commit of the run")
            origin = {
                "kind": "ci_test",
                "run_url": run.url,
                "test": ci_releases.name_of_test(path, folder),
                "model": TEST_MODEL,
            }
            found.append(_release(_without_made_up_numbers(release, registered), origin))
    if not found:
        raise ExportRefusedError(f"There is no record of a release in run {number}")
    return found


def registered_versions(history: Path) -> set[tuple[int, str | None]]:
    versions = json.loads(history.read_bytes())["versions"]
    return {(one["version"], one["digest"]) for one in versions}


def require_registered(releases: Sequence[Release], registered: Numbers) -> None:
    for release in releases:
        for version in _versions(release):
            number, digest = version.model_version, version.model_digest
            if number is not None and (number, digest) not in registered:
                raise ExportRefusedError(
                    f"Version {number} of release {release.id} is not in the exported registry. "
                    "Run fraud_platform.registry.export first"
                )


def _versions(release: Release) -> list[Version]:
    tried = [release.tried] if release.tried else []
    return [*tried, *(pod.version for pod in release.pods or ())]


def _without_made_up_numbers(release: Release, registered: Numbers) -> Release:
    """A test gives a number to its model, and the registry never had it."""

    def known(version: Version | None) -> Version | None:
        if version is None or (version.model_version, version.model_digest) in registered:
            return version
        return version.model_copy(update={"model_version": None})

    pods = release.pods and [
        pod.model_copy(update={"version": known(pod.version)}) for pod in release.pods
    ]
    changes = {"tried": known(release.tried), "served": known(release.served), "pods": pods}
    return release.model_copy(update=changes)


def build_releases(releases: Sequence[Release]) -> dict[str, Any]:
    return _file([_release(release, OF_POE_RELEASE) for release in releases])


def _file(releases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if len({release["id"] for release in releases}) != len(releases):
        raise ExportRefusedError("A release is repeated")
    newest_first = sorted(releases, key=lambda one: (one["started_at"], one["id"]), reverse=True)
    return {"kind": KIND, "schema_version": SCHEMA_VERSION, "releases": newest_first}


def _failure(release: Release) -> dict[str, str | None] | None:
    """What failed, only from texts that cannot have a key, a value or the rest of a log."""
    if release.result in ("released", "unfinished"):
        return None
    for message in _errors(release.reason or ""):
        if all(SETTING.fullmatch(part) for part in message.split("; ")):
            return {"cause": "setting", "text": message}
        if message.endswith(WRONG_PACKAGE):
            return {"cause": "package", "text": WRONG_PACKAGE}
    if any(event.step == "answers_wrong" for event in release.events) and release.checks:
        first = release.checks[0]
        if first.verdict != "good":
            cause = "store" if "store_unavailable" in first.reason else "answers"
            return {"cause": cause, "text": first.reason}
    return {"cause": "unknown", "text": None}


def _errors(reason: str) -> list[str]:
    """The messages of the errors in the logs of the pods, which have one JSON object in a line."""
    messages = []
    for line in reason.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("level") == "ERROR":
            messages.append(str(entry.get("message")))
    return messages


def _release(release: Release, origin: Mapping[str, str]) -> dict[str, Any]:
    content = release.model_dump(
        exclude={
            "format": True,
            "started": True,
            "reason": True,
            # The address is only of the network of the cluster, and `tried` has the digest.
            "checks": {"__all__": {"digest": True, "pods": {"__all__": {"address"}}}},
        }
    )
    return {
        "started_at": _instant(release.started),
        "origin": dict(origin),
        **content,
        "failure": _failure(release),
    }


def _instant(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _published(output: Path) -> list[dict[str, Any]]:
    if not output.exists():
        return []
    try:
        published = json.loads(output.read_bytes())
    except ValueError:
        published = None
    if not isinstance(published, dict) or published.get("kind") != KIND:
        raise ExportRefusedError(f"{output} is not an export of the releases")
    releases: list[dict[str, Any]] = published["releases"]
    return releases


def _with_published(
    new: Sequence[dict[str, Any]], published: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    """The records stay in the machine that made the release, so another one has others."""
    ids = {one["id"] for one in new}
    kept = [one for one in published if one["id"] not in ids]
    if any(one["origin"] == OF_POE_RELEASE for one in new):
        lost = [one["id"] for one in kept if one["origin"] == OF_POE_RELEASE]
        if lost:
            raise ExportRefusedError(
                f"{len(lost)} published releases have no record here, such as {min(lost)}"
            )
    return _file([*new, *kept])


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--source", type=Path, default=SOURCE)
    origin.add_argument("--ci-run", type=int, help="number of a finished run of main in CI")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        published = _published(options.output)
        registered = registered_versions(REGISTRY)
        if options.ci_run is None:
            records = read_releases(options.source)
            require_registered(records, registered)
            new = build_releases(records)["releases"]
        else:
            new = read_ci_releases(options.ci_run, registered)
        releases = _with_published(new, published)
        write_history(releases, options.output)
    except (ExportRefusedError, OSError) as error:
        logger.error("%s", error)
        return 1
    logger.info("%d releases in %s", len(releases["releases"]), options.output)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
