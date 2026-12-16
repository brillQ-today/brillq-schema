import json

import pytest

from brillq_schema import adapt, as_tool, load_schema, validate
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
