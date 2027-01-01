"""Writes a value in the shape that an adapted schema asks for, the way a model does that sees only this schema.

Nothing here comes from the library: the shape is read off the schema, and ``jsonschema`` says whether the result fits.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

import jsonschema

CHECKER = jsonschema.Draft202012Validator.FORMAT_CHECKER
OPENAPI_ONLY = ("nullable", "propertyOrdering", "example")
SIGN = "Stands for a property that is left out."  # how an option describes itself that is no value of the property


def as_json_schema(node: Any) -> Any:
    """A Gemini schema (OpenAPI 3.0 style) as JSON Schema: ``nullable`` becomes an option for null, and objects are closed.

    Gemini has no word for closed, but in no recorded answer does an object have a property that its schema does not list.
    """
    if not isinstance(node, dict):
        return node
    out = {key: value for key, value in node.items() if key not in OPENAPI_ONLY}
    if isinstance(out.get("properties"), dict):
        out["properties"] = {name: as_json_schema(sub) for name, sub in out["properties"].items()}
        out.setdefault("additionalProperties", False)
    for key in ("items", "additionalProperties"):
        out.update({key: as_json_schema(out[key])} if key in out else {})
    if isinstance(out.get("anyOf"), list):
        out["anyOf"] = [as_json_schema(option) for option in out["anyOf"]]
    return {"anyOf": [out, {"type": "null"}]} if node.get("nullable") is True else out


class Encoder:
    """Where a schema leaves a choice, the option is taken that says the same with the fewest properties left out."""

    def __init__(self, schema: dict[str, Any]) -> None:
        self.schema = schema
        self.validator = jsonschema.Draft202012Validator(schema, format_checker=CHECKER)

    def fits(self, value: Any) -> bool:
        return self.validator.is_valid(value)

    def write(self, value: Any) -> Any:
        return self._write(value, self.schema)[0]

    def reasons(self, value: Any) -> list[str]:
        """The keywords that the value breaks, looking inside anyOf at the option that comes closest."""
        return sorted(set(_leaves(self.validator.iter_errors(value))))

    def _follow(self, node: Any) -> Any:
        while isinstance(node, dict) and "$ref" in node:
            target: Any = self.schema
            for part in node["$ref"][2:].split("/") if node["$ref"] != "#" else []:
                target = target[part.replace("~1", "/").replace("~0", "~")]
            node = target
        return node

    def _write(self, value: Any, node: Any) -> tuple[Any, int]:
        """The value in the shape of ``node``, and how often something stands for a property that it does not have."""
        node = self._follow(node)
        if not isinstance(node, dict):
            return value, 0
        if "anyOf" in node:
            tried = []
            for option in node["anyOf"]:
                written, nulls = self._write(value, option)
                errors = list(self.validator.evolve(schema=option).iter_errors(written))
                tried.append((_distance(errors), nulls, written))
            _, nulls, written = min(tried, key=lambda one: one[:2], default=(0, 0, value))
            return written, nulls
        if isinstance(value, dict):
            pair = _pair(self._follow(node.get("items")))
            if pair is not None and "array" in _types(node):
                parts = {name: self._write(item, pair) for name, item in value.items()}
                return [{"key": name, "value": part} for name, (part, _) in parts.items()], sum(n for _, n in parts.values())
            properties, extra = node.get("properties", {}), node.get("additionalProperties")
            parts = {}
            for name, sub in properties.items():
                if name in value:
                    parts[name] = self._write(value[name], sub)
                elif name in node.get("required", []):
                    parts[name] = self._left_out(sub), 1
            parts.update({name: self._write(value[name], extra) for name in value if name not in properties})
            return {name: part for name, (part, _) in parts.items()}, sum(n for _, n in parts.values())
        if isinstance(value, list) and "items" in node:
            items = [self._write(item, node["items"]) for item in value]
            return [part for part, _ in items], sum(n for _, n in items)
        return value, 0

    def _left_out(self, node: Any) -> Any:
        """What leaves out a property that the schema demands: the option that says so of itself, or null."""
        for option in map(self._follow, node.get("anyOf", [])):
            if option.get("description") == SIGN:
                return {name: part["const"] for name, part in option["properties"].items()}
        return None


def _distance(errors: list[Any]) -> tuple[bool, bool, int]:
    """How far a value is from a schema: a value of another type is further away than any other mistake."""
    return bool(errors), any(error.validator == "type" and not error.path for error in errors), len(errors)


def _leaves(errors: Iterable[Any]) -> Iterator[str]:
    for error in errors:
        if error.validator == "anyOf" and error.context:
            options: dict[Any, list[Any]] = {}
            for inner in error.context:
                options.setdefault(inner.schema_path[0], []).append(inner)
            yield from _leaves(min(options.values(), key=_distance))
        else:
            yield str(error.validator)


def _types(node: dict[str, Any]) -> list[str]:
    kind = node.get("type", [])
    return kind if isinstance(kind, list) else [kind]


def _pair(entry: Any) -> Any:
    """The schema of the values, when the entries of a list are pairs of a key and a value."""
    if isinstance(entry, dict) and set(entry.get("properties", {})) == {"key", "value"} and "object" in _types(entry):
        return entry["properties"]["value"]
    return None


def same(a: Any, b: Any) -> bool:
    """Equality of JSON values: 1 and 1.0 are equal, 1 and true are not."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b and (type(a) is type(b) or (isinstance(a, (int, float)) and isinstance(b, (int, float))))


def nulls_added(original: Any, returned: Any) -> bool:
    """Whether the only difference is that properties missing in the original came back as null."""
    if isinstance(original, dict) and isinstance(returned, dict):
        return original.keys() <= returned.keys() and all(
            nulls_added(original[name], item) if name in original else item is None for name, item in returned.items())
    if isinstance(original, list) and isinstance(returned, list):
        return len(original) == len(returned) and all(nulls_added(x, y) for x, y in zip(original, returned))
    return same(original, returned)
