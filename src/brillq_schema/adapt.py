"""Adapting one JSON Schema to the rules of each model provider.

Rules (December 2026):

* OpenAI structured outputs and strict function calling: the root is an
  object, every object lists its ``properties``, every property is required
  (optional ones become nullable), ``additionalProperties`` is false, every
  schema names a type, and only these keywords are accepted: string
  ``minLength``, ``maxLength``, ``pattern`` (without looking around or back),
  ``format`` (date-time, time, date, duration, email, hostname, ipv4, ipv6,
  uuid); number ``multipleOf``, ``minimum``, ``maximum``,
  ``exclusiveMinimum``, ``exclusiveMaximum``; array ``minItems``,
  ``maxItems``; ``enum``, ``const``, ``anyOf``, ``$ref`` and ``$defs``
  (recursion allowed). Limits: 5000 properties and 10 levels of objects in
  the root and in each definition, 1000 enum values, 15,000 characters in one
  enum with more than 250 values, 120,000 characters of names and values.
  Characters are those of Unicode, and only strings have them; null is a value.
* Anthropic structured outputs and strict tools (the documented rules and
  those of the official SDK): ``additionalProperties`` is false; ``type``,
  ``anyOf``, ``$ref``, ``$defs``, ``properties``, ``required``, ``items`` are
  kept, and ``enum`` and ``const`` with simple values, but without a ``type``
  next to them; string formats date-time, time, date, duration, email,
  hostname, uri, ipv4, ipv6, uuid; ``minItems`` only 0 or 1; no recursion.
  Models up to version 5.5 take at most 24 optional properties and 16 with
  ``anyOf`` or several types in one request, and can refuse fewer as too
  complex; for later ones no number is published. Those models can also skip
  an optional property that stands before a required one, so the required
  ones come first.
* Gemini ``responseSchema`` (an OpenAPI 3.0 subset): every schema has one
  ``type`` or ``anyOf``; no ``$ref`` (definitions are inlined, so no
  recursion), no ``additionalProperties``, ``nullable`` instead of a null
  type, string-only ``enum``, no exclusive bounds or ``multipleOf``,
  every array names its ``items``, ``propertyOrdering`` for key order. No
  limits of size are published.

``validation/rules.py`` compares these rules with what the providers publish.

Each constraint ends in one of three ways. The provider enforces it, because
it stands in the adapted schema. Or it is written into the description as a
plain instruction, and :meth:`Adapted.validate` checks the answer against the
full original schema. Or the provider has no form for it, and ``problems``
names the place and the reason. Objects are closed: a property that the
original schema does not name cannot be given. Where the adapted schema
forbids more than that, ``changes`` or ``problems`` has a note.
"""

from __future__ import annotations

import copy
import itertools
import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from .patterns import looks_around
from .references import SCHEMA_LISTS, SCHEMA_MAPS, SCHEMA_VALUES, References
from .restore import MARK, Reader, Writer
from .validate import Error, Validator, counted, equal, is_multiple, validate

PROVIDERS = ("openai", "anthropic", "gemini", "generic")
OPENAI_FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"}
ANTHROPIC_FORMATS = OPENAI_FORMATS | {"uri"}
GEMINI_FORMATS = {"string": {"date-time", "enum"}, "number": {"float", "double"}, "integer": {"int32", "int64"}}
# Keywords that only serve references; they are followed and written as "#/$defs/Name".
IDENTIFIERS = {"$schema", "$id", "$anchor", "$dynamicAnchor", "$recursiveAnchor", "$defs", "definitions"}
SILENT = {"$comment", "readOnly", "writeOnly", "deprecated"}
# Keywords that say nothing about which values are valid.
ANNOTATIONS = SILENT | {"title", "description", "default", "examples", "discriminator"}
# Keywords that only make sense together; two different groups are not merged.
GROUPS: tuple[tuple[str, ...], ...] = (("if", "then", "else"), ("contains", "minContains", "maxContains"), ("prefixItems", "items"))
KEYWORD_TYPES = {
    "string": {"minLength", "maxLength", "pattern", "format", "contentEncoding", "contentMediaType"},
    "number": {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "format"},
    "array": {"items", "prefixItems", "minItems", "maxItems", "uniqueItems", "contains", "minContains",
              "maxContains", "unevaluatedItems"},
    "object": {"properties", "required", "additionalProperties", "patternProperties", "propertyNames",
               "minProperties", "maxProperties", "dependentRequired", "dependentSchemas", "unevaluatedProperties"},
}
FORBID_NOTHING: dict[str, tuple[Any, ...]] = {  # the values with which a keyword lets everything pass
    "minLength": (0,), "minItems": (0,), "minProperties": (0,), "uniqueItems": (False,), "required": ([],), "propertyNames": (True, {}),
    "patternProperties": ({},), "dependentRequired": ({},), "dependentSchemas": ({},), "additionalProperties": (True, {}),
    "unevaluatedProperties": (True, {}), "unevaluatedItems": (True, {})}
COMMON = {"type", "description", "title", "enum", "const"}
OPENAI_KEYS = COMMON | {"anyOf", "$ref", "$defs", "properties", "required", "additionalProperties", "items",
                        "minLength", "maxLength", "pattern", "format", "multipleOf", "maximum", "minimum",
                        "exclusiveMaximum", "exclusiveMinimum", "minItems", "maxItems"}
ANTHROPIC_KEYS = COMMON | {"anyOf", "allOf", "$ref", "$defs", "properties", "required", "additionalProperties",
                           "items", "format", "minItems"}
GEMINI_KEYS = COMMON | {"format", "nullable", "properties", "required", "items", "minItems", "maxItems",
                        "minLength", "maxLength", "pattern", "minimum", "maximum", "minProperties",
                        "maxProperties", "anyOf", "propertyOrdering", "default", "example"}
