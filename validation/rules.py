"""Compares the rules in the library with what the providers publish today.

    python validation/rules.py             read the published rules; exit code 1 when one differs from the library
    python validation/rules.py --schemas   give every adapted real schema to the SDKs that are installed

The first part needs nothing but the library. It reads official sources only: documentation, the code of an SDK, the
definition of an API. A rule that cannot be found any more counts as a difference, because then somebody has to look. The
second part needs the packages of requirements.txt, best in their newest versions: it shows whether an SDK would change or
refuse what the library sends.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brillq_schema import adapt
from brillq_schema.adapt import (
    ANTHROPIC_EARLIER_LIMITS,
    ANTHROPIC_FORMATS,
    GEMINI_KEYS,
    OPENAI_KEYS,
    OPENAI_LIMITS,
    OPENAI_LONG_ENUM,
)

HERE = Path(__file__).resolve().parent


@dataclass
class Rule:
    """One rule: its name, what the provider publishes (None when it is not found) and what the library goes by."""

    name: str
    published: Any
    ours: Any

    @property
    def same(self) -> bool:
        return self.published is not None and self.published == self.ours


# ------------------------------------------------------------------ reading what is published


def number(pattern: str, text: str) -> int | None:
    found = re.search(pattern, text)
    return int(re.sub(r"[,_]", "", found[1])) if found else None


def section(text: str, heading: str) -> str:
    """The part of a Markdown page under a heading, up to the next heading of any level."""
    found = re.search(rf"(?ms)^#+ {re.escape(heading)}\s*$(.*?)(?=^#+ |\Z)", text)
    return found[1] if found else ""


def points(text: str) -> list[str]:
    """The points of a list in Markdown, without the addresses of links and with plain apostrophes."""
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("\u2019", "'")
    return re.findall(r"(?m)^\* (.+?)\s*$", plain)


def openai_validator(text: str) -> Iterator[Rule]:
    """The limits and keywords in the validator that OpenAI's Java SDK runs over a schema before it is sent."""
    for name, constant, ours in (
            ("properties in the root and in each definition", "MAX_OBJECT_PROPERTIES", OPENAI_LIMITS["properties"]),
            ("levels of nesting", "MAX_NESTING_DEPTH", OPENAI_LIMITS["depth"]),
            ("values in all enums", "MAX_ENUM_VALUES", OPENAI_LIMITS["enum_values"]),
            ("characters in names and values", "MAX_TOTAL_STRING_LENGTH", OPENAI_LIMITS["characters"]),
            ("values from which one enum is limited", "UNRESTRICTED_ENUM_VALUES_LIMIT", OPENAI_LONG_ENUM["values"]),
            ("characters in such an enum", "MAX_ENUM_TOTAL_STRING_LENGTH", OPENAI_LONG_ENUM["characters"])):
        yield Rule(name, number(rf"const val {constant} = ([\d_]+)", text), ours)
    spelled = dict(re.findall(r'const val (\w+) = "\\?(\$?\w+)"', text))
    named = [name for one in re.findall(r"(?s)ALLOWED_KEYWORDS_\w+ =\s*setOf\((.*?)\)", text) for name in re.findall(r"\w+", one)]
    # The validator does not know minLength and maxLength. The API takes them, and the referee pydantic-ai counts on that.
    yield Rule("keywords", sorted({spelled.get(name, name) for name in named}) or None,
               sorted((OPENAI_KEYS - {"minLength", "maxLength"}) | {"$schema", "$id"}))


# What Anthropic lists, and what the library makes of it.
ANTHROPIC_SUPPORTED = {
    "All basic types: object, array, string, integer, number, boolean, null": "kept",
    "`enum` and `const` (strings, numbers, booleans, or nulls only), which the output matches exactly": "kept",
    "`anyOf` and `allOf`, except the uses listed under Unsupported features": "anyOf kept, allOf merged",
    "`$ref`, `$defs`, and `definitions`": "kept, definitions as $defs",
    "`default` property for all supported types": "described, as the SDK does",
    "`required` and `additionalProperties` (must be set to `false` for objects)": "kept, every object closed",
    "`pattern`, with the features listed under Regex patterns": "described, as the SDK does, because complex patterns are refused",
    "Array `minItems` (only values 0 and 1 supported)": "kept for 0 and 1, else described",
}
ANTHROPIC_UNSUPPORTED = {
    "Recursive schemas that use `$defs` or `definitions`": "a problem",
    "`oneOf` (use `anyOf` instead)": "anyOf",
    "`not`": "described",
    "`anyOf` in the same schema object as keywords such as `type` or `properties` (annotations such as `title` and `description` "
    "are fine)": "moved into every option",
    "`allOf` with schemas that conflict (for example, different `type` values)": "merged, or a problem",
    "`allOf` with two or more schemas when one of them directly contains `$ref`, `anyOf`, or `allOf`": "merged",
    "Complex types within enums": "described",
    "External `$ref` (for example, `'$ref': 'http://...'`)": "refused with an error",
    "Numerical constraints (such as `minimum`, `maximum`, `multipleOf`)": "described",
    "Array constraints beyond `minItems` of 0 or 1": "described",
    "`additionalProperties` set to anything other than `false` (see Objects with arbitrary keys)": "closed, a map becomes a list",
}


