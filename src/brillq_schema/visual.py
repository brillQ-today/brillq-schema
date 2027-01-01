"""The picture and the report of one schema at every provider: which constraint holds, and which one travels as words."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from ._stage import Stage, cell, grid, listing, page, section
from .adapt import Adapted
from .compare import matrix, rows_of, summary

_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini"}


def _short(path: str) -> str:
    names, parts = [], [p for p in path.split("/") if p]
    while parts:
        part = parts.pop(0)
        if part in ("properties", "$defs") and parts:
            names.append(parts.pop(0))
    return ".".join(names) or "root"


def draw(adapted: Mapping[str, Adapted], found: Mapping[str, Any] | None = None) -> Stage:
    """Draw a thread for every constraint, through each provider, to the check of the answer; ``found`` is the summary."""
    providers = list(adapted)
    found = found or summary(adapted)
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
        changed, lost = len(adapted[provider].changes), len(found[provider]["losses"])
        counts = f"{changed} change{'s' * (changed != 1)}" + f", {lost} loss{'es' * (lost != 1)}" * bool(lost)
        stage.text(x, bottom + 24, counts, 15, colour="soft", anchor="middle", at=0.5)
    stage.text(1140, top - 34, "answer checked", 18, anchor="end", at=0.3)
    stage.text(60, top - 34, "your constraint", 18, at=0.3)
    first_words = None
    for number, (path, keyword, value, states) in enumerate(shown):
        y = top + row * (number + 0.5) - 6
        at = 0.6 + number * 0.13
        label = f"{_short(path)} {keyword}" if keyword else f"{_short(path)}: {value}"
        plain = keyword and value is not ... and not isinstance(value, (list, dict))
        stage.text(60, y + 5, label + (f" {json.dumps(value, ensure_ascii=False)}" if plain else ""),
                   14, "mono", at=at, limit=270)
        x = 336.0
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
            elif state == "problem":
                stage.cross(column, y, 13, "red", at + 0.5)
            else:
                stage.line((column - 34, y), (column + 34, y), "gold", 2.4, at + 0.4, 0.3)
                stage.dot((column, y), 6, "gold" if state == "kept" else "soft", at + 0.5)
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
    if any("removed" in row[3] for row in shown):
        stage.dot((66, y + 23), 6, "soft", 2)
        stage.text(82, y + 28, "no word for it at this provider, checked here", 15, colour="soft", at=2)
        y += 28
    if broken:
        stage.cross(66, y + 23, 11, "red", 2)
        stage.text(82, y + 28, "no form for it at this provider, reported before anything is sent", 15, colour="soft", at=2)
        y += 28
    if any(one["losses"] for one in found.values()):
        stage.text(60, y + 28, "a loss: an answer that your schema allows, and that the provider cannot give or that comes back as another one", 15, colour="soft", at=2)
        y += 28
    stage.height = max(stage.height, round(y + 24))
    if len(every) > len(shown):
        stage.text(1140, bottom + 24, f"and {len(every) - len(shown)} more", 15, colour="soft", anchor="end", at=2)
    return stage


def report(adapted: Mapping[str, Adapted], found: Mapping[str, Any] | None = None) -> str:
    """The HTML report: the picture, the table of all providers, every change and loss with its path, and the schema each one gets."""
    every = rows_of(adapted)
    found = found or summary(adapted)
    facts: list[tuple[str, object]] = [("Constraints", sum(bool(keyword) for _, keyword, *_ in every))]
    facts += [(f"Changes for {_NAMES.get(name, name)}", len(a.changes)) for name, a in adapted.items()]
    words = {"kept": ("enforced", "good"), "described": ("in the description", "warn"), "converted": ("reshaped", ""), "removed": ("only checked", "soft"),
             "problem": ("no form", "bad")}
    table: list[Sequence[str]] = []
    for path, keyword, value, states in every:
        words_of = "merged from several parts" if value is ... else json.dumps(value, ensure_ascii=False)[:160] if keyword else value
        table.append([cell(path or "#", "code"), cell(keyword), cell(words_of, "code"),
                      *(cell(*words[state]) for state in states)])
    names = [_NAMES.get(name, name) for name in adapted]
    sections = [section("At a glance", grid(["", *names], [[cell(one) for one in row] for row in matrix(found)])),
                section("Every constraint", grid(["Where", "Keyword", "Value", *names], table))]
    for name, result in adapted.items():
        title = _NAMES.get(name, name)
        rows = [[cell(c.path or "#", "code"), cell(c.keyword), cell(c.action), cell(c.detail)] for c in result.changes]
        rows += [["", cell("some models", "warn"), "", cell(w)] for w in result.warnings]
        rows += [["", cell("problem", "bad"), "", cell(p)] for p in result.problems]
        rows += [[cell(loss["path"], "code"), cell("lost", "warn"), "", cell(loss["what"])] for loss in found[name]["losses"]]
        sections.append(section(f"What {title} needs changed", grid(["Where", "Keyword", "Change", "Detail"], rows) if rows else "<p>Nothing.</p>"))
        sections.append(section(f"The schema {title} gets", listing(json.dumps(result.schema, indent=2, ensure_ascii=False))))
    return page(draw(adapted, found), facts, sections, "brillq-schema")