OPENAI_LIMITS = {"properties": 5000, "depth": 10, "enum_values": 1000, "characters": 120_000}
OPENAI_LONG_ENUM = {"values": 250, "characters": 15_000}  # an enum with more values has at most these characters
# Of the models up to version 5.5, for all strict schemas of one request together.
ANTHROPIC_EARLIER_LIMITS = {"optional": 24, "unions": 16}
ANTHROPIC_REFUSED = 13  # optional properties in one object, which two of these models refused as too complex in recorded requests
# References written out can multiply without end; a schema of this size is beyond what any provider takes.
MAX_PARTS = 20_000
MAX_READABLE = 200  # parts of one hint in a description; references beyond that are only named
ALSO = "x-brillq-also"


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
    warnings: list[str] = field(default_factory=list)  # what only some models of the provider refuse
    wrapped: bool = False
    limits: dict[str, tuple[int, int]] = field(default_factory=dict)  # what the schema uses of each limit, and the limit
    plan: dict[str, Any] = field(default_factory=dict, repr=False)  # how to read the answer back
    source: dict[str, Any] = field(default_factory=dict, repr=False)  # the original with every reference in $defs

    @property
    def ok(self) -> bool:
        return not self.problems

    def restore(self, data: Any) -> Any:
        """Turn a provider answer back into the shape of the original schema.

        Undoes the root wrapper, drops nulls that stand for omitted optional
        properties, and turns key/value lists back into objects. A list that
        repeats a key or has other entries is left as it is, so that
        validation reports it. A wrong answer comes back too: :meth:`parse`
        restores and checks.
        """
        if self.wrapped:
            if not isinstance(data, dict) or set(data) != {"value"}:
                return data
        elif not self.plan:
            return data
        value = Reader(self.plan, self.source).restore(data)
        return value["value"] if self.wrapped else value

    def write(self, value: Any) -> Any:
        """Turn a value of the original shape into the one the provider asks for: the opposite of :meth:`restore`.

        For examples in a prompt, and for earlier answers in a conversation. A value for which the provider's schema has
        no shape, such as an object with a property that it does not name, is a ``ValueError``.
        """
        if not self.plan:
            return value
        form, error = Writer(self.plan).write({"value": value} if self.wrapped else value)
        if error:
            raise ValueError(f"the schema for {self.provider} has no shape for this value: {error}")
        return form

    def validate(self, data: Any, *, restored: bool = False) -> list[Error]:
        """Errors of the (restored) answer against the full original schema."""
        return validate(data if restored else self.restore(data), self.original)

    def parse(self, answer: str | bytes | dict[str, Any] | list[Any]) -> tuple[Any, list[Error]]:
        """Restore and validate an answer: JSON text, or the arguments of a tool call that an SDK has decoded already."""
        data = self.restore(answer if isinstance(answer, (dict, list)) else json.loads(answer))
        return data, validate(data, self.original)


# --------------------------------------------------------------------------- helpers

HINT = {
    "pattern": "must match the regular expression {}",
    "format": "format {}",
    "minimum": "at least {}",
    "maximum": "at most {}",
    "exclusiveMinimum": "greater than {}",
    "exclusiveMaximum": "less than {}",
    "multipleOf": "a multiple of {}",
    "default": "default {}",
    "const": "always {}",
    "enum": "one of {}",
}
SIZES = {
    "minLength": ("at least", "character", "characters"),
    "maxLength": ("at most", "character", "characters"),
    "minItems": ("at least", "item", "items"),
    "maxItems": ("at most", "item", "items"),
    "minProperties": ("at least", "property", "properties"),
    "maxProperties": ("at most", "property", "properties"),
}


def _hint(keyword: str, value: Any) -> str:
    if keyword == "uniqueItems":
        return "items must be unique"
    if keyword == "examples" and isinstance(value, list):
        return "for example " + ", ".join(json.dumps(v, ensure_ascii=False) for v in value[:3])
    if keyword in ("pattern", "format"):
        return HINT[keyword].format(value)
    if keyword in HINT:
        return HINT[keyword].format(json.dumps(value, ensure_ascii=False))
    if keyword in SIZES:
        bound, one, more = SIZES[keyword]
        return f"{bound} {counted(json.dumps(value, ensure_ascii=False), one, more)}"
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


def _map_schemas(node: Mapping[str, Any], fn: Callable[[Any], Any]) -> dict[str, Any]:
    """A copy of the schema with ``fn`` applied to every direct subschema."""
    out = dict(node)
    for key in SCHEMA_MAPS:
        if isinstance(out.get(key), dict):
            out[key] = {name: fn(sub) for name, sub in out[key].items()}
    for key in SCHEMA_LISTS:
        if isinstance(out.get(key), list):
            out[key] = [fn(sub) for sub in out[key]]
    for key in SCHEMA_VALUES:
        if isinstance(out.get(key), (dict, bool)):
            out[key] = fn(out[key])
    return out


def _modern(node: dict[str, Any]) -> dict[str, Any]:
    """Keywords of older drafts written the way draft 2020-12 writes them."""
    if isinstance(node.get("items"), list):
        node["prefixItems"] = node.pop("items")
        if "additionalItems" in node:
            node["items"] = node.pop("additionalItems")
    node.pop("additionalItems", None)  # without a list of items it says nothing
    for key, nothing in (("uniqueItems", False), ("examples", [])):
        if node.get(key) == nothing:
            del node[key]
    if isinstance(node.get("dependencies"), dict):
        for name, needed in node.pop("dependencies").items():
            key = "dependentRequired" if isinstance(needed, list) else "dependentSchemas"
            node[key] = {**node.get(key, {}), name: needed}
    for flag, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
        if isinstance(node.get(flag), bool) and node.pop(flag) and bound in node:
            node[flag] = node.pop(bound)
    return node


def _collect_references(root: dict[str, Any], hoist_root: bool, changes: list[Change]) -> dict[str, Any]:
    """The schema with everything a reference points to directly in ``$defs``, wherever it was defined."""
    references = References(root)
    defs: dict[str, Any] = {}
    names: dict[int, str] = {} if hoist_root else {id(root): "#"}
    reserved = set(root.get("$defs", {}))

    def name_for(target: Any, ref: str) -> str:
        if id(target) not in names:
            document, _, fragment = ref.partition("#")
            last = unquote((fragment or document).split("/")[-1]).replace("~1", "/").replace("~0", "~") or "Root"
            name, number = last, 1
            if target is not root.get("$defs", {}).get(name):
                while name in reserved:
                    number += 1
                    name = f"{last}{number}"
                reserved.add(name)
            names[id(target)] = "#/$defs/" + name.replace("~", "~0").replace("/", "~1")
            defs[name] = {}
            defs[name] = convert(target)
        return names[id(target)]

    def convert(node: Any) -> Any:
        if not isinstance(node, dict):
            return node
        dropped = IDENTIFIERS | {MARK, ALSO} | ({"id"} if references.place(node).draft == 4 else set())
        kept = set(node)
        if references.alone(node):
            kept = ANNOTATIONS | {"$ref"}
            changes.extend(Change("", key, "removed", f"next to $ref {node['$ref']}, where drafts 4 to 7 ignore it")
                           for key in node if key not in kept | IDENTIFIERS | {"id"})
        out = _map_schemas(_modern({k: v for k, v in node.items() if k in kept and k not in dropped}), convert)
        if "$ref" in out:
            out["$ref"] = name_for(references.resolve(out["$ref"], node), out["$ref"])
        for ref in [out.pop(key) for key in ("$dynamicRef", "$recursiveRef") if key in out]:
            only = {"$ref": name_for(references.only_target(ref, node), ref)}
            out = {**out, **(only if "$ref" not in out else {"allOf": [*out.get("allOf", []), only]})}
        return out

    result: dict[str, Any] = convert(root)
    if defs:
        result["$defs"] = defs
    return result


