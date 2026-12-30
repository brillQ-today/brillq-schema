"""Part 1: the validator against the official JSON-Schema-Test-Suite, next to the ``jsonschema`` package."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema
import referencing
import referencing.jsonschema

from brillq_schema import validate

TOOLS = ("brillq-schema", "jsonschema")
# The release that the suite calls 2020 is the default of the library; the others are named by ``$schema``.
RELEASES = {
    2020: ("draft 2020-12", None, jsonschema.Draft202012Validator, referencing.jsonschema.DRAFT202012),
    2019: ("draft 2019-09", "https://json-schema.org/draft/2019-09/schema", jsonschema.Draft201909Validator,
           referencing.jsonschema.DRAFT201909),
    7: ("draft 7", "http://json-schema.org/draft-07/schema#", jsonschema.Draft7Validator, referencing.jsonschema.DRAFT7),
    6: ("draft 6", "http://json-schema.org/draft-06/schema#", jsonschema.Draft6Validator, referencing.jsonschema.DRAFT6),
    4: ("draft 4", "http://json-schema.org/draft-04/schema#", jsonschema.Draft4Validator, referencing.jsonschema.DRAFT4),
}


def compatible(rule: str | None, version: int) -> bool:
    """Whether a case applies to a release of JSON Schema; the algorithm is the one in the README of the suite."""
    valid = True
    for part in rule.split(",") if rule else []:
        found = re.fullmatch(r"(<=|=)?(\d+)", part)
        if found is None:
            raise ValueError(f"unknown compatibility {rule!r}")
        operator, number = found[1], int(found[2])
        valid = version >= number if not operator else version <= number if operator == "<=" else version == number
        if version <= number:
            break
    return valid


def cases(suite: Path, version: int) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Group, file name and test case for every case of one release; formats and optional tests only for the newest."""
    root = suite / "validation" / "tests"
    name, uri, *_ = RELEASES[version]
    paths = [*root.glob("*.json"), *((root / "optional").glob("*.json") if uri is None else [])]
    for path in sorted(paths):
        for case in json.loads(path.read_text(encoding="utf-8"))["tests"]:
            tags = case.get("tags", [])
            # The library checks formats, so of the two readings of the standard only the one that does applies.
            if not compatible(case.get("compatibility"), version) or "format-annotation" in tags:
                continue
            if uri is not None:
                if isinstance(case["schema"], dict):
                    case["schema"] = {"$schema": uri, **case["schema"]}
                yield name, path.name, case
            elif path.parent.name == "optional":
                yield "formats" if "format-assertion" in tags else "optional", "optional/" + path.name, case
            else:
                yield "formats" if "format-assertion" in tags else "required", path.name, case


def ours(schema: Any, data: Any, expected: bool) -> str:
    """The outcome of one test: with a ValueError the library says that it cannot check the schema."""
    try:
        valid = not validate(data, schema)
    except ValueError:
        return "no verdict"
    except Exception:
        return "crash"
    return "right" if valid == expected else "wrong"


def reference(version: int, case: dict[str, Any], data: Any, expected: bool) -> str:
    """The same for ``jsonschema``, which also gets the other documents that the case refers to."""
    _, _, validator, specification = RELEASES[version]
    registry = referencing.Registry().with_resources(
        (uri, specification.create_resource(schema)) for uri, schema in case.get("externalSchemas", {}).items())
    try:
        valid = validator(case["schema"], registry=registry, format_checker=validator.FORMAT_CHECKER).is_valid(data)
    except Exception:
        return "no verdict"
    return "right" if valid == expected else "wrong"


def measure(suite: Path) -> dict[str, Any]:
    """Counts for each group and file, and every test that the library did not get right."""
    groups: dict[str, Any] = {}
    files: dict[str, Any] = {}
    left = []
    for version in RELEASES:
        for group, file, case in cases(suite, version):
            for test in case["tests"]:
                got = (ours(case["schema"], test["data"], test["valid"]), reference(version, case, test["data"], test["valid"]))
                rows = [groups.setdefault(group, {"tests": 0})]
                if version == 2020:
                    rows.append(files.setdefault(f"{group}: {file}", {"tests": 0}))
                for row in rows:
                    row["tests"] += 1
                    for tool, outcome in zip(TOOLS, got):
                        counts = row.setdefault(tool, Counter())
                        counts[outcome] += 1
                if version == 2020 and got[0] != "right":
                    left.append({"file": file, "case": case["description"], "test": test["description"], "outcome": got[0],
                                 "expected": "valid" if test["valid"] else "invalid", "jsonschema": got[1]})
    return {"groups": groups, "files": files, "not right": left}
