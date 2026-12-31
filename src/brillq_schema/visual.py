"""The picture and the report of one schema at every provider: which constraint holds, and which one travels as words."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from ._stage import Stage, cell, grid, listing, page, section
from .adapt import Adapted

_NOT_RULES = {"type", "properties", "items", "title", "description", "default", "examples", "$defs", "$comment"}
_JOINTS = {"$ref", "allOf"}  # they lead to constraints, so they count only when they are described or have no form
_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini"}


def rules(schema: Any) -> Iterator[tuple[str, str, Any]]:
    """Every constraint of a schema: where it stands, its keyword and its value. The definitions that are used come last."""
    if not isinstance(schema, Mapping):
        return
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
        if keyword not in _NOT_RULES:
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


def _short(path: str) -> str:
    names, parts = [], [p for p in path.split("/") if p]
    while parts:
        part = parts.pop(0)
        if part in ("properties", "$defs") and parts:
            names.append(parts.pop(0))
    return ".".join(names) or "root"


def _without_options(path: str) -> str:
    return re.sub(r"/anyOf/\d+", "", path)


class _Fate:
    """What became of each constraint at one provider: kept, converted, described, removed, or a problem."""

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
            if change.action in order:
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
                self.shown.add(place)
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
                if action == "described" and key not in self.shown and key[1] not in _NOT_RULES]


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


def draw(adapted: Mapping[str, Adapted]) -> Stage:
    """Draw a thread for every constraint, through each provider, to the check of the answer."""
    providers = list(adapted)
    every = [row for row in rows_of(adapted) if row[1] != "required" or set(row[3]) != {"kept"}]
    telling = sorted(every, key=lambda row: ("problem" not in row[3], set(row[3]) == {"kept"}))[:9]
    shown = [row for row in every if any(row is one for one in telling)]
    broken = any("problem" in row[3] for row in shown)
    problems = [p for a in adapted.values() for p in a.problems]
    if problems:
        marked = "cannot be expressed"
        verdict = f"Part of this schema {marked} for {' and '.join(_NAMES.get(n, n) for n, a in adapted.items() if a.problems)}."
    else:
        marked = "every constraint checked"
        verdict = f"One schema, {len(providers)} provider{'s' if len(providers) != 1 else ''}, {marked}."
    row = 41.0
    stage = Stage(1200, int(300 + row * max(3, len(shown))), f"brillQ Schema: {verdict}",
                  "Each constraint of the schema passes every provider and ends at the check of the answer.")
    top = stage.heading("Schema", verdict, marked, problems[0] if problems else "", "bad" if problems else "good") + 58
    left, right = 330.0, 1040.0
    columns = [left + (right - left) * (i + 0.62) / (len(providers) + 0.35) for i in range(len(providers))]
    bottom = top + row * len(shown)
    for number, provider in enumerate(providers):
        x = columns[number]
        stage.area([(x - 62, top - 22), (x + 62, top - 22), (x + 62, bottom + 2), (x - 62, bottom + 2)], "card", 0.3)
        stage.box(x - 62, top - 22, 124, bottom - top + 24, "faint", "none", 1.6, 0.3)
        stage.text(x, top - 34, _NAMES.get(provider, provider), 18, anchor="middle", at=0.3)
        changed = len(adapted[provider].changes)
        stage.text(x, bottom + 24, f"{changed} change{'s' if changed != 1 else ''}", 15, colour="soft", anchor="middle", at=0.5)
    stage.text(1140, top - 34, "answer checked", 18, anchor="end", at=0.3)
    stage.text(60, top - 34, "your constraint", 18, at=0.3)
    first_words = None
    for number, (path, keyword, value, states) in enumerate(shown):
        y = top + row * (number + 0.5) - 6
        at = 0.6 + number * 0.13
        label = f"{_short(path)} {keyword}" if keyword else f"{_short(path)}: {value}"
        plain = keyword and value is not ... and not isinstance(value, (list, dict))
        stage.text(60, y + 5, label + (f" {json.dumps(value, ensure_ascii=False)}" if plain else ""),
                   14, "mono", at=at, limit=258)
        x = 324.0
        for state, column in zip(states, columns):
            stage.line((x, y), (column - 34, y), "gold", 2.4, at + 0.2, 0.3)
            if state == "described":
                stage.path(f"M{column - 34:.1f} {y:.1f}q10 11 34 11t34 -11", "goldtext", 2, at + 0.5, dashed="3 5")
                stage.text(column, y + 2, "in words", 21, "hand", "goldtext", "middle", at + 0.5)
                first_words = first_words or (column, y)
            elif state == "converted":
                stage.line((column - 34, y), (column - 10, y), "gold", 2.4, at + 0.4, 0.2)
                stage.box(column - 9, y - 8, 18, 16, "ink", "gold", 1.6, at + 0.5)
                stage.line((column + 10, y), (column + 34, y), "gold", 2.4, at + 0.5, 0.2)
            elif state in ("removed", "problem"):
                stage.cross(column, y, 13, "soft" if state == "removed" else "red", at + 0.5)
            else:
                stage.line((column - 34, y), (column + 34, y), "gold", 2.4, at + 0.4, 0.3)
                stage.dot((column, y), 6, "gold", at + 0.5)
            x = column + 34
        if set(states) != {"problem"}:
            stage.line((x, y), (1096, y), "gold", 2.4, at + 0.7, 0.3)
            stage.tick(1104, y + 2, 21, "green", at + 1.0)
    y = bottom + 62
    stage.dot((66, y - 5), 6, "gold", 2)
    stage.text(82, y, "enforced by the provider", 15, colour="soft", at=2)
    stage.box(312, y - 13, 18, 16, "ink", "gold", 1.6, 2)
    stage.text(342, y, "reshaped, turned back in the answer", 15, colour="soft", at=2)
    if first_words:
        stage.text(656, y + 1, "in words", 21, "hand", "goldtext", at=2)
        stage.text(728, y, "written into the description, then checked here", 15, colour="soft", at=2)
    if broken:
        stage.cross(66, y + 23, 11, "red", 2)
        stage.text(82, y + 28, "no form for it at this provider, reported before anything is sent", 15, colour="soft", at=2)
        y += 28
    stage.height = max(stage.height, round(y + 24))
    if len(every) > len(shown):
        stage.text(1140, bottom + 24, f"and {len(every) - len(shown)} more", 15, colour="soft", anchor="end", at=2)
    return stage


def report(adapted: Mapping[str, Adapted]) -> str:
    """The HTML report: the picture, every change with its path, and the schema each provider gets."""
    every = rows_of(adapted)
    facts: list[tuple[str, object]] = [("Constraints", sum(bool(keyword) for _, keyword, *_ in every))]
    facts += [(f"Changes for {_NAMES.get(name, name)}", len(a.changes)) for name, a in adapted.items()]
    words = {"kept": ("enforced", "good"), "described": ("in the description", "warn"), "converted": ("reshaped", ""), "removed": ("left out", "soft"),
             "problem": ("no form", "bad")}
    table: list[Sequence[str]] = []
    for path, keyword, value, states in every:
        words_of = "merged from several parts" if value is ... else json.dumps(value, ensure_ascii=False)[:160] if keyword else value
        table.append([cell(path or "#", "code"), cell(keyword), cell(words_of, "code"),
                      *(cell(*words[state]) for state in states)])
    sections = [section("Every constraint", grid(["Where", "Keyword", "Value", *(_NAMES.get(n, n) for n in adapted)], table))]
    for name, result in adapted.items():
        title = _NAMES.get(name, name)
        rows = [[cell(c.path or "#", "code"), cell(c.keyword), cell(c.action), cell(c.detail)] for c in result.changes]
        rows += [["", cell("some models", "warn"), "", cell(w)] for w in result.warnings]
        rows += [["", cell("problem", "bad"), "", cell(p)] for p in result.problems]
        sections.append(section(f"What {title} needs changed", grid(["Where", "Keyword", "Change", "Detail"], rows) if rows else "<p>Nothing.</p>"))
        sections.append(section(f"The schema {title} gets", listing(json.dumps(result.schema, indent=2, ensure_ascii=False))))
    return page(draw(adapted), facts, sections, "brillq-schema")
