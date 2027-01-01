"""Hard cases for the way back: what is null and what was left out must arrive as it was meant, at every provider.

Each case has a schema, answers in the form that OpenAI gives (null for every property that is left out) with what they
must become, and more values that have to survive the way there and back. Every answer here is written by hand.
"""

import json

import pytest

from brillq_schema import adapt, trial, validate
from brillq_schema.validate import equal

TEXT = {"type": ["string", "null"]}
NUMBER = {"type": ["integer", "null"]}


def record(properties, required=(), **more):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False, **more}


PAYMENT = record({"kind": {"enum": ["card", "bank"]}, "card": TEXT, "iban": TEXT}, ["kind"],
                 **{"if": {"properties": {"kind": {"const": "card"}}}, "then": {"required": ["card"], "not": {"required": ["iban"]}},
                    "else": {"required": ["iban"], "not": {"required": ["card"]}}})
ONE_OF_TWO = record({"a": TEXT, "b": TEXT}, oneOf=[{"required": ["a"]}, {"required": ["b"]}])
TREE = {"$ref": "#/$defs/Node", "$defs": {"Node": record(
    {"name": {"type": "string"}, "note": TEXT, "parts": {"type": "array", "items": {"$ref": "#/$defs/Node"}}}, ["name"],
    **{"if": {"properties": {"name": {"const": "leaf"}}}, "then": {"not": {"required": ["note"]}}, "else": {"required": ["note"]}})}}

