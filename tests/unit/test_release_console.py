"""What `tools/release_console.py` decides without a cluster. The rest is in `tests/cluster`."""

import base64
import json
import sys
from collections.abc import Sequence

import httpx
import pytest

import cluster
import release_console

OLD = f"localhost:5001/fraud-console@sha256:{'a' * 64}"
NEW = f"sha256:{'b' * 64}"
KEY = "console-" + "k" * 32
OLD_KEY = "console-" + "o" * 32


class FakeCluster:
    """Helm and kubectl. A command whose first word is in `broken` fails."""

    def __init__(self, *statuses: str, broken: tuple[str, ...] = (), after: str = OLD) -> None:
        self.statuses = statuses
        self.broken = broken
        self.images = iter([OLD, after])
        self.changes: list[tuple[str, ...]] = []
        self.key = OLD_KEY

    def helm(self, *given: str) -> str:
        if given[0] == "history":
            if not self.statuses:
                raise cluster.ClusterError("helm failed: Error: release: not found")
            return json.dumps(
                [{"revision": at, "status": one} for at, one in enumerate(self.statuses, 1)]
            )
        self.changes.append((given[0], given[2]) if given[0] == "rollback" else given[:1])
        if given[0] in self.broken:
            raise cluster.ClusterError(f"{given[0]} failed")
        return ""

    def kubectl(self, *given: str) -> str:
        if given[0] in self.broken:
            raise cluster.ClusterError(f"no answer to {given[0]}")
        if "secret" in given:
            return base64.b64encode(self.key.encode()).decode()
        return next(self.images) if "deployment" in given else f"the reason, with {self.key}"

    def save_secret(self, name: str, values: dict[str, str], _: str) -> str:
        assert name == "fraud-console-key"
        self.key = values["key"]
        return "1"


class Page:
    """What each request to the page gets. The last one goes on for ever."""

    def __init__(self, answers: Sequence[int | httpx.TransportError]) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def __call__(self, address: str, **_: object) -> httpx.Response:
        self.asked.append(address)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, httpx.TransportError):
            raise answer
        return httpx.Response(answer)


def use(monkeypatch: pytest.MonkeyPatch, fake: FakeCluster) -> None:
    monkeypatch.setattr(cluster, "helm", fake.helm)
    monkeypatch.setattr(cluster, "kubectl", fake.kubectl)
    monkeypatch.setattr(cluster, "save_secret", fake.save_secret)
    monkeypatch.setattr(cluster, "run", lambda *_: "127.0.0.1:8090")
    monkeypatch.setattr(httpx, "get", Page([200]))


def error_of(monkeypatch: pytest.MonkeyPatch, fake: FakeCluster) -> str:
    use(monkeypatch, fake)
    with pytest.raises(cluster.ClusterError) as caught:
        release_console.replace_console(NEW, KEY)
    return str(caught.value)


@pytest.mark.parametrize(
    ("statuses", "changes"),
    [
        ((), []),
        (("deployed",), []),
        (("superseded", "deployed"), []),
        (("superseded", "deployed", "pending-upgrade"), [("rollback", "2")]),
        (("deployed", "failed"), [("rollback", "1")]),
        (("pending-install",), [("uninstall",)]),
    ],
)
def test_what_a_killed_console_release_left_is_ended_first(
    monkeypatch: pytest.MonkeyPatch, statuses: tuple[str, ...], changes: list[tuple[str, ...]]
) -> None:
    fake = FakeCluster(*statuses)
    use(monkeypatch, fake)
    release_console.replace_console(NEW, KEY)
    assert fake.changes == [*changes, ("upgrade",)]
    assert fake.key == KEY


def test_a_cluster_that_is_down_is_not_a_first_console(monkeypatch: pytest.MonkeyPatch) -> None:
    def helm(*_: str) -> str:
        raise cluster.ClusterError("helm failed: Error: Kubernetes cluster unreachable")

    monkeypatch.setattr(cluster, "helm", helm)
    with pytest.raises(cluster.ClusterError, match="unreachable"):
        release_console.replace_console(NEW, KEY)


