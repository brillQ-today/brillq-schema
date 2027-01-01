"""The sizes that providers take, each tried at its limit and one step beyond it."""

import json
import random

import pytest
from test_schema import _schema

from brillq_schema import adapt, visual
from brillq_schema.cli import main

OTHERS = ("anthropic", "gemini")


def words(count, characters):
    """``count`` different strings that have ``characters`` characters together."""
    size, more = divmod(characters, count)
    out = [f"{number:04d}".ljust(size + (number < more), "x") for number in range(count)]
    assert len(set(out)) == count and sum(map(len, out)) == characters
    return out


def record(properties, required=True, **more):
    return {"type": "object", "properties": properties, "required": list(properties) if required else [], **more}


PLACES = {
    "a required property": lambda enum: record({"code": enum}),
    "an optional property": lambda enum: record({"code": enum}, required=False),
    "the items of a list": lambda enum: record({"codes": {"type": "array", "items": enum}}),
    "the values of a map": lambda enum: record({"codes": {"type": "object", "additionalProperties": enum}}),
    "an option": lambda enum: record({"code": {"oneOf": [enum, {"type": "integer"}]}}),
    "a definition": lambda enum: record({"a": {"$ref": "#/$defs/Code"}, "b": {"$ref": "#/$defs/Code"}}, **{"$defs": {"Code": enum}}),
    "the root": lambda enum: enum,
}


# ------------------------------------------------------------------ one enum: 15,000 characters above 250 values


def test_251_values_with_15060_characters_are_reported():
    adapted = adapt(record({"code": {"type": "string", "enum": [f"{number:03d}".ljust(60, "x") for number in range(251)]}}), "openai")
    assert not adapted.ok and adapted.problems == [
        "/properties/code: enum with 251 values and 15060 characters exceeds the OpenAI limit of 15000 characters for more than 250 values"]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize(("values", "characters", "fits"), [
    (250, 14_999, True), (250, 15_000, True), (250, 15_001, True),
    (251, 14_999, True), (251, 15_000, True), (251, 15_001, False),
])
def test_an_enum_of_more_than_250_values_has_at_most_15000_characters(values, characters, fits, place):
    for enum in ({"type": "string", "enum": words(values, characters)}, {"enum": words(values, characters)}):
        adapted = adapt(PLACES[place](enum), "openai")
        assert adapted.ok is fits
        assert [f"enum with {values} values and {characters} characters" in problem for problem in adapted.problems] == [True] * (not fits)
        assert all(adapt(PLACES[place](enum), other).ok for other in OTHERS)


def test_characters_are_those_of_unicode():
    faces = [f"{number:03d}" + "\U0001f600" * 56 for number in range(251)]  # 14,809 characters, 28,865 in UTF-16, 56,977 bytes
    assert adapt(record({"face": {"enum": faces}}), "openai").ok
    assert not adapt(record({"face": {"enum": [face + "\u00e9" for face in faces]}}), "openai").ok


def test_null_is_a_value_and_numbers_have_no_characters():
    for strings, fits in ((249, True), (250, False)):
        enum = {"type": ["string", "null"], "enum": [*words(strings, 15_001), None]}
        assert adapt(record({"code": enum}), "openai").ok is fits
        assert adapt(record({"code": enum}, required=False), "openai").ok is fits
    assert adapt(record({"number": {"enum": [10**60 + number for number in range(300)]}}), "openai").ok


def test_the_limit_holds_for_each_enum_apart():
    full = {"type": "string", "enum": words(251, 15_000)}
    assert adapt(record({"a": full, "b": full}), "openai").ok
    over = adapt(record({"a": full, "b": {"type": "string", "enum": words(251, 15_001)}}), "openai").problems
    assert len(over) == 1 and over[0].startswith("/properties/b: ")


# ------------------------------------------------------------------ the whole schema


