"""Write the JSON Schema of each new version: `python -m fraud_platform.events.versions`.

A new version can add an optional field. Any other change needs a new topic, so a file that is
already there is never written again.
"""

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fraud_platform.events.content import Message
from fraud_platform.events.labels import LabelEvent
from fraud_platform.events.predictions import PredictionEvent
from fraud_platform.events.transactions import TransactionMessage

SCHEMAS = Path(__file__).with_name("schemas")
# The latest version of each contract.
CONTRACTS: Mapping[str, tuple[type[Message], int]] = {
    "transactions": (TransactionMessage, 2),
    "predictions": (PredictionEvent, 1),
    "labels": (LabelEvent, 1),
}


class VersionError(RuntimeError):
    """The change is not allowed in this version, or in this topic."""


def describe(kind: type[Message]) -> dict[str, Any]:
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **kind.model_json_schema()}


def file_of(folder: Path, name: str, version: int) -> Path:
    return folder / name / f"v{version}.json"


def changes_between(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """Everything in the new schema that is more than another optional field."""
    before, after = old["properties"], new["properties"]
    found = [f"{name} was removed" for name in before if name not in after]
    if "version" in before and not _numbers(before) <= _numbers(after):
        found.append("an earlier version is not accepted")
    # Each version adds its own number, so it is the only field that can change.
    found += [
        f"{name} changed"
        for name in before
        if name in after and name != "version" and before[name] != after[name]
    ]
    was, now = set(old.get("required", ())), set(new.get("required", ()))
    found += [f"{name} became required" for name in sorted(now - was)]
    found += [f"{name} became optional" for name in sorted(was - now) if name in after]
    # A rule that starts at a new field says nothing about the earlier events.
    together = {
        name: others for name, others in new.get("dependentRequired", {}).items() if name in before
    }
    if together != old.get("dependentRequired", {}):
        found.append("the fields that come together changed")
    if _other_rules(old) != _other_rules(new):
        found.append("a rule of the whole event changed")
    for name, part in old.get("$defs", {}).items():
        # When one is gone, the field that used it changed too.
        if name in new.get("$defs", {}):
            found += [f"{name}: {change}" for change in changes_between(part, new["$defs"][name])]
    return found


def _numbers(properties: Mapping[str, Any]) -> set[int]:
    """The versions that a schema accepts. Another kind of field accepts none."""
    field = properties.get("version", {})
    if field.get("type") != "integer":
        return set()
    return set(field.get("enum", [field["const"]] if "const" in field else []))


def _other_rules(schema: Mapping[str, Any]) -> dict[str, Any]:
    apart = {"properties", "required", "dependentRequired", "$defs", "title", "description"}
    return {name: rule for name, rule in schema.items() if name not in apart}


def write_schemas(
    folder: Path = SCHEMAS, contracts: Mapping[str, tuple[type[Message], int]] = CONTRACTS
) -> list[Path]:
    """The files that were missing. Nothing is written if one contract is refused."""
    texts = {}
    for name, (kind, version) in contracts.items():
        schema, target = describe(kind), file_of(folder, name, version)
        if target.exists():
            if json.loads(target.read_text(encoding="utf-8")) != schema:
                raise VersionError(f"{name} changed, and version {version} is already published")
            continue
        if version > 1:
            previous = file_of(folder, name, version - 1)
            if not previous.exists():
                raise VersionError(f"{name} has no version {version - 1}")
            earlier = json.loads(previous.read_text(encoding="utf-8"))
            if changes := changes_between(earlier, schema):
                raise VersionError(f"{name} needs a new topic: {', '.join(changes)}")
        texts[target] = json.dumps(schema, indent=2) + "\n"
    for target, text in texts.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    return list(texts)


def main() -> int:
    try:
        for target in write_schemas():
            sys.stdout.write(f"{target}\n")
    except VersionError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
