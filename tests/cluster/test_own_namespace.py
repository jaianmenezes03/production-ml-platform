"""The namespace of an exercise, in the real cluster."""

import json

import pytest

import cluster
import exercise

pytestmark = pytest.mark.cluster


def namespaces() -> set[str]:
    items = json.loads(cluster.kubectl("get", "namespaces", "--output", "json"))["items"]
    return {item["metadata"]["name"] for item in items}


def break_halfway(before: set[str], names: list[str]) -> None:
    with exercise.own_namespace() as name:
        names.append(name)
        assert namespaces() - before == {name}
        raise RuntimeError("halfway")


def test_the_namespace_of_an_exercise_that_breaks_is_deleted() -> None:
    before = namespaces()
    names: list[str] = []
    with pytest.raises(RuntimeError, match="halfway"):
        break_halfway(before, names)
    assert names[0] not in namespaces()
