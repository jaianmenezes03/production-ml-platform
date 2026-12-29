"""The GitOps profile, where Argo CD applies what is in Git. See docs/prediction-api.md.

It can be repeated. With another package it makes a commit, and Argo CD does the rest.
"""

import argparse
import base64
import json
import os
import re
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

import cluster
from cluster import ClusterError, kubectl
from release import history_of
from release_console import open_address

FOLDER = cluster.DEPLOY / "gitops"
VALUES = FOLDER / "values.yaml"
CHART = cluster.DEPLOY / "fraud-api"
ARGO = "argocd"
NODE_PORT = 30083
SECONDS = 300
# Argo CD asks Git for a new commit this often. Its default is two minutes or more.
POLL = "15s"
IMAGE = re.compile(r"^\s*(?:- )?image: (\S+)$", re.MULTILINE)
# The commit is made beside the branch, which only moves if nobody moved it and something changed.
COMMIT = """
set -e
base64 -d | git fast-import --quiet --force
if [ -n "$2" ] && git diff --quiet "$2" "refs/next/$1"; then
  echo "$2"
else
  git update-ref "refs/heads/$1" "refs/next/$1" "$2"
  git rev-parse "refs/heads/$1"
fi
"""


@dataclass(frozen=True)
class Place:
    """The name is the one of the application, of its project and of its namespace."""

    name: str = "fraud-gitops"
    branch: str = "main"


def pin_images(manifest: str, images: Sequence[str]) -> str:
    """The files of Argo have tags, which can point to another image later."""
    for image in images:
        name = image.partition("@")[0]
        manifest = re.sub(rf"image: {re.escape(name)}$", f"image: {image}", manifest, flags=re.M)
    loose = [image for image in IMAGE.findall(manifest) if image not in images]
    if loose:
        raise ClusterError(f"Images without a digest in deploy/versions.yaml: {', '.join(loose)}")
    return manifest


def change_sources(manifest: str, sources: Mapping[str, str]) -> str:
    """Takes an image from another registry. The digest of `pin_images` says that it is the same."""
    for old, new in sources.items():
        manifest, count = re.subn(rf"image: {re.escape(old)}:", f"image: {new}:", manifest)
        if not count:
            raise ClusterError(f"No image comes from {old}, so remove it from deploy/versions.yaml")
    return manifest


def apply(manifest: str, *arguments: str) -> None:
    # On the server, because the definitions of Argo do not fit in the annotation of the other way.
    kubectl("apply", "--server-side", *arguments, "--filename", "-", text=manifest)


def object_of(kind: str, name: str, **content: object) -> str:
    return json.dumps(
        {"apiVersion": "v1", "kind": kind, "metadata": {"name": name}, **content},
    )


def install() -> None:
    parts = cluster.read_versions()["argo"]
    for namespace, settings in parts.items():
        text = cluster.download(settings["manifest"], settings["sha256"]).decode()
        text = change_sources(text, settings.get("sources", {}))
        manifest = pin_images(text, settings["images"])
        apply(object_of("Namespace", namespace))
        if namespace == ARGO:
            # Before the rest, because Argo CD reads it only when it starts.
            timing = {"timeout.reconciliation": POLL, "timeout.reconciliation.jitter": "0s"}
            settings_map = object_of("ConfigMap", "argocd-cm", data=timing)
            apply(settings_map, "--namespace", ARGO, "--field-manager", "gitops")
        apply(manifest, "--namespace", namespace)
    in_argo = ("--namespace", ARGO)
    # It creates applications from templates, and here there is only one.
    kubectl(*in_argo, "scale", "deployment/argocd-applicationset-controller", "--replicas=0")
    apply((FOLDER / "git-server.yaml").read_text(encoding="utf-8"), *in_argo)
    for namespace in parts:
        wait = ("--namespace", namespace, "rollout", "status", f"--timeout={SECONDS}s")
        kinds = kubectl(
            *("--namespace", namespace, "get", "deployments,statefulsets", "--output", "name")
        )
        for name in kinds.split():
            kubectl(*wait, name)


def files_of(values: Mapping[str, Any]) -> dict[str, str]:
    """What goes to Git, in the same folders as here."""
    # Only what this repository tracks, because a file left there by someone could have a key.
    names = cluster.run("git", "ls-files", "--", CHART.relative_to(cluster.ROOT).as_posix())
    files = {name: (cluster.ROOT / name).read_text(encoding="utf-8") for name in names.split("\n")}
    files[VALUES.relative_to(cluster.ROOT).as_posix()] = yaml.safe_dump(dict(values))
    return files


