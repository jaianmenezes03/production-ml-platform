"""The cluster of this machine: `up`, `deploy` and `down`. See docs/prediction-api.md.

It never uses the kubeconfig of the user, which may point to another cluster.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

ROOT = Path(__file__).parents[1]
DEPLOY = ROOT / "deploy"
KUBECONFIG = ROOT / "artifacts" / "cluster" / "kubeconfig"
DOCKERFILE = "src/fraud_platform/serving/Dockerfile"

CLUSTER = "fraud-platform"
NODE = f"{CLUSTER}-control-plane"
REGISTRY = "fraud-platform-registry"
# The name is the same for this machine and for the node, which finds it in another place.
REGISTRY_ADDRESS = "localhost:5001"
REPOSITORY = "fraud-api"
# Nothing answers here. A release holds the port, so that there is only one at a time.
LOCK_PORT = 5002
LOG_TRIES = 5
STACK_NETWORK = "fraud-platform_default"
RELEASE = "fraud-api"
KEYS = "fraud-api-keys"
NAMESPACE = "fraud"
NODE_PORT = 30080
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)


class ClusterError(RuntimeError):
    """The command cannot go on, and the text says why."""


def run(
    *command: str, text: str | None = None, seconds: float = 600, keeps_lock: bool = False
) -> str:
    try:
        result = subprocess.run(
            command,
            cwd=ROOT,
            input=text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            # The log of a broken pod can have anything.
            errors="replace",
            timeout=seconds,
            check=False,
            close_fds=not keeps_lock,
        )
    except FileNotFoundError:
        raise ClusterError(f"{command[0]} is not installed") from None
    except subprocess.TimeoutExpired:
        raise ClusterError(f"{command[0]} did not end in {seconds:g} seconds") from None
    if result.returncode:
        raise ClusterError(f"{command[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def kubectl(*arguments: str, text: str | None = None, seconds: float = 600) -> str:
    """The one inside the node, so that it always has the version of the cluster."""
    command = ("docker", "exec", "--interactive", NODE, "kubectl", *arguments)
    return run(*command, text=text, seconds=seconds)


def helm(*arguments: str) -> str:
    return run("helm", *arguments, "--kubeconfig", str(KUBECONFIG), keeps_lock=True)


@contextmanager
def one_at_a_time() -> Iterator[None]:
    """Helm inherits the port. If this command is killed, the next one waits for its Helm too."""
    with socket.socket() as lock:
        if sys.platform == "win32":
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            raise ClusterError(
                f"Another release is running, or something else uses the port {LOCK_PORT}"
            ) from None
        lock.set_inheritable(True)
        yield


def read_versions() -> dict[str, Any]:
    versions: dict[str, Any] = yaml.safe_load(
        (DEPLOY / "versions.yaml").read_text(encoding="utf-8")
    )
    return versions


def require_version(tool: str, expected: str, output: str) -> None:
    found = re.search(r"v(\d+\.\d+\.\d+(?:-[\w.]+)?)", output)
    if found is None or found.group(1) != expected:
        raise ClusterError(f"{tool} {expected} is needed, and this one says: {output}")


def require_tools() -> None:
    versions = read_versions()
    require_version("kind", versions["kind"], run("kind", "version"))
    require_version("helm", versions["helm"], run("helm", "version", "--short"))


def networks_of(container: str) -> dict[str, Any]:
    text = run("docker", "inspect", "--format", "{{json .NetworkSettings.Networks}}", container)
    networks: dict[str, Any] = json.loads(text)
    return networks


def connect(container: str, network: str) -> None:
    if network not in networks_of(container):
        # Without the priority the new network could become the way out of the node.
        run("docker", "network", "connect", "--gw-priority", "-1", network, container)


def write_kubeconfig() -> None:
    KUBECONFIG.parent.mkdir(parents=True, exist_ok=True)
    KUBECONFIG.write_text(run("kind", "get", "kubeconfig", "--name", CLUSTER), encoding="utf-8")


def start_registry(image: str) -> None:
    if run("docker", "ps", "--all", "--quiet", "--filter", f"name=^{REGISTRY}$"):
        run("docker", "start", REGISTRY)
        return
    port = REGISTRY_ADDRESS.rpartition(":")[2]
    run(
        *("docker", "run", "--detach", "--name", REGISTRY, "--restart", "unless-stopped"),
        *("--cap-drop", "ALL", "--security-opt", "no-new-privileges"),
        *("--publish", f"127.0.0.1:{port}:5000", image),
    )


def download(address: str, sha256: str) -> bytes:
    response = httpx.get(address, follow_redirects=True, timeout=60).raise_for_status()
    if hashlib.sha256(response.content).hexdigest() != sha256:
        raise ClusterError(f"{address} is not the expected file")
    return response.content


def install_metrics(settings: dict[str, str]) -> None:
    """Automatic scaling reads the CPU of the pods from here."""
    content = download(settings["chart"], settings["sha256"])
    with tempfile.TemporaryDirectory() as folder:
        chart = Path(folder) / "metrics-server.tgz"
        chart.write_bytes(content)
        helm(
            *("upgrade", "--install", "metrics-server", str(chart), "--namespace", "kube-system"),
            *("--set-string", f"image.tag={settings['tag']}"),
            # The nodes of kind have certificates that nobody signed.
            *("--set", "args={--kubelet-insecure-tls}", "--wait", "--timeout", "180s"),
        )


def up() -> None:
    """Can be repeated. The stack has to be running, because the pods read the histories there."""
    require_tools()
    if not run("docker", "network", "ls", "--quiet", "--filter", f"name=^{STACK_NETWORK}$"):
        raise ClusterError("The stack is not running. Run 'uv run poe stack' first")
    versions = read_versions()
    start_registry(versions["registry"])
    if CLUSTER not in run("kind", "get", "clusters").splitlines():
        KUBECONFIG.parent.mkdir(parents=True, exist_ok=True)
        run(
            *("kind", "create", "cluster", "--name", CLUSTER, "--wait", "180s"),
            *("--config", str(DEPLOY / "kind.yaml"), "--kubeconfig", str(KUBECONFIG)),
        )
    write_kubeconfig()
    connect(REGISTRY, "kind")
    # The DNS of the cluster asks the one of the node, which then knows the services of the stack.
    connect(NODE, STACK_NETWORK)
    folder = f"/etc/containerd/certs.d/{REGISTRY_ADDRESS}"
    run("docker", "exec", NODE, "mkdir", "-p", folder)
    run(
        *("docker", "exec", "--interactive", NODE, "cp", "/dev/stdin", f"{folder}/hosts.toml"),
        text=f'[host."http://{REGISTRY}:5000"]\n',
    )
    install_metrics(versions["metrics_server"])


def manifest_address(reference: str, repository: str = REPOSITORY) -> str:
    address = REGISTRY_ADDRESS.replace("localhost", "127.0.0.1")
    return f"http://{address}/v2/{repository}/manifests/{reference}"


def digest_in_registry(tag: str, repository: str = REPOSITORY) -> str | None:
    """None if no image has the tag."""
    response = httpx.head(
        manifest_address(tag, repository), headers={"Accept": ", ".join(MANIFESTS)}
    )
    if response.status_code == httpx.codes.NOT_FOUND:
        return None
    digest: str = response.raise_for_status().headers["Docker-Content-Digest"]
    return digest


def add_tag(digest: str, tag: str) -> None:
    manifest = httpx.get(
        manifest_address(digest), headers={"Accept": ", ".join(MANIFESTS)}
    ).raise_for_status()
    kind = {"Content-Type": manifest.headers["Content-Type"]}
    httpx.put(manifest_address(tag), content=manifest.content, headers=kind).raise_for_status()


def push(*build: str, text: str | None = None, repository: str = REPOSITORY) -> str:
    """Builds an image, and gives back the digest that the registry of this machine has for it."""
    tag = uuid.uuid4().hex
    image = f"{REGISTRY_ADDRESS}/{repository}:{tag}"
    run("docker", "build", "--tag", image, *build, text=text)
    try:
        run("docker", "push", "--quiet", image)
    finally:
        run("docker", "image", "rm", image)
    digest = digest_in_registry(tag, repository)
    if digest is None:
        raise ClusterError("The registry does not have the image that was just sent")
    return digest


def push_package(package: Path, model_digest: str) -> str:
    return push(
        *("--file", DOCKERFILE, "--build-context", f"package={package.resolve()}"),
        *("--build-arg", f"MODEL_DIGEST={model_digest}", "."),
    )


def save_keys(keys: str, namespace: str) -> str:
    return save_secret(KEYS, {"keys": keys}, namespace)


def save_secret(name: str, values: dict[str, str], namespace: str) -> str:
    """Gives back the version of the secret. Helm would keep the values in its own records."""
    labels = {"pod-security.kubernetes.io/enforce": "restricted"}
    items = [
        {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {"name": namespace, "labels": labels},
        },
        {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": name, "namespace": namespace},
            "data": {
                key: base64.b64encode(value.encode()).decode() for key, value in values.items()
            },
        },
    ]
    for item in items:
        # On the server, because the other way keeps a copy of the secret in an annotation.
        kubectl("apply", "--server-side", "--filename", "-", text=json.dumps(item))
    version = "jsonpath={.metadata.resourceVersion}"
    return kubectl("--namespace", namespace, "get", "secret", name, "--output", version)


def chart_arguments(
    image_digest: str, keys_version: str, node_port: int, values: Sequence[Path]
) -> list[str]:
    files = [argument for path in values for argument in ("--values", str(path.resolve()))]
    return [
        *(RELEASE, str(DEPLOY / "fraud-api"), *files),
        *("--set-string", f"image.digest={image_digest}"),
        *("--set-string", f"keys.version={keys_version}"),
        *("--set", f"nodePort={node_port}"),
    ]


def release(
    image_digest: str,
    keys: str,
    namespace: str = NAMESPACE,
    node_port: int = NODE_PORT,
    values: Sequence[Path] = (),
    seconds: int = 180,
) -> None:
    """Waits until every new pod is ready. If one never is, the old ones go on answering."""
    write_kubeconfig()
    version = save_keys(keys, namespace)
    chart = chart_arguments(image_digest, version, node_port, values)
    try:
        helm(
            *("upgrade", "--install", *chart, "--namespace", namespace),
            *("--wait", "--timeout", f"{seconds}s"),
        )
    except ClusterError as error:
        raise ClusterError(f"{error}\n{problems_of(namespace)}") from None
    wait_for_scaling(namespace, seconds)


def wait_for_scaling(namespace: str, seconds: int, kind: str = "deployment") -> None:
    """A new Deployment has one pod until the scaling asks for more, and Helm does not wait."""
    get = ("--namespace", namespace, "get")
    limit = time.monotonic() + seconds
    while True:
        owner = json.loads(kubectl(*get, kind, RELEASE, "--output", "json"))
        scalers = json.loads(kubectl(*get, "hpa", "--output", "json"))["items"]
        needed = max([1, *(scaler["spec"]["minReplicas"] for scaler in scalers)])
        ready = owner["status"].get("readyReplicas", 0)
        if ready >= needed:
            return
        if time.monotonic() > limit:
            raise ClusterError(f"Only {ready} of {needed} pods are ready\n{problems_of(namespace)}")
        time.sleep(1)


def is_ready(pod: dict[str, Any]) -> bool:
    conditions = pod["status"].get("conditions", [])
    return any(one["type"] == "Ready" and one["status"] == "True" for one in conditions)


@dataclass(frozen=True)
class Problem:
    """`ended` means that the text is the log of a container that ended, so it has the reason."""

    text: str
    ended: bool = False


def add_problems(known: dict[str, Problem], namespace: str, app: str = RELEASE) -> None:
    """Helm only says that the time ended. The pods that are not ready say why.

    Kubernetes can delete the container that ended, so a reason that is known is only replaced by
    another reason.
    """
    get = ("--namespace", namespace, "get", "pods", "--selector", f"app={app}")
    for pod in json.loads(kubectl(*get, "--output", "json"))["items"]:
        if is_ready(pod) or "deletionTimestamp" in pod["metadata"]:
            continue
        name, problem = pod["metadata"]["name"], last_log(pod)
        if problem.ended or name not in known or not known[name].ended:
            known[name] = problem


def last_log(pod: dict[str, Any]) -> Problem:
    logs = ("--namespace", pod["metadata"]["namespace"], "logs", pod["metadata"]["name"])
    containers = pod["status"].get("containerStatuses", [])
    # A container that has just started again did not say anything yet.
    if any(one["restartCount"] for one in containers):
        with suppress(ClusterError):
            log = kubectl(*logs, "--previous", "--tail", "10")
            if is_log(log):
                return Problem(log, ended=True)
    try:
        log = kubectl(*logs, "--tail", "10")
    except ClusterError as error:
        # Its container never started, for example without the image.
        return Problem(str(error))
    running = any("running" in one.get("state", {}) for one in containers)
    return Problem(log, ended=is_log(log) and not running)


def is_log(text: str) -> bool:
    """For a container that was deleted, Kubernetes can give this in the place of the log."""
    return bool(text) and not text.startswith("unable to retrieve container logs for")


def text_of(problems: Mapping[str, Problem]) -> str:
    return "\n".join(f"{name}:\n{problem.text}" for name, problem in problems.items())


def problems_of(namespace: str) -> str:
    problems: dict[str, Problem] = {}
    for _ in range(LOG_TRIES):
        add_problems(problems, namespace)
        if all(problem.ended for problem in problems.values()):
            break
        time.sleep(1)
    return text_of(problems)


def deploy(arguments: argparse.Namespace) -> None:
    require_tools()
    keys = os.environ.get("FRAUD_API_KEYS")
    if not keys:
        raise ClusterError("Set FRAUD_API_KEYS first, see docs/prediction-api.md")
    with one_at_a_time():
        digest = push_package(arguments.package, arguments.digest)
        release(digest, keys, arguments.namespace, arguments.node_port, arguments.values)
    sys.stdout.write(f"Running {REGISTRY_ADDRESS}/{REPOSITORY}@{digest}\n")


def down() -> None:
    """Deletes the cluster and its registry. The stack and its data stay."""
    require_tools()
    run("kind", "delete", "cluster", "--name", CLUSTER, "--kubeconfig", str(KUBECONFIG))
    run("docker", "rm", "--force", "--volumes", REGISTRY)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("up", help="Create the cluster and its registry")
    commands.add_parser("down", help="Delete the cluster and its registry")
    one = commands.add_parser("deploy", help="Build the image of a package and run it")
    one.add_argument("package", type=Path, help="The folder written by registry.pack")
    one.add_argument("digest", help="The digest of its model")
    one.add_argument("--namespace", default=NAMESPACE)
    one.add_argument("--node-port", type=int, default=NODE_PORT, help="One of deploy/kind.yaml")
    one.add_argument("--values", type=Path, action="append", default=[], help="More Helm values")
    arguments = parser.parse_args()
    try:
        if arguments.command == "up":
            up()
        elif arguments.command == "down":
            down()
        else:
            deploy(arguments)
    except (ClusterError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
