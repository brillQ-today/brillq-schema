"""The picture and the report of one schema at every provider: which constraint holds, and which one travels as words."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from ._stage import Stage, cell, grid, listing, page, section
from .adapt import Adapted

_NOT_RULES = {"type", "properties", "items", "title", "description", "default", "examples", "$defs", "definitions", "$schema", "$id",
              "$comment", "prefixItems", "patternProperties"}
_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini"}


def rules(schema: Any, path: str = "") -> Iterator[tuple[str, str, Any]]:
    """Every constraint of a schema: where it stands, its keyword and its value."""
    if not isinstance(schema, Mapping):
        return
    for keyword, value in schema.items():
        if keyword not in _NOT_RULES:
            yield path, keyword, value
    for name, child in (schema.get("properties") or {}).items():
        yield from rules(child, f"{path}/properties/{name}")
    if isinstance(schema.get("items"), Mapping):
        yield from rules(schema["items"], f"{path}/items")


def _short(path: str) -> str:
    names, parts = [], [p for p in path.split("/") if p]
    while parts:
        part = parts.pop(0)
        if part == "properties" and parts:
            names.append(parts.pop(0))
    return ".".join(names) or "root"


def _state(adapted: Adapted, path: str, keyword: str) -> str:
    """kept, described, converted or removed: what the provider's version did with a constraint."""
    found = [c.action for c in adapted.changes if c.path == path and c.keyword == keyword]
    for action in ("removed", "described", "converted"):
        if action in found:
            return action
    return "kept"


def draw(adapted: Mapping[str, Adapted]) -> Stage:
    """Draw a thread for every constraint, through each provider, to the check of the answer."""
    providers = list(adapted)
    original = next(iter(adapted.values())).original
    every = [r for r in rules(original) if r[1] != "required" or any(_state(adapted[p], r[0], r[1]) != "kept" for p in providers)]
    telling = sorted(every, key=lambda r: all(_state(adapted[p], r[0], r[1]) == "kept" for p in providers))[:9]
    shown = [r for r in every if any(r is t for t in telling)]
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
    for number, (path, keyword, value) in enumerate(shown):
        y = top + row * (number + 0.5) - 6
        at = 0.6 + number * 0.13
        stage.text(60, y + 5, f"{_short(path)} {keyword}" + ("" if isinstance(value, (list, dict)) else f" {json.dumps(value, ensure_ascii=False)}"),
                   14, "mono", at=at, limit=258)
        x = 324.0
        for provider, column in zip(providers, columns):
            state = _state(adapted[provider], path, keyword)
            stage.line((x, y), (column - 34, y), "gold", 2.4, at + 0.2, 0.3)
            if state == "described":
                stage.path(f"M{column - 34:.1f} {y:.1f}q10 11 34 11t34 -11", "goldtext", 2, at + 0.5, dashed="3 5")
                stage.text(column, y + 2, "in words", 21, "hand", "goldtext", "middle", at + 0.5)
                first_words = first_words or (column, y)
            elif state == "converted":
                stage.line((column - 34, y), (column - 10, y), "gold", 2.4, at + 0.4, 0.2)
                stage.box(column - 9, y - 8, 18, 16, "ink", "gold", 1.6, at + 0.5)
                stage.line((column + 10, y), (column + 34, y), "gold", 2.4, at + 0.5, 0.2)
            elif state == "removed":
                stage.cross(column, y, 13, "soft", at + 0.5)
            else:
                stage.line((column - 34, y), (column + 34, y), "gold", 2.4, at + 0.4, 0.3)
                stage.dot((column, y), 6, "gold", at + 0.5)
            x = column + 34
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
    if len(every) > len(shown):
        stage.text(1140, bottom + 24, f"and {len(every) - len(shown)} more", 15, colour="soft", anchor="end", at=2)
    return stage


def report(adapted: Mapping[str, Adapted]) -> str:
    """The HTML report: the picture, every change with its path, and the schema each provider gets."""
    original = next(iter(adapted.values())).original
    every = list(rules(original))
    facts: list[tuple[str, object]] = [("Constraints", len(every))]
    facts += [(f"Changes for {_NAMES.get(name, name)}", len(a.changes)) for name, a in adapted.items()]
    words = {"kept": ("enforced", "good"), "described": ("in the description", "warn"), "converted": ("reshaped", ""), "removed": ("left out", "soft")}
    table: list[Sequence[str]] = []
    for path, keyword, value in every:
        table.append([cell(path or "#", "code"), cell(keyword), cell(json.dumps(value, ensure_ascii=False)[:160], "code"),
                      *(cell(*words[_state(a, path, keyword)]) for a in adapted.values())])
    sections = [section("Every constraint", grid(["Where", "Keyword", "Value", *(_NAMES.get(n, n) for n in adapted)], table))]
    for name, result in adapted.items():
        title = _NAMES.get(name, name)
        rows = [[cell(c.path or "#", "code"), cell(c.keyword), cell(c.action), cell(c.detail)] for c in result.changes]
        rows += [["", cell("problem", "bad"), "", cell(p)] for p in result.problems]
        sections.append(section(f"What {title} needs changed", grid(["Where", "Keyword", "Change", "Detail"], rows) if rows else "<p>Nothing.</p>"))
        sections.append(section(f"The schema {title} gets", listing(json.dumps(result.schema, indent=2, ensure_ascii=False))))
    return page(draw(adapted), facts, sections, "brillq-schema")