def version_values(
    image_digest: str, keys_version: str, more: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    values: dict[str, Any] = yaml.safe_load(VALUES.read_text(encoding="utf-8"))
    return {
        **values,
        **(more or {}),
        "image": {"digest": image_digest},
        "keys": {"version": keys_version},
    }


def commit_stream(
    files: Mapping[str, str], branch: str, parent: str, message: str, now: int
) -> bytes:
    """One commit with exactly these files, in the format of git fast-import."""

    def data(text: str) -> bytes:
        content = text.encode()
        return b"data %d\n%s\n" % (len(content), content)

    lines = [
        f"commit refs/next/{branch}\ncommitter Release <release@localhost> {now} +0000\n".encode(),
        data(message),
    ]
    if parent:
        lines.append(f"from {parent}\n".encode())
    lines.append(b"deleteall\n")
    for path, text in files.items():
        lines += [f"M 100644 inline {path}\n".encode(), data(text)]
    return b"".join(lines)


def in_git(*command: str, text: str | None = None) -> str:
    stdin = [] if text is None else ["--stdin"]
    return kubectl("--namespace", ARGO, "exec", *stdin, "deployment/git", "--", *command, text=text)


def commit(values: Mapping[str, Any], message: str, place: Place) -> str:
    """Gives back the last commit of the branch, which is the old one if nothing changed."""
    parent = in_git("git", "for-each-ref", "--format=%(objectname)", f"refs/heads/{place.branch}")
    stream = commit_stream(files_of(values), place.branch, parent, message, int(time.time()))
    # In base64, because Windows would change the ends of the lines on the way.
    text = base64.b64encode(stream).decode()
    return in_git("sh", "-c", COMMIT, "sh", place.branch, parent, text=text)


def application(place: Place) -> str:
    text = (FOLDER / "application.yaml").read_text(encoding="utf-8")
    project, app = yaml.safe_load_all(text)
    project["metadata"]["name"] = app["metadata"]["name"] = app["spec"]["project"] = place.name
    project["spec"]["destinations"][0]["namespace"] = place.name
    app["spec"]["destination"]["namespace"] = place.name
    app["spec"]["source"]["targetRevision"] = place.branch
    return yaml.safe_dump_all([project, app])


def is_running(app: Mapping[str, Any], revision: str) -> bool:
    status = app.get("status", {})
    sync = status.get("sync", {})
    return bool(
        sync.get("status") == "Synced"
        and sync.get("revision") == revision
        and status.get("health", {}).get("status") == "Healthy"
    )


def reasons_of(app: Mapping[str, Any]) -> str:
    status = app.get("status", {})
    said = [one.get("message", "") for one in status.get("conditions", [])]
    said.append(status.get("operationState", {}).get("message", ""))
    state = [status.get(part, {}).get("status", "Unknown") for part in ("sync", "health")]
    return "\n".join([" and ".join(state), *(text for text in said if text)])


def wait_for(revision: str, place: Place, seconds: int = SECONDS) -> None:
    get = ("--namespace", ARGO, "get", "applications.argoproj.io", place.name, "--output", "json")
    limit = time.monotonic() + seconds
    while not is_running(app := json.loads(kubectl(*get)), revision):
        if time.monotonic() > limit:
            raise ClusterError(
                f"Argo CD did not bring the commit {revision} up in {seconds} seconds: "
                f"{reasons_of(app)}\n{cluster.problems_of(place.name)}"
            )
        time.sleep(1)
    cluster.wait_for_scaling(place.name, seconds)


def bring_up(
    image_digest: str, keys: str, place: Place, more: Mapping[str, Any] | None = None
) -> str:
    cluster.write_kubeconfig()
    if history_of(place.name):
        raise ClusterError(f"Helm already has a release in {place.name}, and both would manage it")
    install()
    keys_version = cluster.save_keys(keys, place.name)
    values = version_values(image_digest, keys_version, more)
    revision = commit(values, f"Release {image_digest}", place)
    apply(application(place))
    wait_for(revision, place)
    return revision


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="The folder written by registry.pack")
    parser.add_argument("digest", help="The digest of its model")
    arguments = parser.parse_args()
    keys = os.environ.get("FRAUD_API_KEYS")
    try:
        if not keys:
            raise ClusterError("Set FRAUD_API_KEYS first, see docs/prediction-api.md")
        cluster.require_tools()
        open_address(NODE_PORT)
        with cluster.one_at_a_time():
            digest = cluster.push_package(arguments.package, arguments.digest)
            revision = bring_up(digest, keys, Place())
    except (ClusterError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    image = f"{cluster.REGISTRY_ADDRESS}/{cluster.REPOSITORY}@{digest}"
    sys.stdout.write(f"Running {image} from the commit {revision}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
