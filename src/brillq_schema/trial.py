"""Finds out by trial what a schema loses at a provider, without trusting the notes of the adapter.

Values are built from the original schema: the smallest one that fits, and one more for every choice that the schema leaves,
such as a property that is there, left out or null, each option of ``anyOf``, each bound at its edge. Each value is written
in the shape that the provider asks for and read back. A value that has no shape there, or comes back as another one, is a
loss, with its place in the schema. The same schema always gives the same values.

One choice is tried at a time, so a loss that needs two of them at once is not found. What could not be tried is listed.
"""

from __future__ import annotations

import functools
import json
import math
import re
from collections.abc import Callable, Generator, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import accumulate, islice
from typing import Any

from .adapt import ANNOTATIONS, KEYWORD_TYPES, Adapted
from .patterns import PatternError, compile_pattern
from .restore import Reader, Writer
from .validate import Validator, _identity, counted, equal

MOST = 500_000  # steps of work for one schema, nearly all of them a part of a value held against a part of a schema
MANY, LONG = 100, 10_000  # items and characters at the edge of a bound; longer lists and texts are not tried
NOTHING: Any = object()  # no value was found
STRING = {"type": "string"}
KINDS = ("string", "object", "array", "number", "integer", "boolean", "null")
TEXTS = {
    "date": "2026-01-31", "time": "09:30:00Z", "date-time": "2026-01-31T09:30:00Z", "duration": "P1DT2H", "email": "a@example.com",
    "idn-email": "a@example.com", "hostname": "example.com", "idn-hostname": "example.com", "ipv4": "192.0.2.1", "ipv6": "2001:db8::1",
    "uri": "https://example.com/a", "uri-reference": "/a", "iri": "https://example.com/a", "iri-reference": "/a",
    "uri-template": "/a/{b}", "uuid": "123e4567-e89b-12d3-a456-426614174000", "json-pointer": "/a", "relative-json-pointer": "0",
    "regex": "a+",
}
_TOKEN = re.compile(r"""
    \\(?: [pP]\{[^}]*\} | u\{[^}]*\} | u[0-9A-Fa-f]{4} | x[0-9A-Fa-f]{2} | c[A-Za-z] | k<[^>]*> | . )
  | \[\^? (?: \\. | [^\]\\] )* \]
  | \( (?: \?(?: <?[=!] | : | <[^>]*> ) )?
  | (?: [*+?] | \{\d+(?:,\d*)?\} )\??
  | .
""", re.S | re.X)

Part = tuple[Any, str]  # a schema and its place
Example = tuple[Any, str, str]  # a value, the place that it tries, and what it tries there
Examples = Generator[Example, "bool | None", None]  # learns of each value whether it came through


@dataclass(frozen=True)
class Loss:
    """What a provider cannot carry, and where: a value that has no shape there, or that comes back as another one."""

    path: str
    what: str
    changed: bool  # it comes back as another value

    def __str__(self) -> str:
        return f"{self.path or '#'}: {self.what}"


@dataclass
class Trial:
    """What came out when values built from a schema were written for a provider and read back."""

    losses: list[Loss] = field(default_factory=list)
    tried: int = 0  # values that the original schema accepts
    untried: list[str] = field(default_factory=list)  # places for which no such value was found, with the reason when a pattern cannot be checked


def trial(adapted: Adapted) -> Trial:
    """Write values built from the original schema for the provider, read them back, and name every loss."""
    return _Explorer(adapted).run() if adapted.plan else Trial()


# --------------------------------------------------------------------------- texts for patterns


@functools.lru_cache(maxsize=512)
def _character(token: str) -> str:
    """A character that one part of a pattern stands for."""
    if len(token) == 1 and token != ".":
        return token
    fits = compile_pattern(token).fullmatch
    return next((char for char in (*"a0A_-", *map(chr, range(128)), "\xe9", "\u4e2d") if fits(char)), "")