# name: (schema, [(answer of OpenAI, what it must become)], [more values that must come back])
CASES = {
    "one null stays and the other one goes": (PAYMENT, [
        ({"kind": "card", "card": None, "iban": None}, {"kind": "card", "card": None}),
        ({"kind": "bank", "card": None, "iban": None}, {"kind": "bank", "iban": None}),
        ({"kind": "bank", "card": None, "iban": "PL1"}, {"kind": "bank", "iban": "PL1"})], []),
    "exactly one of two nullable properties": (ONE_OF_TWO, [
        ({"value": {"a": None, "b": None}}, {"a": None}), ({"value": {"a": None, "b": "x"}}, {"b": "x"}),
        ({"value": {"a": "x", "b": None}}, {"a": "x"})], [{"b": None}]),
    "at least one of two": (record({"a": {"type": "string"}, "b": TEXT}, anyOf=[{"required": ["a"]}, {"required": ["b"]}]), [
        ({"value": {"a": None, "b": None}}, {"b": None})], [{"a": "x"}, {"a": "x", "b": None}]),
    "a property that needs another one": (record({"a": TEXT, "b": {"type": "string"}, "c": TEXT}, dependentRequired={"a": ["b"]}), [
        ({"a": None, "b": None, "c": None}, {"c": None}), ({"a": None, "b": "x", "c": "y"}, {"a": None, "b": "x", "c": "y"})], [{}, {"b": "x"}]),
    "a property that changes the rules": (record({"a": TEXT, "b": TEXT}, dependentSchemas={"a": {"properties": {"b": {"type": "string"}}}}), [
        ({"a": None, "b": None}, {"a": None}), ({"a": "x", "b": None}, {"a": "x"})], [{"b": None}, {"a": None, "b": "y"}]),
    "the rules of draft 7": ({"$schema": "http://json-schema.org/draft-07/schema#", **record(
        {"a": TEXT, "b": {"$ref": "#/definitions/B"}}, dependencies={"a": ["b"]}), "definitions": {"B": {"type": "string"}}}, [
        ({"a": None, "b": None}, {}), ({"a": None, "b": "x"}, {"a": None, "b": "x"})], [{"b": "x"}]),
    "a property that must be left out": (record({"id": {"type": "integer"}, "old": TEXT, "note": TEXT}, ["id"], **{"not": {"required": ["old"]}}), [
        ({"id": 1, "old": None, "note": None}, {"id": 1, "note": None})], [{"id": 1}]),
    "parts merged with allOf": ({"allOf": [record({"a": TEXT, "b": TEXT}), {"required": ["b"]}, {"not": {"required": ["a"]}}]}, [
        ({"value": {"a": None, "b": None}}, {"b": None})], [{"b": "x"}]),
    "each item of a list on its own": (record({"payments": {"type": "array", "items": PAYMENT}}, ["payments"]), [
        ({"payments": [{"kind": "card", "card": None, "iban": None}, {"kind": "bank", "card": None, "iban": None}]},
         {"payments": [{"kind": "card", "card": None}, {"kind": "bank", "iban": None}]})], [{"payments": []}]),
    "items by position": (record({"pair": {"type": "array", "prefixItems": [PAYMENT, ONE_OF_TWO], "items": False, "minItems": 2}}, ["pair"]), [
        ({"pair": [{"kind": "card", "card": None, "iban": None}, {"a": None, "b": None}]},
         {"pair": [{"kind": "card", "card": None}, {"a": None}]})], []),
    "items that differ only in a null": (record({"rows": {"type": "array", "uniqueItems": True, "items": record({"a": TEXT})}}, ["rows"]), [
        ({"rows": [{"a": None}, {"a": None}]}, {"rows": [{"a": None}, {}]})], [{"rows": [{}, {"a": None}, {"a": "x"}]}]),
    "a list that must contain something": (record({"rows": {"type": "array", "contains": {"required": ["a"]}, "maxContains": 1,
                                                            "items": record({"a": TEXT})}}, ["rows"]), [
        ({"rows": [{"a": None}, {"a": None}, {"a": None}]}, {"rows": [{"a": None}, {}, {}]})], [{"rows": [{}, {"a": "x"}]}]),
    "the values of a map": ({"type": "object", "additionalProperties": PAYMENT}, [
        ({"value": [{"key": "x", "value": {"kind": "card", "card": None, "iban": None}}, {"key": "y", "value": {"kind": "bank", "card": None, "iban": None}}]},
         {"x": {"kind": "card", "card": None}, "y": {"kind": "bank", "iban": None}})], [{}]),
    "a map whose values are null": (record({"scores": {"type": "object", "additionalProperties": NUMBER}, "note": TEXT}, ["scores"]), [
        ({"scores": [{"key": "a", "value": None}, {"key": "b", "value": 2}], "note": "x"}, {"scores": {"a": None, "b": 2}, "note": "x"}),
        ({"scores": [], "note": None}, {"scores": {}, "note": None})], [{"scores": {}}]),
    "a map with patterns for its keys": ({"type": "object", "patternProperties": {"^x-": TEXT}, "additionalProperties": False}, [
        ({"value": [{"key": "x-a", "value": None}]}, {"x-a": None})], [{}, {"x-a": "1", "x-b": None}]),
    "a tree": (TREE, [
        ({"value": {"name": "root", "note": None, "parts": [{"name": "leaf", "note": None, "parts": None}, {"name": "b", "note": None, "parts": []}]}},
         {"name": "root", "note": None, "parts": [{"name": "leaf"}, {"name": "b", "note": None, "parts": []}]})], []),
    "two objects that depend on each other": (record(
        {"from": record({"id": TEXT}), "to": record({"id": TEXT})}, ["from", "to"],
        **{"if": {"properties": {"from": {"required": ["id"]}}}, "then": {"properties": {"to": {"not": {"required": ["id"]}}}},
           "else": {"properties": {"to": {"required": ["id"]}}}}), [
        ({"from": {"id": None}, "to": {"id": None}}, {"from": {"id": None}, "to": {}}),
        ({"from": {"id": None}, "to": {"id": "x"}}, {"from": {}, "to": {"id": "x"}})], [{"from": {}, "to": {"id": None}}]),
    "options that differ only in a null": (record({"event": {"oneOf": [
        record({"kind": {"const": "stop"}, "at": {"type": "integer"}}, ["kind"]), record({"kind": {"const": "go"}, "at": NUMBER}, ["kind", "at"])]}}, ["event"]), [
        ({"event": {"kind": "stop", "at": None}}, {"event": {"kind": "stop"}}), ({"event": {"kind": "go", "at": None}}, {"event": {"kind": "go", "at": None}})],
        [{"event": {"kind": "stop", "at": 1}}]),
    "always null": (record({"a": {"const": None}, "b": {"type": "null"}, "c": {"type": "string"}}, ["b"]), [
        ({"a": None, "b": None, "c": None}, {"a": None, "b": None})], [{"b": None, "c": "x"}]),
    "null among the values": (record({"size": {"enum": ["S", "M", None]}, "fit": {"enum": ["slim", "wide"]}}, **{"not": {"required": ["size", "fit"]}}), [
        ({"size": None, "fit": None}, {"size": None}), ({"size": None, "fit": "slim"}, {"fit": "slim"})], [{}, {"size": "M"}]),
    "null as the default": (record({"a": {"type": ["string", "null"], "default": None}, "b": {"type": "string", "default": "x"}}), [
        ({"a": None, "b": None}, {"a": None})], [{}, {"a": "1", "b": "2"}]),
    "objects without properties": (record({"options": record({}), "more": {"anyOf": [record({}), {"type": "null"}]}}, ["options"]), [
        ({"options": {}, "more": None}, {"options": {}, "more": None}), ({"options": {}, "more": {}}, {"options": {}, "more": {}})], [{"options": {}}]),
    "properties that no part covers": ({"type": "object", "properties": {"kind": {"enum": ["a", "b"]}, "x": TEXT, "y": TEXT}, "required": ["kind"],
                                        "additionalProperties": False, "allOf": [{"properties": {"kind": True}, "unevaluatedProperties": False,
                                        "if": {"properties": {"kind": {"const": "a"}}}, "then": {"properties": {"x": True}}, "else": {"properties": {"y": True}}}]}, [
        ({"kind": "a", "x": None, "y": None}, {"kind": "a", "x": None}), ({"kind": "b", "x": None, "y": None}, {"kind": "b", "y": None})], [{"kind": "a"}]),
    "at most two properties": (record({"a": TEXT, "b": TEXT, "c": TEXT}, maxProperties=2), [
        ({"a": None, "b": None, "c": None}, {"a": None, "b": None}), ({"a": None, "b": None, "c": "x"}, {"a": None, "c": "x"})], [{}, {"c": None}]),
    "at least one property": (record({"a": {"type": "string"}, "b": TEXT}, minProperties=1), [
        ({"a": None, "b": None}, {"b": None}), ({"a": "x", "b": None}, {"a": "x", "b": None})], [{"a": "x"}]),
    "a root that is a list": ({"type": "array", "items": PAYMENT}, [
        ({"value": [{"kind": "card", "card": None, "iban": None}]}, [{"kind": "card", "card": None}])], [[]]),
    "a root that may be null": ({"anyOf": [PAYMENT, {"type": "null"}]}, [
        ({"value": None}, None), ({"value": {"kind": "bank", "card": None, "iban": None}}, {"kind": "bank", "iban": None})], []),
    "lists in maps in lists": ({"type": "array", "items": {"type": "object", "additionalProperties": {"type": "array", "items": ONE_OF_TWO}}}, [
        ({"value": [[{"key": "k", "value": [{"a": None, "b": None}, {"a": None, "b": "x"}]}], []]}, [{"k": [{"a": None}, {"b": "x"}]}, {}])], [[]]),
    "names that the forms use themselves": (record(
        {"value": TEXT, "key": TEXT, "absent": record({"absent": {"type": "boolean"}, "other": TEXT})}, **{"not": {"required": ["key"]}}), [
        ({"value": None, "key": None, "absent": {"absent": True, "other": None}}, {"value": None, "absent": {"absent": True, "other": None}})],
        [{"absent": {"absent": True}}, {}]),
}
IMPOSSIBLE = {  # a part of the message that says why the provider cannot take the schema
    ("a tree", "anthropic"): "recursive reference", ("a tree", "gemini"): "recursive reference", ("always null", "gemini"): "always null"}