def anthropic_rules(text: str) -> Iterator[Rule]:
    """The features that Anthropic's documentation names as supported and as refused, word for word."""
    supported, formats = [], None
    for point in points(section(text, "Supported features")):
        if point.startswith("String formats:"):
            formats = set(re.findall(r"`([^`]+)`", point))
        else:
            supported.append(point)
    yield Rule("string formats", formats, ANTHROPIC_FORMATS)
    for name, found, known in (("supported", supported, ANTHROPIC_SUPPORTED),
                               ("refused", points(section(text, "Unsupported features")), ANTHROPIC_UNSUPPORTED)):
        yield from (Rule(f"{name}: {point}", point if point in found else None, point) for point in known)
        yield from (Rule(f"{name}: {point}", point, None) for point in found if point not in known)


def anthropic_earlier(text: str) -> Iterator[Rule]:
    """The limits of the models up to version 5.5."""
    table = section(text, "Complexity limits")
    yield Rule("optional properties, models up to 5.5", number(r"\| Optional parameters \| ([\d,]+) \|", table), ANTHROPIC_EARLIER_LIMITS["optional"])
    yield Rule("properties with several types, models up to 5.5", number(r"\| Parameters with union types \| ([\d,]+) \|", table),
               ANTHROPIC_EARLIER_LIMITS["unions"])


def gemini_definition(text: str) -> Iterator[Rule]:
    """The fields of ``Schema`` in the machine-readable definition of the Gemini API."""
    fields = json.loads(text)["schemas"]["Schema"]["properties"]
    yield Rule("fields of Schema", sorted(fields), sorted(GEMINI_KEYS - {"const"}))  # the library writes const as an enum
    yield Rule("types", sorted(fields["type"]["enum"]),
               ["ARRAY", "BOOLEAN", "INTEGER", "NULL", "NUMBER", "OBJECT", "STRING", "TYPE_UNSPECIFIED"])
    yield Rule("type of the values in enum", fields["enum"]["items"]["type"], "string")


DOCUMENTATION = "https://platform.claude.com/docs/en/build-with-claude/structured-outputs"
SOURCES: list[tuple[str, str, str, Callable[[str], Iterator[Rule]]]] = [
    ("OpenAI", "validator of the Java SDK",
     "https://raw.githubusercontent.com/openai/openai-java/main/openai-java-core/src/main/kotlin/com/openai/core/JsonSchemaValidator.kt",
     openai_validator),
    ("Anthropic", "documentation, rules of a schema", f"{DOCUMENTATION}/schema-rules.md", anthropic_rules),
    ("Anthropic", "documentation, earlier models", f"{DOCUMENTATION}/earlier-models.md", anthropic_earlier),
    ("Gemini", "definition of the API", "https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta", gemini_definition),
]


def fetch(url: str, tries: int = 3) -> str:
    for left in reversed(range(tries)):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rules check)"}), timeout=30) as answer:
                return str(answer.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError):
            if not left:
                raise
            time.sleep(5)
    raise AssertionError("unreachable")


