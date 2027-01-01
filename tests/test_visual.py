"""The picture and the report of this library, drawn from ordinary, empty, large and hostile data."""

import json
import random

from test_report import EVIL, check
from test_schema import _schema

from brillq_schema import adapt, compare, visual
from brillq_schema.cli import main
from brillq_schema.demo import SCHEMA


def both(schema, providers=("openai", "anthropic", "gemini")):
    adapted = {provider: adapt(schema, provider) for provider in providers}
    found = compare.summary(adapted)
    stage, html = visual.draw(adapted, found), visual.report(adapted, found)
    check(stage, html)
    return stage.svg("light"), html


def test_every_provider_and_constraint_is_on_the_picture():
    picture, html = both(SCHEMA)
    for word in ("OpenAI", "Anthropic", "Gemini", "maxItems", "every constraint checked"):
        assert word in picture
    assert "customer_email" in html


def test_a_schema_a_provider_cannot_express():
    picture, _ = both({"$defs": {"n": {"type": "object", "properties": {"c": {"$ref": "#/$defs/n"}}}}, "$ref": "#/$defs/n"})
    assert "cannot be expressed" in picture


def states(schema, providers=("openai", "anthropic", "gemini")):
    """The state of every row of the picture, by its place and keyword."""
    return {(path, keyword): found for path, keyword, _, found in compare.rows_of({p: adapt(schema, p) for p in providers})}


def test_a_part_without_a_form_is_crossed_out_where_it_stands():
    schema = {"type": "object", "properties": {"meta": {}, "code": {"enum": [f"{n:03d}".ljust(60, "x") for n in range(251)]}}}
    assert states(schema) == {("/properties/code", "enum"): ["problem", "kept", "kept"], ("/properties/meta", ""): ["problem"] * 3}
    picture, html = both(schema)
    assert "no form for it at this provider, reported before anything is sent" in picture
    assert "meta: a value of any type" in picture and "no form" in html
    assert "no form" not in both(SCHEMA)[0]


def test_constraints_in_definitions_options_and_maps_are_rows_too():
    part = {"type": "object", "properties": {"zip": {"type": "string", "pattern": "^[0-9]{5}$"}}, "required": ["zip"]}
    found = states({"definitions": {"Part": part, "Unused": {"type": "string", "maxLength": 3}}, "type": "object", "properties": {
        "home": {"$ref": "#/definitions/Part"},
        "size": {"oneOf": [{"type": "integer", "minimum": 3}, {"type": "string"}]},
        "both": {"allOf": [{"type": "string"}, {"minLength": 3}]},
        "map": {"type": "object", "additionalProperties": {"type": "integer", "maximum": 4}},
        "pair": {"type": "array", "prefixItems": [{"type": "string", "maxLength": 2}]},
        "two": {"type": "array", "prefixItems": [{"type": "string", "maxLength": 2}, {"type": "integer"}]}},
        "required": ["home", "size", "both", "map", "pair", "two"]})
    in_words = ["kept", "described", "kept"]
    for place in (("/$defs/Part/properties/zip", "pattern"), ("/properties/size/anyOf/0", "minimum"), ("/properties/both", "minLength"),
                  ("/properties/map/additionalProperties", "maximum"), ("/properties/pair/items", "maxLength"), ("/properties/two/items/anyOf/0", "maxLength")):
        assert found[place] == in_words, place
    assert not any("Unused" in path or keyword in ("$ref", "allOf") for path, keyword in found)
    assert found["/properties/pair", "prefixItems"] == ["described"] * 3


def test_every_described_constraint_is_a_row_whatever_was_merged_on_the_way():
    seen = 0
    for seed in range(300):
        schema = _schema(random.Random(seed), 3, [])
        try:
            adapted = {provider: adapt(schema, provider) for provider in ("openai", "anthropic", "gemini")}
        except ValueError:
            continue
        rows = compare.rows_of(adapted)
        for number, one in enumerate(adapted.values()):
            shown = {keyword for _, keyword, _, found in rows if found[number] in ("described", "problem")}
            noted = {change.keyword for change in one.changes if change.action == "described"} - {"default", "examples"}
            assert noted <= shown, (seed, noted - shown)
            seen += len(noted)
        both(schema)
    assert seen > 300


def test_a_recursive_reference_is_one_row_and_a_wrapped_root_keeps_its_places():
    node = {"type": "object", "properties": {"next": {"$ref": "#/$defs/N"}, "v": {"type": "integer", "maximum": 3}}}
    assert states({"$defs": {"N": node}, "type": "object", "properties": {"n": {"$ref": "#/$defs/N"}}, "required": ["n"]}) == {
        ("", "required"): ["kept"] * 3, ("/$defs/N/properties/next", "$ref"): ["kept", "problem", "problem"],
        ("/$defs/N/properties/v", "maximum"): ["kept", "described", "kept"]}
    assert states({"type": "array", "uniqueItems": True, "items": {"type": "string", "format": "uri"}}) == {
        ("", "uniqueItems"): ["described"] * 3, ("/items", "format"): ["described", "kept", "described"]}
    assert states({}) == {("", ""): ["problem"] * 3}


def test_empty_single_provider_large_and_hostile_schemas():
    both({"type": "object", "properties": {}})
    both(SCHEMA, ("gemini",))
    name = EVIL.replace("\ud800", "")
    picture, _ = both({"type": "object", "properties": {
        f"p{i}{name if i == 3 else ''}": {"type": "string", "pattern": "a" * i, "maxLength": i} for i in range(60)}})
    assert "more" in picture


def test_check_saves_the_report(tmp_path, capsys):
    (tmp_path / "s.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
    assert main(["check", str(tmp_path / "s.json"), "--json", "--report", str(tmp_path / "r.html")]) == 0
    json.loads(capsys.readouterr().out)
    assert "Anthropic" in (tmp_path / "r.html").read_text(encoding="utf-8")
