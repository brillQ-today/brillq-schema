"""Between the shape of the original schema and the one that a provider asks for: reading answers back, and writing values.

A provider's form can say two things with the same words. OpenAI demands every property, so null stands for one that was
left out, and where the original allows null as well, it can mean either. A map travels as a list of pairs, and an option
next to it may want such a list. Every spot of an answer that can be read in two ways is a :class:`Place`.

The rule: a null stays null when the original accepts an answer with it, otherwise the property was left out. Of several
options those count that take the answer: where a property is never null in them, its null says that it was left out. Objects
are read from the inside out, and the nulls of one object in the order of its properties. A list is read as the first option
that gives a valid answer.

How the reading is found: nearly always the preferred ways together are valid, and one check says so. If not, the parts
that break the original are read again, each on its own, so the work grows with the number of nulls and not with its power.
Only objects that depend on each other are searched together. The search knows after every decision what no reading can
repair any more (:meth:`Reader.weigh`), and it gives up after an amount of work that depends on the size of the answer alone.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Container, Hashable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from .patterns import compile_pattern
from .validate import Error, Validator, _identity, _type_ok

MARK = "x-brillq-restore"  # notes of the adapter in its plan: properties that may be left out, lists that stand for maps
ABSENT: Any = object()  # how a null is read that stands for a property that was left out
WORK = 500_000  # steps that the search may take, besides a hundred for each place and ten times those of one full check

Weight = tuple[int, int]  # the errors that every reading has, and the number of the first open place that may add more
SETTLED = sys.maxsize  # no open place has a say
FINE: Weight = (0, SETTLED)
BROKEN: Weight = (1, SETTLED)
WHOLE = {"enum", "const", "unevaluatedItems", "unevaluatedProperties"}  # rules that cannot be judged part by part
DOUBT = 1_000_000  # the weight of a null for a property that was left out, where it will be read as null: more than all others


@dataclass(eq=False, slots=True)
class Place:
    """A spot in an answer that can be read in several ways; the preferred one comes first."""

    number: int
    ways: list[Any]
    demanded: bool = False  # the option that the answer was written for demands this property, which another one may not
    way: int = -1  # below 0 the place is open, and the first way counts


class Sent(Validator):
    """Checks an answer against the adapted schema. Gemini's says ``nullable`` for null, and not that objects are closed."""

    def _keywords(self, value: Any, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if value is not None or schema.get("nullable") is not True:
            yield from super()._keywords(value, schema, path)
        if isinstance(value, dict) and "additionalProperties" not in schema and "properties" in schema:
            yield from (Error(f"{path}.{name}", "is not a listed property", "properties") for name in value if name not in schema["properties"])


def _all(weights: Iterable[Weight]) -> Weight:
    """What must hold together: the errors add up."""
    bad, first = 0, SETTLED
    for more, place in weights:
        bad, first = bad + more, min(first, place)
    return bad, first


def _between(weights: list[Weight], low: int, high: int) -> Weight:
    """One rule about how many of several schemas hold."""
    sure = sum(one == FINE for one in weights)
    places = [place for bad, place in weights if not bad and place != SETTLED]
    if sure > high or sure + len(places) < low:
        return BROKEN
    return FINE if low <= sure and sure + len(places) <= high else (0, min(places))


def _when(condition: Weight, then: Weight, otherwise: Weight = FINE) -> Weight:
    """A rule that depends on a condition."""
    if condition[0] or condition[1] == SETTLED:
        return otherwise if condition[0] else then
    if then == otherwise and then[1] == SETTLED:
        return then
    return min(then[0], otherwise[0]), min(condition[1], then[1], otherwise[1])


def _parts(item: Any) -> Iterable[tuple[Any, Any]]:
    return item.items() if isinstance(item, dict) else enumerate(item) if isinstance(item, list) else ()


def _below(schema: Mapping[str, Any], key: Any, item: Any) -> list[Any]:
    """The schemas that the keywords for properties and items give to one part of a value."""
    if isinstance(item, list):
        first = schema.get("prefixItems", [])
        return [first[key]] if key < len(first) else [schema["items"]] if "items" in schema else []
    found = [schema["properties"][key]] if key in schema.get("properties", {}) else []
    found += [sub for pattern, sub in schema.get("patternProperties", {}).items() if compile_pattern(pattern).search(key)]
    return found or ([schema["additionalProperties"]] if "additionalProperties" in schema else [])


def _core(item: Any) -> Hashable:
    """What stays of a value without its nulls and places: two values whose cores differ never become equal."""
    if isinstance(item, dict):
        return frozenset((name, core) for name, part in item.items() if (core := _core(part)) is not None)
    if isinstance(item, list):
        return tuple(map(_core, item))
    return None if item is None or isinstance(item, Place) else _identity(item)


class Reader(Validator):
    """Reads answers, each as if it were the first: a validator for the original schema that also understands open places."""

    def __init__(self, plan: dict[str, Any], source: dict[str, Any]) -> None:
        super().__init__(source)
        self.plan = plan
        self.sent = Sent(plan)
        self.nulls = plan.get(MARK, {}).get("nulls", False)  # null is the only word for what is left out
        self.places: list[Place] = []
        self.inside: dict[int, range] = {}  # the numbers of the places in a part of the answer, by the id of the part
        self.above: dict[int, list[Any]] = {}  # what a part belongs to, by the id of the part
        self.known: dict[int, dict[Hashable, Any]] = {}  # what was found out about a part since its last change
        self.among: dict[tuple[int, int, str], bool] = {}  # whether a part can become one of the values of a schema
        self.work = 0

    def restore(self, data: Any) -> Any:
        before = self.steps
        for state in (self.places, self.inside, self.above, self.known, self.among):
            state.clear()
        try:
            answer = self.read(data, [self.plan])
            if self.places and self.count(answer, [self.root]):
                self.work = WORK + 100 * len(self.places) + 10 * (self.steps - before)
                self.repair(answer, [self.root])
            return self.plain(answer)
        except RecursionError:
            raise ValueError("the answer is nested too deeply to be read") from None

    # ------------------------------------------------------------------ the answer with its places

    def read(self, data: Any, nodes: list[Any], chosen: bool = False) -> Any:
        """The answer in the original shape, with a place wherever the plan allows more than one reading."""
        if not isinstance(data, (dict, list)):
            return data
        nodes, chosen = self.fitting(data, nodes, chosen)
        return self.read_object(data, nodes, chosen, len(self.places), {}) if isinstance(data, dict) else self.read_list(data, nodes, chosen)

    def fitting(self, data: Any, nodes: list[Any], chosen: bool) -> tuple[list[dict[str, Any]], bool]:
        """The parts of the plan that the answer was written for: of several options those that take it, or the closest.

        ``chosen`` says whether there were options up to here: one of them can demand a property that another one does not.
        """
        found: list[dict[str, Any]] = []
        waiting = list(nodes)
        while waiting:
            node = waiting.pop(0)
            if "$ref" in node:
                waiting.insert(0, self.sent.resolve(node["$ref"]))
            elif node.get("anyOf"):
                chosen = chosen or sum(option.get("type") != "null" for option in node["anyOf"]) > 1
                options = [option for option in node["anyOf"] if self.sent._accepts(data, option)]
                waiting[:0] = options or [min(node["anyOf"], key=lambda option: sum(1 for _ in self.sent._errors(data, option, "")))]
            elif not any(node is one for one in found):
                found.append(node)
        return found, chosen

    def place(self, ways: list[Any], demanded: bool = False) -> Place:
        self.places.append(Place(len(self.places), ways, demanded))
        return self.places[-1]

    def made_of(self, item: Any, parts: Iterable[Any], start: int) -> Any:
        """Note that ``item`` consists of these parts and holds all places since ``start``."""
        self.inside[id(item)] = range(start, len(self.places))
        for part in parts:
            if isinstance(part, (dict, list, Place)):
                self.above.setdefault(id(part), []).append(item)
        return item

    def read_object(self, data: dict[str, Any], nodes: list[dict[str, Any]], chosen: bool, start: int, known: dict[str, Any]) -> Any:
        listed = [(node["properties"], node.get(MARK, {})) for node in nodes if "properties" in node]
        gone = {name for _, mark in listed for name, sign in mark.get("absent", {}).items() if data.get(name) == sign}
        item = dict.fromkeys(name for name in data if name not in gone)
        order = dict.fromkeys(name for properties, _ in listed for name in properties if name in item)
        for name in {**order, **item}:
            notes = [mark for properties, mark in listed if name in properties]
            optional = any(name in mark.get("optional", ()) for mark in notes)
            if name in known:
                item[name] = known[name]
            elif data[name] is None and (optional or (self.nulls and chosen)):
                stays = any(name in mark.get("nullable", ()) or name not in mark.get("optional", ()) for mark in notes)
                item[name] = self.place([None, ABSENT] if stays or not optional else [ABSENT, None], not optional)
            else:
                item[name] = self.read(data[name], [properties[name] for properties, _ in listed if name in properties], chosen)
        return self.made_of(item, item.values(), start)

    def read_list(self, data: list[Any], nodes: list[dict[str, Any]], chosen: bool) -> Any:
        """A list, or the map that it stands for; a list that repeats a key or has other entries is no map."""
        start = len(self.places)
        maps = [node for node in nodes if node.get(MARK, {}).get("map")]
        entries = [node["items"] for node in nodes if "items" in node and not any(node is one for one in maps)]
        keys = [part["key"] for part in data if isinstance(part, dict) and set(part) == {"key", "value"} and isinstance(part["key"], str)]
        if not maps or len(set(keys)) != len(data):
            item = [self.read(part, entries, chosen) for part in data]
            return self.made_of(item, item, start)
        both = None if len(maps) == len(nodes) else self.place([])  # its number comes before those of the places inside
        as_map, as_list = {}, []
        for part in data:
            inside, (fitting, several) = len(self.places), self.fitting(part, entries, chosen)
            values = [node["items"]["properties"]["value"] for node in maps] + [
                node["properties"]["value"] for node in fitting if "value" in node.get("properties", {})]
            as_map[part["key"]] = value = self.read(part["value"], values, several)
            if both:  # the two readings share the value, so that lists in lists do not multiply
                as_list.append(self.read_object(part, fitting, several, inside, {} if value is None else {"value": value}))
        self.made_of(as_map, as_map.values(), start)
        if not both:
            return as_map
        both.ways += [as_map, as_list] if nodes[0] is maps[0] else [as_list, as_map]
        self.made_of(as_list, as_list, start)
        return self.made_of(both, both.ways, start)

    def plain(self, item: Any) -> Any:
        """The answer as it is read at the moment."""
        self.steps += 1
        if isinstance(item, Place):
            return self.plain(item.ways[max(item.way, 0)])
        if isinstance(item, dict):
            return {name: value for name, part in item.items() if (value := self.plain(part)) is not ABSENT}
        return [self.plain(part) for part in item] if isinstance(item, list) else item

    # ------------------------------------------------------------------ the reading that the original accepts

    def repair(self, item: Any, schemas: list[Any]) -> int:
        """Read the places inside ``item`` so that it breaks the schemas as little as possible; returns the errors left."""
        best = self.count(item, schemas)
        inside = self.inside.get(id(item), range(0))
        if not best or not inside:
            return best
        least = sum([self.repair(part, subs) for part, subs in self.parts(item, schemas)])
        best = self.count(item, schemas)
        own = {part.number for _, part in _parts(item) if isinstance(part, Place)}
        for free in (own, inside) if 0 < len(own) < len(inside) else (inside,):
            if best > least:
                best = self.search(item, schemas, free, best, least)
        return best

    def count(self, item: Any, schemas: list[Any]) -> int:
        self._answers.clear()
        value = self.plain(item)
        return sum(1 for schema in schemas for _ in self._errors(value, schema, ""))

    def parts(self, item: Any, schemas: list[Any]) -> list[tuple[Any, list[Any]]]:
        """The parts of a value that can be read on their own, with the schemas that each must fit whatever the rest says."""
        held: list[dict[str, Any]] = []
        waiting = list(schemas)
        while waiting:
            schema = waiting.pop()
            if isinstance(schema, bool) or any(schema is one for one in held):
                continue
            held.append(schema)
            waiting += [*(target for _, target in self._targets(schema)), *schema.get("allOf", [])]
            for options in (schema.get("anyOf", []), schema.get("oneOf", [])):
                left = [option for option in options if not self.weigh(item, option)[0]]
                waiting += left if len(left) == 1 else []
            condition = self.weigh(item, schema["if"]) if "if" in schema else (0, 0)
            if condition[0] or condition[1] == SETTLED:
                waiting.append(schema.get("else" if condition[0] else "then", True))
        return [(part, [sub for schema in held for sub in _below(schema, key, item)])
                for key, part in _parts(item) if not isinstance(part, Place) or part.ways[0] not in (None, ABSENT)]

    def search(self, item: Any, schemas: list[Any], free: Container[int], best: int, least: int) -> int:
        """Go through the readings of the free places inside ``item``, the preferred ones first, until it is as good as can be."""
        places = [self.places[number] for number in self.inside[id(item)]]
        found = [max(place.way, 0) for place in places]
        for place, way in zip(places, found):
            self.decide(place, -1 if place.number in free else way)
        trail: list[Place] = []
        while self.work > 0:
            before = self.steps
            bad, first = _all(self.weigh(item, schema) for schema in schemas)
            self.work -= self.steps - before
            if bad < best and first != SETTLED:
                trail.append(self.places[first])
                self.decide(trail[-1], 0)
                continue
            if bad < best:
                best, found = bad, [max(place.way, 0) for place in places]
                if best <= least:
                    break
            while trail and trail[-1].way + 1 == len(trail[-1].ways):
                self.decide(trail.pop(), -1)
            if not trail:
                break
            self.decide(trail[-1], trail[-1].way + 1)
        for place, way in zip(places, found):
            self.decide(place, way)
        if self.work <= 0:  # where it gave up, leaving out every null may still be right
            for place in places:
                gone = place.number in free and ABSENT in place.ways and not place.demanded
                self.decide(place, place.ways.index(ABSENT) if gone else max(place.way, 0))
            bad = self.count(item, schemas)
            if bad < best:
                return bad
            for place, way in zip(places, found):
                self.decide(place, way)
        return best

    def decide(self, place: Place, way: int) -> None:
        place.way = way
        waiting: list[Any] = [place]
        while waiting:
            part = waiting.pop()
            self.known.pop(id(part), None)
            waiting += self.above.get(id(part), ())

    # ------------------------------------------------------------------ checking an answer with open places

    def note(self, item: Any, what: Hashable, find: Callable[[], Any]) -> Any:
        """What is known about a part, found out again only after a place inside it was decided."""
        known = self.known.setdefault(id(item), {})
        if what not in known:
            known[what] = find()
        return known[what]

    def identity(self, item: Any) -> Hashable:
        found: Hashable = self.note(item, "identity", lambda: _identity(self.plain(item)))
        return found

    def first_open(self, item: Any) -> int:
        """The number of the first open place inside ``item``."""
        if isinstance(item, Place):
            return item.number if item.way < 0 else self.first_open(item.ways[item.way])
        if not self.inside.get(id(item)):
            return SETTLED
        first: int = self.note(item, "open", lambda: min((self.first_open(part) for _, part in _parts(item)), default=SETTLED))
        return first

    def weigh(self, item: Any, schema: Any) -> Weight:
        """The errors that ``item`` has in every reading, and the first open place on which more depends.

        Where it is not worth knowing exactly, the first open place inside is named: that costs work, never a wrong answer.
        """
        self.steps += 1
        while isinstance(schema, dict) and schema.keys() == {"$ref"}:
            schema = self.resolve(schema["$ref"])
        if isinstance(schema, bool):
            return FINE if schema else BROKEN
        if isinstance(item, Place):
            return (0, item.number) if item.way < 0 else self.weigh(item.ways[item.way], schema)
        weight: Weight = self.note(item, id(schema), lambda: self._weight(item, schema))
        return weight

    def _weight(self, item: Any, schema: Mapping[str, Any]) -> Weight:
        first = self.first_open(item)
        if not self.inside.get(id(item)) or (first == SETTLED and WHOLE & schema.keys()):
            value = self.note(item, "plain", lambda: self.plain(item))
            return sum(1 for _ in self._errors(value, schema, "")), SETTLED
        return _all(self._weights(item, schema, first))

    def _weights(self, item: Any, schema: Mapping[str, Any], first: int) -> Iterator[Weight]:
        """The weight of every rule of ``schema`` for an object or a list with places inside."""
        yield from (self.weigh(item, target) for _, target in self._targets(schema))
        if "type" in schema and not any(_type_ok(kind, item) for kind in (schema["type"] if isinstance(schema["type"], list) else [schema["type"]])):
            yield BROKEN
            return
        yield from (self.weigh(item, part) for part in schema.get("allOf", []))
        for keyword in ("const", "enum"):
            if keyword in schema:
                pair = id(item), id(schema), keyword
                if pair not in self.among:  # the places inside have no say in it
                    self.among[pair] = _core(item) in map(_core, schema["enum"] if keyword == "enum" else [schema["const"]])
                yield (0, first) if self.among[pair] else BROKEN
        for key, most in (("anyOf", SETTLED), ("oneOf", 1)):
            if key in schema:
                yield _between([self.weigh(item, option) for option in schema[key]], 1, most)
        if "not" in schema:
            yield _when(self.weigh(item, schema["not"]), BROKEN)
        if "if" in schema:
            then, otherwise = (self.weigh(item, schema.get(key, True)) for key in ("then", "else"))
            yield _when(self.weigh(item, schema["if"]), then, otherwise)
        yield from self._weights_of_list(item, schema) if isinstance(item, list) else self._weights_of_object(item, schema)
        if "unevaluatedItems" in schema or "unevaluatedProperties" in schema:
            yield 0, first

    def _weights_of_list(self, item: list[Any], schema: Mapping[str, Any]) -> Iterator[Weight]:
        yield BROKEN if not schema.get("minItems", 0) <= len(item) <= schema.get("maxItems", SETTLED) else FINE
        yield from (self.weigh(part, sub) for index, part in enumerate(item) for sub in _below(schema, index, item))
        if "contains" in schema:
            yield _between([self.weigh(part, schema["contains"]) for part in item], schema.get("minContains", 1), schema.get("maxContains", SETTLED))
        if schema.get("uniqueItems"):
            settled = [self.identity(part) for part in item if self.first_open(part) == SETTLED]
            yield BROKEN if len(set(settled)) < len(settled) else (0, min(map(self.first_open, item), default=SETTLED))

    def _weights_of_object(self, item: dict[str, Any], schema: Mapping[str, Any]) -> Iterator[Weight]:
        def there(name: str) -> Weight:
            """Whether a property is there, has been left out, or may be either."""
            part = item.get(name, ABSENT)
            if not isinstance(part, Place) or ABSENT not in part.ways:
                return BROKEN if part is ABSENT else FINE
            return (0, part.number) if part.way < 0 else FINE if part.ways[part.way] is None else BROKEN

        yield from map(there, schema.get("required", []))
        if "minProperties" in schema or "maxProperties" in schema:
            yield _between(list(map(there, item)), schema.get("minProperties", 0), schema.get("maxProperties", SETTLED))
        for name, others in schema.get("dependentRequired", {}).items():
            yield from (_when(there(name), there(other)) for other in others)
        yield from (_when(there(name), self.weigh(item, sub)) for name, sub in schema.get("dependentSchemas", {}).items())
        if "propertyNames" in schema:
            yield from (_when(there(name), self.weigh(name, schema["propertyNames"])) for name in item)
        if schema.keys() & {"properties", "patternProperties", "additionalProperties"}:
            for name, part in item.items():
                null = isinstance(part, Place) and ABSENT in part.ways
                for sub in _below(schema, name, item):
                    # An open null that the schema allows is right in both readings; any other has to go.
                    yield _when(there(name), self.weigh(None if null else part, sub))


class Writer:
    """Writes values in the shape that a provider asks for; :class:`Reader` is the way back."""

    def __init__(self, plan: dict[str, Any]) -> None:
        self.plan = plan
        self.sent = Sent(plan)
        self.forms: dict[tuple[int, int], tuple[Any, int]] = {}  # of every part once: options in options would multiply

    def write(self, value: Any) -> tuple[Any, Error | None]:
        """The value in that shape, and the first error when the provider has no shape for it."""
        self.forms.clear()
        form = self.form(value, self.plan)[0]
        return form, next(self.sent.errors(form), None)

    def form(self, value: Any, node: dict[str, Any]) -> tuple[Any, int]:
        """The shape of ``value`` that fits ``node`` best, and the weight of what stands in it for properties that were left out."""
        if "$ref" in node:
            return self.form(value, self.sent.resolve(node["$ref"]))
        key = id(value), id(node)
        if key not in self.forms:
            self.forms[key] = self._form(value, node)
        return self.forms[key]

    def _form(self, value: Any, node: dict[str, Any]) -> tuple[Any, int]:
        if node.get("anyOf"):
            tried = [(*self.form(value, option), option) for option in node["anyOf"]]
            best = min(tried, key=lambda one: (sum(1 for _ in self.sent._errors(one[0], one[2], "")), one[1]))
            return best[:2]
        mark = node.get(MARK, {})
        parts: dict[Any, tuple[Any, int]] = {}
        if isinstance(value, list) and "items" in node:
            parts = {index: self.form(part, node["items"]) for index, part in enumerate(value)}
            return [form for form, _ in parts.values()], sum(filled for _, filled in parts.values())
        if not isinstance(value, dict):
            return value, 0
        if mark.get("map"):
            parts = {name: self.form(part, node["items"]["properties"]["value"]) for name, part in value.items()}
            return [{"key": name, "value": form} for name, (form, _) in parts.items()], sum(filled for _, filled in parts.values())
        for name, sub in node.get("properties", {}).items():
            if name in value:
                parts[name] = self.form(value[name], sub)
            elif name in mark.get("absent", {}):
                parts[name] = dict(mark["absent"][name]), 1
            elif name in mark.get("optional", ()):
                parts[name] = None, DOUBT if name in mark["nullable"] else 1
        parts.update({name: (part, 0) for name, part in value.items() if name not in parts})
        return {name: form for name, (form, _) in parts.items()}, sum(filled for _, filled in parts.values())