def _references_in(node: Any, everywhere: bool) -> Iterator[str]:
    """The references that a value of ``node`` must follow; with ``everywhere`` also those for its properties and items."""
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"]
        parts = [sub for key in ("allOf", "anyOf", "oneOf") for sub in node.get(key, [])]
        if everywhere:
            parts += [*node.get("properties", {}).values(), *node.get("patternProperties", {}).values(),
                      *node.get("prefixItems", []), node.get("items"), node.get("additionalProperties")]
        for part in parts:
            yield from _references_in(part, everywhere)


def _loops(root: Mapping[str, Any], everywhere: bool) -> set[str]:
    """The references that lead back to themselves (and those on a way from one loop to another)."""
    schemas = {"#": {k: v for k, v in root.items() if k != "$defs"},
               **{"#/$defs/" + name.replace("~", "~0").replace("/", "~1"): schema for name, schema in root.get("$defs", {}).items()}}
    left = {ref: set(_references_in(schema, everywhere)) for ref, schema in schemas.items()}
    while True:
        reached = {target for targets in left.values() for target in targets}
        rest = {ref: targets & left.keys() for ref, targets in left.items() if ref in reached and targets & left.keys()}
        if len(rest) == len(left):
            return set(rest)
        left = rest


class _Contradiction(Exception):
    """Two schemas that no value can satisfy together."""


def _both(a: Any, b: Any) -> Any:
    """One schema for two that must both hold; merged when the adapter reaches it."""
    if a is False or b is False:
        return False
    if a in (True, {}) or a == b:
        return b
    return a if b in (True, {}) else {"allOf": [a, b]}


def _for_property(node: Mapping[str, Any], name: str) -> Any:
    if name in node.get("properties", {}):
        return node["properties"][name]
    return node.get("additionalProperties", True)


