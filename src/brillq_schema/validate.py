"""A JSON Schema validator (draft 2020-12 core and validation vocabularies), standard library only."""

from __future__ import annotations

import ipaddress
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URI = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[^\s]*$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*$")
_TIME = re.compile(r"^\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?$", re.I)
_DURATION = re.compile(r"^P(?!$)(\d+Y)?(\d+M)?(\d+W)?(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+(\.\d+)?S)?)?$")


@dataclass(frozen=True)
class Error:
    path: str
    message: str
    keyword: str

    def __str__(self) -> str:
        return f"{self.path or '$'}: {self.message}"


def _check_format(fmt: str, value: str) -> bool:
    try:
        if fmt == "date":
            date.fromisoformat(value)
            return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", value))
        if fmt == "date-time":
            if not re.match(r"^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$", value):
                return False
            datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
            return True
        if fmt == "time":
            return bool(_TIME.match(value))
        if fmt == "email":
            return bool(_EMAIL.match(value))
        if fmt in ("uri", "iri", "uri-reference"):
            return bool(_URI.match(value)) if fmt != "uri-reference" else " " not in value
        if fmt == "uuid":
            return bool(_UUID.match(value))
        if fmt == "ipv4":
            ipaddress.IPv4Address(value)
            return True
        if fmt == "ipv6":
            ipaddress.IPv6Address(value)
            return True
        if fmt in ("hostname", "idn-hostname"):
            return bool(_HOSTNAME.match(value))
        if fmt == "duration":
            return bool(_DURATION.match(value))
        if fmt == "regex":
            re.compile(value)
            return True
    except ValueError:
        return False
    return True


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
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_equal(a[k], b[k]) for k in a)
    return a == b


class Validator:
    def __init__(self, schema: Mapping[str, Any]) -> None:
        self.root = schema

    def resolve(self, ref: str) -> Any:
        if ref == "#":
            return self.root
        if not ref.startswith("#/"):
            raise ValueError(f"only local references are supported, got {ref!r}")
        node: Any = self.root
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            node = node[part]
        return node

    def errors(self, value: Any, schema: Any = None, path: str = "") -> Iterator[Error]:
        schema = self.root if schema is None else schema
        if schema is True or schema == {}:
            return
        if schema is False:
            yield Error(path, "no value is allowed here", "false")
            return
        if "$ref" in schema:
            yield from self.errors(value, self.resolve(schema["$ref"]), path)
        if "type" in schema:
            types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(_type_ok(t, value) for t in types):
                yield Error(path, f"expected {' or '.join(types)}, got {type(value).__name__}", "type")
                return
        if "enum" in schema and not any(_equal(value, option) for option in schema["enum"]):
            yield Error(path, f"must be one of {schema['enum']}", "enum")
        if "const" in schema and not _equal(value, schema["const"]):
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
                for error in self.errors(value, sub, path):
                    yield Error(error.path, f"{error.message} (allOf #{index})", error.keyword)
        if "anyOf" in schema and not any(self.ok(value, sub) for sub in schema["anyOf"]):
            yield Error(path, "matches none of the anyOf options", "anyOf")
        if "oneOf" in schema:
            matches = sum(1 for sub in schema["oneOf"] if self.ok(value, sub))
            if matches != 1:
                yield Error(path, f"matches {matches} of the oneOf options instead of exactly one", "oneOf")
        if "not" in schema and self.ok(value, schema["not"]):
            yield Error(path, "matches a schema it must not match", "not")
        if "if" in schema:
            branch = "then" if self.ok(value, schema["if"]) else "else"
            if branch in schema:
                yield from self.errors(value, schema[branch], path)

    def ok(self, value: Any, schema: Any) -> bool:
        return next(iter(self.errors(value, schema)), None) is None

    def _string(self, value: str, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        length = len(value)
        if "minLength" in schema and length < schema["minLength"]:
            yield Error(path, f"must have at least {schema['minLength']} characters", "minLength")
        if "maxLength" in schema and length > schema["maxLength"]:
            yield Error(path, f"must have at most {schema['maxLength']} characters", "maxLength")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            yield Error(path, f"must match the pattern {schema['pattern']}", "pattern")
        if "format" in schema and not _check_format(schema["format"], value):
            yield Error(path, f"is not a valid {schema['format']}", "format")

    def _number(self, value: float, schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if "minimum" in schema and value < schema["minimum"]:
            yield Error(path, f"must be at least {schema['minimum']}", "minimum")
        if "maximum" in schema and value > schema["maximum"]:
            yield Error(path, f"must be at most {schema['maximum']}", "maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            yield Error(path, f"must be greater than {schema['exclusiveMinimum']}", "exclusiveMinimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            yield Error(path, f"must be less than {schema['exclusiveMaximum']}", "exclusiveMaximum")
        if "multipleOf" in schema:
            quotient = value / schema["multipleOf"]
            if not math.isclose(quotient, round(quotient), rel_tol=0, abs_tol=1e-9):
                yield Error(path, f"must be a multiple of {schema['multipleOf']}", "multipleOf")

    def _array(self, value: list[Any], schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        if "minItems" in schema and len(value) < schema["minItems"]:
            yield Error(path, f"must have at least {schema['minItems']} items", "minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield Error(path, f"must have at most {schema['maxItems']} items", "maxItems")
        if schema.get("uniqueItems"):
            for i in range(len(value)):
                if any(_equal(value[i], value[j]) for j in range(i)):
                    yield Error(f"{path}[{i}]", "repeats an earlier item", "uniqueItems")
                    break
        prefix = schema.get("prefixItems", [])
        for index, sub in enumerate(prefix[: len(value)]):
            yield from self.errors(value[index], sub, f"{path}[{index}]")
        items = schema.get("items")
        if items is not None:
            for index in range(len(prefix), len(value)):
                yield from self.errors(value[index], items, f"{path}[{index}]")
        if "contains" in schema:
            found = sum(1 for item in value if self.ok(item, schema["contains"]))
            low, high = schema.get("minContains", 1), schema.get("maxContains")
            if found < low or (high is not None and found > high):
                yield Error(path, f"{found} item(s) match contains, expected at least {low}", "contains")

    def _object(self, value: dict[str, Any], schema: Mapping[str, Any], path: str) -> Iterator[Error]:
        for name in schema.get("required", []):
            if name not in value:
                yield Error(f"{path}.{name}", "is required", "required")
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            yield Error(path, f"must have at least {schema['minProperties']} properties", "minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            yield Error(path, f"must have at most {schema['maxProperties']} properties", "maxProperties")
        for name, dependants in schema.get("dependentRequired", {}).items():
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
                for error in self.errors(name, names, child):
                    yield Error(child, f"property name {error.message}", "propertyNames")
            matched = False
            if name in properties:
                matched = True
                yield from self.errors(item, properties[name], child)
            for pattern, sub in patterns.items():
                if re.search(pattern, name):
                    matched = True
                    yield from self.errors(item, sub, child)
            if not matched and "additionalProperties" in schema:
                extra = schema["additionalProperties"]
                if extra is False:
                    yield Error(child, "is not an allowed property", "additionalProperties")
                elif isinstance(extra, dict):
                    yield from self.errors(item, extra, child)


def validate(instance: Any, schema: Mapping[str, Any]) -> list[Error]:
    """Every way ``instance`` breaks ``schema`` (an empty list when it is valid)."""
    return list(Validator(schema).errors(instance))
