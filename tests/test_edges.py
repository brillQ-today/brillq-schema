"""Cases at the edge: parts of allOf that say the same, options that nothing satisfies, values of mixed types."""

import json

import pytest
from test_report import check

from brillq_schema import adapt, compare, load_schema, validate, visual

CLOSED = ("openai", "anthropic")


def field(schema, required=True):
    return {"type": "object", "properties": {"a": schema}, "required": ["a"] if required else []}


def adapted_field(schema, provider="openai", required=True):
    result = adapt(field(schema, required), provider)
    return result.schema["properties"]["a"], result


def test_a_schema_as_text_or_from_a_model_class():
    class Order:
        @staticmethod
        def model_json_schema():
            return field({"type": "integer"})

    expected = adapt(field({"type": "integer"}), "openai").schema
    assert adapt(Order, "openai").schema == expected
    assert adapt(json.dumps(field({"type": "integer"})), "openai").schema == expected
    with pytest.raises(ValueError, match="must be a JSON object, got list"):
        load_schema("[1, 2]")


def test_parts_that_say_the_same_are_said_once():
    node, result = adapted_field({"allOf": [{"type": "array", "contains": {"const": 1}}, {"contains": {"const": 1}}]}, "anthropic")
    assert node["description"].count("contains") == 1 and "must also match" not in node["description"]
    node, _ = adapted_field({"allOf": [{"const": 1.0}, {"const": 1}]})
    assert node["const"] == 1
    _, result = adapted_field({"allOf": [{"const": 1}, {"const": True}]})  # 1 and true are different values
    assert any("contradict" in problem for problem in result.problems)
    node, _ = adapted_field({"allOf": [{"type": "string", "title": "A"}, {"title": "B"}]})
    assert node == {"type": "string", "title": "A"}
    assert adapted_field({"allOf": [True, {"type": "string"}]})[0] == {"type": "string"}


def test_the_stricter_answer_wins_when_parts_disagree_about_repeated_items():
    schema = {"allOf": [{"type": "array", "items": {"type": "string"}, "uniqueItems": False}, {"uniqueItems": True}]}
    node, result = adapted_field(schema)
    assert "items must be unique" in node["description"]
    _, errors = result.parse('{"a": ["x", "x"]}')
    assert len(errors) == 1


def test_a_rule_that_is_switched_off_is_not_put_into_words():
    node, _ = adapted_field({"type": "array", "items": {"type": "string"}, "uniqueItems": False})
    assert node == {"type": "array", "items": {"type": "string"}}


def test_examples_travel_in_the_description():
    node, _ = adapted_field({"type": "string", "examples": ["ORD-1", "ORD-2"]})
    assert 'for example "ORD-1", "ORD-2"' in node["description"]


def test_options_that_nothing_satisfies():
    node, result = adapted_field({"anyOf": [False, {"type": "string"}]})
    assert node == {"anyOf": [{"type": "string"}]} and not result.problems
    _, result = adapted_field({"anyOf": [False]})
    assert any("no value can satisfy" in problem for problem in result.problems)
    data, errors = result.parse('{"a": "anything"}')
    assert data == {"a": "anything"} and errors


def test_positions_of_any_type():
    schema = {"type": "array", "prefixItems": [True, {"type": "string"}]}
    node, result = adapted_field(schema, "anthropic")
    assert "items" not in node and "prefixItems" in node["description"]
    assert not result.parse('{"a": [1, "x"]}')[1] and result.parse('{"a": [1, 2]}')[1]
    old_style, _ = adapted_field({"type": "array", "items": [{"type": "string"}, {"type": "integer"}]})
    assert old_style["items"] == {"anyOf": [{"type": "string"}, {"type": "integer"}]}


def test_a_list_as_the_only_value_is_described_for_gemini():
    node, _ = adapted_field({"const": [1, 2]}, "gemini")
    assert "type" not in node and "enum" not in node and "always [1, 2]" in node["description"]


