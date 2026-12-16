"""Adapting one JSON Schema to the rules of each model provider.

Rules (December 2026):

* OpenAI structured outputs and strict function calling: the root is an
  object, every property is required (optional ones become nullable),
  ``additionalProperties`` is false, and only these keywords are accepted:
  string ``minLength``, ``maxLength``, ``pattern``, ``format`` (date-time,
  time, date, duration, email, hostname, ipv4, ipv6, uuid); number
  ``multipleOf``, ``minimum``, ``maximum``, ``exclusiveMinimum``,
  ``exclusiveMaximum``; array ``minItems``, ``maxItems``; ``enum``, ``const``,
  ``anyOf``, ``$ref`` and ``$defs`` (recursion allowed). Limits: 5000
  properties, 10 levels of nesting, 1000 enum values, 120,000 characters of
  names and values.
* Anthropic structured outputs and strict tools (the rules applied by the
  official SDK): ``additionalProperties`` is false; ``type``, ``enum``,
  ``const``, ``anyOf``, ``allOf``, ``$ref``, ``$defs``, ``properties``,
  ``required``, ``items`` are kept; string formats date-time, time, date,
  duration, email, hostname, uri, ipv4, ipv6, uuid; ``minItems`` only 0 or 1.
* Gemini ``responseSchema`` (an OpenAPI 3.0 subset): no ``$ref`` (definitions
  are inlined), ``nullable`` instead of a null type, string-only ``enum``,
  no exclusive bounds or ``multipleOf``, ``propertyOrdering`` for key order.

Keywords a provider does not accept are not lost: they are written into the
description as plain instructions, and :meth:`Adapted.validate` checks the
answer against the full original schema.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .validate import Error, validate

PROVIDERS = ("openai", "anthropic", "gemini", "generic")
OPENAI_FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"}
ANTHROPIC_FORMATS = OPENAI_FORMATS | {"uri"}
GEMINI_FORMATS = {"string": {"date-time", "enum"}, "number": {"float", "double"}, "integer": {"int32", "int64"}}
SILENT = {"$schema", "$id", "$comment", "$anchor", "readOnly", "writeOnly", "deprecated", "contentEncoding",
          "contentMediaType", "unevaluatedItems"}
STRUCTURE = {"properties", "items", "prefixItems", "anyOf", "oneOf", "allOf", "not", "if", "then", "else",
             "additionalProperties", "patternProperties", "contains", "propertyNames", "dependentSchemas", "$defs"}
COMMON = {"type", "description", "title", "enum", "const"}
OPENAI_KEYS = COMMON | {"anyOf", "$ref", "$defs", "properties", "required", "additionalProperties", "items",
                        "minLength", "maxLength", "pattern", "format", "multipleOf", "maximum", "minimum",
                        "exclusiveMaximum", "exclusiveMinimum", "minItems", "maxItems"}
ANTHROPIC_KEYS = COMMON | {"anyOf", "allOf", "$ref", "$defs", "properties", "required", "additionalProperties",
                           "items", "format", "minItems"}
GEMINI_KEYS = COMMON | {"format", "nullable", "properties", "required", "items", "minItems", "maxItems",
                        "minLength", "maxLength", "pattern", "minimum", "maximum", "minProperties",
                        "maxProperties", "anyOf", "propertyOrdering", "default", "example",
                        "additionalProperties"}
OPENAI_LIMITS = {"properties": 5000, "depth": 10, "enum_values": 1000, "characters": 120_000}
MARK = "x-brillq-restore"


@dataclass
class Change:
    path: str
    keyword: str
    action: str  # described, removed, converted, added
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.path or '#'}: {self.keyword} {self.action}" + (f" ({self.detail})" if self.detail else "")


@dataclass
class Adapted:
    """A schema adapted for one provider, with everything needed to read the answer back."""

    provider: str
    schema: dict[str, Any]
    original: dict[str, Any]
    changes: list[Change] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    wrapped: bool = False
    markers: dict[int, dict[str, Any]] = field(default_factory=dict, repr=False)

    @property
    def ok(self) -> bool:
        return not self.problems

    def restore(self, data: Any) -> Any:
        """Turn a provider answer back into the shape of the original schema.

        Undoes the root wrapper, drops nulls that stand for omitted optional
        properties, and turns key/value lists back into objects.
        """
        value = _restore(data, self.schema, self.schema, self.markers, set())
        if self.wrapped and isinstance(value, dict):
            return value.get("value")
        return value

    def validate(self, data: Any, *, restored: bool = False) -> list[Error]:
        """Errors of the (restored) answer against the full original schema."""
        return validate(data if restored else self.restore(data), self.original)

    def parse(self, text: str) -> tuple[Any, list[Error]]:
        """Decode a JSON answer, restore it and validate it."""
        data = self.restore(json.loads(text))
        return data, validate(data, self.original)


# --------------------------------------------------------------------------- helpers

HINT = {
    "minLength": "at least {} characters",
    "maxLength": "at most {} characters",
    "pattern": "must match the regular expression {}",
    "format": "format {}",
    "minimum": "at least {}",
    "maximum": "at most {}",
    "exclusiveMinimum": "greater than {}",
    "exclusiveMaximum": "less than {}",
    "multipleOf": "a multiple of {}",
    "minItems": "at least {} items",
    "maxItems": "at most {} items",
    "minProperties": "at least {} properties",
    "maxProperties": "at most {} properties",
    "default": "default {}",
    "const": "always {}",
    "enum": "one of {}",
}


def _hint(keyword: str, value: Any) -> str | None:
    if keyword == "uniqueItems":
        return "items must be unique" if value else None
    if keyword == "examples" and isinstance(value, list):
        return "for example " + ", ".join(json.dumps(v, ensure_ascii=False) for v in value[:3])
    if keyword in ("pattern", "format"):
        return HINT[keyword].format(value)
    if keyword in HINT:
        return HINT[keyword].format(json.dumps(value, ensure_ascii=False))
    if keyword == "not":
        return "must not match " + json.dumps(value, ensure_ascii=False)
    return f"{keyword}: {json.dumps(value, ensure_ascii=False)}"


def _add_hints(node: dict[str, Any], hints: list[str]) -> None:
    hints = [h for h in hints if h]
    if not hints:
        return
    text = "Constraints: " + "; ".join(hints) + "."
    node["description"] = f"{node['description']} {text}" if node.get("description") else text


def _types(node: Mapping[str, Any]) -> list[str]:
    value = node.get("type")
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def _resolve(root: Mapping[str, Any], ref: str) -> dict[str, Any]:
    if ref == "#":
        return dict(root)
    if not ref.startswith("#/"):
        raise ValueError(f"only local references are supported, got {ref!r}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node


def _merge(target: dict[str, Any], other: Mapping[str, Any]) -> None:
    for key, value in other.items():
        if key == "properties" and isinstance(value, Mapping):
            target.setdefault("properties", {}).update(copy.deepcopy(dict(value)))
        elif key == "required":
            merged = list(target.get("required", []))
            merged += [name for name in value if name not in merged]
            target["required"] = merged
        elif key == "description" and target.get("description"):
            target["description"] = f"{target['description']} {value}"
        else:
            target.setdefault(key, copy.deepcopy(value))


def load_schema(schema: Any) -> dict[str, Any]:
    """A schema as a dict, from a dict, JSON text, or a class with ``model_json_schema`` (pydantic)."""
    if hasattr(schema, "model_json_schema"):
        schema = schema.model_json_schema()
    elif isinstance(schema, str):
        schema = json.loads(schema)
    data = copy.deepcopy(dict(schema))
    if "definitions" in data and "$defs" not in data:
        data["$defs"] = data.pop("definitions")
    text = json.dumps(data).replace('"#/definitions/', '"#/$defs/')
    return json.loads(text)


# --------------------------------------------------------------------------- the adapter


class _Adapter:
    def __init__(self, provider: str, root: dict[str, Any]) -> None:
        self.provider = provider
        self.root = root
        self.changes: list[Change] = []
        self.problems: list[str] = []
        self.expanding: list[str] = []

    @property
    def allowed(self) -> set[str]:
        return {"openai": OPENAI_KEYS, "anthropic": ANTHROPIC_KEYS, "gemini": GEMINI_KEYS}[self.provider]

    def note(self, path: str, keyword: str, action: str, detail: str = "") -> None:
        self.changes.append(Change(path, keyword, action, detail))

    def mark(self, node: dict[str, Any], **values: Any) -> None:
        node.setdefault(MARK, {}).update(values)

    def adapt(self, node: Any, path: str) -> Any:
        if not isinstance(node, dict):
            return node
        node = dict(node)
        if "$ref" in node:
            keep_description = self.provider == "anthropic"
            if self.provider == "gemini" or len(node) > 1 + ("description" in node and keep_description):
                ref = node.pop("$ref")
                if ref in self.expanding:
                    self.problems.append(f"{path or '#'}: recursive reference {ref} cannot be inlined for {self.provider}")
                    node.setdefault("type", "object")
                else:
                    self.expanding.append(ref)
                    resolved = self.adapt(copy.deepcopy(_resolve(self.root, ref)), path)
                    self.expanding.pop()
                    merged = dict(resolved)
                    merged.update({k: v for k, v in node.items() if k != "description"})
                    if node.get("description"):
                        merged["description"] = node["description"]
                    self.note(path, "$ref", "converted", f"inlined {ref}")
                    return self.adapt_siblings(merged, path) if len(node) else merged
            else:
                return node
        if "oneOf" in node:
            node["anyOf"] = node.pop("oneOf")
            self.note(path, "oneOf", "converted", "anyOf, which accepts more than one match")
        if "allOf" in node and self.provider != "anthropic":
            parts = node.pop("allOf")
            for part in parts:
                part = _resolve(self.root, part["$ref"]) if isinstance(part, dict) and "$ref" in part else part
                _merge(node, part)
            self.note(path, "allOf", "converted", f"merged {len(parts)} schemas")
        return self.adapt_siblings(node, path)

    def adapt_siblings(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        hints: list[str] = []
        types = _types(node)
        adapted_any_of = False
        if self.provider == "gemini":
            if isinstance(node.get("anyOf"), list):
                node["anyOf"] = [
                    sub if isinstance(sub, dict) and sub.get("type") == "null" else self.adapt(sub, f"{path}/anyOf/{i}")
                    for i, sub in enumerate(node["anyOf"])
                ]
                adapted_any_of = True
            self.gemini_types(node, path, hints)
            types = _types(node)
        if "format" in node:
            fmt = node["format"]
            ok = (
                fmt in OPENAI_FORMATS if self.provider == "openai" else
                fmt in ANTHROPIC_FORMATS if self.provider == "anthropic" else
                any(fmt in GEMINI_FORMATS.get(t, set()) for t in types)
            )
            if not ok:
                hints.append(_hint("format", node.pop("format")))
                self.note(path, "format", "described", str(fmt))
        if self.provider == "anthropic" and "minItems" in node and node["minItems"] not in (0, 1):
            hints.append(_hint("minItems", node.pop("minItems")))
            self.note(path, "minItems", "described")
        if self.provider == "anthropic" and "enum" in node and not all(
            v is None or isinstance(v, (str, int, float, bool)) for v in node["enum"]
        ):
            hints.append(_hint("enum", node.pop("enum")))
            self.note(path, "enum", "described", "only simple values are kept")
        for key in list(node):
            if key == MARK:
                continue
            if key in SILENT:
                node.pop(key)
                self.note(path, key, "removed")
            elif key not in self.allowed and key not in STRUCTURE:
                value = node.pop(key)
                if key == "examples" and self.provider == "gemini" and isinstance(value, list) and value:
                    node["example"] = value[0]
                    self.note(path, key, "converted", "example")
                    continue
                hints.append(_hint(key, value))
                self.note(path, key, "described")
        for key in ("properties", "patternProperties", "$defs", "dependentSchemas"):
            if isinstance(node.get(key), dict):
                node[key] = {name: self.adapt(sub, f"{path}/{key}/{name}") for name, sub in node[key].items()}
        for key in ("items", "not", "if", "then", "else", "contains", "propertyNames"):
            if isinstance(node.get(key), dict):
                node[key] = self.adapt(node[key], f"{path}/{key}")
        for key in ("anyOf", "allOf", "prefixItems"):
            if key == "anyOf" and adapted_any_of:
                continue
            if isinstance(node.get(key), list):
                node[key] = [self.adapt(sub, f"{path}/{key}/{i}") for i, sub in enumerate(node[key])]
        if isinstance(node.get("additionalProperties"), dict):
            node["additionalProperties"] = self.adapt(node["additionalProperties"], f"{path}/additionalProperties")
        for key in ("not", "if", "then", "else", "contains", "propertyNames", "patternProperties",
                    "dependentSchemas", "prefixItems"):
            if key in node and key not in self.allowed:
                hints.append(_hint(key, node.pop(key)))
                self.note(path, key, "described")
        if "allOf" in node and "allOf" not in self.allowed:
            node.pop("allOf")
        if "$defs" in node and path:
            self.root.setdefault("$defs", {}).update(node.pop("$defs"))
        elif "$defs" in node and self.provider == "gemini":
            node.pop("$defs")
        if "object" in types or "properties" in node:
            node = self.object(node, path, hints)
        _add_hints(node, hints)
        return node

    def gemini_types(self, node: dict[str, Any], path: str, hints: list[str]) -> None:
        types = _types(node)
        if "null" in types:
            others = [t for t in types if t != "null"]
            node["nullable"] = True
            if len(others) == 1:
                node["type"] = others[0]
            elif others:
                node.pop("type")
                node["anyOf"] = [{"type": t} for t in others]
            else:
                node.pop("type")
                self.problems.append(f"{path or '#'}: a value that is always null cannot be expressed for gemini")
            self.note(path, "type", "converted", "nullable")
        if "anyOf" in node:
            options = node["anyOf"]
            nulls = [o for o in options if isinstance(o, dict) and o.get("type") == "null"]
            if nulls:
                node["anyOf"] = [o for o in options if o not in nulls]
                node["nullable"] = True
                if len(node["anyOf"]) == 1:
                    only = node.pop("anyOf")[0]
                    for key, value in only.items():
                        node.setdefault(key, value)
                self.note(path, "anyOf", "converted", "null option became nullable")
        if "const" in node:
            value = node.pop("const")
            if isinstance(value, str):
                node["enum"] = [value]
                node.setdefault("type", "string")
                self.note(path, "const", "converted", "enum with one value")
            else:
                hints.append(_hint("const", value))
                self.note(path, "const", "described")
        if "enum" in node and not all(isinstance(v, str) for v in node["enum"] if v is not None):
            hints.append(_hint("enum", node.pop("enum")))
            self.note(path, "enum", "described", "gemini accepts only string enums")
        for key in ("exclusiveMinimum", "exclusiveMaximum", "multipleOf"):
            if key in node:
                hints.append(_hint(key, node.pop(key)))
                self.note(path, key, "described")

    def object(self, node: dict[str, Any], path: str, hints: list[str]) -> dict[str, Any]:
        properties = node.get("properties", {})
        extra = node.get("additionalProperties")
        if self.provider in ("openai", "anthropic"):
            if isinstance(extra, dict) and not properties:
                self.note(path, "additionalProperties", "converted", "map became a list of key and value pairs")
                entry = {"type": "object", "properties": {"key": {"type": "string"}, "value": extra},
                         "required": ["key", "value"], "additionalProperties": False}
                converted = {"type": "array", "items": entry}
                for key in ("description", "title"):
                    if key in node:
                        converted[key] = node[key]
                self.mark(converted, map=True)
                return converted
            if extra is not False:
                if extra is not None:
                    self.note(path, "additionalProperties", "converted", "extra properties are no longer allowed")
                node["additionalProperties"] = False
        if self.provider == "openai":
            required = set(node.get("required", []))
            optional = [name for name in properties if name not in required]
            already_nullable = {name for name in optional if _allows_null(properties[name])}
            for name in optional:
                properties[name] = _nullable(properties[name])
            if optional:
                self.note(path, "required", "converted", "optional properties became required and nullable: "
                          + ", ".join(optional))
                self.mark(node, optional=set(optional) - already_nullable)
            node["required"] = list(properties)
        if self.provider == "gemini" and len(properties) > 1 and "propertyOrdering" not in node:
            node["propertyOrdering"] = list(properties)
        if properties:
            node["properties"] = properties
        if node.get("type") is None and "anyOf" not in node:
            node["type"] = "object"
        return node


def _allows_null(schema: Any) -> bool:
    if not isinstance(schema, dict):
        return False
    if "null" in _types(schema) or schema.get("const", 0) is None:
        return True
    if None in schema.get("enum", [0]):
        return True
    return any(_allows_null(option) for option in schema.get("anyOf", []))


def _nullable(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return schema
    schema = dict(schema)
    if "$ref" in schema or "const" in schema:
        wrapper: dict[str, Any] = {}
        if "description" in schema:
            wrapper["description"] = schema.pop("description")
        wrapper["anyOf"] = [schema, {"type": "null"}]
        return wrapper
    if "anyOf" in schema:
        if not any(isinstance(o, dict) and o.get("type") == "null" for o in schema["anyOf"]):
            schema["anyOf"] = [*schema["anyOf"], {"type": "null"}]
        return schema
    if "type" in schema:
        types = _types(schema)
        if "null" not in types:
            schema["type"] = [*types, "null"]
        if "enum" in schema and None not in schema["enum"]:
            schema["enum"] = [*schema["enum"], None]
        return schema
    return {"anyOf": [schema, {"type": "null"}]}


def _count(schema: Any, depth: int = 0, seen: set[int] | None = None) -> dict[str, int]:
    seen = seen if seen is not None else set()
    totals = {"properties": 0, "depth": depth, "enum_values": 0, "characters": 0}
    if not isinstance(schema, dict) or id(schema) in seen:
        return totals
    seen.add(id(schema))
    props = schema.get("properties", {})
    totals["properties"] += len(props)
    totals["characters"] += sum(len(name) for name in props)
    if isinstance(schema.get("enum"), list):
        totals["enum_values"] += len(schema["enum"])
        totals["characters"] += sum(len(str(v)) for v in schema["enum"])
    if "const" in schema:
        totals["characters"] += len(str(schema["const"]))
    totals["characters"] += sum(len(name) for name in schema.get("$defs", {}))
    children = list(props.values())
    nested = 1 if props or "items" in schema else 0
    if isinstance(schema.get("items"), dict):
        children.append(schema["items"])
    children += [s for s in schema.get("anyOf", []) if isinstance(s, dict)]
    children += list(schema.get("$defs", {}).values())
    for child in children:
        sub = _count(child, depth + nested, seen)
        totals["properties"] += sub["properties"]
        totals["enum_values"] += sub["enum_values"]
        totals["characters"] += sub["characters"]
        totals["depth"] = max(totals["depth"], sub["depth"])
    return totals


def adapt(schema: Any, provider: str) -> Adapted:
    """Adapt ``schema`` (dict, JSON text or pydantic model) for ``provider``."""
    if provider not in PROVIDERS:
        raise ValueError(f"provider must be one of {PROVIDERS}")
    original = load_schema(schema)
    if provider == "generic":
        return Adapted(provider, copy.deepcopy(original), original)
    root = copy.deepcopy(original)
    wrapped = False
    if provider == "openai" and ("object" not in _types(root) or "anyOf" in root or "oneOf" in root) \
            and "properties" not in root:
        defs = root.pop("$defs", None)
        root = {"type": "object", "properties": {"value": root}, "required": ["value"]}
        if defs:
            root["$defs"] = defs
        wrapped = True
    adapter = _Adapter(provider, root)
    defs = root.pop("$defs", None)
    if defs:
        adapter.root["$defs"] = defs
        if provider != "gemini":
            adapter.root["$defs"] = {name: adapter.adapt(sub, f"/$defs/{name}") for name, sub in defs.items()}
    result = adapter.adapt({k: v for k, v in root.items() if k != "$defs"}, "")
    if provider != "gemini" and adapter.root.get("$defs"):
        result["$defs"] = adapter.root["$defs"]
    if wrapped:
        adapter.note("", "type", "converted", "the root was wrapped in an object with the property value")
    markers: dict[int, dict[str, Any]] = {}
    _collect(result, markers, set())
    if provider == "openai":
        counts = _count(result)
        for key, limit in OPENAI_LIMITS.items():
            if counts[key] > limit:
                adapter.problems.append(f"{key} {counts[key]} exceeds the OpenAI limit of {limit}")
    if provider == "gemini" and "$ref" in json.dumps(result):
        adapter.problems.append("a reference could not be inlined for gemini")
    return Adapted(provider, result, original, adapter.changes, adapter.problems, wrapped, markers)


def _collect(node: Any, markers: dict[int, dict[str, Any]], seen: set[int]) -> None:
    """Move the private restore markers out of the schema sent to the provider."""
    if isinstance(node, list):
        for item in node:
            _collect(item, markers, seen)
        return
    if not isinstance(node, dict) or id(node) in seen:
        return
    seen.add(id(node))
    if MARK in node:
        markers[id(node)] = node.pop(MARK)
    for value in node.values():
        _collect(value, markers, seen)


# --------------------------------------------------------------------------- restoring answers


def _restore(data: Any, schema: Any, root: dict[str, Any], markers: dict[int, dict[str, Any]],
             seen: set[tuple[int, int]]) -> Any:
    if not isinstance(schema, dict):
        return data
    if "$ref" in schema:
        schema = _resolve(root, schema["$ref"])
    marker = markers.get(id(schema), {})
    if marker.get("map") and isinstance(data, list):
        entry = schema.get("items", {}).get("properties", {}).get("value", {})
        return {str(item.get("key")): _restore(item.get("value"), entry, root, markers, seen)
                for item in data if isinstance(item, dict)}
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            resolved = _resolve(root, option["$ref"]) if isinstance(option, dict) and "$ref" in option else option
            if not validate(data, {**resolved, "$defs": root.get("$defs", {})}):
                return _restore(data, option, root, markers, seen)
        return data
    if isinstance(data, dict):
        properties = schema.get("properties", {})
        optional = marker.get("optional", set())
        out = {}
        for key, value in data.items():
            if key in optional and value is None:
                continue
            out[key] = _restore(value, properties.get(key, {}), root, markers, seen)
        return out
    if isinstance(data, list) and isinstance(schema.get("items"), dict):
        return [_restore(item, schema["items"], root, markers, seen) for item in data]
    return data


def as_tool(name: str, description: str, schema: Any, provider: str) -> tuple[dict[str, Any], Adapted]:
    """A tool definition for ``provider`` whose parameters follow ``schema``."""
    adapted = adapt(schema, provider)
    if provider == "openai":
        return {"type": "function", "name": name, "description": description,
                "parameters": adapted.schema, "strict": True}, adapted
    if provider == "anthropic":
        return {"name": name, "description": description, "input_schema": adapted.schema, "strict": True}, adapted
    if provider == "gemini":
        return {"name": name, "description": description, "parameters": adapted.schema}, adapted
    return {"name": name, "description": description, "parameters": adapted.schema}, adapted
