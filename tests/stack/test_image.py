"""The image of the service, with a small model, in front of the Feast of compose.yaml."""

import json
import random
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import datetime
from importlib import import_module
from pathlib import Path

import httpx
import pytest

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import OnlineStore
from fraud_platform.registry.package import read_package
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import Predictor

pytestmark = pytest.mark.stack

ROOT = Path(__file__).parents[2]
FEAST = "http://127.0.0.1:6566"
KEY = "k" * 32
LOCKED = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
# What a caller or an attacker would find inside.
CONTENT = """
import json, os
from importlib.util import find_spec
from pathlib import Path
heavy = ["mlflow", "pyarrow", "matplotlib", "confluent_kafka", "redis", "git", "pytest"]
print(json.dumps({
    "user": os.getuid(),
    "group": os.getgid(),
    "app": sorted(path.name for path in Path("/app").iterdir()),
    "modules": sorted(p.name for p in Path("/app/fraud_platform").iterdir() if p.is_dir()),
    "registry": sorted(path.name for path in Path("/app/fraud_platform/registry").glob("*.py")),
    "installed": [name for name in heavy if find_spec(name)],
}))
"""


def docker(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def output_of(*arguments: str) -> str:
    result = docker(*arguments)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def build(package: Path, digest: str, tag: str) -> subprocess.CompletedProcess[str]:
    file = "src/fraud_platform/serving/Dockerfile"
    context = f"package={package}"
    return docker(
        *("build", "--progress", "plain", "--file", file, "--build-context", context),
        *("--build-arg", f"MODEL_DIGEST={digest}", "--tag", tag, "."),
    )


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    folder = tmp_path_factory.mktemp("package") / "small"
    with pytest.MonkeyPatch.context() as patch:
        # The helper is beside the unit tests, which may not be part of this run.
        patch.syspath_prepend(ROOT / "tests" / "unit")
        digest: str = import_module("small_package").write_small_package(folder)
    return folder, digest


@pytest.fixture(scope="module")
def image(package: tuple[Path, str]) -> Iterator[str]:
    tag = f"fraud-platform/serving-test:{uuid.uuid4().hex}"
    built = build(*package, tag)
    assert built.returncode == 0, built.stderr
    yield tag
    output_of("image", "rm", tag)


@pytest.fixture
def service(image: str) -> Iterator[tuple[str, httpx.Client]]:
    """The container and a client of it, with as few permissions as it will have."""
    container = output_of(
        *("run", "--detach", *LOCKED, "--network", "fraud-platform_default"),
        *("--publish", "127.0.0.1::8000"),
        *("--env", "FRAUD_API_STORE=http://feast:6566"),
        *("--env", f"FRAUD_API_KEYS={json.dumps({'test': KEY})}"),
        # The first requests to a busy machine are slow, and the time is not what is tested.
        *("--env", "FRAUD_API_STORE_SECONDS=10", "--env", "FRAUD_API_DEADLINE_SECONDS=20"),
        image,
    )
    try:
        address = output_of("port", container, "8000")
        with httpx.Client(base_url=f"http://{address}", timeout=30, trust_env=False) as client:
            wait_until_ready(container, client)
            yield container, client
    finally:
        output_of("rm", "--force", container)


def wait_until_ready(container: str, client: httpx.Client) -> None:
    limit = time.monotonic() + 60
    while True:
        try:
            if client.get("/readyz").is_success:
                return
        except httpx.TransportError:
            pass
        assert time.monotonic() < limit, docker("logs", container).stderr
        time.sleep(0.2)


@pytest.mark.parametrize("digest", ["a" * 64, ""])
def test_a_build_with_another_digest_fails(package: tuple[Path, str], digest: str) -> None:
    result = build(package[0], digest, "fraud-platform/serving-test:never")
    assert result.returncode != 0
    assert "PackageError: The " in result.stderr


def test_a_build_with_a_changed_model_fails(package: tuple[Path, str], tmp_path: Path) -> None:
    changed = tmp_path / "changed"
    shutil.copytree(package[0], changed)
    with (changed / "model" / "model.skops").open("ab") as model:
        model.write(b"x")
    result = build(changed, package[1], "fraud-platform/serving-test:never")
    assert result.returncode != 0
    assert "The model files do not match the digest" in result.stderr


def test_the_image_has_only_what_serving_needs(image: str) -> None:
    found = json.loads(output_of("run", "--rm", *LOCKED, image, "python", "-c", CONTENT))
    assert found == {
        "user": 65534,
        "group": 65534,
        "app": [".venv", "fraud_platform", "pyproject.toml", "uv.lock"],
        "modules": ["__pycache__", "features", "registry", "serving"],
        "registry": ["__init__.py", "package.py", "policy.py", "reference.py"],
        "installed": [],
    }


def test_the_image_predicts_with_the_history_of_the_card(
    service: tuple[str, httpx.Client], package: tuple[Path, str]
) -> None:
    container, client = service
    # Far above the cards of the dataset, as in the other tests of the store.
    card = random.SystemRandom().randrange(10**12, 2**53)
    known = CardTransaction("before", card, datetime(2020, 6, 30, 8), 20.5)
    with OnlineStore(FEAST, 15.0) as store:
        empty = store.read(card)
        history: CardHistory = store.save(empty, empty.history.add(known)).history
    body = {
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
    expected = Predictor(read_package(*package)).predict(
        parse_request(json.dumps(body).encode()), history
    )
    assert client.post("/v1/predictions", json=body).status_code == 401
    response = client.post("/v1/predictions", json=body, headers={"X-API-Key": KEY})
    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["score"] == pytest.approx(expected.score, rel=0, abs=1e-6)
    assert answer["decision"] == expected.decision.value
    assert answer["model"]["digest"] == package[1]

    # It is the first process of the container, so it has to handle the signal itself.
    output_of("stop", "--timeout", "30", container)
    assert output_of("inspect", "--format", "{{.State.ExitCode}}", container) == "0"
