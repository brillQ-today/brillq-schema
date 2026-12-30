import copy
import io
import json
import random
import sys
import time

import pytest

from brillq_schema import Validator, adapt, as_tool, load_schema, validate
from brillq_schema.cli import main

ORDER = {
    "title": "Order",
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": "^ORD-[0-9]{6}$", "description": "Order number"},
        "email": {"type": "string", "format": "email"},
        "website": {"type": "string", "format": "uri"},
        "quantity": {"type": "integer", "minimum": 1, "maximum": 100},
        "tags": {"type": "array", "items": {"type": "string"}, "minItems": 2, "uniqueItems": True},
        "status": {"enum": ["new", "paid"]},
        "priority": {"type": "integer", "enum": [1, 2, 3]},
        "kind": {"const": "order"},
        "notes": {"type": ["string", "null"]},
        "attrs": {"type": "object", "additionalProperties": {"type": "number"}},
        "customer": {"$ref": "#/$defs/Customer"},
        "shipping": {"oneOf": [{"$ref": "#/$defs/Customer"}, {"type": "null"}]},
    },
    "required": ["id", "quantity", "status", "kind", "customer"],
    "$defs": {"Customer": {"type": "object", "properties": {"name": {"type": "string", "minLength": 2},
                                                            "vip": {"type": "boolean", "default": False}},
                           "required": ["name"]}},
}
GOOD = {"id": "ORD-123456", "quantity": 3, "status": "new", "kind": "order", "customer": {"name": "Ann"},
        "tags": ["a", "b"], "attrs": {"weight": 1.5}}


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def test_validator_core_keywords():
    assert validate(GOOD, ORDER) == []
    bad = dict(GOOD, id="X1", quantity=0, tags=["a", "a"], extra=1, status="lost")
    messages = {e.keyword for e in validate(bad, ORDER)}
    assert {"pattern", "minimum", "uniqueItems", "enum"} <= messages
    assert validate({"a": 1}, {"type": "object", "required": ["b"], "additionalProperties": False})[0].keyword == "required"
    assert validate("2026-02-30", {"type": "string", "format": "date"})
    assert not validate("2026-12-16T10:00:00Z", {"type": "string", "format": "date-time"})
    assert validate(1.5, {"type": "integer"})
    assert not validate(3, {"oneOf": [{"type": "integer"}, {"type": "string"}]})
    assert validate(3, {"oneOf": [{"type": "integer"}, {"type": "number"}]})
    assert validate({"a": 1}, {"if": {"required": ["a"]}, "then": {"required": ["b"]}})
    assert validate({"card": 1}, {"dependentRequired": {"card": ["cvv"]}})


def test_openai_rules():
    adapted = adapt(ORDER, "openai")
    schema = adapted.schema
    assert adapted.ok
    assert schema["additionalProperties"] is False
    assert schema["required"] == list(schema["properties"])
    assert schema["properties"]["email"]["type"] == ["string", "null"]
    assert schema["properties"]["priority"]["enum"] == [1, 2, 3, None]
    assert "format" not in schema["properties"]["website"] and "uri" in schema["properties"]["website"]["description"]
    assert "Constraints: items must be unique." in schema["properties"]["tags"]["description"]
    assert schema["properties"]["shipping"]["anyOf"][1] == {"type": "null"}
    assert schema["properties"]["attrs"]["items"]["required"] == ["key", "value"]
    allowed = {"type", "description", "title", "enum", "const", "anyOf", "$ref", "$defs", "properties", "required",
               "additionalProperties", "items", "minLength", "maxLength", "pattern", "format", "multipleOf",
               "maximum", "minimum", "exclusiveMaximum", "exclusiveMinimum", "minItems", "maxItems"}
    for node in walk(schema):
        if "properties" in node and isinstance(node["properties"], dict) and node.get("type") in ("object", ["object", "null"]):
            assert node["additionalProperties"] is False
    keys = {k for node in walk(schema) for k in node if not isinstance(node.get(k), dict) or k != "properties"}
    assert not ({k for k in keys if not k.startswith("$")} - allowed - {"name", "vip", "key", "value", "id", "email",
                "website", "quantity", "tags", "status", "priority", "kind", "notes", "attrs", "customer", "shipping", "Customer"})


def test_openai_answer_restored_and_checked_against_original():
    adapted = adapt(ORDER, "openai")
    answer = {"id": "ORD-123456", "email": None, "website": None, "quantity": 3, "tags": ["a", "b"],
              "status": "new", "priority": None, "kind": "order", "notes": None,
              "attrs": [{"key": "weight", "value": 1.5}], "customer": {"name": "Ann", "vip": None},
              "shipping": None}
    restored = adapted.restore(answer)
    assert restored == {"id": "ORD-123456", "quantity": 3, "tags": ["a", "b"], "status": "new", "kind": "order",
                        "notes": None, "attrs": {"weight": 1.5}, "customer": {"name": "Ann"}, "shipping": None}
    assert adapted.validate(answer) == []
    broken = dict(answer, tags=["a", "a"], customer={"name": "A", "vip": None})
    keywords = {e.keyword for e in adapted.validate(broken)}
    assert keywords == {"uniqueItems", "minLength"}
    data, errors = adapted.parse(json.dumps(answer))
    assert errors == [] and data["attrs"] == {"weight": 1.5}