def _text(pattern: str, more: int) -> str:
    """A text that a pattern should match; what may repeat is there ``more`` times than it must."""
    try:
        compile_pattern(pattern)
    except PatternError:  # its parts say nothing
        return ""
    tokens = _TOKEN.findall(pattern if len(pattern) <= LONG else "")[::-1]

    def read() -> str:
        options = [""]
        while tokens and tokens[-1] != ")":
            token = tokens.pop()
            if token == "|":
                options.append("")
                continue
            if token[0] == "(":
                part = read()
                del tokens[-1:]
                part = "" if token in ("(?=", "(?!", "(?<=", "(?<!") else part
            else:
                part = "" if token in ("^", "$", "\\b", "\\B") else _character(token)
            low = high = 1
            if tokens and re.fullmatch(r"(?:[*+?]|\{\d.*\})\??", tokens[-1]):
                often = tokens.pop()
                numbers = [int(number) for number in re.findall(r"\d+", often)] or [int(often[0] == "+")]
                low, high = numbers[0], 1 if often[0] == "?" else LONG if often[0] in "*+" or ",}" in often else numbers[-1]
            options[-1] += part * min(low + more, high, LONG)
        return options[0]

    return read()


# --------------------------------------------------------------------------- values for a schema


def _say(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 60 else text[:57] + "..."


def _up_to(path: str) -> list[str]:
    """A place and all that it lies in, from the root on."""
    return list(accumulate(path.split("/"), "{}/{}".format))


class _Explorer:
    def __init__(self, adapted: Adapted) -> None:
        self.source = adapted.source
        self.check = Validator(adapted.source)
        self.writer = Writer(adapted.plan)
        self.reader = Reader(adapted.plan, adapted.source)
        self.built = 0  # the work of putting values together
        self.wrapper = "/properties/value" if adapted.wrapped else ""
        self.found: dict[tuple[str, bool], dict[str, None]] = {}  # what is lost at each place, and whether it is changed
        self.places: dict[str, bool] = {}  # every place, and whether a value was tried there
        self.reasons: dict[str, str] = {}  # why no value fits a place, when a pattern cannot be checked
        self.unclear = ""  # the same for the value that is being built
        self.tried = 0
        self.copies: dict[tuple[Any, ...], dict[str, Any]] = {}  # schemas without the keywords that are decided already
        self.bases: dict[tuple[int, ...], Any] = {}  # the smallest value for each schema
        self.building: set[tuple[int, ...]] = set()
        self.explored: set[tuple[int, ...]] = set()
        self.made: dict[int, tuple[Any, str, dict[str, str]]] = {}  # the place of each part of a value, and those of its properties

    def steps(self) -> int:
        """The work so far, counted and not timed, so that a trial ends at the same point everywhere."""
        return self.built + self.check.steps + self.writer.sent.steps + self.reader.steps + self.reader.sent.steps

    def run(self) -> Trial:
        examples = self.values([(self.source, "")], "")
        fine: bool | None = None
        left: list[str] = []
        while self.steps() < MOST:
            try:
                fine = self.attempt(*examples.send(fine))
            except StopIteration:
                break
            except (RecursionError, ValueError):  # deeper than Python can follow
                fine, left = None, ["what is nested too deeply"]
        else:
            left = [f"what is left after {MOST:,} steps"]
        losses = []
        for (path, changed), found in self.found.items():
            most = 2 if changed else 6
            what = ("; " if changed else ", ").join([*found][:most]) + " and more" * (len(found) > most)
            losses.append(Loss(path.removeprefix(self.wrapper), what if changed else f"{what} cannot be given", changed))
        untried = []
        for path, tried in self.places.items():
            if not tried and all(self.places.get(above, True) for above in _up_to(path)[:-1]):
                why = self.reasons.get(path) or next((why for place, why in self.reasons.items() if place.startswith(f"{path}/")), "")
                untried.append((path.removeprefix(self.wrapper) or "#") + f": {why}" * bool(why))
        return Trial(losses, self.tried, untried + left)

    def attempt(self, value: Any, path: str, what: str) -> bool | None:
        """Write a value and read it back; false when the provider has no shape for it, None when there is nothing to try."""
        self.places.setdefault(path, False)
        way = self.there_and_back(value)
        if self.unclear and way is None:
            self.reasons.setdefault(path, self.unclear)
        self.unclear = ""
        if way is None:
            return None
        self.places.update(dict.fromkeys(_up_to(path), True))
        self.tried += 1
        back, possible = way
        if not possible:
            self.found.setdefault((path, False), {})[what] = None
            return False
        for place, how in self.differences(value, back, path):
            self.found.setdefault((place, True), {})[how] = None
        return True

    def there_and_back(self, value: Any) -> tuple[Any, bool] | None:
        """What a value is after the way to the provider and back, and whether the provider has a shape for it. None when it cannot be tried."""
        if value is NOTHING or not self.accepts(value):
            return None
        try:
            form, error = self.writer.write(value)
            return (self.reader.restore(form), True) if error is None else (None, False)
        except PatternError as wrong:  # to tell which option an answer took
            self.unclear = str(wrong)
            return None

    def accepts(self, value: Any, schema: Any = None) -> bool:
        """Whether a schema takes a value. None counts as taken where a pattern cannot be checked."""
        try:
            return self.check.ok(value, schema)
        except PatternError as error:
            self.unclear = str(error)
            return False

    def finds(self, pattern: str, text: str) -> bool:
        """Whether a pattern is found in a text; not where it cannot be checked."""
        try:
            return compile_pattern(pattern).search(text) is not None
        except PatternError as error:
            self.unclear = str(error)
            return False

    def differences(self, value: Any, back: Any, path: str) -> Iterator[tuple[str, str]]:
        """Every place where a value came back as another one."""
        _, path, names = self.made.get(id(value), (value, path, {}))
        if isinstance(value, dict) and isinstance(back, dict):
            for name in dict.fromkeys((*value, *back)):
                if name in value and name in back:
                    yield from self.differences(value[name], back[name], names.get(name, path))
                else:
                    yield names.get(name, path), " comes back as ".join(_say(one[name]) if name in one else "left out" for one in (value, back))
        elif isinstance(value, list) and isinstance(back, list) and len(value) == len(back):
            for one, other in zip(value, back):
                yield from self.differences(one, other, path)
        elif not equal(value, back):
            yield path, f"{_say(value)} comes back as {_say(back)}"

    # ------------------------------------------------------------------ the choices that a schema leaves

    def values(self, parts: list[Part], path: str) -> Examples:
        """Values that fit all of these schemas: the smallest first, then one for every choice that they leave."""
        if not self.building:
            self.places.setdefault(path, False)
        held = self.together(parts)
        if held is None or self.steps() >= MOST:
            return
        self.built += 1 + len(held)
        key = tuple(id(schema) for schema, _ in held)
        examples = self.options(held, path)
        for example in examples:
            fine = yield example
            if example[0] is NOTHING:
                continue
            if key not in self.explored:  # a schema that stands in many places is explored in the first one that takes it
                self.explored.add(key)
                try:
                    yield from self.relay(examples, path, fine=fine)
                finally:
                    if fine is None:
                        self.explored.discard(key)
            return

    def relay(self, examples: Examples, path: str, around: Callable[[Any], Any] | None = None, fine: bool | None = None) -> Examples:
        """The values of a part inside the value around it, and back to the part what became of each."""
        while True:
            try:
                value, place, what = examples.send(fine)
            except StopIteration:
                return
            fine = yield around(value) if around and value is not NOTHING else value, place, what
            if fine is not None:
                self.places[path] = True  # the value itself can belong to the place of a definition

    def together(self, parts: list[Part]) -> list[Part] | None:
        """The schemas that a value must fit, with those that they refer to; None when nothing fits."""
        found: list[Part] = []
        waiting = list(parts)
        while waiting:
            schema, path = waiting.pop(0)
            if schema is False:
                return None
            if schema is True:
                continue
            if "$ref" in schema:
                waiting.insert(0, (self.check.resolve(schema["$ref"]), schema["$ref"][1:]))
            waiting += [(part, f"{path}/allOf/{index}") for index, part in enumerate(schema.get("allOf", []))]
            schema = self.without(schema, "$ref", "allOf")
            if schema.keys() - ANNOTATIONS - {"$defs"} or "default" in schema or "examples" in schema:
                found.append((schema, path))
        return found

    def without(self, schema: dict[str, Any], *keys: str) -> dict[str, Any]:
        """The schema without some of its keywords: every time the same copy."""
        if schema.keys().isdisjoint(keys):
            return schema
        return self.copies.setdefault((id(schema), *keys), {key: value for key, value in schema.items() if key not in keys})

    def options(self, held: list[Part], path: str) -> Examples:
        """The values for each option of ``anyOf``, ``oneOf`` or ``if``, and at the end for each type."""
        for index, (schema, place) in enumerate(held):
            key = next((key for key in ("anyOf", "oneOf", "if") if key in schema), None)
            if key is None:
                continue
            rest = [*held[:index], (self.without(schema, key), place), *held[index + 1:]]
            if key == "if":
                otherwise = self.copies.setdefault((id(schema), "else"), {"not": schema["if"]})
                yield from self.values([*rest, (schema["if"], place), (schema.get("then", True), f"{place}/then")], path)
                yield from self.values([*rest, (otherwise, place), (schema.get("else", True), f"{place}/else")], path)
            else:
                for number, option in enumerate(schema[key]):
                    parts = [*rest, (option, f"{place}/{key}/{number}")]
                    if key == "oneOf" and len(schema[key]) > 1:  # an object needs what sets it apart, such as its kind
                        other = [*schema[key][:number], *schema[key][number + 1:]]
                        parts.insert(0, (self.copies.setdefault((id(schema), number), {"not": {"anyOf": other}}), place))
                    near = islice(self.near(parts), 100)
                    yield from self.relay(self.values(parts, parts[-1][1]), parts[-1][1], functools.partial(self.only, schema, near))
            return
        listed = self.listed(held)
        if listed is not None:
            yield from ((value, path, _say(value)) for value in listed)
            return
        for kind in self.kinds(held):
            yield from getattr(self, "of_" + kind)(held, path)

    def only(self, schema: dict[str, Any], others: Iterator[Any], value: Any) -> Any:
        """The value of an option when the schema around it takes it: with ``oneOf`` no other option may. Else one of the others."""
        return value if self.accepts(value, schema) else next((one for one in others if self.accepts(one, schema)), NOTHING)

    def listed(self, held: list[Part]) -> list[Any] | None:
        """The values that ``enum`` or ``const`` name and the other schemas allow, at most as many as are tried."""
        for schema, _ in held:
            if "enum" in schema or "const" in schema:
                return list(islice((value for value in schema.get("enum", [schema.get("const")]) if self.fits(value, held)), MANY))
        return None

    def kinds(self, held: list[Part]) -> list[str]:
        """The types that a value may have, first those that the keywords speak of."""
        named = [[schema["type"]] if isinstance(schema["type"], str) else schema["type"] for schema, _ in held if "type" in schema]
        found = [kind for kind in KINDS if all(kind in types or (kind == "integer" and "number" in types) for types in named)]
        if "number" in found and "integer" in found:
            found.remove("integer")
        meant = [kind for kind, keys in KEYWORD_TYPES.items() if any(keys & schema.keys() for schema, _ in held)]
        return sorted(found, key=lambda kind: (kind not in meant, kind == "null"))

    def fits(self, value: Any, held: list[Part]) -> bool:
        return all(self.accepts(value, schema) for schema, _ in held)

    def first(self, parts: list[Part]) -> Any:
        """The smallest value that fits all of these schemas."""
        held = self.together(parts)
        if held is None:
            return NOTHING
        key = tuple(id(schema) for schema, _ in held)
        if key in self.bases:
            return self.bases[key]
        if key in self.building:
            return NOTHING
        self.building.add(key)
        with closing(self.values(parts, "")) as examples:
            found = next((value for value, *_ in examples if value is not NOTHING and self.fits(value, parts)), NOTHING)
        self.building.discard(key)
        if found is not NOTHING or not self.building:  # inside another value it may only be missing because that one is not ready
            self.bases[key] = found
        return found

    # ------------------------------------------------------------------ values of each type

    def of_null(self, held: list[Part], path: str) -> Examples:
        yield None, path, "null"

    def of_boolean(self, held: list[Part], path: str) -> Examples:
        yield True, path, "true"
        yield False, path, "false"

    def of_string(self, held: list[Part], path: str) -> Examples:
        patterns = [schema["pattern"] for schema, _ in held if "pattern" in schema]
        formats = [schema["format"] for schema, _ in held if "format" in schema]
        low = max((schema.get("minLength", 0) for schema, _ in held), default=0)
        high = min((schema.get("maxLength", math.inf) for schema, _ in held), default=math.inf)
        given = [text for schema, _ in held for text in (schema.get("default"), *(schema.get("examples") or ())) if isinstance(text, str)]
        tries: list[Any] = [*(TEXTS.get(name, "a") for name in formats), "a" * min(max(low, 1), LONG), "", *given, ("aA1!" * LONG)[:min(max(low, 8), LONG)]]
        tries += [_text(pattern, more) for more in (0, 1, 2, 4, 8, 16, 32, 64) for pattern in patterns]
        text = next((text for text in tries if self.fits(text, held)), NOTHING)
        yield text, path, "a text" if text is NOTHING else _say(text)
        if text is not NOTHING and not patterns and not formats:
            for size in {low, high} - {0, len(text)}:
                if size <= LONG:
                    yield "a" * int(size), path, counted(size, "character", "characters")

    def of_number(self, held: list[Part], path: str, whole: bool = False) -> Examples:
        def read(*keys: str) -> list[Fraction]:
            return [Fraction(str(schema[key])) for schema, _ in held for key in keys if key in schema and abs(schema[key]) < 1e300]

        bounds = read("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum")
        step = max(read("multipleOf"), default=Fraction(1))
        near = [bound + more for bound in bounds for more in (0, step, -step, Fraction(1, 2), -bound % step, -(bound % step))]
        tries = {number for number in (Fraction(0), Fraction(1), Fraction(1, 2), step, *near) if not whole or number.denominator == 1}
        numbers = [int(number) if number.denominator == 1 else float(number) for number in sorted(tries, key=abs)]
        fitting = [number for number in numbers if self.fits(number, held)] or [NOTHING]
        broken = [number for number in fitting if isinstance(number, float)][:1]
        for number in dict.fromkeys([fitting[0], *([] if fitting[0] is NOTHING else [min(fitting), max(fitting), *broken])]):
            yield number, path, "a number" if number is NOTHING else _say(number)

    def of_integer(self, held: list[Part], path: str) -> Examples:
        return self.of_number(held, path, whole=True)

    def below(self, held: list[Part], key: str | int) -> list[Part]:
        """The schemas for one property or one item."""
        found: list[Part] = []
        for schema, place in held:
            if isinstance(key, int):
                first = schema.get("prefixItems", [])
                if key < len(first) or "items" in schema:
                    found.append((first[key], f"{place}/prefixItems/{key}") if key < len(first) else (schema["items"], f"{place}/items"))
                continue
            own = [(schema["properties"][key], f"{place}/properties/{key}")] if key in schema.get("properties", {}) else []
            own += [(sub, f"{place}/patternProperties/{pattern}") for pattern, sub in schema.get("patternProperties", {}).items()
                    if self.finds(pattern, key)]
            found += own or ([(schema["additionalProperties"], f"{place}/additionalProperties")] if "additionalProperties" in schema else [])
        return found

    def of_object(self, held: list[Part], path: str) -> Examples:
        names = {name: self.below(held, name) for schema, _ in held for name in (*schema.get("properties", {}), *schema.get("required", []))}
        extra = [name for name in self.keys(held) if name not in names]
        places = {name: subs[0][1] if subs else path for name, subs in names.items()}

        def build(value: dict[str, Any]) -> Any:
            value = next((one for one in islice(self.fuller(value, held, names, extra), 100)
                          if NOTHING not in one.values() and self.fits(one, held)), NOTHING)
            self.made[id(value)] = value, path, places
            return value

        least = build({name: self.first(names[name]) for schema, _ in held for name in schema.get("required", [])})
        fine = yield least, path, "an object"
        if least is NOTHING or fine is False:
            return
        for name, subs in names.items():
            yield from self.relay(self.values(subs, places[name]), places[name], lambda value, name=name: build({**least, name: value}))  # type: ignore[misc]
        for name in extra:
            subs = self.below(held, name)
            place = subs[0][1] if subs else f"{path}/additionalProperties"
            if place not in places.values():
                places[name] = place
                value = self.first(subs)
                if value is NOTHING:
                    yield from self.nothing(subs, place)
                elif (yield build({**least, name: value}), place, "a property that is not listed") is not False:
                    yield from self.relay(self.values(subs, place), place, lambda value, name=name: build({**least, name: value}))  # type: ignore[misc]
        every = {name: self.first(subs) for name, subs in names.items()}
        yield build({name: value for name, value in every.items() if value is not NOTHING}), path, "every property at once"

    def nothing(self, parts: list[Part], path: str) -> Examples:
        """A place for which there is no value is named as not tried, unless the schema closes it."""
        if all(schema is not False for schema, _ in parts):
            yield NOTHING, path, ""

    def keys(self, held: list[Part]) -> list[str]:
        """Names for properties that the schemas do not list, one for each pattern and a few others."""
        rules = [(schema["propertyNames"], place) for schema, place in held if "propertyNames" in schema]
        found = [self.first([*rules, (STRING, "")]), *(self.listed(self.together(rules) or []) or [])] if rules else []
        found += [_text(pattern, more) for more in (0, 1, 3) for schema, _ in held for pattern in schema.get("patternProperties", {})]
        return [name for name in dict.fromkeys([*found, "extra", "extra2", "extra3"]) if isinstance(name, str)]

    def fuller(self, value: dict[str, Any], held: list[Part], names: dict[str, list[Part]], extra: list[str]) -> Iterator[dict[str, Any]]:
        """An object as it is, then with what else its schemas may demand: companions, more properties, other values."""
        yield value
        more = dict(value)
        for _ in names:
            missing = [other for schema, _ in held for name, others in schema.get("dependentRequired", {}).items()
                       if name in more for other in others if other not in more]
            if not missing:
                break
            more[missing[0]] = self.first(names.get(missing[0]) or self.below(held, missing[0]))
            yield more
        spare = {name: self.first(names.get(name) or self.below(held, name)) for name in (*names, *extra) if name not in more}
        spare = {name: one for name, one in spare.items() if one is not NOTHING}
        yield from ({**more, name: one} for name, one in spare.items())
        for name in value:
            subs = self.together(names.get(name) or []) or []
            yield from ({**value, name: other} for other in (self.listed(subs) or ([False] if value[name] is True else []))[:20])
        for name, one in spare.items():
            more = {**more, name: one}
            yield more

    def of_array(self, held: list[Part], path: str) -> Examples:
        contains = [(schema["contains"], f"{place}/contains") for schema, place in held if "contains" in schema]
        inside = max((schema.get("minContains", 1) for schema, _ in held if "contains" in schema), default=0)
        low = max([inside, *(schema.get("minItems", 0) for schema, _ in held)])
        high = min((schema["maxItems"] for schema, _ in held if "maxItems" in schema), default=math.inf)
        listed = max((len(schema.get("prefixItems", [])) for schema, _ in held), default=0)
        unique = any(schema.get("uniqueItems") for schema, _ in held)

        def build(start: list[Any], count: int = low) -> Any:
            """The items at the start, and more until there are enough; where they must differ, none that is there already."""
            if NOTHING in start:
                return NOTHING
            items = list(start)
            lacking = inside - sum(self.fits(one, contains) for one in items)  # items that the list must still contain
            taken, others = set(map(_identity, items)), self.near([])
            while (len(items) < count or lacking > 0) and count <= MANY and NOTHING not in items:
                subs = self.below(held, len(items)) + (contains if lacking > 0 else [])
                if not unique:
                    items.append(self.first(subs))
                else:
                    if len(items) in (len(start), *range(listed + 1)) or not lacking:  # from here on the schemas are others
                        others = self.near(subs)
                    items.append(next((one for one in others if _identity(one) not in taken), NOTHING))
                    taken.add(_identity(items[-1]))
                lacking -= 1
            self.made[id(items)] = items, path, {}
            return NOTHING if NOTHING in items or len(items) < count else items

        least = build([])
        fine = yield least, path, "a list"
        if least is NOTHING or fine is False:
            return
        for index in range(min(listed + 1, int(min(high, listed + 1)))):
            subs, before = self.below(held, index), build([], index)
            place = subs[0][1] if subs else f"{path}/items"
            if before is NOTHING:
                return
            if index == listed:
                value = next((one for one in self.near(subs) if not unique or one not in before), NOTHING)
                if value is NOTHING:
                    yield from self.nothing(subs, place)
                    return
                if (yield build([*before, value]), place, "an item" + " after the listed ones" * (listed > 0)) is False:
                    return
            yield from self.relay(self.values(subs, place), place, lambda value, before=before: build([*before, value]))  # type: ignore[misc]
        if max(low, 1) < high <= MANY:
            yield build([], int(high)), path, f"{high} items"

    def near(self, parts: list[Part]) -> Iterator[Any]:
        """Values that fit these schemas and differ from each other: the first one, and what one change makes of it."""
        first, held = self.first(parts), self.together(parts) or []

        def tries() -> Iterator[Any]:
            yield from (first, *(self.listed(held) or []))
            if isinstance(first, str):
                yield from (first[:index] + char + first[index + 1:] for char in "aA1bB2cC3dD4eE5fF6789xyzXYZ0" for index in range(min(len(first), 40)))
                yield from (f"{first}{number}" for number in range(2, MANY + 2))
            elif isinstance(first, (bool, int, float)):
                step = max((schema["multipleOf"] for schema, _ in held if "multipleOf" in schema), default=1)
                yield from [not first] if isinstance(first, bool) else (first + step * number for number in range(1, MANY + 2))
            elif isinstance(first, dict):
                yield from ({**first, name: other} for name in first for other in self.near(self.below(held, name)))
            elif isinstance(first, list) and first:
                yield from ([other, *first[1:]] for other in self.near(self.below(held, 0)))

        if first is not NOTHING:
            yield from (one for one in tries() if self.fits(one, parts))