def every_value(name):
    _, answers, more = CASES[name]
    return [value for _, value in answers] + more


@pytest.mark.parametrize("name", CASES)
def test_answers_of_openai_are_read_as_they_were_meant(name):
    schema, answers, _ = CASES[name]
    adapted = adapt(schema, "openai")
    assert adapted.ok
    for answer, value in answers:
        assert validate(value, schema) == [] and validate(answer, adapted.schema) == []
        back, errors = adapted.parse(json.dumps(answer))
        assert errors == [] and equal(back, value), f"{answer} became {back}"


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
@pytest.mark.parametrize("name", CASES)
def test_every_value_comes_back_exactly(name, provider):
    adapted = adapt(CASES[name][0], provider, absent="object")
    if (name, provider) in IMPOSSIBLE:
        assert not adapted.ok and IMPOSSIBLE[name, provider] in " ".join(adapted.problems)
        return
    assert adapted.ok
    for value in every_value(name):
        assert validate(value, CASES[name][0]) == []
        back, errors = adapted.parse(json.dumps(adapted.write(value)))
        assert errors == [] and equal(back, value), f"{value} became {back}"
    assert trial(adapted).losses == []


@pytest.mark.parametrize("name", CASES)
def test_where_null_says_two_things_it_is_named(name):
    """With null for what is left out, a valid value always comes back valid, and only a property that is named may differ."""
    adapted = adapt(CASES[name][0], "openai")
    marked = "null can mean null or left out: "
    named = {word for change in adapted.changes if change.detail.startswith(marked) for word in change.detail.removeprefix(marked).split(", ")}

    def differing(value, back):
        if isinstance(value, dict) and isinstance(back, dict):
            return {key for key in value.keys() ^ back.keys()} | {name for key in value.keys() & back.keys() for name in differing(value[key], back[key])}
        if isinstance(value, list) and isinstance(back, list) and len(value) == len(back):
            return {name for one, other in zip(value, back) for name in differing(one, other)}
        return set() if equal(value, back) else {"something else"}

    for value in every_value(name):
        back, errors = adapted.parse(json.dumps(adapted.write(value)))
        assert errors == [] and differing(value, back) <= named, f"{value} became {back}"
    assert {loss.path.split("/")[-1] for loss in trial(adapted).losses} <= named