@pytest.mark.parametrize(("provider", "options"), [
    ("openai", [{"type": "string", "enum": ["auto"]}, {"type": "integer", "enum": [1, 2]}, {"type": "null"}]),
    ("gemini", [{"type": "string", "enum": ["auto"]}, {"type": "integer", "description": "Constraints: one of [1, 2]."}]),
])
def test_values_of_several_types_become_one_option_for_each_type(provider, options):
    node, result = adapted_field({"enum": ["auto", 1, 2, None]}, provider)
    assert result.ok and node["anyOf"] == options and node.get("nullable") is (True if provider == "gemini" else None)
    for value, right in (("auto", True), (2, True), (None, True), (3, False), ("on", False)):
        assert (not result.parse(json.dumps({"a": value}))[1]) is right
    numbers, _ = adapted_field({"enum": [1, 2.5]}, "openai")
    assert numbers == {"enum": [1, 2.5], "type": "number"}  # a whole number is a number too
    fixed, result = adapted_field({"type": ["string", "integer"], "const": "x"}, provider)
    assert result.ok and len(fixed["anyOf"]) == 1 and not result.parse('{"a": "x"}')[1] and result.parse('{"a": 1}')[1]


def test_an_optional_constant_keeps_its_description():
    node, result = adapted_field({"const": "x", "description": "always the same"}, required=False)
    assert node["description"] == "always the same" and {"type": "null"} in node["anyOf"]
    assert result.parse('{"a": null}') == ({}, [])


@pytest.mark.parametrize("provider", CLOSED)
def test_an_object_that_does_not_name_its_type(provider):
    schema = {"properties": {"a": {"type": "string"}}, "required": ["a"]}
    assert adapt(schema, provider).schema["type"] == "object"


def test_answers_with_more_than_was_asked_for_are_kept_and_reported():
    schema = {**field({"type": "string"}), "additionalProperties": False}
    data, errors = adapt(schema, "openai").parse('{"a": "x", "b": {"c": 1}}')
    assert data == {"a": "x", "b": {"c": 1}} and len(errors) == 1


def test_an_answer_that_fits_two_options_but_neither_original():
    options = [{"type": "string", "pattern": "^a"}, {"type": "string", "pattern": "^b"}]
    _, result = adapted_field({"anyOf": options}, "anthropic")
    data, errors = result.parse('{"a": "c"}')
    assert data == {"a": "c"} and errors


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_a_keyword_that_forbids_nothing_is_not_written_into_the_description(provider):
    part = {"type": "object", "properties": {"x": {"type": "string", "minLength": 0}}, "required": ["x"], "minProperties": 0, "propertyNames": {},
            "patternProperties": {}, "dependentRequired": {}, "dependentSchemas": {}, "unevaluatedProperties": True}
    adapted, result = adapted_field(part, provider)
    assert "description" not in adapted and "description" not in adapted["properties"]["x"]
    assert {change.detail for change in result.changes} == {"it forbids nothing"}
    again, _ = adapted_field({**part, "minProperties": 1, "propertyNames": {"pattern": "^x"}}, "openai")
    assert again["description"] == 'Constraints: at least 1 properties; propertyNames: {"pattern": "^x"}.'


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
@pytest.mark.parametrize("name", ["x-brillq-restore", "x-brillq-also"])
def test_a_schema_that_uses_the_private_names_of_the_library(provider, name):
    text = {"type": "string"}
    schema = {"type": "object", name: "a text", "required": [name, "b", "c"], "additionalProperties": False, "properties": {
        name: text, "b": {"$ref": f"#/$defs/{name}"}, "c": {"type": "array", "items": text, name: {"map": True}}}, "$defs": {name: text}}
    adapted = adapt(schema, provider)
    assert adapted.ok and [*adapted.schema["properties"]] == [name, "b", "c"]
    assert not {name, "description"} & {*adapted.schema, *adapted.schema["properties"]["c"]}
    assert provider == "gemini" or adapted.schema["$defs"] == {name: text}
    value = {name: "x", "b": "y", "c": []}
    assert adapted.parse(json.dumps(adapted.write(value))) == (value, [])


def test_a_picture_with_ignored_rules_and_fields_of_any_type():
    schema = {"type": "object", "properties": {"n": {"type": "integer", "minLength": 3, "minimum": 1}, "any": True}, "required": ["n"]}
    versions = {name: adapt(schema, name) for name in ("openai", "anthropic", "gemini")}
    stage, html = visual.draw(versions), visual.report(versions)
    check(stage, html)
    assert ("/properties/n", "minLength", 3) in list(compare.rules(schema))
    assert not validate({"n": 1}, schema)
