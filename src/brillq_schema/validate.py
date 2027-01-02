"""A JSON Schema validator (draft 2020-12 core, validation and format vocabularies), standard library only.

A ``$schema`` that names draft 4, 6, 7 or 2019-09 brings back the rules that were different then: identifiers,
references next to other keywords, items by position, exclusive bounds as flags, 1.0 as no integer. Keywords that
came later count in such a schema too: whoever wrote ``const`` into a draft 4 schema meant it.
"""

from __future__ import annotations

import math
from collections.abc import Generator, Hashable, Iterator, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from .formats import is_format
from .patterns import compile_pattern
from .references import References


@dataclass(frozen=True)
class Error:
    path: str
    message: str
    keyword: str

    def __str__(self) -> str:
        return f"{self.path or '$'}: {self.message}"


def counted(number: object, one: str, more: str) -> str:
    """``1 property`` or ``2 properties``."""
    return f"{number} {one if str(number) == '1' else more}"


def _is_finite(value: float) -> bool:
    return isinstance(value, int) or math.isfinite(value)  # an int may be too large for a float


def _type_ok(expected: str, value: Any) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and value.is_integer()
        )
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and _is_finite(value)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    return isinstance(value, dict)


def _identity(value: Any) -> Hashable:
    """A key that is the same exactly for values that JSON Schema calls equal (1 and 1.0, but not 1 and true)."""
    if isinstance(value, (bool, str)) or value is None:
        return type(value).__name__, value
    if isinstance(value, list):
        return "list", tuple(_identity(item) for item in value)
    if isinstance(value, dict):
        return "dict", frozenset((key, _identity(item)) for key, item in value.items())
    return "number", value


def equal(a: Any, b: Any) -> bool:
    return _identity(a) == _identity(b)


def is_multiple(value: float, step: float) -> bool:
    """Whether the decimal text of ``value`` is a multiple of ``step``, without rounding errors."""
    number, unit = (Fraction(x) if isinstance(x, int) else Fraction(str(x)) for x in (value, step))
    return number % unit == 0


