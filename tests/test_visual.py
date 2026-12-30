"""The picture and the report of this library, drawn from ordinary, empty, large and hostile data."""

import json

from test_report import EVIL, check

from brillq_schema import adapt, visual
from brillq_schema.cli import main
from brillq_schema.demo import SCHEMA


def both(schema, providers=("openai", "anthropic", "gemini")):
    adapted = {provider: adapt(schema, provider) for provider in providers}
    stage, html = visual.draw(adapted), visual.report(adapted)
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
