"""Where the references of a schema lead: base URIs, anchors, pointers and dynamic anchors."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple
from urllib.parse import unquote, urljoin

SCHEMA_MAPS = ("properties", "patternProperties", "dependentSchemas")
SCHEMA_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
SCHEMA_VALUES = ("items", "additionalProperties", "not", "if", "then", "else", "contains", "propertyNames",
                 "unevaluatedItems", "unevaluatedProperties")
TYPES = ("null", "boolean", "integer", "number", "string", "array", "object")
_SHAPES: dict[str, tuple[Any, str]] = {
    **dict.fromkeys((*SCHEMA_MAPS, "$defs", "definitions", "dependencies", "dependentRequired"), (Mapping, "an object")),
    **dict.fromkeys((*SCHEMA_LISTS, "enum", "required"), (list, "a list")),
    **dict.fromkeys((*SCHEMA_VALUES, "additionalItems", "contentSchema"), ((Mapping, bool), "a schema")),
    **dict.fromkeys(("$ref", "$dynamicRef", "$recursiveRef", "pattern", "format"), (str, "a string")),
    **dict.fromkeys(("minLength", "maxLength", "minItems", "maxItems", "minContains", "maxContains", "minProperties",
                     "maxProperties", "minimum", "maximum", "multipleOf"), ((int, float), "a number")),
    "exclusiveMinimum": ((int, float), "a number"),
    "exclusiveMaximum": ((int, float), "a number"),
    "items": ((Mapping, bool, list), "a schema"),  # older drafts give a list for the items by position
    "type": ((str, list), "a type or a list of types"),
    "uniqueItems": (bool, "true or false"),
}


class Place(NamedTuple):
    """What a schema inherits from the schemas around it."""

    base: str = ""  # the URI that its references are relative to
    draft: int = 2020  # the release of JSON Schema that it is written in


class References:
    """Finds what every ``$ref``, ``$dynamicRef`` and ``$recursiveRef`` inside one schema document points to.

    Only the places where JSON Schema expects a schema count: an ``$id`` or
    ``$anchor`` inside ``enum``, ``const`` or an unknown keyword is data.
    Nothing is ever downloaded; a reference to another document is an error.
    """

    def __init__(self, root: Any) -> None:
        self.targets: dict[str, Any] = {}  # by URI, with the anchor as its fragment
        self.dynamic: set[str] = set()  # the URIs of dynamic anchors
        self.has_dynamic = False
        self._places: dict[int, Place] = {}
        self._index(root, Place())
        self._outside = self.place(root) if isinstance(root, Mapping) else Place()
        self.targets.setdefault(self._outside.base, root)

    def place(self, schema: Any) -> Place:
        return self._places.get(id(schema)) or self._outside

    def alone(self, schema: Mapping[str, Any]) -> bool:
        """Whether the ``$ref`` of this schema hides everything next to it, as it does up to draft 7."""
        return self.place(schema).draft < 2019 and isinstance(schema.get("$ref"), str)

    def _index(self, schema: Any, place: Place) -> None:
        if isinstance(schema, bool) or id(schema) in self._places:
            return
        _check(schema)
        base, draft = place
        if isinstance(schema.get("$schema"), str):
            named = re.search(r"/draft-0?([1-7])/", schema["$schema"])
            draft = int(named[1]) if named else 2020
            if draft < 4:
                raise ValueError(f"draft {draft} of JSON Schema is not supported, only draft 4 and later")
        name = schema.get("$id" if draft > 4 else "id")
        if isinstance(name, str) and not (draft < 2019 and "$ref" in schema):
            uri, _, anchor = _join(base, name).partition("#")
            if uri != base:
                base = uri
                self.targets.setdefault(base, schema)
            if anchor and anchor[0] != "/":  # older drafts name an anchor this way
                self.targets.setdefault(f"{base}#{anchor}", schema)
        self._places[id(schema)] = Place(base, draft)
        for key in ("$anchor", "$dynamicAnchor", "$recursiveAnchor"):
            anchor = "" if schema.get(key) is True else schema.get(key)
            if isinstance(anchor, str):
                self.targets.setdefault(f"{base}#{anchor}", schema)
                if key != "$anchor":
                    self.dynamic.add(f"{base}#{anchor}")
        self.has_dynamic |= "$dynamicRef" in schema or "$recursiveRef" in schema
        for part in _parts(schema):
            self._index(part, Place(base, draft))

    def uri(self, ref: str, schema: Any = None) -> str:
        """The full URI of a reference that stands in ``schema``."""
        return _join(self.place(schema).base, ref)

    def resolve(self, ref: str, schema: Any = None) -> Any:
        """What the reference ``ref`` of ``schema`` points to."""
        uri = self.uri(ref, schema)
        if uri not in self.targets:
            document, _, pointer = uri.partition("#")
            if document not in self.targets:
                raise ValueError(f"only local references are supported, got {ref!r}")
            self.targets[uri] = self._walk(self.targets[document], pointer, ref)
        return self.targets[uri]

    def _walk(self, node: Any, pointer: str, ref: str) -> Any:
        place = self.place(node)
        first, *names = pointer.split("/")
        try:
            if first:
                raise KeyError(first)
            for name in names:
                if isinstance(node, list):
                    node = node[int(name)]
                    continue
                plain = name.replace("~1", "/").replace("~0", "~")
                node = node[plain if plain in node else unquote(name).replace("~1", "/").replace("~0", "~")]
                place = self._places.get(id(node), place)
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError(f"the reference {ref!r} points to nothing in the schema") from None
        self._index(node, place)
        return node

    def resolve_dynamic(self, ref: str, schema: Any, scope: tuple[str, ...]) -> Any:
        """What a dynamic reference points to, given the base URIs of the schemas on the way to it, outermost first."""
        target, uri = self.resolve(ref, schema), self.uri(ref, schema)
        document, _, anchor = uri.partition("#")
        if f"{document}#{anchor}" in self.dynamic:
            return next((self.targets[f"{base}#{anchor}"] for base in scope if f"{base}#{anchor}" in self.dynamic), target)
        return target

    def only_target(self, ref: str, schema: Any) -> Any:
        """What a dynamic reference points to, if that is the same wherever the validation comes from."""
        target, (document, _, anchor) = self.resolve(ref, schema), self.uri(ref, schema).partition("#")
        if f"{document}#{anchor}" in self.dynamic and sum(uri.partition("#")[2] == anchor for uri in self.dynamic) > 1:
            raise ValueError(f"the dynamic reference {ref!r} has more than one possible target")
        return target


def _join(base: str, ref: str) -> str:
    if ref.startswith("#"):
        joined = base + ref
    elif re.match("[A-Za-z][A-Za-z0-9+.-]*:", ref):
        joined = ref
    else:
        joined = urljoin(base, ref)
    return joined[:-1] if joined.endswith("#") else joined


def _check(schema: Any) -> None:
    """Refuse a keyword whose value has the wrong shape: it could only be ignored or misread."""
    if not isinstance(schema, Mapping):
        raise ValueError(f"expected a schema, which is an object or a boolean, got {schema!r}")
    for key in schema.keys() & _SHAPES.keys():
        kind, name = _SHAPES[key]
        value = schema[key]
        flag = isinstance(value, bool) and name == "a number" and not key.startswith("exclusive")  # draft 4 has flags there
        if not isinstance(value, kind) or flag:
            raise ValueError(f"the keyword {key!r} must be {name}, got {value!r}")
    for name in schema["type"] if isinstance(schema.get("type"), list) else [schema.get("type", "null")]:
        if name not in TYPES:
            raise ValueError(f"unknown type {name!r} in the schema, expected one of {', '.join(TYPES)}")
    if schema.get("multipleOf", 1) <= 0:
        raise ValueError(f"the keyword 'multipleOf' must be greater than 0, got {schema['multipleOf']!r}")
    for key in ("dependentRequired", "dependencies"):
        for names in schema.get(key, {}).values():
            if not isinstance(names, list if key == "dependentRequired" else (list, Mapping, bool)):
                raise ValueError(f"the keyword {key!r} must give a list of names, got {names!r}")


def _parts(schema: Mapping[str, Any]) -> Iterator[Any]:
    """Every direct subschema, by the keywords of all drafts."""
    for key in (*SCHEMA_MAPS, "$defs", "definitions", "dependencies"):
        yield from (part for part in schema.get(key, {}).values() if key != "dependencies" or not isinstance(part, list))
    for key in SCHEMA_LISTS:
        yield from schema.get(key, [])
    for key in (*SCHEMA_VALUES, "additionalItems", "contentSchema"):
        if key in schema:
            yield from schema[key] if isinstance(schema[key], list) else [schema[key]]