# Also when nobody can say why the new pods failed.
@pytest.mark.parametrize("broken", [("upgrade",), ("upgrade", "logs", "get")])
def test_a_console_that_never_gets_ready_goes_back(
    monkeypatch: pytest.MonkeyPatch, broken: tuple[str, ...]
) -> None:
    fake = FakeCluster("superseded", "deployed", broken=broken)
    error = error_of(monkeypatch, fake)
    assert fake.changes == [("upgrade",), ("rollback", "2")]
    assert ("no answer to logs" if "logs" in broken else "the reason") in error
    assert error.endswith(f"Went back to {OLD}")
    # The old pod reads it again when it restarts.
    assert fake.key == OLD_KEY
    assert KEY not in error


def test_the_console_is_only_running_when_its_page_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The node hears about a new pod after it is ready, and refuses connections until then."""
    use(monkeypatch, FakeCluster())
    page = Page([httpx.ReadError("reset"), httpx.ConnectError("refused"), 502, 200])
    monkeypatch.setattr(httpx, "get", page)
    release_console.replace_console(NEW, KEY)
    assert page.asked == ["http://127.0.0.1:8090/"] * 4


@pytest.mark.parametrize(
    ("answer", "problem"), [(httpx.ReadError("reset"), "ReadError"), (404, "status 404")]
)
def test_a_page_that_never_answers_goes_back(
    monkeypatch: pytest.MonkeyPatch, answer: int | httpx.TransportError, problem: str
) -> None:
    fake = FakeCluster("deployed")
    use(monkeypatch, fake)
    monkeypatch.setattr(httpx, "get", Page([answer]))
    with pytest.raises(cluster.ClusterError, match=problem) as caught:
        release_console.replace_console(NEW, KEY, seconds=0)
    assert fake.changes == [("upgrade",), ("rollback", "1")]
    assert str(caught.value).endswith(f"Went back to {OLD}")


def test_a_first_console_that_fails_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeCluster(broken=("upgrade",))
    error = error_of(monkeypatch, fake)
    assert fake.changes == [("upgrade",), ("uninstall",)]
    assert "nothing to go back to" in error


@pytest.mark.parametrize(
    "fake",
    [
        FakeCluster("deployed", broken=("upgrade", "rollback")),
        FakeCluster("deployed", broken=("upgrade",), after="another"),
        FakeCluster(broken=("upgrade", "uninstall")),
    ],
)
def test_a_way_back_that_failed_is_never_called_one(
    monkeypatch: pytest.MonkeyPatch, fake: FakeCluster
) -> None:
    error = error_of(monkeypatch, fake)
    assert "The way back failed too" in error
    assert "Went back" not in error
    assert "nothing to go back to" not in error


def test_a_log_that_is_not_text_is_still_read() -> None:
    script = "import sys; sys.stdout.buffer.write(b'before \\xff after')"
    assert cluster.run(sys.executable, "-c", script) == "before \N{REPLACEMENT CHARACTER} after"


@pytest.mark.parametrize("key", [None, ""])
def test_the_console_is_not_built_without_its_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], key: str | None
) -> None:
    monkeypatch.setattr("sys.argv", ["release_console.py"])
    monkeypatch.setattr(cluster, "require_tools", lambda: None)
    monkeypatch.setattr(cluster, "push", lambda *_, **__: pytest.fail("It was built"))
    monkeypatch.delenv(release_console.VARIABLE, raising=False)
    if key is not None:
        monkeypatch.setenv(release_console.VARIABLE, key)
    assert release_console.main() == 1
    assert "Set FRAUD_CONSOLE_API_KEY first" in capsys.readouterr().err


def test_a_cluster_without_the_port_has_to_be_created_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run(*given: str) -> str:
        assert given == ("docker", "port", cluster.NODE, "30090/tcp")
        raise cluster.ClusterError("docker failed: no public port '30090/tcp'")

    monkeypatch.setattr(cluster, "run", run)
    with pytest.raises(cluster.ClusterError, match="has to be created again"):
        release_console.open_address(release_console.NODE_PORT)


def test_the_console_has_a_repository_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[tuple[str, ...]] = []
    asked: list[str] = []

    def head(address: str, **_: object) -> httpx.Response:
        asked.append(address)
        return httpx.Response(
            200, headers={"Docker-Content-Digest": NEW}, request=httpx.Request("HEAD", address)
        )

    monkeypatch.setattr(cluster, "run", lambda *given, **_: commands.append(given))
    monkeypatch.setattr(httpx, "head", head)
    assert cluster.push("frontend", repository="fraud-console") == NEW
    assert "localhost:5001/fraud-console:" in commands[1][-1]
    assert "/v2/fraud-console/manifests/" in asked[0]
