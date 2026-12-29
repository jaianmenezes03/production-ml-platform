"""Rules of the cluster that do not need one. The rest is in `tests/cluster`."""

import re
from pathlib import Path

import pytest
import yaml

import check_job
import cluster

PINNED = re.compile(r"\S+:\S+@sha256:[0-9a-f]{64}")
(NODE,) = yaml.safe_load((cluster.DEPLOY / "kind.yaml").read_text(encoding="utf-8"))["nodes"]


def test_every_port_is_open_only_to_this_machine() -> None:
    addresses = [mapping["listenAddress"] for mapping in NODE["extraPortMappings"]]
    assert addresses == ["127.0.0.1"] * 5


def test_every_version_is_pinned() -> None:
    versions = cluster.read_versions()
    metrics = versions["metrics_server"]
    for image in (NODE["image"], versions["registry"], f"metrics-server:{metrics['tag']}"):
        assert PINNED.fullmatch(image)
    assert re.fullmatch(r"[0-9a-f]{64}", metrics["sha256"])
    for part in versions["argo"].values():
        assert re.fullmatch(r"[0-9a-f]{64}", part["sha256"])
        assert part["images"]
        assert all(PINNED.fullmatch(image) for image in part["images"])
    for tool in ("kind", "helm"):
        assert re.fullmatch(r"\d+\.\d+\.\d+", versions[tool])


@pytest.mark.parametrize(
    "output", ["v4.3.3+gcd79a89", "kind v4.3.3 go1.26.1 linux/amd64", "v4.3.3"]
)
def test_the_expected_version_is_accepted(output: str) -> None:
    cluster.require_version("helm", "4.3.3", output)


@pytest.mark.parametrize("output", ["v4.3.30", "v4.3.3-rc.1+gcd79a89", "v3.22.1", "", "4.3.3"])
def test_another_version_is_refused(output: str) -> None:
    with pytest.raises(cluster.ClusterError, match=r"helm 4\.3\.3 is needed"):
        cluster.require_version("helm", "4.3.3", output)


def test_a_tool_that_is_missing_says_so() -> None:
    with pytest.raises(cluster.ClusterError, match="no-such-tool is not installed"):
        cluster.run("no-such-tool")


def test_the_service_is_not_deployed_without_keys(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["cluster.py", "deploy", "package", "a" * 64])
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.delenv("FRAUD_API_KEYS", raising=False)
    assert cluster.main() == 1
    assert "Set FRAUD_API_KEYS first" in capsys.readouterr().err


def test_the_release_check_needs_a_new_pod(tmp_path: Path) -> None:
    """Without one there would be nothing wrong, and the release would pass."""
    with pytest.raises(cluster.ClusterError, match="no new pod to check"):
        check_job.run_check(f"sha256:{'a' * 64}", tmp_path, "key", [])
