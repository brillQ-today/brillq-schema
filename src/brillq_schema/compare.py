"""What becomes of a schema at each provider, in numbers: who takes it, what holds each rule, what is lost, how near the limits are."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from .adapt import FORBID_NOTHING, KEYWORD_TYPES, Adapted
from .trial import Trial, trial

_JOINTS = {"$ref", "allOf"}  # they lead to constraints, so they count only when they are described or have no form
_RULES = (_JOINTS | {"enum", "const", "not", "if", "then", "else", "anyOf", "oneOf"}.union(*KEYWORD_TYPES.values())) - {
    "properties", "items", "contentEncoding", "contentMediaType"}  # the shape itself, and words that no validator checks


def rules(schema: Mapping[str, Any]) -> Iterator[tuple[str, str, Any]]:
    """Every constraint of a schema: where it stands, its keyword and its value. The definitions that are used come last."""
    definitions = dict(schema.get("$defs") or {})
    waiting = [("", schema)]
    while waiting:
        path, part = waiting.pop(0)
        for rule in _walk(part, path):
            yield rule
            name = str(rule[2]).removeprefix("#/$defs/").replace("~1", "/").replace("~0", "~")
            if rule[1] == "$ref" and name in definitions:
                waiting.append((f"/$defs/{name}", definitions.pop(name)))


def _walk(schema: Any, path: str) -> Iterator[tuple[str, str, Any]]:
    """The constraints of one part, at the places that the notes of ``adapt`` name: the parts of allOf are merged into it."""
    if not isinstance(schema, Mapping):
        return
    for keyword, value in schema.items():
        if keyword in _RULES and value not in FORBID_NOTHING.get(keyword, ()):
            yield path, keyword, value
    for part in schema.get("allOf") or ():
        yield from _walk(part, path)
    for name, child in (schema.get("properties") or {}).items():
        yield from _walk(child, f"{path}/properties/{name}")
    options = {"": [*(schema.get("anyOf") or ()), *(schema.get("oneOf") or ())]}
    # The providers get the schemas of listed items and of patterns as options of one schema for all.
    for keyword, listed in (("items", schema.get("prefixItems") or ()), ("additionalProperties", (schema.get("patternProperties") or {}).values())):
        options[f"/{keyword}"] = [*listed, *([schema[keyword]] if isinstance(schema.get(keyword), Mapping) else [])]
    for place, children in options.items():
        for index, child in enumerate(children):
            yield from _walk(child, path + place + (f"/anyOf/{index}" if len(children) > 1 or not place else ""))


def _without_options(path: str) -> str:
    return re.sub(r"/anyOf/\d+", "", path)


class _Fate:
    """What became of each constraint at one provider: kept, converted, described, removed without a word, or a problem."""

    def __init__(self, adapted: Adapted, places: set[str]) -> None:
        wrapper = "/properties/value" if adapted.wrapped else ""
        self.shown: set[Any] = set()  # the problems and notes that stand in a row
        self.problems: dict[str, str] = {}
        for problem in adapted.problems:
            place, colon, text = problem.partition(": ")
            place = place.removeprefix("#").removeprefix(wrapper)
            if colon and place[:1] in ("", "/"):
                # An optional value stands in an option of its own in the adapted schema.
                self.problems.setdefault(place if place in places else re.sub(r"(/anyOf/\d+)+$", "", place), text)
        self.written: dict[str, list[str]] = {}  # Gemini gets a definition written out at every reference
        self.actions: dict[tuple[str, str], str] = {}
        self.spread: dict[tuple[str, str], str] = {}  # what stands next to anyOf goes into every option
        order = ("converted", "described", "removed")
        for change in adapted.changes:
            place = change.path.removeprefix(wrapper)
            if change.keyword == "$ref" and change.detail.startswith("inlined #/$defs/"):
                self.written.setdefault(change.detail.removeprefix("inlined #"), []).append(place)
            if change.action in order and not (change.action == "removed" and change.detail):  # the detail says why nothing can break it
                key, found = (place, change.keyword), self.actions
                if place not in places:
                    key, found = (_without_options(place), change.keyword), self.spread
                found[key] = max(found.get(key, "converted"), change.action, key=order.index)

    def of(self, path: str, keyword: str, keywords: set[str]) -> str:
        """The state of one constraint; ``keywords`` are all that stand at the same place."""
        found = re.match(r"/\$defs/[^/]+", path)
        places = [path, *(start + path[len(found[0]):] for start in self.written.get(found[0], ()))] if found else [path]
        for place in places:
            text = self.problems.get(place)
            if text is not None and (text.split(" ")[0] == keyword or text.split(" ")[0] not in keywords):
                self.shown |= {place, (place, keyword)}
                return "problem"
        for place in places:
            for noted, key in ((self.actions, (place, keyword)), (self.spread, (_without_options(place), keyword))):
                if key in noted:
                    self.shown.add(key)
                    return noted[key]
        return "kept"

    def left(self) -> list[tuple[str, str]]:
        """The described constraints that are in no row, because merging two parts of the schema made them."""
        return [key for key, action in {**self.spread, **self.actions}.items()
                if action == "described" and key not in self.shown and key[1] in _RULES]


Row = tuple[str, str, Any, "list[str]"]


def rows_of(adapted: Mapping[str, Adapted]) -> list[Row]:
    """Every constraint with its state at each provider, and every place for which a provider has no form."""
    first = min(adapted.values(), key=lambda one: one.wrapped)
    source = first.source or first.original
    found = list(rules({**source["properties"]["value"], "$defs": source.get("$defs", {})} if first.wrapped else source))
    at: dict[str, set[str]] = {}
    for path, keyword, _ in found:
        at.setdefault(path, set()).add(keyword)
    fates = [_Fate(one, set(at)) for one in adapted.values()]
    rows: list[Row] = []
    for path, keyword, value in found:
        states = [fate.of(path, keyword, at[path]) for fate in fates]
        if keyword not in _JOINTS or {"problem", "described"} & set(states):
            rows.append((path, keyword, value, states))
    for path, keyword in dict.fromkeys(key for fate in fates for key in fate.left()):
        rows.append((path, keyword, ..., [fate.of(path, keyword, set()) for fate in fates]))
    for place in dict.fromkeys(place for fate in fates for place in fate.problems if place not in fate.shown):
        text = next(fate.problems[place] for fate in fates if place in fate.problems).split(" cannot be expressed")[0]
        rows.append((place, "", text, ["problem" if place in fate.problems else "kept" for fate in fates]))
    return rows


# --------------------------------------------------------------------------- the report

STATES = {"kept": "enforced", "converted": "reshaped", "described": "checked after", "removed": "checked after", "problem": "without a form"}
SIZES = {"properties": "properties", "depth": "levels of objects", "enum_values": "enum values", "characters": "characters",
         "optional": "optional properties", "unions": "properties with several types"}


def summary(adapted: Mapping[str, Adapted]) -> dict[str, dict[str, Any]]:
    """What the report says about each provider, in plain values: every rule is named under what holds it."""
    rows = rows_of(adapted)
    out: dict[str, dict[str, Any]] = {}
    for number, (provider, one) in enumerate(adapted.items()):
        found = Trial() if one.problems else trial(one)
        rules: dict[str, list[str]] = {word: [] for word in STATES.values()}
        for path, keyword, value, states in rows:
            rules[STATES[states[number]]].append(f"{path or '#'}: {keyword or value}")
        out[provider] = {
            "takes": "no" if one.problems else "adapted" if one.changes or one.schema != one.original else "as it is",
            "rules": rules, "limits": one.limits, "untried": found.untried,
            "losses": [{"path": loss.path or "#", "what": loss.what, "changed": loss.changed} for loss in found.losses],
            "changes": [str(change) for change in one.changes], "warnings": one.warnings, "problems": one.problems}
    return out


def matrix(found: Mapping[str, Mapping[str, Any]]) -> list[list[str]]:
    """The summary as a table with one column for each provider."""
    every = list(found.values())
    rows = [["takes the schema", *(one["takes"] for one in every)]]
    for word in dict.fromkeys(STATES.values()):
        counts = [(len(one["rules"][word]), sum(map(len, one["rules"].values()))) for one in every]
        if word == "enforced" or any(count for count, _ in counts):
            rows.append([f"rules {word}", *(f"{count} of {of}" if word == "enforced" else str(count or "-") for count, of in counts)])
    for words, changed in (("cannot be given", False), ("comes back changed", True)):
        lost = [len({loss["path"] for loss in one["losses"] if loss["changed"] is changed}) for one in every]
        rows.append([words, *("-" if one["problems"] else f"{count} place{'s' * (count != 1)}" if count else "nothing" for one, count in zip(every, lost))])
    nearest = [max(one["limits"].items(), key=lambda size: size[1][0] / size[1][1], default=None) for one in every]
    rows.append(["nearest limit", *(f"{size[1][0]:,} of {size[1][1]:,} {SIZES[size[0]]}" if size else "none published" for size in nearest)])
    return rows


def grouped(losses: list[dict[str, Any]], most: int = 4) -> Iterator[str]:
    """Each kind of loss once, with the first places where it happens."""
    places: dict[str, list[str]] = {}
    for loss in losses:
        places.setdefault(loss["what"], []).append(loss["path"])
    for what, found in places.items():
        yield ", ".join(found[:most]) + (f" and {len(found) - most} more" if len(found) > most else "") + f": {what}"