@pytest.mark.parametrize("required", [True, False])
def test_1000_values_in_all_enums(required):
    def enums(count):
        return record({f"p{part}": {"enum": [f"{part}-{number}" for number in range(count // 10 + (part < count % 10))]}
                       for part in range(10)}, required)
    assert adapt(enums(1000), "openai").ok  # the null that stands for a missing property is not one more value
    assert adapt(enums(1001), "openai").problems == ["enum_values 1001 exceeds the OpenAI limit of 1000"]


def test_120000_characters_in_names_and_values():
    def schema(characters):
        long = [{"const": "x" * 20_000}, {"enum": ["y" * 29_990, 10**400, None]}, {"$ref": "#/$defs/" + "D" * 30_000}]
        properties = dict(zip(("a", "b", "c"), long))
        rest = characters - 20_000 - 29_990 - 30_000 - 3
        return record({**properties, "n" * rest: {"type": "boolean", "description": "not counted " * 5_000}},
                      **{"$defs": {"D" * 30_000: {"type": "integer"}}})
    assert adapt(schema(120_000), "openai").ok
    assert adapt(schema(120_001), "openai").problems == ["characters 120001 exceeds the OpenAI limit of 120000"]


def test_5000_properties_and_10_levels_of_objects():
    def many(count):
        return record({f"p{number}": {"type": "string"} for number in range(count)})

    def deep(levels):
        schema = {"type": "string"}
        for _ in range(levels):
            schema = record({"x": {"type": "array", "items": schema}})
        return schema
    assert adapt(many(5000), "openai").ok and adapt(deep(10), "openai").ok
    assert adapt(many(5001), "openai").problems == ["properties 5001 exceeds the OpenAI limit of 5000"]
    assert adapt(deep(11), "openai").problems == ["depth 11 exceeds the OpenAI limit of 10"]


# ------------------------------------------------------------------ limits of some models only


def test_choices_that_earlier_models_of_anthropic_limit_are_warnings():
    def schema(optional, unions):
        free = [{f"o{number}": {"type": "string"} for number in numbers} for numbers in (range(12), range(12, optional))]
        several = {f"u{number}": {"type": ["string", "null"]} if number % 2 else {"anyOf": [{"type": "string"}, {"type": "integer"}]}
                   for number in range(unions)}
        inner = {"type": "array", "items": {"$ref": "#/$defs/Part"}}
        more = {"more": {"type": "array", "items": record(free[1], required=False)}}
        return {**record({**several, "parts": inner, **more}), "$defs": {"Part": record(free[0], required=False)}}
    within = adapt(schema(24, 16), "anthropic")
    assert within.ok and within.warnings == []
    over = adapt(schema(25, 17), "anthropic")
    assert over.ok and over.warnings == [
        "25 optional properties: models up to version 5.5 take at most 24 in one request",
        "17 properties with anyOf or several types: models up to version 5.5 take at most 16 in one request"]
    assert not any(adapt(schema(25, 17), other).warnings for other in ("openai", "gemini", "generic"))


def test_many_optional_properties_in_one_object_are_a_warning_below_the_published_limit():
    """Two earlier models of Anthropic refused an object with 13 optional texts as too complex; a later one took 30."""
    def schema(optional):
        return record({f"o{number}": {"type": "string"} for number in range(optional)}, required=False)
    assert adapt(schema(12), "anthropic").warnings == []
    assert adapt(schema(13), "anthropic").warnings == [
        "13 optional properties in one object: models up to version 5.5 can refuse that as too complex"]
    assert adapt(schema(13), "anthropic").ok and len(adapt(schema(25), "anthropic").warnings) == 1


def test_required_properties_come_first_for_anthropic():
    """Earlier models can skip an optional property that stands before a required one, and never come back to it."""
    parts = {"notes": {"type": "string"}, "name": {"type": "string"}, "age": {"type": "integer"}, "email": {"type": "string"}, "city": {"type": "string"}}
    schema = {**record(parts), "required": ["email", "name"]}
    adapted = adapt(schema, "anthropic")
    assert list(adapted.schema["properties"]) == ["name", "email", "notes", "age", "city"]
    assert [str(change) for change in adapted.changes] == ["#: properties converted (optional properties moved behind the required ones: notes, age)"]
    for other in ("openai", "gemini", "generic"):
        assert list(adapt(schema, other).schema["properties"]) == list(parts)
    for required in ([], ["notes"], ["notes", "name"], [*parts]):
        assert adapt({**schema, "required": required}, "anthropic").changes == []


def test_warnings_are_shown_and_do_not_count_as_problems(tmp_path, capsys):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(record({f"p{number}": {"type": "string"} for number in range(30)}, required=False)), encoding="utf-8")
    assert main(["check", str(path), "--provider", "anthropic"]) == 0
    out = capsys.readouterr().out
    assert "anthropic: 0 change(s), ok\n  ~ 30 optional properties: models up to version 5.5" in out
    assert main(["check", str(path), "--json"]) == 0
    assert [len(one["warnings"]) for one in json.loads(capsys.readouterr().out).values()] == [0, 1, 0]
    assert main(["adapt", str(path), "--provider", "anthropic"]) == 0
    assert "warning 30 optional properties" in capsys.readouterr().err
    page = visual.report({"anthropic": adapt(json.loads(path.read_text(encoding="utf-8")), "anthropic")})
    assert "some models" in page and "30 optional properties" in page


# ------------------------------------------------------------------ the form of each schema


def test_every_schema_for_openai_names_one_type():
    """OpenAI's own validator (openai-java) wants one of type, anyOf and $ref, and in type one name, alone or with null."""
    seen = 0
    for seed in range(400):
        rng = random.Random(seed)
        try:
            adapted = adapt(_schema(rng, 3, []), "openai")
        except ValueError:
            continue
        if not adapted.ok:
            continue
        for node in _schemas(adapted.schema):
            assert len({"type", "anyOf", "$ref"} & set(node)) == 1, (seed, node)
            kinds = node.get("type", "string")
            assert isinstance(kinds, str) or (len(kinds) == 2 and "null" in kinds), (seed, node)
            seen += 1
    assert seen > 2000


def _schemas(node):
    yield node
    for child in (*node.get("properties", {}).values(), *node.get("anyOf", []), *([node["items"]] if "items" in node else [])):
        yield from _schemas(child)
