"""Rules of the local stack that a running container does not show."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]
SERVICES = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
PINNED = re.compile(r"\S+:\S+@sha256:[0-9a-f]{64}")


def test_every_port_is_open_only_to_this_machine() -> None:
    ports = {name: service["ports"] for name, service in SERVICES.items()}
    assert ports == {
        "redis": ["127.0.0.1:6379:6379"],
        "redpanda": ["127.0.0.1:9092:9092"],
        "feast": ["127.0.0.1:6566:6566"],
    }
    assert not any("network_mode" in service for service in SERVICES.values())


def test_every_image_is_pinned_by_digest() -> None:
    files = [ROOT / "feature_store", ROOT / "src" / "fraud_platform" / "serving", ROOT / "frontend"]
    dockerfiles = [(folder / "Dockerfile").read_text(encoding="utf-8") for folder in files]
    images = re.findall(r"^FROM (\S+)", "\n".join(dockerfiles), re.MULTILINE)
    # The empty image of Docker, which has no version.
    images.remove("scratch")
    images += [service["image"] for service in SERVICES.values() if "build" not in service]
    assert len(images) == 8
    assert [image for image in images if not PINNED.fullmatch(image)] == []


def test_the_image_of_the_console_is_built_with_the_node_that_ci_tests() -> None:
    folder = ROOT / "frontend"
    version = (folder / ".node-version").read_text(encoding="utf-8").strip()
    assert f"FROM node:{version}-" in (folder / "Dockerfile").read_text(encoding="utf-8")
