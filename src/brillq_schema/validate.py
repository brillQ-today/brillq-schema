"""A JSON Schema validator (draft 2020-12 core and validation vocabularies), standard library only."""

from __future__ import annotations

import functools
import ipaddress
import math
import re
from collections.abc import Hashable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from typing import Any
from urllib.parse import unquote

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:[^\s]*")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HOSTNAME = re.compile(r"(?=.{1,253}\Z)([A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)(\.[0-9]+)?(Z|[+-]([01][0-9]|2[0-3]):[0-5][0-9])?", re.I)
_DURATION = re.compile(r"P(?!\Z)([0-9]+Y)?([0-9]+M)?([0-9]+W)?([0-9]+D)?(T(?=[0-9])([0-9]+H)?([0-9]+M)?([0-9]+(\.[0-9]+)?S)?)?")
_TYPES = ("null", "boolean", "integer", "number", "string", "array", "object")


@dataclass(frozen=True)
class Error:
    path: str
    message: str
    keyword: str

    def __str__(self) -> str:
        return f"{self.path or '$'}: {self.message}"


_PATTERN_PART = re.compile(r"\\[dDwW]|\\.|\(\?<(?=[A-Za-z_])|\[\^?|\]|\$", re.S)


@functools.lru_cache(maxsize=512)
def compile_pattern(pattern: str) -> re.Pattern[str]:
    """A JSON Schema pattern (the ECMAScript dialect) as a Python one.

    ``$`` matches only at the very end, ``\\d`` and ``\\w`` only ASCII, and
    named groups are written ``(?<name>...)``.
    """
    in_class = False

    def translate(match: re.Match[str]) -> str:
        nonlocal in_class
        part = match.group(0)
        if part[0] == "[":
            if in_class:
                return part.replace("[", r"\[")
            in_class = True
        elif part == "]":
            in_class = False
        elif part == "$" and not in_class:
            return r"\Z"
        elif part == "(?<" and not in_class:
            return "(?P<"
        elif part in (r"\d", r"\w"):
            inner = "0-9" if part == r"\d" else "A-Za-z0-9_"
            return inner if in_class else f"[{inner}]"
        elif part in (r"\D", r"\W") and not in_class:
            return "[^0-9]" if part == r"\D" else "[^A-Za-z0-9_]"
        return part

    try:
        return re.compile(_PATTERN_PART.sub(translate, pattern))
    except re.error as error:
        raise ValueError(f"the pattern {pattern!r} cannot be checked: {error}") from None


def _check_format(fmt: str, value: str) -> bool:
    try:
        if fmt == "date":
            return bool(_DATE.fullmatch(value) and date.fromisoformat(value))
        if fmt == "date-time":
            if not (value[10:11] in ("T", "t", " ") and _DATE.fullmatch(value[:10]) and _TIME.fullmatch(value[11:])
                    and re.search(r"([Zz]|[+-][0-9:]{5})\Z", value)):
                return False
            return bool(datetime.fromisoformat(value[:10]))
        if fmt == "time":
            return bool(_TIME.fullmatch(value))
        if fmt == "email":
            return bool(_EMAIL.fullmatch(value))
        if fmt in ("uri", "iri", "uri-reference"):
            return bool(_URI.fullmatch(value)) if fmt != "uri-reference" else not re.search(r"\s", value)
        if fmt == "uuid":
            return bool(_UUID.fullmatch(value))
        if fmt == "ipv4":
            ipaddress.IPv4Address(value)
            return True
        if fmt == "ipv6":
            ipaddress.IPv6Address(value)
            return "%" not in value
        if fmt in ("hostname", "idn-hostname"):
            return bool(_HOSTNAME.fullmatch(value))
        if fmt == "duration":
            return bool(_DURATION.fullmatch(value))
        if fmt == "regex":
            compile_pattern(value)
            return True
    except ValueError:
        return False
    return True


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
    if expected == "object":
        return isinstance(value, dict)
    raise ValueError(f"unknown type {expected!r} in the schema, expected one of {', '.join(_TYPES)}")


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


def resolve_pointer(root: Any, ref: str) -> Any:
    """The part of the schema that a local reference such as ``#/$defs/Name`` points to."""
    if ref != "#" and not ref.startswith("#/"):
        raise ValueError(f"only local references are supported, got {ref!r}")
    node = root
    for part in ref[2:].split("/") if ref != "#" else []:
        try:
            if isinstance(node, list):
                node = node[int(part)]
                continue
            plain = part.replace("~1", "/").replace("~0", "~")
            node = node[plain] if plain in node else node[unquote(plain)]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError(f"the reference {ref!r} points to nothing in the schema") from None
    return node


class Validator:
    def __init__(self, schema: Mapping[str, Any] | bool) -> None:
        self.root = schema
        self._following: set[tuple[str, int]] = set()
        self._answers: dict[tuple[int, int], tuple[bool, Any, Any]] = {}

    def resolve(self, ref: str) -> Any:
        return resolve_pointer(self.root, ref)

    def _follow(self, ref: str, value: Any, path: str) -> Iterator[Error]:
        step = (ref, id(value))
        if step in self._following:
            raise ValueError(f"the reference {ref!r} leads back to itself")
        self._following.add(step)
        try:
            yield from self._errors(value, self.resolve(ref), path)
        finally:
            self._following.discard(step)

    def errors(self, value: Any, schema: Any = None, path: str = "") -> Iterator[Error]:
        """Every way ``value`` breaks ``schema`` (by default the whole schema this validator was made for)."""
        self._answers.clear()
        yield from self._errors(value, self.root if schema is None else schema, path)

    def ok(self, value: Any, schema: Any = None) -> bool:
        return next(self.errors(value, schema), None) is None

    def _accepts(self, value: Any, schema: Any) -> bool:
        """Like ``ok``, but asks only once: nested options would otherwise take exponential time."""
        key = (id(value), id(schema))
        if key not in self._answers:
            answer = next(self._errors(value, schema, ""), None) is None
            self._answers[key] = (answer, value, schema)  # holding both keeps their ids from being used again
        return self._answers[key][0]

    def _errors(self, value: Any, schema: Any, path: str) -> Iterator[Error]:
        if schema is True or schema == {}:
            return
        if schema is False:
            yield Error(path, "no value is allowed here", "false")
            return
        if "$ref" in schema:
            yield from self._follow(schema["$ref"], value, path)
        if "type" in schema:
            types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(_type_ok(t, value) for t in types):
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
            yield Error(path, f"must have at least {schema['minLength']} characters", "minLength")
        if "maxLength" in schema and length > schema["maxLength"]:
            yield Error(path, f"must have at most {schema['maxLength']} characters", "maxLength")
        if "pattern" in schema and not compile_pattern(schema["pattern"]).search(value):
            yield Error(path, f"must match the pattern {schema['pattern']}", "pattern")
        if "format" in schema and not _check_format(schema["format"], value):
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
            yield Error(path, f"must have at least {schema['minItems']} items", "minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield Error(path, f"must have at most {schema['maxItems']} items", "maxItems")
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
                yield Error(path, f"{found} item(s) match contains, expected {wanted}", "contains")
        if "unevaluatedItems" in schema:
            done = self._evaluated_items(value, {**schema, "unevaluatedItems": None})
            for index in sorted(set(range(len(value))) - done):
                yield from self._unevaluated(value[index], schema["unevaluatedItems"], f"{path}[{index}]", "unevaluatedItems")

    def _object(self, value: dict[str, Any], schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        for name in schema.get("required", []):
            if name not in value:
                yield Error(f"{path}.{name}", "is required", "required")
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            yield Error(path, f"must have at least {schema['minProperties']} properties", "minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            yield Error(path, f"must have at most {schema['maxProperties']} properties", "maxProperties")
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
            done = self._evaluated_names(value, {**schema, "unevaluatedProperties": None})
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
        subs = [self.resolve(schema["$ref"])] if "$ref" in schema else []
        subs += schema.get("allOf", [])
        subs += [sub for key in ("anyOf", "oneOf") for sub in schema.get(key, []) if self._accepts(value, sub)]
        if "if" in schema:
            chosen = "then" if self._accepts(value, schema["if"]) else "else"
            subs += [schema[key] for key in (("if", chosen) if chosen == "then" else (chosen,)) if key in schema]
        if isinstance(value, dict):
            dependent = {**schema.get("dependencies", {}), **schema.get("dependentSchemas", {})}
            subs += [sub for name, sub in dependent.items() if name in value]
        yield from (sub for sub in subs if isinstance(sub, Mapping))

    def _evaluated_names(self, value: dict[str, Any], schema: Mapping[str, Any]) -> set[str]:
        if isinstance(schema.get("additionalProperties"), (dict, bool)) or \
                isinstance(schema.get("unevaluatedProperties"), (dict, bool)):
            return set(value)
        names = set(value) & set(schema.get("properties", {}))
        names |= {n for n in value for p in schema.get("patternProperties", {}) if compile_pattern(p).search(n)}
        return names.union(*(self._evaluated_names(value, sub) for sub in self._applied(value, schema)))

    def _evaluated_items(self, value: list[Any], schema: Mapping[str, Any]) -> set[int]:
        prefix, items = _array_parts(schema)
        if items is not None or isinstance(schema.get("unevaluatedItems"), (dict, bool)):
            return set(range(len(value)))
        done = set(range(min(len(prefix), len(value))))
        if "contains" in schema:
            done |= {i for i, item in enumerate(value) if self._accepts(item, schema["contains"])}
        return done.union(*(self._evaluated_items(value, sub) for sub in self._applied(value, schema)))


def _array_parts(schema: Mapping[str, Any]) -> tuple[list[Any], Any]:
    """The schemas of the first items and of the rest; older drafts give a list as ``items``."""
    items = schema.get("items")
    if isinstance(items, list):
        return items, schema.get("additionalItems")
    return schema.get("prefixItems", []), items


def validate(instance: Any, schema: Mapping[str, Any] | bool) -> list[Error]:
    """Every way ``instance`` breaks ``schema`` (an empty list when it is valid)."""
    return list(Validator(schema).errors(instance))