class Validator:
    def __init__(self, schema: Mapping[str, Any] | bool) -> None:
        self.root = schema
        self.references = References(schema)
        self._scope: tuple[str, ...] = ()  # the base URIs passed on the way to the current schema, for dynamic references
        self._following: set[tuple[int, int, tuple[str, ...]]] = set()
        self._answers: dict[tuple[int, int, tuple[str, ...]], tuple[bool, Any, Any]] = {}
        self.steps = 0  # how often a part of a value was held against a part of the schema

    def resolve(self, ref: str, schema: Any = None) -> Any:
        """What a reference points to, seen from ``schema`` (by default from the root)."""
        return self.references.resolve(ref, schema)

    def _targets(self, schema: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
        if "$ref" in schema:
            yield schema["$ref"], self.resolve(schema["$ref"], schema)
        for key in ("$dynamicRef", "$recursiveRef"):
            if key in schema:
                yield schema[key], self.references.resolve_dynamic(schema[key], schema, self._scope)

    def _enter(self, schema: Any) -> tuple[str, ...]:
        """Add the resource of ``schema`` to the dynamic scope; returns the scope to go back to."""
        before = self._scope
        if self.references.has_dynamic and self.references.place(schema).base not in before:
            self._scope = (*before, self.references.place(schema).base)
        return before

    def _follow(self, ref: str, target: Any, value: Any, path: str) -> Iterator[Error]:
        step = (id(target), id(value), self._scope)
        if step in self._following:
            raise ValueError(f"the reference {ref!r} leads back to itself")
        self._following.add(step)
        try:
            yield from self._errors(value, target, path)
        finally:
            self._following.discard(step)

    def errors(self, value: Any, schema: Any = None, path: str = "") -> Iterator[Error]:
        """Every way ``value`` breaks ``schema`` (by default the whole schema this validator was made for)."""
        self._answers.clear()
        self._following.clear()
        self._scope = ()
        try:
            yield from self._errors(value, self.root if schema is None else schema, path)
        except RecursionError:
            raise ValueError("the value is nested too deeply to be checked") from None

    def ok(self, value: Any, schema: Any = None) -> bool:
        return next(self.errors(value, schema), None) is None

    def _accepts(self, value: Any, schema: Any) -> bool:
        """Like ``ok``, but asks only once: nested options would otherwise take exponential time."""
        scope = self._scope
        key = (id(value), id(schema), scope)
        if key not in self._answers:
            errors = self._errors(value, schema, "")
            answer = next(errors, None) is None
            errors.close()
            self._scope = scope
            self._answers[key] = (answer, value, schema)  # holding both keeps their ids from being used again
        return self._answers[key][0]

    def _errors(self, value: Any, schema: Any, path: str) -> Generator[Error, None, None]:
        self.steps += 1
        if schema is True or schema == {}:
            return
        if schema is False:
            yield Error(path, "no value is allowed here", "false")
            return
        before = self._enter(schema)
        for ref, target in self._targets(schema):
            yield from self._follow(ref, target, value, path)
        if not self.references.alone(schema):
            yield from self._keywords(value, schema, path)
        self._scope = before

    def _keywords(self, value: Any, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if "type" in schema:
            types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if isinstance(value, float) and self.references.place(schema).draft == 4:
                fits = _type_ok("number", value) and "number" in types  # there 1.0 is a number, but no integer
            else:
                fits = any(_type_ok(t, value) for t in types)
            if not fits:
                yield Error(path, f"expected {' or '.join(types)}, got {type(value).__name__}", "type")
                return
        if "enum" in schema and not any(equal(value, option) for option in schema["enum"]):
            yield Error(path, f"must be one of {schema['enum']}", "enum")
        if "const" in schema and not equal(value, schema["const"]):
            yield Error(path, f"must be {schema['const']!r}", "const")
        if isinstance(value, str):
            yield from self._string(value, schema, path)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            yield from self._number(value, schema, path)
        if isinstance(value, list):
            yield from self._array(value, schema, path)
        if isinstance(value, dict):
            yield from self._object(value, schema, path)
        for keyword in ("allOf",):
            for index, sub in enumerate(schema.get(keyword, [])):
                for error in self._errors(value, sub, path):
                    yield Error(error.path, f"{error.message} (allOf #{index})", error.keyword)
        if "anyOf" in schema and not any(self._accepts(value, sub) for sub in schema["anyOf"]):
            yield Error(path, "matches none of the anyOf options", "anyOf")
        if "oneOf" in schema:
            matches = sum(1 for sub in schema["oneOf"] if self._accepts(value, sub))
            if matches != 1:
                yield Error(path, f"matches {matches} of the oneOf options instead of exactly one", "oneOf")
        if "not" in schema and self._accepts(value, schema["not"]):
            yield Error(path, "matches a schema it must not match", "not")
        if "if" in schema:
            branch = "then" if self._accepts(value, schema["if"]) else "else"
            if branch in schema:
                yield from self._errors(value, schema[branch], path)

    def _string(self, value: str, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        length = len(value)
        if "minLength" in schema and length < schema["minLength"]:
            yield Error(path, f"must have at least {counted(schema['minLength'], 'character', 'characters')}", "minLength")
        if "maxLength" in schema and length > schema["maxLength"]:
            yield Error(path, f"must have at most {counted(schema['maxLength'], 'character', 'characters')}", "maxLength")
        if "pattern" in schema and not compile_pattern(schema["pattern"]).search(value):
            yield Error(path, f"must match the pattern {schema['pattern']}", "pattern")
        if "format" in schema and not is_format(schema["format"], value):
            yield Error(path, f"is not a valid {schema['format']}", "format")

    def _number(self, value: float, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if not _is_finite(value):
            yield Error(path, "must be a finite number", "type")
            return
        low, high = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
        if low is True and value == schema.get("minimum"):  # draft 4 wrote the exclusive bounds as flags
            yield Error(path, f"must be greater than {value}", "exclusiveMinimum")
        if high is True and value == schema.get("maximum"):
            yield Error(path, f"must be less than {value}", "exclusiveMaximum")
        if "minimum" in schema and value < schema["minimum"]:
            yield Error(path, f"must be at least {schema['minimum']}", "minimum")
        if "maximum" in schema and value > schema["maximum"]:
            yield Error(path, f"must be at most {schema['maximum']}", "maximum")
        if low is not None and not isinstance(low, bool) and value <= low:
            yield Error(path, f"must be greater than {low}", "exclusiveMinimum")
        if high is not None and not isinstance(high, bool) and value >= high:
            yield Error(path, f"must be less than {high}", "exclusiveMaximum")
        if "multipleOf" in schema and not is_multiple(value, schema["multipleOf"]):
            yield Error(path, f"must be a multiple of {schema['multipleOf']}", "multipleOf")

    def _array(self, value: list[Any], schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if "minItems" in schema and len(value) < schema["minItems"]:
            yield Error(path, f"must have at least {counted(schema['minItems'], 'item', 'items')}", "minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield Error(path, f"must have at most {counted(schema['maxItems'], 'item', 'items')}", "maxItems")
        if schema.get("uniqueItems"):
            seen: set[Hashable] = set()
            for i, item in enumerate(value):
                key = _identity(item)
                if key in seen:
                    yield Error(f"{path}[{i}]", "repeats an earlier item", "uniqueItems")
                    break
                seen.add(key)
        prefix, items = _array_parts(schema)
        for index, sub in enumerate(prefix[: len(value)]):
            yield from self._errors(value[index], sub, f"{path}[{index}]")
        if items is not None:
            for index in range(len(prefix), len(value)):
                yield from self._errors(value[index], items, f"{path}[{index}]")
        if "contains" in schema:
            found = sum(1 for item in value if self._accepts(item, schema["contains"]))
            low, high = schema.get("minContains", 1), schema.get("maxContains")
            if found < low or (high is not None and found > high):
                wanted = f"at least {low}" + (f" and at most {high}" if high is not None else "")
                yield Error(path, f"{counted(found, 'item matches', 'items match')} contains, expected {wanted}", "contains")
        if "unevaluatedItems" in schema:
            done = self._evaluated_items(value, schema, but="unevaluatedItems")
            for index in sorted(set(range(len(value))) - done):
                yield from self._unevaluated(value[index], schema["unevaluatedItems"], f"{path}[{index}]", "unevaluatedItems")

    def _object(self, value: dict[str, Any], schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        for name in schema.get("required", []):
            if name not in value:
                yield Error(f"{path}.{name}", "is required", "required")
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            yield Error(path, f"must have at least {counted(schema['minProperties'], 'property', 'properties')}", "minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            yield Error(path, f"must have at most {counted(schema['maxProperties'], 'property', 'properties')}", "maxProperties")
        for name, needed in {**schema.get("dependencies", {}), **schema.get("dependentSchemas", {})}.items():
            if name in value and not isinstance(needed, list):
                yield from self._errors(value, needed, path)
        listed = {name: names for name, names in schema.get("dependencies", {}).items() if isinstance(names, list)}
        for name, dependants in [*listed.items(), *schema.get("dependentRequired", {}).items()]:
            if name in value:
                for other in dependants:
                    if other not in value:
                        yield Error(f"{path}.{other}", f"is required when {name} is present", "dependentRequired")
        properties = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        names = schema.get("propertyNames")
        for name, item in value.items():
            child = f"{path}.{name}"
            if names is not None:
                for error in self._errors(name, names, child):
                    yield Error(child, f"property name {error.message}", "propertyNames")
            matched = False
            if name in properties:
                matched = True
                yield from self._errors(item, properties[name], child)
            for pattern, sub in patterns.items():
                if compile_pattern(pattern).search(name):
                    matched = True
                    yield from self._errors(item, sub, child)
            if not matched and "additionalProperties" in schema:
                extra = schema["additionalProperties"]
                if extra is False:
                    yield Error(child, "is not an allowed property", "additionalProperties")
                elif isinstance(extra, dict):
                    yield from self._errors(item, extra, child)
        if "unevaluatedProperties" in schema:
            done = self._evaluated_names(value, schema, but="unevaluatedProperties")
            for name in [n for n in value if n not in done]:
                yield from self._unevaluated(value[name], schema["unevaluatedProperties"], f"{path}.{name}",
                                             "unevaluatedProperties")

    def _unevaluated(self, item: Any, schema: Any, path: str, keyword: str) -> Iterator[Error]:
        if schema is False:
            yield Error(path, "is not covered by any part of the schema", keyword)
        else:
            yield from self._errors(item, schema, path)

    def _applied(self, value: Any, schema: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
        """The subschemas that apply to the same value and accept it."""
        subs = [target for _, target in self._targets(schema)]
        if not self.references.alone(schema):
            subs += schema.get("allOf", [])
            subs += [sub for key in ("anyOf", "oneOf") for sub in schema.get(key, []) if self._accepts(value, sub)]
            if "if" in schema:
                chosen = "then" if self._accepts(value, schema["if"]) else "else"
                subs += [schema[key] for key in (("if", chosen) if chosen == "then" else (chosen,)) if key in schema]
            if isinstance(value, dict):
                dependent = {**schema.get("dependencies", {}), **schema.get("dependentSchemas", {})}
                subs += [sub for name, sub in dependent.items() if name in value]
        yield from (sub for sub in subs if isinstance(sub, Mapping))

    def _evaluated_names(self, value: dict[str, Any], schema: Mapping[str, Any], but: str = "") -> set[str]:
        """The properties that ``schema`` covers, not counting the keyword ``but``."""
        own = {} if self.references.alone(schema) else schema
        if any(key in own and key != but for key in ("additionalProperties", "unevaluatedProperties")):
            return set(value)
        names = set(value) & set(own.get("properties", {}))
        names |= {n for n in value for p in own.get("patternProperties", {}) if compile_pattern(p).search(n)}
        before = self._enter(schema)
        for sub in self._applied(value, schema):
            names |= self._evaluated_names(value, sub)
        self._scope = before
        return names

    def _evaluated_items(self, value: list[Any], schema: Mapping[str, Any], but: str = "") -> set[int]:
        """The items that ``schema`` covers, not counting the keyword ``but``."""
        own = {} if self.references.alone(schema) else schema
        prefix, items = _array_parts(own)
        if items is not None or ("unevaluatedItems" in own and but != "unevaluatedItems"):
            return set(range(len(value)))
        done = set(range(min(len(prefix), len(value))))
        if "contains" in own:
            done |= {i for i, item in enumerate(value) if self._accepts(item, own["contains"])}
        before = self._enter(schema)
        for sub in self._applied(value, schema):
            done |= self._evaluated_items(value, sub)
        self._scope = before
        return done


def _array_parts(schema: Mapping[str, Any]) -> tuple[list[Any], Any]:
    """The schemas of the first items and of the rest; older drafts give a list as ``items``."""
    items = schema.get("items")
    if isinstance(items, list):
        return items, schema.get("additionalItems")
    return schema.get("prefixItems", []), items


def validate(instance: Any, schema: Mapping[str, Any] | bool) -> list[Error]:
    """Every way ``instance`` breaks ``schema`` (an empty list when it is valid)."""
    return list(Validator(schema).errors(instance))