def test_openai_wraps_non_object_roots():
    adapted = adapt({"type": "array", "items": {"type": "integer"}}, "openai")
    assert adapted.wrapped and adapted.schema["properties"]["value"]["type"] == "array"
    assert adapted.restore({"value": [1, 2]}) == [1, 2]


def test_openai_limits():
    big = {"type": "object", "properties": {f"p{i}": {"type": "string"} for i in range(5001)}}
    assert "exceeds the OpenAI limit" in adapt(big, "openai").problems[0]
    deep = {"type": "string"}
    for _ in range(12):
        deep = {"type": "object", "properties": {"x": deep}}
    assert any("depth" in p for p in adapt(deep, "openai").problems)


def test_anthropic_rules():
    adapted = adapt(ORDER, "anthropic")
    props = adapted.schema["properties"]
    assert adapted.schema["required"] == ORDER["required"]
    assert props["website"]["format"] == "uri"
    assert "pattern" not in props["id"] and "regular expression" in props["id"]["description"]
    assert "minimum" not in props["quantity"] and "at least 1" in props["quantity"]["description"]
    assert "minItems" not in props["tags"]
    assert adapt({"type": "array", "minItems": 1, "items": {"type": "string"}}, "anthropic").schema["minItems"] == 1


def test_gemini_rules():
    adapted = adapt(ORDER, "gemini")
    schema = adapted.schema
    assert adapted.ok
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    props = schema["properties"]
    assert props["notes"] == {"type": "string", "nullable": True}
    assert props["kind"] == {"enum": ["order"], "type": "string"}
    assert "enum" not in props["priority"] and "one of [1, 2, 3]" in props["priority"]["description"]
    assert props["shipping"]["nullable"] is True and props["shipping"]["properties"]["name"]["minLength"] == 2
    assert schema["propertyOrdering"][0] == "id"
    recursive = {"type": "object", "properties": {"child": {"$ref": "#"}}}
    assert adapt({"$defs": {"Node": {"type": "object", "properties": {"next": {"$ref": "#/$defs/Node"}}}},
                  "type": "object", "properties": {"head": {"$ref": "#/$defs/Node"}}}, "gemini").problems
    assert adapt(recursive, "openai").ok


def test_pydantic_models_and_tools():
    pydantic = pytest.importorskip("pydantic")

    class Item(pydantic.BaseModel):
        sku: str = pydantic.Field(pattern=r"^[A-Z]{3}\d{3}$")
        count: int = pydantic.Field(ge=1, le=99)
        note: str | None = None

    class Cart(pydantic.BaseModel):
        items: list[Item] = pydantic.Field(min_length=1)

    schema = load_schema(Cart)
    assert "$defs" in schema
    for provider in ("openai", "anthropic", "gemini"):
        adapted = adapt(Cart, provider)
        assert adapted.ok, (provider, adapted.problems)
    tool, adapted = as_tool("save_cart", "Save the cart", Cart, "openai")
    assert tool["strict"] is True and tool["parameters"]["additionalProperties"] is False
    answer = {"items": [{"sku": "ABC123", "count": 2, "note": None}]}
    assert adapted.restore(answer) == answer  # "note" may be null in the original schema, so null is kept
    assert Cart.model_validate(adapted.restore(answer))
    assert as_tool("t", "d", Cart, "anthropic")[0]["input_schema"]["type"] == "object"