def _intersect(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """One schema that holds exactly when both hold. What cannot be merged is kept under ``ALSO``."""
    out = dict(a)
    rest = dict(b)
    also = [*out.pop(ALSO, []), *rest.pop(ALSO, [])]

    if {"patternProperties"} & (out.keys() | rest.keys()) and {"properties", "additionalProperties"} & out.keys() \
            and {"properties", "additionalProperties", "patternProperties"} & rest.keys():
        group = {key: rest.pop(key) for key in ("properties", "additionalProperties", "patternProperties") if key in rest}
        also.append(group)
    elif "properties" in rest or "additionalProperties" in rest:
        names = [*out.get("properties", {}), *(n for n in rest.get("properties", {}) if n not in out.get("properties", {}))]
        merged = {name: _both(_for_property(out, name), _for_property(rest, name)) for name in names}
        extra = _both(out.get("additionalProperties", True), rest.pop("additionalProperties", True))
        if rest.pop("properties", None) is not None or "properties" in out:
            out["properties"] = merged
        if extra is not True:
            out["additionalProperties"] = extra
    for group_keys in GROUPS:
        if group_keys[0] in rest or (group_keys[0] == "prefixItems" and "items" in rest):
            together = {key: rest.pop(key) for key in group_keys if key in rest}
            if not any(key in out for key in group_keys):
                out.update(together)
            elif "items" in together and "items" in out and "prefixItems" not in out and "prefixItems" not in together:
                out["items"] = _both(out["items"], together["items"])
            elif any(out.get(key) != together.get(key) for key in group_keys):
                also.append(together)
    for key, value in rest.items():
        if key not in out:
            out[key] = value
        elif out[key] == value and not isinstance(value, (bool, int)):
            continue
        elif key == "type":
            out["type"] = _common_types(_types(out), _types(rest))
        elif key == "enum":
            out["enum"] = [v for v in out["enum"] if any(equal(v, w) for w in value)]
            if not out["enum"]:
                raise _Contradiction
        elif key == "const":
            if not equal(out["const"], value):
                raise _Contradiction
        elif key == "required":
            out["required"] = [*out["required"], *(name for name in value if name not in out["required"])]
        elif key == "description":
            out["description"] = f"{out['description']} {value}"
        elif key.startswith("min") or key == "exclusiveMinimum":
            out[key] = max(out[key], value)
        elif key.startswith("max") or key == "exclusiveMaximum":
            out[key] = min(out[key], value)
        elif key == "multipleOf" and is_multiple(out[key], value):
            continue
        elif key == "multipleOf" and is_multiple(value, out[key]):
            out[key] = value
        elif key == "uniqueItems":
            out[key] = bool(out[key] or value)
        elif key not in ANNOTATIONS and out[key] != value:
            also.append({key: value})
    if also:
        out[ALSO] = also
    return out


def _common_types(a: list[str], b: list[str]) -> Any:
    common = [t for t in a if t in b or (t == "integer" and "number" in b)]
    common += [t for t in b if t not in common and t == "integer" and "number" in a]
    if not common:
        raise _Contradiction
    return common[0] if len(common) == 1 else common


def _is_null(schema: Any) -> bool:
    """Whether null is the only value that the schema allows."""
    return isinstance(schema, dict) and (
        _types(schema) == ["null"] or schema.get("const", ...) is None or all(value is None for value in schema.get("enum") or [...]))


def _union(options: list[Any]) -> Any:
    different: list[Any] = []
    for option in options:
        if option not in different:
            different.append(option)
    return different[0] if len(different) == 1 else {"anyOf": different}


def load_schema(schema: Any) -> dict[str, Any]:
    """A schema as a dict, from a dict, JSON text, or a class with ``model_json_schema`` (pydantic)."""
    if hasattr(schema, "model_json_schema"):
        schema = schema.model_json_schema()
    elif isinstance(schema, str):
        schema = json.loads(schema)
    if not isinstance(schema, Mapping):
        raise ValueError(f"the schema must be a JSON object, got {type(schema).__name__}")
    return copy.deepcopy(dict(schema))


# --------------------------------------------------------------------------- the adapter


class _Adapter:
    def __init__(self, provider: str, root: dict[str, Any], absent: str = "null") -> None:
        self.provider = provider
        self.root = root
        self.absent = ""  # the name of the definition that stands for a property that is left out
        if absent == "object" and provider == "openai":
            self.absent = next(word for word in ("absent" + "_" * number for number in itertools.count())
                               if f'"{word}":' not in json.dumps(root))
        self.source = Validator(root)
        self.changes: list[Change] = []
        self.problems: list[str] = []
        self.parts = 0
        self.recursive = _loops(root, everywhere=True)
        self.expanding: list[str] = ["#"]  # references whose content was merged into the schemas around the current one
        self.unfinished: list[str] = ["#"]  # references whose own definition is being adapted
        self.defs: dict[str, Any] = {}
        self.both: list[tuple[str, dict[str, Any]]] = []  # where a list and an object may stand, each of them empty
        for ref in sorted(_loops(root, everywhere=False)):
            raise ValueError(f"the reference {ref!r} leads back to itself")

    @property
    def allowed(self) -> set[str]:
        return {"openai": OPENAI_KEYS, "anthropic": ANTHROPIC_KEYS, "gemini": GEMINI_KEYS}[self.provider]

    def note(self, path: str, keyword: str, action: str, detail: str = "") -> None:
        self.changes.append(Change(path, keyword, action, detail))

    def problem(self, path: str, text: str) -> None:
        if self.parts <= MAX_PARTS:
            self.problems.append(f"{path or '#'}: {text}")

    def mark(self, node: dict[str, Any], **values: Any) -> None:
        node.setdefault(MARK, {}).update(values)

    def describe(self, node: dict[str, Any], key: str, path: str, hints: list[str], detail: str = "") -> None:
        """Move a keyword from the schema into the description."""
        hint = _hint(key, self.readable(node.pop(key)))
        if hint:
            hints.append(hint)
        self.note(path, key, "described", detail)

    def readable(self, value: Any) -> Any:
        """A part of a schema for a description, with its references written out as long as it stays short.

        Under a keyword that JSON Schema does not know, ``$ref`` need not lead anywhere: it is only named.
        """
        written = 0

        def write(value: Any, seen: tuple[str, ...]) -> Any:
            nonlocal written
            if isinstance(value, list):
                return [write(item, seen) for item in value]
            if not isinstance(value, dict):
                return value
            written += 1
            ref = value.get("$ref")
            if not isinstance(ref, str):
                return {k: write(v, seen) for k, v in value.items() if k != "$defs"}
            siblings = {k: v for k, v in value.items() if k != "$ref"}
            try:
                target = self.source.resolve(ref)
            except ValueError:
                target = None
            if ref in seen or written > MAX_READABLE or target is None:
                return {**siblings, "description": f"{'again ' if ref in seen else ''}a {ref.split('/')[-1]}"}
            return write({**target, **siblings} if isinstance(target, dict) else target, (*seen, ref))

        return write(value, ())

    # ------------------------------------------------------------------ references and allOf

    def reference(self, ref: str, path: str) -> dict[str, Any]:
        """A reference that stays in the schema; what it points to is adapted once."""
        if ref in self.unfinished and self.provider == "anthropic":
            self.problem(path, f"the recursive reference {ref} cannot be expressed for anthropic")
        if ref != "#":
            name = ref[len("#/$defs/"):].replace("~1", "/").replace("~0", "~")
            if name not in self.defs:
                self.defs[name] = {}
                before, self.expanding = self.expanding, [ref]
                self.unfinished.append(ref)
                adapted = self.adapt(self.root["$defs"][name], f"/$defs/{name}")
                self.defs[name] = adapted if isinstance(adapted, dict) else {}
                self.expanding = before
                self.unfinished.pop()
        return {"$ref": ref}

    def comes_back(self, ref: Any) -> bool:
        """Whether writing out the reference here would never end."""
        return ref in self.recursive and ref in self.expanding

    def flatten(self, node: Any, path: str, used: list[str]) -> dict[str, Any]:
        """The schema with its own ``$ref`` and ``allOf`` merged into it; ``used`` collects the references."""
        if node is False:
            raise _Contradiction
        if not isinstance(node, dict):
            return {}
        if "$ref" not in node and "allOf" not in node:
            return node
        merged: dict[str, Any] = dict(node)
        ref, parts = merged.pop("$ref", None), merged.pop("allOf", [])
        if ref is not None:
            if self.comes_back(ref):
                if self.provider != "openai":
                    self.problem(path, f"the recursive reference {ref} cannot be expressed for {self.provider}")
                    merged.setdefault("type", "object")
                    merged.setdefault("properties", {})
                else:
                    beside = {k: merged.pop(k) for k in list(merged) if k not in ANNOTATIONS}
                    merged.update({"anyOf": [{"$ref": ref}]}, **({ALSO: [beside]} if beside else {}))
            else:
                target = dict(self.flatten(self.source.resolve(ref), path, used))
                target.pop("$defs", None)  # of the root
                used.append(ref)
                for key in ("title", "description"):
                    if key in merged:
                        target.pop(key, None)
                self.note(path, "$ref", "converted", f"inlined {ref}")
                merged = _intersect(merged, target)
        for part in parts:
            merged = _intersect(merged, self.flatten(part, path, used))
        if parts:
            self.note(path, "allOf", "converted", f"merged {counted(len(parts), 'schema', 'schemas')}")
        return merged

    # ------------------------------------------------------------------ one schema

    def adapt(self, node: Any, path: str) -> Any:
        if node is True:
            node = {}
        if not isinstance(node, dict):
            return node
        if self.parts == MAX_PARTS:
            self.problem("", f"with its references written out the schema has more than {MAX_PARTS} parts")
        self.parts += 1
        if self.parts > MAX_PARTS:
            return {}
        if set(node) - ANNOTATIONS == {"allOf"} and len(node["allOf"]) == 1 and set(node["allOf"][0]) == {"$ref"}:
            node = {**{k: v for k, v in node.items() if k != "allOf"}, **node["allOf"][0]}
        if "$ref" in node and self.provider != "gemini":
            others = set(node) - {"$ref"}
            if not others or (self.provider == "anthropic" and others == {"description"}):
                return {**node, **self.reference(node["$ref"], path)}
        used: list[str] = []
        before = len(self.expanding)
        try:
            try:
                flat = dict(self.flatten(node, path, used))
                if "const" in flat and not any(equal(flat["const"], v) for v in flat.pop("enum", [flat["const"]])):
                    raise _Contradiction
            except _Contradiction:
                self.problem(path, "the parts of this schema contradict each other, so no value can satisfy it")
                flat = {k: v for k, v in node.items() if k not in ("$ref", "allOf")}
            self.expanding += used
            return self.adapt_flat(flat, path)
        finally:
            del self.expanding[before:]

    def adapt_flat(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        hints: list[str] = []
        if self.provider == "gemini" and _is_null(node):
            self.problem(path, "a value that is always null cannot be expressed for gemini")
            return {**{k: v for k, v in node.items() if k in ("title", "description")}, "nullable": True}
        if len(_types(node)) == 1:
            node["type"] = _types(node)[0]
        if "oneOf" in node:
            if "anyOf" in node:
                node[ALSO] = [*node.get(ALSO, []), {"oneOf": node.pop("oneOf")}]
            else:
                node["anyOf"] = node.pop("oneOf")
            self.note(path, "oneOf", "converted", "anyOf, which accepts more than one match")
        for part in node.pop(ALSO, []):
            hints.append("must also match " + json.dumps(self.readable(part), ensure_ascii=False))
            self.note(path, "allOf", "described", "a part that cannot be merged")
        node = self.closed_values(node, path, hints)
        if "anyOf" not in node:
            node = self.split_types(node, path)
        if "anyOf" in node:
            node = self.options(node, path, hints)
            self.keywords(node, path, hints, [])
            if self.provider == "gemini":
                node = self.null_option(node, path)
            _add_hints(node, hints)
            return node
        if self.provider == "gemini":
            self.gemini_types(node, path, hints)
        types = _types(node)
        if not types and not node.get("properties", True):
            del node["properties"]  # an empty list of properties says nothing, not even that the value is an object
        is_object = "object" in types or (not types and "properties" in node)
        extra = node.get("additionalProperties")
        if is_object and "patternProperties" in node and not node.get("properties"):
            node["additionalProperties"] = _union([*node["patternProperties"].values(),
                                                   *([extra] if isinstance(extra, dict) and extra else [])])
            if extra in (None, True, {}):
                self.note(path, "patternProperties", "converted", "keys that match no pattern are limited to the same schemas")
        required, raw_properties = node.get("required", []), node.get("properties", {})
        self.keywords(node, path, hints, types)
        self.children(node, path, hints)
        if is_object:
            node = self.object(node, path, hints, required, raw_properties)
        if not {"type", "enum", "const"} & set(node):
            self.problem(path, f"a value of any type cannot be expressed for {self.provider}")
        _add_hints(node, hints)
        return node

    def closed_values(self, node: dict[str, Any], path: str, hints: list[str]) -> dict[str, Any]:
        """``enum`` and ``const`` with the values that the keywords next to them allow, only simple ones, and their type."""
        key = "enum" if "enum" in node else "const"
        if key not in node or "anyOf" in node:
            return node
        beside = {k: v for k, v in node.items() if k not in ANNOTATIONS and k != key}
        values = node[key] if key == "enum" else [node[key]]
        fitting = [value for value in values if self.source.ok(value, beside)]
        if not fitting:
            self.problem(path, "the parts of this schema contradict each other, so no value can satisfy it")
        elif len(fitting) < len(values):
            node[key] = fitting
            self.note(path, key, "converted", "only the values that the keywords next to it allow")
        if any(isinstance(value, (dict, list)) for value in fitting):
            if self.provider != "gemini":
                self.describe(node, key, path, hints, "only simple values are kept")
        elif self.provider == "anthropic":
            for name in beside:
                del node[name]
                self.note(path, name, "removed", f"{key} already says it")
        elif fitting and not _types(node):
            node["type"] = _types_of(fitting)
            self.note(path, "type", "added", f"that of the values of {key}")
        return node

    def impossible(self, node: Any) -> bool:
        """Whether the parts of a schema contradict each other, so that no value can satisfy it."""
        changes, problems = len(self.changes), len(self.problems)
        try:
            return not self.possible(self.flatten(node, "", []))
        except _Contradiction:
            return True
        finally:
            del self.changes[changes:], self.problems[problems:]

    def possible(self, node: dict[str, Any]) -> bool:
        """Whether ``enum`` or ``const`` leaves a value that the keywords next to it allow."""
        values = node["enum"] if "enum" in node else [node["const"]] if "const" in node else None
        return values is None or any(self.source.ok(value, node) for value in values)

    def split_types(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        """Several types as options of ``anyOf``, where the provider cannot take them in one schema."""
        types = _types(node)
        others = [t for t in types if t != "null"]
        shapes = {"object", "array"} & set(others)
        if len(others) < 2 or (self.provider == "anthropic" and not shapes):
            return node
        shared = {k: v for k, v in node.items() if k in ANNOTATIONS}
        options = []
        for kind in types:
            family = "number" if kind == "integer" else kind
            foreign = {k for other, keys in KEYWORD_TYPES.items() if other != family for k in keys}
            foreign -= KEYWORD_TYPES.get(family, set())
            option = {k: v for k, v in node.items() if k not in ANNOTATIONS and k not in foreign}
            option["type"] = kind
            if "enum" in option:
                option["enum"] = [v for v in option["enum"] if Validator({"type": kind}).ok(v, {"type": kind})]
            if not self.possible(option):
                continue
            options.append({"type": "null"} if kind == "null" else option)
        self.note(path, "type", "converted", "one option for each type")
        return {**shared, "anyOf": options}

    def options(self, node: dict[str, Any], path: str, hints: list[str]) -> dict[str, Any]:
        """Adapt the options of ``anyOf``; constraints next to it move into every option."""
        base = {k: v for k, v in node.items() if k not in ANNOTATIONS and k != "anyOf"}
        out: dict[str, Any] = {k: v for k, v in node.items() if k in ANNOTATIONS}
        adapted: list[dict[str, Any]] = []
        for index, option in enumerate(node["anyOf"]):
            here = f"{path}/anyOf/{index}"
            before = len(self.expanding)
            changes = len(self.changes)
            if base and isinstance(option, dict) and self.comes_back(option.get("$ref")) and self.provider != "gemini":
                hints.append("must also match " + json.dumps(self.readable(base), ensure_ascii=False))
                self.note(path, "anyOf", "described", "constraints next to a recursive option")
            elif base:
                used: list[str] = []
                try:
                    flat = self.flatten(option, here, used)
                    merged = _intersect(base, flat)
                except _Contradiction:
                    continue
                if not self.possible(merged):
                    continue
                if merged == flat:
                    del self.changes[changes:]
                else:
                    option = merged
                    self.expanding += used
            if option is False:
                continue
            if self.provider == "gemini" and _is_null(option):
                if option.get("description"):
                    hints.append(f"null: {option['description']}")
                adapted.append({"type": "null"})
            else:
                adapted.append(self.adapt(option, here))
            del self.expanding[before:]
        if not adapted:
            self.problem(path, "no value can satisfy any option of anyOf")
        elif base and len(node["anyOf"]) > 0:
            self.note(path, "anyOf", "converted", "the constraints next to it moved into every option")
        out["anyOf"] = adapted
        if self.source.ok([], node) and self.source.ok({}, node):
            self.both.append((path, out))
        return out

    def null_option(self, node: dict[str, Any], path: str) -> dict[str, Any]:
        """``nullable`` for a null option; when one other option is left, it takes the place of ``anyOf``."""
        left = [option for option in node["anyOf"] if option != {"type": "null"}]
        if len(left) == len(node["anyOf"]):
            return node
        self.note(path, "anyOf", "converted", "null option became nullable")
        if not left:
            self.problem(path, "a value that is always null cannot be expressed for gemini")
        node["nullable"] = True
        node["anyOf"] = left
        if len(left) != 1:
            return node
        around = {k: v for k, v in node.items() if k != "anyOf"}
        texts = [part["description"] for part in (around, left[0]) if part.get("description")]
        return {**left[0], **around, **({"description": " ".join(texts)} if texts else {})}

    def keywords(self, node: dict[str, Any], path: str, hints: list[str], types: list[str]) -> None:
        """Remove or describe every keyword that the provider does not accept."""
        families = {"number" if kind == "integer" else kind for kind in types}
        useful = {key for family in families for key in KEYWORD_TYPES.get(family, ())}
        for key in [k for k in node if types and k not in useful and any(k in keys for keys in KEYWORD_TYPES.values())]:
            node.pop(key)
            self.note(path, key, "removed", f"it has no effect on type {' or '.join(types)}")
        if "format" in node:
            fmt = node["format"]
            ok = (
                fmt in OPENAI_FORMATS if self.provider == "openai" else
                fmt in ANTHROPIC_FORMATS if self.provider == "anthropic" else
                any(fmt in GEMINI_FORMATS.get(t, set()) for t in types)
            )
            if not ok:
                self.describe(node, "format", path, hints, str(fmt))
        if "pattern" in node and looks_around(node["pattern"]):
            self.describe(node, "pattern", path, hints, "it looks around or back")
        if self.provider == "anthropic" and "minItems" in node and node["minItems"] not in (0, 1):
            self.describe(node, "minItems", path, hints)
        if "prefixItems" in node:
            self.tuple_items(node, path)
        elif node.get("items") is False:
            node.pop("items")
            node["maxItems"] = 0
            self.note(path, "items", "converted", "an array that is always empty")
        is_object = "object" in types or "properties" in node
        for key in list(node):
            if key == MARK or key in self.allowed or (key == "additionalProperties" and is_object):
                continue
            if key in SILENT or node[key] in FORBID_NOTHING.get(key, ()):
                node.pop(key)
                self.note(path, key, "removed", "" if key in SILENT else "it forbids nothing")
            elif key == "examples" and self.provider == "gemini" and isinstance(node[key], list) and node[key]:
                node["example"] = node.pop(key)[0]
                self.note(path, key, "converted", "example")
            else:
                self.describe(node, key, path, hints)

    def tuple_items(self, node: dict[str, Any], path: str) -> None:
        """Items by position become one schema for all items; the positions are described."""
        first, rest = node["prefixItems"], node.get("items")
        if rest is False:
            node["maxItems"] = min(node.get("maxItems", len(first)), len(first))
        elif not isinstance(rest, dict) and node.get("maxItems", len(first) + 1) > len(first):
            self.note(path, "items", "converted", "items after the listed ones are limited to the same schemas")
        possible = [sub for sub in [*first, rest] if isinstance(sub, dict) and sub]
        node.pop("items", None)
        if True not in first and {} not in first and possible:
            node["items"] = _union(possible)

    def children(self, node: dict[str, Any], path: str, hints: list[str]) -> None:
        if isinstance(node.get("properties"), dict):
            adapted = {}
            for name, sub in node["properties"].items():
                if sub is False or (name not in node.get("required", []) and self.impossible(sub)):
                    hints.append(f"never give {name}")
                    self.note(f"{path}/properties/{name}", "properties", "removed", "no value is allowed")
                else:
                    adapted[name] = self.adapt(sub, f"{path}/properties/{name}")
            node["properties"] = adapted
        for key in ("items", "additionalProperties"):
            if isinstance(node.get(key), dict) and node[key] and not (key != "items" and node.get("properties")):
                node[key] = self.adapt(node[key], f"{path}/{key}")
        if "array" in _types(node) and node.get("items", True) in (True, {}):
            if node.pop("items", None) is not None:
                self.note(path, "items", "removed", "items of any type")
            if node.get("maxItems") == 0 and self.provider != "anthropic":
                node["items"] = {"type": "string"}  # must be there, although no item will ever follow it
            elif self.provider != "anthropic":
                self.problem(path, f"an array with items of any type cannot be expressed for {self.provider}")

    def gemini_types(self, node: dict[str, Any], path: str, hints: list[str]) -> None:
        types = _types(node)
        if "null" in types:
            node["nullable"] = True
            node["type"] = next(kind for kind in types if kind != "null")
            self.note(path, "type", "converted", "nullable")
        if "const" in node:
            value = node["const"]
            if isinstance(value, str):
                node["enum"] = [node.pop("const")]
                self.note(path, "const", "converted", "enum with one value")
            else:
                self.describe(node, "const", path, hints)
        if "enum" in node:
            values = [v for v in node["enum"] if v is not None]
            if values and all(isinstance(v, str) for v in values):
                node["enum"] = values
            else:
                self.describe(node, "enum", path, hints, "gemini accepts only string enums")
        for key in ("exclusiveMinimum", "exclusiveMaximum", "multipleOf"):
            if key in node:
                self.describe(node, key, path, hints)

    def object(self, node: dict[str, Any], path: str, hints: list[str], required: list[str],
               raw: dict[str, Any]) -> dict[str, Any]:
        properties = node.get("properties", {})
        extra = node.pop("additionalProperties", None)
        if node.get("type") is None:
            node["type"] = "object"
            self.note(path, "type", "added", "only an object is allowed, because the schema lists properties")
        if isinstance(extra, dict) and extra and not properties:
            return self.key_value_list(node, extra, path, hints, required)
        if "properties" not in node and extra is not False:
            self.problem(path, f"an object with arbitrary properties cannot be expressed for {self.provider}")
        if extra not in (None, False):
            self.note(path, "additionalProperties", "converted", "extra properties are no longer allowed")
        if self.provider == "gemini":
            if extra is False:
                self.note(path, "additionalProperties", "removed")
        else:
            node["additionalProperties"] = False
            node.setdefault("properties", properties)
        for name in required:
            if name not in properties:
                self.problem(path, f"the required property {name} is not listed in properties")
        if self.provider == "openai":
            optional = [name for name in properties if name not in required]
            nullable = [name for name in optional if self.source.ok(None, raw[name])]
            if optional:
                self.optional(node, path, optional, nullable)
            node["required"] = list(properties)
        if self.provider == "anthropic":
            last = max((index for index, name in enumerate(properties) if name in required), default=0)
            early = [name for name in [*properties][:last] if name not in required]
            if early:
                node["properties"] = {name: properties[name] for name in sorted(properties, key=lambda name: name not in required)}
                self.note(path, "properties", "converted", "optional properties moved behind the required ones: " + ", ".join(early))
        if self.provider == "gemini" and len(properties) > 1 and "propertyOrdering" not in node:
            node["propertyOrdering"] = list(properties)
        return node

    def optional(self, node: dict[str, Any], path: str, names: list[str], nullable: list[str]) -> None:
        """A form for optional properties where every property is required; ``nullable`` are those that may be null as well."""
        properties = node["properties"]
        if not self.absent:
            properties.update({name: _nullable(properties[name]) for name in names})
            self.note(path, "required", "converted", "optional properties became required and nullable: " + ", ".join(names))
            if nullable:
                self.note(path, "required", "converted", "null can mean null or left out: " + ", ".join(nullable))
            self.mark(node, optional=names, nullable=nullable)
            return
        sign = {self.absent: True}
        self.defs[self.absent] = {"type": "object", "description": "Stands for a property that is left out.",
                                  "properties": {self.absent: {"type": "boolean", "const": True}},
                                  "required": [self.absent], "additionalProperties": False}
        properties.update({name: _or(properties[name], {"$ref": f"#/$defs/{self.absent}"}) for name in names})
        self.note(path, "required", "converted", f"optional properties became required, {json.dumps(sign)} leaves one out: " + ", ".join(names))
        self.mark(node, absent=dict.fromkeys(names, sign))

    def key_value_list(self, node: dict[str, Any], values: Any, path: str, hints: list[str],
                       required: list[str]) -> dict[str, Any]:
        self.note(path, "additionalProperties", "converted", "map became a list of key and value pairs")
        entry = {"type": "object", "properties": {"key": {"type": "string"}, "value": values}, "required": ["key", "value"],
                 **({"propertyOrdering": ["key", "value"]} if self.provider == "gemini" else {"additionalProperties": False})}
        converted = {"type": ["array", "null"] if "null" in _types(node) else "array", "items": entry}
        for bound, items in (("minProperties", "minItems"), ("maxProperties", "maxItems")):
            if bound in node:  # every pair is one property
                converted[items] = node.pop(bound)
        if required:
            hints.append("must contain the keys " + ", ".join(required))
            self.note(path, "required", "described")
        for key, value in node.items():
            if key not in ("type", "properties", "required"):
                converted[key] = value
        self.mark(converted, map=True)
        return converted


def _types_of(values: list[Any]) -> Any:
    """The ``type`` for a list of simple values: one name, or several."""
    kinds = {kind: Validator({"type": kind}) for kind in ("string", "boolean", "integer", "number", "null")}
    first = (next((kind for kind, validator in kinds.items() if validator.ok(value, {"type": kind})), "") for value in values)
    found = [kind for kind in dict.fromkeys(first) if kind]
    if "number" in found and "integer" in found:  # an integer is a number too
        found.remove("integer")
    return found[0] if len(found) == 1 else found


def _nullable(schema: Any) -> Any:
    """The schema with null allowed; next to ``enum`` as an option of its own, so that it is not one more value."""
    if not isinstance(schema, dict):
        return schema
    types = _types(schema)
    if _is_null(schema) or (None in schema.get("enum", ()) and "null" in types):
        return schema
    if "anyOf" in schema and any(_is_null(option) for option in schema["anyOf"]):
        return schema
    if types and not {"anyOf", "const", "enum"} & set(schema):
        return schema if "null" in types else {**schema, "type": [*types, "null"]}
    return _or(schema, {"type": "null"})


def _or(schema: dict[str, Any], option: dict[str, Any]) -> dict[str, Any]:
    """The schema with one more option; the description stays around both."""
    if "anyOf" in schema:
        return {**schema, "anyOf": [*schema["anyOf"], option]}
    around = {key: value for key, value in schema.items() if key == "description"}
    return {**around, "anyOf": [{key: value for key, value in schema.items() if key != "description"}, option]}


def _sizes(schema: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    """How much the schema uses of each size that OpenAI limits, and every enum that is too long.

    Properties and levels of objects count apart for the root and for each definition.
    """
    definitions = schema.get("$defs", {})
    most = {"properties": 0, "depth": 0, "enum_values": 0, "characters": sum(len(name) for name in definitions)}
    too_long = []
    for start, part in (("", schema), *((f"/$defs/{name}", part) for name, part in definitions.items())):
        properties = 0
        waiting = [(start, part, 0)]
        while waiting:
            path, node, depth = waiting.pop()
            if not isinstance(node, dict):
                continue
            listed = node.get("properties", {})
            depth += "properties" in node
            properties += len(listed)
            values = node.get("enum", [])
            characters = sum(len(value) for value in values if isinstance(value, str))
            if len(values) > OPENAI_LONG_ENUM["values"] and characters > OPENAI_LONG_ENUM["characters"]:
                too_long.append(f"{path or '#'}: enum with {len(values)} values and {characters} characters exceeds the OpenAI limit of "
                                f"{OPENAI_LONG_ENUM['characters']} characters for more than {OPENAI_LONG_ENUM['values']} values")
            const = node.get("const")
            most["depth"] = max(most["depth"], depth)
            most["enum_values"] += len(values)
            most["characters"] += characters + sum(len(name) for name in listed) + (len(const) if isinstance(const, str) else 0)
            waiting += [(f"{path}/properties/{name}", child, depth) for name, child in listed.items()]
            waiting += [(f"{path}/anyOf/{index}", child, depth) for index, child in enumerate(node.get("anyOf", []))]
            waiting.append((f"{path}/items", node.get("items"), depth))
        most["properties"] = max(most["properties"], properties)
    return most, too_long


def _choices(schema: dict[str, Any]) -> dict[str, int]:
    """How many choices the schema leaves open, which Anthropic limits for its earlier models; ``most`` are the optional
    properties of one object."""
    counts = {"optional": 0, "unions": 0, "most": 0}
    waiting: list[Any] = [schema, *schema.get("$defs", {}).values()]
    while waiting:
        node = waiting.pop()
        if isinstance(node, dict):
            listed = node.get("properties", {})
            optional = len(listed.keys() - set(node.get("required", [])))
            counts["optional"] += optional
            counts["most"] = max(counts["most"], optional)
            counts["unions"] += sum("anyOf" in one or isinstance(one.get("type"), list) for one in listed.values())
            waiting += [*listed.values(), node.get("items"), *node.get("anyOf", [])]
    return counts


def _is_plain_object(root: Mapping[str, Any]) -> bool:
    """Whether the adapted root is an object with named properties, as OpenAI and tool parameters need."""
    if {"$ref", "anyOf", "oneOf"} & set(root) or _types(root) not in ([], ["object"]):
        return False
    if _types(root) == [] and not root.get("properties"):
        return False
    is_map = isinstance(root.get("additionalProperties"), dict) or "patternProperties" in root
    return bool(root.get("properties")) or not is_map


def adapt(schema: Any, provider: str, *, absent: str = "null") -> Adapted:
    """Adapt ``schema`` (dict, JSON text or pydantic model) for ``provider``.

    OpenAI demands every property, so null stands for one that is left out. Where the schema allows null as well, the two
    look the same. With ``absent="object"`` the model writes ``{"absent": true}`` for a property that it leaves out, and
    null always means null. The other providers have optional properties, so for them it changes nothing.
    """
    return _adapt(schema, provider, provider == "openai", absent)


def _adapt(schema: Any, provider: str, object_root: bool, absent: str) -> Adapted:
    for name, value, known in (("provider", provider, PROVIDERS), ("absent", absent, ("null", "object"))):
        if value not in known:
            raise ValueError(f"{name} must be one of {known}")
    try:
        return _adapted(load_schema(schema), provider, object_root, absent)
    except RecursionError:
        raise ValueError("the schema is nested too deeply to be adapted") from None


def _adapted(original: dict[str, Any], provider: str, object_root: bool, absent: str) -> Adapted:
    if provider == "generic":
        return Adapted(provider, copy.deepcopy(original), original)
    changes: list[Change] = []
    source = _collect_references(copy.deepcopy(original), False, changes)
    wrapped = object_root and not _is_plain_object(source)
    if wrapped:
        source = _collect_references(copy.deepcopy(original), True, [])
        defs = source.pop("$defs", None)
        source = {"type": "object", "properties": {"value": source}, "required": ["value"],
                  "additionalProperties": False}
        if defs:
            source["$defs"] = defs
    adapter = _Adapter(provider, source, absent)
    plan = adapter.adapt({k: v for k, v in source.items() if k != "$defs"}, "")
    if adapter.defs:
        plan["$defs"] = adapter.defs
    if adapter.both:
        writer, empty_map = Writer(plan), dict[str, Any]()
        for path, node in adapter.both:
            if writer.form(empty_map, node)[0] == []:
                adapter.note(path, "anyOf", "converted", "an empty list can mean an empty list or an empty map")
    if wrapped:
        adapter.note("", "type", "converted", "the root was wrapped in an object with the property value")
    if provider == "openai" and absent == "null":
        adapter.mark(plan, nulls=True)
    result = _without_marks(plan)
    adapted = Adapted(provider, result, original, changes + adapter.changes, adapter.problems, [], wrapped, plan=plan, source=source)
    if provider == "openai":
        sizes, too_long = _sizes(result)
        adapted.limits = {key: (sizes[key], limit) for key, limit in OPENAI_LIMITS.items()}
        adapted.problems += too_long
        adapted.problems += [f"{key} {size} exceeds the OpenAI limit of {limit}" for key, (size, limit) in adapted.limits.items() if size > limit]
    if provider == "anthropic":
        choices = _choices(result)
        adapted.limits = {key: (choices[key], limit) for key, limit in ANTHROPIC_EARLIER_LIMITS.items()}
        what = {"optional": "optional properties", "unions": "properties with anyOf or several types"}
        adapted.warnings = [f"{count} {what[key]}: models up to version 5.5 take at most {limit} in one request"
                            for key, (count, limit) in adapted.limits.items() if count > limit]
        if choices["most"] >= ANTHROPIC_REFUSED and choices["optional"] <= ANTHROPIC_EARLIER_LIMITS["optional"]:
            adapted.warnings.append(f"{choices['most']} optional properties in one object: models up to version 5.5 can refuse that as too complex")
    return adapted


def _without_marks(node: Any) -> Any:
    """The schema sent to the provider: a copy without the private notes for restoring."""
    if isinstance(node, list):
        return [_without_marks(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {key: {name: _without_marks(sub) for name, sub in value.items()} if key in ("$defs", "properties") and isinstance(value, dict)
            else _without_marks(value) for key, value in node.items() if key != MARK}


def as_tool(name: str, description: str, schema: Any, provider: str, *, absent: str = "null") -> tuple[dict[str, Any], Adapted]:
    """A tool definition for ``provider`` whose parameters follow ``schema``; ``absent`` as in :func:`adapt`.

    Parameters are always an object; any other schema is wrapped in one, which
    ``adapted.restore`` undoes.
    """
    adapted = _adapt(schema, provider, provider != "generic", absent)
    if provider == "openai":
        return {"type": "function", "name": name, "description": description,
                "parameters": adapted.schema, "strict": True}, adapted
    if provider == "anthropic":
        return {"name": name, "description": description, "input_schema": adapted.schema, "strict": True}, adapted
    if provider == "gemini":
        return {"name": name, "description": description, "parameters": adapted.schema}, adapted
    return {"name": name, "description": description, "parameters": adapted.schema}, adapted