def compare(read: Callable[[str], str] = fetch) -> tuple[list[str], bool]:
    """A line for every source and every difference, and whether everything is the same."""
    lines, reached, right = [], set(), True
    for provider, what, url, rules_of in SOURCES:
        try:
            rules = list(rules_of(read(url)))
        except Exception as error:  # an unreachable or rebuilt page must not hide what the other sources say
            lines.append(f"{provider:10} {what}: NOT READ, {type(error).__name__}: {error} ({url})")
            continue
        reached.add(provider)
        wrong = [rule for rule in rules if not rule.same]
        lines.append(f"{provider:10} {what}: {len(rules) - len(wrong)} of {len(rules)} rules are the same ({url})")
        for rule in wrong:
            right = False
            lines += [f"  DIFFERENT {rule.name}", f"    published: {'not found on the page' if rule.published is None else _short(rule.published)}",
                      f"    library:   {'not known' if rule.ours is None else _short(rule.ours)}"]
            if isinstance(rule.published, (list, set)) and isinstance(rule.ours, (list, set)):
                lines.append(f"    only published: {sorted(set(rule.published) - set(rule.ours))}, only here: {sorted(set(rule.ours) - set(rule.published))}")
    missing = {provider for provider, *_ in SOURCES} - reached
    lines += [f"  NOTHING READ of {provider}" for provider in sorted(missing)]
    return lines, right and not missing


def _short(value: Any) -> str:
    return str(sorted(value) if isinstance(value, set) else value)[:300]


# ------------------------------------------------------------------ the SDKs that are installed


def official_form(schema: dict[str, Any]) -> str:
    """The first place where a schema has not the form that OpenAI's own validator asks for, or an empty text.

    One of ``type``, ``anyOf`` and ``$ref`` in every schema; in ``type`` one name, alone or with null.
    """
    waiting: list[tuple[str, Any]] = [("#", schema), *((f"#/$defs/{name}", part) for name, part in schema.get("$defs", {}).items())]
    while waiting:
        path, node = waiting.pop()
        kinds = node.get("type", "")
        if len({"type", "anyOf", "$ref"} & set(node)) != 1 or (isinstance(kinds, list) and not (len(kinds) == 2 and "null" in kinds)):
            return f"{path} has {sorted(set(node) & {'type', 'anyOf', '$ref', 'enum', 'const'})} with type {kinds or 'missing'}"
        waiting += [(f"{path}/properties/{name}", part) for name, part in node.get("properties", {}).items()]
        waiting += [(f"{path}/anyOf/{index}", part) for index, part in enumerate(node.get("anyOf", []))]
        waiting += [(f"{path}/items", node["items"])] if "items" in node else []
    return ""


def study(path: Path) -> list[tuple[str, str]]:
    """For each provider and referee: "" when it takes the adapted schema as it is, else what it says."""
    from referees import verdicts

    schema = json.loads(path.read_text(encoding="utf-8"))["schema"]
    out = []
    for provider, absent in (("openai", "null"), ("openai", "object"), ("anthropic", "null"), ("gemini", "null")):
        try:
            adapted = adapt(schema, provider, absent=absent)
        except ValueError:
            continue
        if adapted.ok:
            said = verdicts(provider, adapted.schema)
            if provider == "openai":
                said["form of openai-java"] = official_form(adapted.schema)
            form = f"{provider} with absent={absent}" if absent != "null" else provider
            out += [(f"{form}, {name}", f"{path.name}: {verdict}" if verdict else "") for name, verdict in said.items()]
    return out


def judge(cache: Path, jobs: int) -> bool:
    """Give every adapted schema of the collection to every referee, and say what they change or refuse."""
    from importlib.metadata import version

    from run import SOURCES, TOOLS
    from sources import fetch as download

    print("installed: " + ", ".join(f"{name} {version(name)}" for name in TOOLS))
    paths = sorted((download("MaskBench", SOURCES["MaskBench"], cache) / "maskbench" / "data").glob("*.json"))
    taken, refused = Counter[str](), {}
    with ProcessPoolExecutor(jobs) as pool:
        for one in pool.map(study, paths, chunksize=40):
            for referee, verdict in one:
                taken[referee] += not verdict
                if verdict:
                    refused.setdefault(referee, []).append(verdict)
    for referee, count in taken.items():
        bad = refused.get(referee, [])
        print(f"{referee}: {count:,} of {count + len(bad):,} adapted schemas are taken as they are")
        print("".join(f"  DIFFERENT {verdict[:300]}\n" for verdict in bad[:5]), end="")
    return not refused


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--schemas", action="store_true", help="give every adapted real schema to the installed SDKs")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="folder for the downloads")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(), help="number of processes")
    options = parser.parse_args()
    if options.schemas:
        right = judge(options.cache, options.jobs)
    else:
        lines, right = compare()
        print("\n".join(lines))
    print("\nthe library goes by the rules of today" if right else "\nthe rules differ: look at the sources and at src/brillq_schema/adapt.py")
    return 0 if right else 1


if __name__ == "__main__":
    sys.exit(main())