def test_cli(tmp_path, capsys):
    schema = tmp_path / "order.json"
    schema.write_text(json.dumps(ORDER), encoding="utf-8")
    assert main(["adapt", str(schema), "--provider", "openai"]) == 0
    assert json.loads(capsys.readouterr().out)["additionalProperties"] is False
    assert main(["adapt", str(schema), "--provider", "anthropic", "--tool", "create_order"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "create_order"
    assert main(["check", str(schema)]) == 0
    out = capsys.readouterr().out
    assert "openai:" in out and "gemini:" in out
    answer = tmp_path / "answer.json"
    answer.write_text(json.dumps(dict(GOOD, quantity=500)), encoding="utf-8")
    assert main(["validate", str(answer), "--schema", str(schema)]) == 1
    assert "at most 100" in capsys.readouterr().out
    answer.write_text(json.dumps(GOOD), encoding="utf-8")
    assert main(["validate", str(answer), "--schema", str(schema)]) == 0


def obj(properties, **more):
    return {"type": "object", "properties": properties, **more}


# ------------------------------------------------------------------ the validator


@pytest.mark.parametrize("schema, valid, invalid", [
    ({"type": "integer"}, [1, 1.0, -0.0, 10**30], [True, 1.5, "1", None]),
    ({"type": "number"}, [1, 1.5], [True, float("nan"), float("inf")]),
    ({"type": "boolean"}, [True], [1, 0]),
    ({"const": 1}, [1, 1.0], [True]),
    ({"enum": [False, [0]]}, [False, [0], [0.0]], [0, [False]]),
    ({"minimum": 3}, [3, "text"], [2, float("nan")]),
    ({"exclusiveMinimum": 3, "exclusiveMaximum": 5}, [4], [3, 5]),
    ({"minimum": 3, "exclusiveMinimum": True, "maximum": 5, "exclusiveMaximum": True}, [4], [3, 5]),
    ({"multipleOf": 0.01}, [19.99, 0.07, 1e300, 1e308], [0.001]),
    ({"multipleOf": 1}, [3.0], [1e-10]),
    ({"multipleOf": 2}, [10**20], [10**20 + 1, 10**400 + 1]),
    ({"minLength": 1, "maxLength": 1}, ["\U0001f600", "\u017c"], ["", "e\u0301"]),
    ({"uniqueItems": True}, [[1, True, "1"], [{"a": 1}, {"a": 2}]], [[1, 1.0], [{"a": [1]}, {"a": [1.0]}]]),
    ({"pattern": "^a$"}, ["a"], ["a\n", "ab"]),
    ({"pattern": r"^\d+$"}, ["12"], ["\u0663"]),
    ({"pattern": r"^[\d$\]]\W\D\\$"}, ["$- \\", "1- \\"], ["a- \\"]),
    ({"pattern": r"^(?<year>\d{4})-\w[[]$"}, ["2026-a["], ["2026-\u017c["]),
    ({"format": "regex"}, ["a+"], ["("]),
    ({"format": "email"}, ["a@b.co"], ["a@b.co\n", "a"]),
    ({"format": "uri"}, ["https://a.b"], ["a b", "a:b\n"]),
    ({"format": "uri-reference"}, ["/a"], ["a b"]),
    ({"format": "uuid"}, ["123e4567-e89b-12d3-a456-426614174000"], ["123e4567"]),
    ({"format": "hostname"}, ["a.example"], ["-a", "a\n"]),
    ({"format": "ipv4"}, ["10.0.0.1"], ["10.0.0"]),
    ({"format": "ipv6"}, ["::1"], ["::1%eth0", "x"]),
    ({"format": "duration"}, ["P1DT2H"], ["P", "PT", "1D"]),
    ({"format": "date"}, ["2028-02-29"], ["2026-02-29", "20260101"]),
    ({"format": "time"}, ["23:59:60Z", "10:00:00.5+01:00"], ["24:00:00Z", "10:60:00Z"]),
    ({"format": "date-time"}, ["2026-01-01T10:00:00.5Z", "2026-12-31t23:59:60z"],
     ["2026-01-01T25:00:00Z", "2026-02-30T10:00:00Z", "2026-01-01T10:00:00", "2026-01-01"]),
    ({"format": "something-else"}, ["x"], []),
    ({"prefixItems": [{"type": "string"}], "items": False}, [[], ["a"]], [["a", 1], [1]]),
    ({"items": [{"type": "string"}], "additionalItems": {"type": "integer"}}, [["a", 1]], [["a", "b"], [1]]),
    ({"contains": {"type": "integer"}, "minContains": 1, "maxContains": 2}, [[1, "a"]], [["a"], [1, 2, 3]]),
    ({"minItems": 1, "maxItems": 1}, [[1]], [[], [1, 2]]),
    ({"minProperties": 1, "maxProperties": 1}, [{"a": 1}], [{}, {"a": 1, "b": 2}]),
    ({"propertyNames": {"maxLength": 1}}, [{"a": 1}], [{"ab": 1}]),
    ({"patternProperties": {"^x": {"type": "integer"}}, "additionalProperties": {"type": "string"}},
     [{"x1": 1, "y": "a"}], [{"x1": "a"}, {"y": 1}]),
    ({"dependentSchemas": {"a": {"required": ["b"]}}}, [{"b": 1}, {"a": 1, "b": 2}], [{"a": 1}]),
    ({"dependencies": {"a": ["b"], "c": {"required": ["d"]}}}, [{"a": 1, "b": 1}], [{"a": 1}, {"c": 1}]),
    ({"not": {"type": "string"}}, [1], ["a"]),
    ({"if": {"type": "string"}, "then": {"minLength": 2}, "else": {"minimum": 2}}, ["ab", 2], ["a", 1]),
    ({"anyOf": [{"type": "string"}, {"$ref": "#/anyOf/0"}]}, ["a"], [1]),
    ({"$ref": "#/$defs/a%20b~1c", "$defs": {"a b/c": {"type": "string"}}}, ["a"], [1]),
    ({"allOf": [obj({"a": {}}), {"if": {"required": ["b"]}, "then": {"properties": {"b": {}}}}],
      "anyOf": [{"patternProperties": {"^x": {}}}], "dependentSchemas": {"a": {"properties": {"d": True}}},
      "unevaluatedProperties": False}, [{"a": 1, "x": 1, "b": 1, "d": 1}], [{"c": 1}, {"d": 1}]),
    ({"allOf": [{"additionalProperties": True}], "unevaluatedProperties": False}, [{"z": 1}], []),
    ({"properties": {"a": {}}, "unevaluatedProperties": {"type": "string"}}, [{"a": 1, "b": "x"}], [{"b": 1}]),
    ({"allOf": [{"prefixItems": [{}]}], "contains": {"const": "x"}, "unevaluatedItems": False},
     [[1, "x"]], [[1, "x", 2]]),
    ({"allOf": [{"items": {}}], "unevaluatedItems": False}, [[1, 2]], []),
])
def test_validator_agrees_with_the_specification(schema, valid, invalid):
    for value in valid:
        assert validate(value, schema) == [], value
    for value in invalid:
        assert validate(value, schema), value


@pytest.mark.parametrize("schema, message", [
    ({"type": "strng"}, "unknown type 'strng'"),
    ({"$ref": "#/$defs/Missing"}, "points to nothing"),
    ({"$ref": "other.json"}, "only local references"),
    ({"$ref": "#"}, "leads back to itself"),
    ({"pattern": r"\p{Script=Greek}"}, "cannot be checked"),
])
def test_schema_that_cannot_be_checked_is_an_error_not_a_pass(schema, message):
    with pytest.raises(ValueError, match=message):
        validate("text", schema)


def test_boolean_schemas_and_reuse_of_a_validator():
    assert validate(1, True) == [] and validate(1, False)
    validator = Validator({"anyOf": [{"minItems": 2}]})
    value = [1]
    assert not validator.ok(value)
    value.append(2)
    assert validator.ok(value)


def test_unique_items_and_nested_options_stay_fast():
    started = time.perf_counter()
    assert validate(list(range(50_000)), {"uniqueItems": True}) == []
    call = {"$ref": "#/$defs/E"}
    schema = {"$defs": {"E": {"anyOf": [obj({"left": call, "op": {"const": op}}, required=["left", "op"])
                                        for op in "+-*/"] + [{"type": "integer"}]}}, **obj({"e": call}, required=["e"])}
    value = 1
    for _ in range(25):
        value = {"left": value, "op": "/"}
    answer = json.dumps({"e": value})
    adapted = adapt(schema, "openai")
    assert adapted.parse(answer) == ({"e": value}, [])
    assert adapted.parse(answer.replace("1", '"x"'))[1]
    assert time.perf_counter() - started < 20


# ------------------------------------------------------------------ no constraint is lost


def prop(schema, provider, **more):
    """The adapted form of one required property."""
    adapted = adapt({**obj({"a": schema}, required=["a"]), **more}, provider)
    assert adapted.ok, adapted.problems
    return adapted.schema["properties"]["a"]


def test_all_of_keeps_the_stricter_of_two_constraints():
    parts = [{"type": "number", "minimum": 1, "maximum": 9, "multipleOf": 2, "description": "One."},
             {"type": "integer", "minimum": 5, "maximum": 20, "multipleOf": 4, "description": "Two."}]
    assert prop({"allOf": parts}, "openai") == {"type": "integer", "minimum": 5, "maximum": 9, "multipleOf": 4,
                                                "description": "One. Two."}
    assert prop({"allOf": parts[::-1]}, "openai")["multipleOf"] == 4
    assert prop({"type": "string", "allOf": [{"allOf": [{"maxLength": 3}]}, {"enum": ["a", "b"]}, {"enum": ["b"]},
                                             {"const": "b"}]}, "openai") == {"type": "string", "maxLength": 3, "const": "b"}


def test_all_of_describes_what_cannot_be_merged():
    text = prop({"type": "string", "allOf": [{"pattern": "a"}, {"pattern": "b"}]}, "openai")
    assert text["pattern"] == "a" and '"pattern": "b"' in text["description"]
    both = prop({"type": "string", "anyOf": [{"pattern": "a"}], "oneOf": [{"pattern": "b"}],
                 "allOf": [{"if": {"minLength": 3}, "then": {"pattern": "c"}}, {"if": {"maxLength": 3}, "then": {"pattern": "d"}}]},
                "openai")
    assert all(f'"pattern": "{letter}"' in json.dumps(both).replace("\\", "") for letter in "abcd")


def test_all_of_objects_become_one_object():
    parts = [obj({"a": {"type": "string"}, "b": {"minimum": 1}}, required=["a"]),
             obj({"b": {"type": "integer"}, "c": {"type": "string"}}, required=["c"])]
    for provider in ("openai", "anthropic", "gemini"):
        adapted = adapt({"type": "object", "properties": {}, "allOf": parts}, provider)
        schema = adapted.schema["properties"]["value"] if adapted.wrapped else adapted.schema
        assert adapted.ok and "allOf" not in schema and set(schema["properties"]) == {"a", "b", "c"}
        assert set(schema["required"]) >= {"a", "c"} and schema["properties"]["a"]["type"] == "string"
    closed = adapt({"allOf": [obj({"a": {"type": "string"}}, additionalProperties=False),
                              obj({"b": {"type": "string"}})]}, "anthropic")
    assert list(closed.schema["properties"]) == ["a"] and "never give b" in closed.schema["description"]


def test_all_of_with_items_and_property_patterns():
    items = prop({"type": "array", "allOf": [{"items": {"type": "string"}}, {"items": {"maxLength": 3}}]}, "openai")
    assert items["items"] == {"type": "string", "maxLength": 3}
    tuples = prop({"type": "array", "items": {"type": "string"}, "allOf": [{"prefixItems": [{"const": "x"}]}]}, "openai")
    assert "must also match" in tuples["description"]
    patterns = prop(obj({"k": {"type": "string"}}, allOf=[{"patternProperties": {"^k": {"maxLength": 3}},
                                                          "additionalProperties": False}]), "openai")
    assert "patternProperties" in patterns["description"]


@pytest.mark.parametrize("schema", [
    {"allOf": [{"type": "string"}, {"type": "integer"}]},
    {"allOf": [{"const": 1}, {"const": 2}]},
    {"allOf": [{"enum": [1]}, {"enum": [2]}]},
    {"allOf": [{"type": "string", "const": "a"}, {"enum": ["b"]}]},
    {"allOf": [{"type": "string"}, False]},
    {"type": "string", "anyOf": [{"type": "integer"}, False]},
])
def test_contradictions_are_problems(schema):
    adapted = adapt(obj({"a": schema}, required=["a"]), "anthropic")
    assert not adapted.ok


def test_siblings_of_a_reference_are_combined_with_its_target():
    defs = {"P": {"type": "integer", "minimum": 5, "description": "A number."}}
    schema = {"$ref": "#/$defs/P", "minimum": 3, "description": "Mine.", "default": 7}
    for provider in ("openai", "gemini"):
        result = prop(schema, provider, **{"$defs": defs})
        assert result["minimum"] == 5 and result["description"].startswith("Mine.")
    assert "at least 5" in prop(schema, "anthropic", **{"$defs": defs})["description"]


def test_hints_of_an_optional_value_survive_for_gemini():
    schema = {"anyOf": [{"type": "integer", "exclusiveMinimum": 0}, {"type": "null"}], "description": "Count."}
    assert prop(schema, "gemini") == {"type": "integer", "nullable": True, "description": "Count. Constraints: greater than 0."}
    assert "greater than 0" in prop({"anyOf": schema["anyOf"]}, "gemini")["description"]


def test_gemini_gets_one_type_and_string_enums():
    assert prop({"type": ["string", "integer", "null"], "minLength": 2, "minimum": 1}, "gemini") == {
        "anyOf": [{"type": "string", "minLength": 2}, {"type": "integer", "minimum": 1}], "nullable": True}
    assert prop({"type": ["string", "integer"], "enum": ["a"]}, "gemini") == {"anyOf": [{"enum": ["a"], "type": "string"}]}
    assert prop({"enum": ["a", None]}, "gemini") == {"enum": ["a"], "type": "string", "nullable": True}
    assert prop({"const": 3}, "gemini") == {"type": "integer", "description": "Constraints: always 3."}
    assert prop({"type": "integer", "examples": [3]}, "gemini")["example"] == 3
    assert not adapt(obj({"a": {"type": "null"}}), "gemini").ok
    patterns = prop({"type": "object", "patternProperties": {"^x": {"type": "string"}}, "additionalProperties": False}, "gemini")
    assert patterns["additionalProperties"] == {"type": "string"} and "^x" in patterns["description"]


def test_conditions_are_described_with_their_references_written_out():
    defs = {"Name": {"const": "x"}, "Tree": {"items": {"$ref": "#/$defs/Tree"}}}
    schema = obj({"b": {"type": "string"}}, **{"not": obj({"b": {"$ref": "#/$defs/Name"}, "t": {"$ref": "#/$defs/Tree"}})})
    for provider in ("openai", "anthropic", "gemini"):
        text = prop(schema, provider, **{"$defs": defs})["description"]
        assert '"const": "x"' in text and "again a Tree" in text and "$ref" not in text
    encoded = prop({"type": "string", "contentEncoding": "base64", "$comment": "x"}, "openai")
    assert "base64" in encoded["description"] and "$comment" not in encoded


def test_tuples_are_a_list_of_the_union():
    pair = {"type": "array", "prefixItems": [{"type": "string"}, {"type": "integer"}], "items": False}
    result = prop(pair, "openai")
    assert result["items"] == {"anyOf": [{"type": "string"}, {"type": "integer"}]} and result["maxItems"] == 2
    assert "prefixItems" in result["description"]
    older = {"type": "array", "items": [{"type": "string"}], "additionalItems": {"type": "integer"}}
    assert prop(older, "openai")["items"] == result["items"]
    assert prop({"type": "array", "items": False}, "openai") == {"type": "array", "maxItems": 0}
    adapted = adapt(obj({"a": {"type": "array", "prefixItems": [{"type": "string"}]}}), "gemini")
    assert any("limited to the same" in str(change) for change in adapted.changes)
    mixed = {"type": "array", "prefixItems": [{"type": "array", "items": {"type": "string"}}],
             "items": {"type": "object", "additionalProperties": {"type": "string"}}}
    adapted = adapt(mixed, "openai")
    assert adapted.restore({"value": [[], [], [{"key": "k", "value": "v"}]]}) == [[], {}, {"k": "v"}]


def test_older_keywords_are_understood():
    schema = obj({"n": {"type": "integer", "minimum": 3, "exclusiveMinimum": True, "maximum": 9, "exclusiveMaximum": False}},
                 required=["n"], dependencies={"n": ["m"], "m": {"required": ["n"]}})
    adapted = adapt(schema, "openai").schema
    assert adapted["properties"]["n"] == {"type": "integer", "exclusiveMinimum": 3, "maximum": 9}
    assert "dependentRequired" in adapted["description"] and "dependentSchemas" in adapted["description"]


def test_constraints_next_to_any_of_move_into_its_options():
    schema = obj({"a": {"type": "string"}, "b": {"type": "string"}}, anyOf=[{"required": ["a"]}, {"required": ["b"]}, {"type": "null"}])
    adapted = adapt(schema, "openai")
    assert adapted.wrapped and adapted.ok
    first, second = adapted.schema["properties"]["value"]["anyOf"]
    assert first["properties"]["a"] == {"type": "string"} and second["properties"]["a"] == {"type": ["string", "null"]}
    assert adapted.parse('{"value": {"a": null, "b": "x"}}') == ({"b": "x"}, [])
    same = {"type": "object", "anyOf": [{"$ref": "#/$defs/X"}]}
    assert prop(same, "openai", **{"$defs": {"X": obj({"k": {"type": "string"}})}})["anyOf"] == [{"$ref": "#/$defs/X"}]


def test_keywords_of_other_types_do_not_reach_the_provider():
    assert prop({"type": "integer", "maxLength": 3, "properties": {"x": {}}}, "openai") == {"type": "integer"}


# ------------------------------------------------------------------ references


def test_references_to_any_place_in_the_schema():
    schema = obj({"a": {"type": "string", "maxLength": 3}, "b": {"$ref": "#/properties/a"},
                  "c": {**obj({"d": {"$ref": "#/properties/c/$defs/Inner"}}), "$defs": {"Inner": {"type": "integer"}}}},
                 definitions={"a": {"type": "boolean"}}, **{"$defs": {"x": {"$ref": "#/definitions/a"}}})
    schema["properties"]["e"] = {"$ref": "#/$defs/x"}
    schema["properties"]["f"] = {"$ref": "#/definitions/a"}
    for provider in ("openai", "anthropic"):
        adapted = adapt(schema, provider)
        assert adapted.ok
        value = {"a": "x", "b": "xy", "c": {"d": 1}, "e": True, "f": False}
        assert validate(value, adapted.schema) == [] and adapted.parse(json.dumps(value)) == (value, [])
        assert validate({**value, "b": "too long"}, schema)
    assert "$ref" not in json.dumps(adapt(schema, "gemini").schema)
    assert adapt({"definitions": {"A": {"type": "string"}}, **obj({"a": {"$ref": "#/definitions/A"}})}, "gemini").ok


def test_recursive_root_that_must_be_wrapped():
    schema = {"type": "array", "items": {"$ref": "#"}}
    adapted = adapt(schema, "openai")
    assert validate({"value": [[], [[]]]}, adapted.schema) == [] and validate({"value": [{"value": []}]}, adapted.schema)
    assert adapted.parse('{"value": [[], [[]]]}') == ([[], [[]]], [])


@pytest.mark.parametrize("next_node", [
    {"$ref": "#/$defs/Node", "description": "The next node."},
    {"allOf": [{"$ref": "#/$defs/Node"}], "description": "The next node."},
    {"$ref": "#/$defs/Node", "description": "The next node.", "minProperties": 1},
    {"anyOf": [{"$ref": "#/$defs/Node"}, {"type": "null"}], "description": "The next node.", "type": ["object", "null"]},
])
def test_recursion_with_siblings(next_node):
    schema = {"$ref": "#/$defs/Node", "$defs": {"Node": obj({"v": {"type": "integer"}, "next": next_node}, required=["v"])}}
    adapted = adapt(schema, "openai")
    assert adapted.ok and "The next node." in json.dumps(adapted.schema)
    answer = {"value": {"v": 1, "next": {"v": 2, "next": None}}}
    assert validate(answer, adapted.schema) == [] and adapted.validate(answer) == []
    assert adapt(schema, "anthropic").ok
    assert any("recursive" in p for p in adapt(schema, "gemini").problems)


def test_references_that_lead_nowhere_are_errors():
    for provider in ("openai", "anthropic", "gemini"):
        with pytest.raises(ValueError, match="leads back to itself"):
            adapt(obj({"a": {"$ref": "#/$defs/A"}}, **{"$defs": {"A": {"$ref": "#/$defs/A"}}}), provider)
        with pytest.raises(ValueError, match="points to nothing"):
            adapt(obj({"a": {"$ref": "#/$defs/A"}}), provider)
    with pytest.raises(ValueError, match="JSON object"):
        adapt([1], "openai")
    with pytest.raises(ValueError, match="provider must be"):
        adapt({}, "other")


# ------------------------------------------------------------------ maps and values that cannot be expressed


def test_maps_keep_null_required_keys_and_patterns():
    adapted = adapt(obj({"m": {"type": ["object", "null"], "additionalProperties": {"type": "integer"}, "required": ["k"]}},
                        required=["m"]), "openai")
    sent = adapted.schema["properties"]["m"]
    assert sent["type"] == ["array", "null"] and "must contain the keys k" in sent["description"]
    assert adapted.parse('{"m": null}') == ({"m": None}, [])
    assert adapted.parse('{"m": [{"key": "x", "value": 1}]}')[1][0].keyword == "required"
    patterns = {"type": "object", "patternProperties": {"^x": {"type": "string"}, "^y": {"type": "integer"}}}
    adapted = adapt(patterns, "openai")
    assert adapted.wrapped and "^x" in json.dumps(adapted.schema)
    assert adapted.parse('{"value": [{"key": "y", "value": 1}]}') == ({"y": 1}, [])
    either = adapt(obj({"m": {"type": ["object", "string"], "additionalProperties": {"type": "integer"}}}), "anthropic")
    assert either.parse('{"m": [{"key": "k", "value": 1}]}') == ({"m": {"k": 1}}, [])
    assert either.parse('{"m": "text"}') == ({"m": "text"}, [])


@pytest.mark.parametrize("entries", [
    [{"key": "a", "value": 1}, {"key": "a", "value": 2}], [{"key": "a", "value": 1}, 7], [{"value": 1}], [{"key": 1, "value": 1}],
])
def test_malformed_maps_are_reported_not_repaired(entries):
    adapted = adapt(obj({"m": {"type": "object", "additionalProperties": {"type": "integer"}}}), "openai")
    data, errors = adapted.parse(json.dumps({"m": entries}))
    assert data == {"m": entries} and errors


@pytest.mark.parametrize("schema, provider", [
    ({"type": "object"}, "openai"), ({"type": "object", "additionalProperties": True}, "anthropic"), ({}, "openai"),
    (True, "openai"), ({"type": "array"}, "openai"), ({"enum": [{"x": 1}]}, "openai"), (obj({}, required=["x"]), "gemini"),
])
def test_what_a_provider_cannot_express_is_a_problem(schema, provider):
    assert not adapt(obj({"a": schema}), provider).ok


def test_extra_properties_and_impossible_ones():
    adapted = adapt(obj({"a": {"type": "string"}, "b": False}, additionalProperties={"type": "string"}), "openai")
    assert list(adapted.schema["properties"]) == ["a"] and adapted.schema["additionalProperties"] is False
    text = " ".join(map(str, adapted.changes))
    assert "no value is allowed" in text and "extra properties" in text


def test_null_that_may_mean_absent_is_read_as_the_valid_one():
    schema = obj({"card": {"type": ["string", "null"]}, "cvv": {"type": "string"}}, dependentRequired={"card": ["cvv"]})
    adapted = adapt(schema, "openai")
    assert adapted.parse('{"card": null, "cvv": null}') == ({}, [])
    assert adapted.parse('{"card": null, "cvv": "1"}') == ({"card": None, "cvv": "1"}, [])


def test_answer_is_read_as_the_option_whose_original_accepts_it():
    schema = {"anyOf": [obj({"code": {"type": "string", "pattern": "^A"}, "note": {"type": "string"}}, required=["code"]),
                        obj({"code": {"type": "string", "pattern": "^B"}, "note": {"type": ["string", "null"]}},
                            required=["code", "note"])]}
    adapted = adapt(schema, "openai")
    assert adapted.parse('{"value": {"code": "A1", "note": null}}') == ({"code": "A1"}, [])
    assert adapted.parse('{"value": {"code": "B1", "note": null}}') == ({"code": "B1", "note": None}, [])
    wrong, errors = adapted.parse('{"value": {"code": 5, "note": null}}')
    assert wrong == {"code": 5} and errors


def test_adapted_can_be_copied_and_wrong_roots_are_reported():
    adapted = copy.deepcopy(adapt(ORDER, "openai"))
    assert adapted.restore({"email": None, "customer": {"name": "Ann", "vip": None}}) == {"customer": {"name": "Ann"}}
    wrapped = adapt({"type": ["string", "null"]}, "openai")
    assert wrapped.parse("{}")[1] and wrapped.parse('{"value": null}') == (None, [])
    generic = adapt(ORDER, "generic")
    assert generic.schema == ORDER and generic.restore(GOOD) == GOOD
    assert as_tool("t", "d", ORDER, "generic")[0]["parameters"] == ORDER


@pytest.mark.parametrize("provider, key", [("openai", "parameters"), ("anthropic", "input_schema"), ("gemini", "parameters")])
def test_tool_parameters_are_always_an_object(provider, key):
    for schema in ({"type": "array", "items": {"type": "string"}}, {"type": ["object", "null"], "properties": {"a": {"type": "string"}}},
                   {"minimum": 3, "type": "integer"}):
        tool, adapted = as_tool("t", "d", schema, provider)
        assert tool[key]["type"] == "object" and adapted.wrapped
    assert adapted.restore({"value": 4}) == 4


# ------------------------------------------------------------------ the round trip


def _schema(rng, depth, names):
    """A random schema of the kind people write."""
    def sub():
        return _schema(rng, depth - 1, names)

    if names and rng.random() < 0.15:
        return {"$ref": f"#/$defs/{rng.choice(names)}", **rng.choice([{}, {"description": "text"}])}
    kind = rng.random() if depth > 0 else 0
    if kind < 0.35:
        return rng.choice([
            {"type": "string", "minLength": 1}, {"type": "string", "pattern": "^a"}, {"type": "integer", "minimum": 0},
            {"type": "number", "multipleOf": 0.5}, {"type": "boolean"}, {"enum": ["a", 1, None]}, {"const": "a"},
            {"type": ["string", "null"]}, {"type": ["integer", "string"], "maximum": 2, "maxLength": 2},
            {"type": "string", "enum": ["a", "ab"]}, {"type": "string", "not": {"const": "a"}}])
    if kind < 0.6:
        properties = {name: sub() for name in rng.sample("abc", rng.randint(1, 3))}
        required = [name for name in properties if rng.random() < 0.5]
        more = rng.choice([{}, {}, {"maxProperties": 2}, {"dependentRequired": {"a": ["b"]}},
                           {"anyOf": [{"required": [name]} for name in properties]}])
        return {"type": rng.choice(["object", ["object", "null"]]), "properties": properties, "required": required,
                "additionalProperties": False, **more}
    if kind < 0.7:
        return {"type": rng.choice(["object", ["object", "null"]]), "additionalProperties": sub(),
                **rng.choice([{}, {"minProperties": 1}])}
    if kind < 0.8:
        return {"type": "array", "items": sub(), **rng.choice([{}, {"uniqueItems": True}, {"minItems": 2}])}
    if kind < 0.87:
        return {"type": "array", "prefixItems": [sub(), sub()], "items": False}
    if kind < 0.95:
        return {"anyOf": [sub(), sub()], **rng.choice([{}, {"description": "text"}, {"type": ["object", "null"]}])}
    return {"allOf": [sub(), sub()]}


def _instance(rng, schema, root, depth=0):
    """A value that is likely to fit the schema."""
    if depth > 7:
        return None
    if "$ref" in schema:
        return _instance(rng, root["$defs"][schema["$ref"].split("/")[-1]], root, depth + 1)
    if "const" in schema or "enum" in schema:
        return schema["const"] if "const" in schema else rng.choice(schema["enum"])
    for key in ("anyOf", "allOf"):
        if key in schema and "properties" not in schema:
            return _instance(rng, rng.choice(schema[key]), root, depth + 1)
    kind = rng.choice(schema["type"]) if isinstance(schema["type"], list) else schema["type"]
    if kind == "object" and "properties" in schema:
        return {name: _instance(rng, sub, root, depth + 1) for name, sub in schema["properties"].items()
                if name in schema["required"] or rng.random() < 0.5}
    if kind == "object":
        return {name: _instance(rng, schema["additionalProperties"], root, depth + 1) for name in "xy"[:rng.randint(0, 2)]}
    if kind == "array":
        parts = schema.get("prefixItems") or [schema["items"]] * 3
        return [_instance(rng, part, root, depth + 1) for part in parts[: rng.randint(0, 3)]]
    return {"string": rng.choice(["a", "ab", "b"]), "integer": rng.choice([0, 1, 2.0]), "number": rng.choice([0.5, -1]),
            "boolean": rng.random() < 0.5}.get(kind)


def _encodings(value, sent, root):
    """The ways a model could write ``value`` in the schema it was sent (without knowing the original)."""
    while "$ref" in sent:
        sent = Validator(root).resolve(sent["$ref"])
    if "anyOf" in sent:
        for option in sent["anyOf"]:
            yield from _encodings(value, option, root)
        return
    out = value
    try:
        if isinstance(value, dict) and "array" in str(sent.get("type")):
            entry = sent["items"]["properties"]["value"]
            out = [{"key": k, "value": next(_encodings(v, entry, root))} for k, v in value.items()]
        elif isinstance(value, dict) and "properties" in sent:
            assert set(value) <= set(sent["properties"])
            out = {k: next(_encodings(value[k], sub, root)) if k in value else None
                   for k, sub in sent["properties"].items() if k in value or k in sent.get("required", [])}
        elif isinstance(value, list) and isinstance(sent.get("items"), dict):
            out = [next(_encodings(v, sent["items"], root)) for v in value]
    except (StopIteration, KeyError, AssertionError):
        return
    if Validator(root).ok(out, sent):
        yield out


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_every_valid_value_can_be_sent_and_comes_back_valid(provider):
    checked = 0
    for seed in range(700):
        rng = random.Random(seed)
        names = ["N", "M"][: rng.randint(0, 2)]
        schema = _schema(rng, 3, names)
        if names:
            schema = {**schema, "$defs": {name: _schema(rng, 2, names) for name in names}}
        try:
            adapted = adapt(schema, provider)
        except ValueError as error:
            assert "leads back to itself" in str(error)
            continue
        if not adapted.ok:
            continue
        assert "x-brillq" not in json.dumps(adapted.schema)
        for _ in range(6):
            value = _instance(rng, schema, schema)
            if validate(value, schema):
                continue
            ways = list(_encodings({"value": value} if adapted.wrapped else value, adapted.schema, adapted.schema))
            assert ways, (seed, value, schema, adapted.schema)
            assert any(not adapted.parse(json.dumps(way))[1] for way in ways), (seed, value, schema, ways)
            checked += 1
    assert checked > 1000


# ------------------------------------------------------------------ files


def test_cli_reads_and_writes_json_in_any_encoding(tmp_path, monkeypatch, capsys):
    text = '{"type": "object", "properties": {"a": {"type": "string", "description": "\u017b\u00f3\u0142w \u6f22"}}}'
    for encoding in ("utf-8-sig", "utf-16"):
        path = tmp_path / f"{encoding}.json"
        path.write_text(text, encoding=encoding)
        assert main(["check", str(path), "--json"]) == 0
        assert set(json.loads(capsys.readouterr().out)) == {"openai", "anthropic", "gemini"}
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text.encode()), encoding="cp1252"))
    assert main(["adapt", "-", "--provider", "gemini"]) == 0
    stream.flush()
    assert json.loads(stream.buffer.getvalue())["properties"]["a"]["description"] == "\u017b\u00f3\u0142w \u6f22"


def test_cli_problems_and_wrong_input(tmp_path, capsys):
    schema, answer = tmp_path / "schema.json", tmp_path / "answer.json"
    schema.write_text('{"type": "object"}', encoding="utf-8")
    assert main(["adapt", str(schema), "--provider", "openai"]) == 1
    assert "PROBLEM" in capsys.readouterr().err
    assert main(["check", str(schema), "--provider", "anthropic"]) == 1
    assert "PROBLEMS" in capsys.readouterr().out
    schema.write_text('{"type": "array", "items": {"type": "integer"}}', encoding="utf-8")
    answer.write_text('{"value": [1, 2]}', encoding="utf-8")
    assert main(["validate", str(answer), "--schema", str(schema), "--provider", "openai"]) == 0
    assert "valid" in capsys.readouterr().out
    schema.write_text('{"$ref": "#/$defs/X"}', encoding="utf-8")
    assert main(["validate", str(answer), "--schema", str(schema)]) == 2
    assert "points to nothing" in capsys.readouterr().err
