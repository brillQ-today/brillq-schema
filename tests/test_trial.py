"""What a schema loses at a provider, found by trial, and the report for all providers that says it."""

import copy
import json
import sys

import pytest

from brillq_schema import Loss, Trial, adapt, trial, validate
from brillq_schema.cli import main
from brillq_schema.compare import grouped, matrix, rows_of, summary
from brillq_schema.visual import draw, report

ALL = ("openai", "anthropic", "gemini")
TEXT = {"type": ["string", "null"]}
OPEN = "a property that is not listed cannot be given"


def record(properties, required=(), **more):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False, **more}


def losses(schema, provider, **more):
    return {loss.path: loss.what for loss in trial(adapt(schema, provider, **more)).losses}


# ------------------------------------------------------------------ what is found


@pytest.mark.parametrize("schema, place, openai, others", [
    (record({"note": TEXT}), "/properties/note", "left out comes back as null", None),
    (record({"a": {"type": "object", "properties": {"b": {"type": "string"}}}}, ["a"]), "/properties/a/additionalProperties", OPEN, OPEN),
    ({"type": "array", "items": {"$ref": "#/$defs/N"}, "$defs": {"N": record({"note": TEXT})}}, "/$defs/N/properties/note",
     "left out comes back as null", None),
    (record({"m": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "object", "additionalProperties": {"type": "string"}}]}}, ["m"]),
     "/properties/m/anyOf/1", "{} comes back as []", "{} comes back as []"),
    (record({"v": {"type": ["string", "object"], "properties": {}, "additionalProperties": False}, "n": {"type": "integer", "maximum": 5}}, ["v", "n"]),
     "", None, None),
    (record({"pair": {"type": "array", "prefixItems": [{"type": "string"}, {"type": "integer"}], "items": False}}, ["pair"]), "", None, None),
])
def test_a_loss_is_found_with_its_place(schema, place, openai, others):
    for provider, what in zip(ALL, (openai, others, others)):
        assert losses(schema, provider) == ({place: what} if what else {}), provider
        found = trial(adapt(schema, provider))
        assert found.tried > 1 and found.untried == []
    if openai == "left out comes back as null":  # with a word of its own for what is left out nothing is lost
        assert losses(schema, "openai", absent="object") == {}


def test_a_loss_says_what_it_is():
    kept, changed = trial(adapt(record({"a": TEXT, "b": {"type": "object", "properties": {}}}), "openai")).losses[::-1]
    assert (str(changed), changed.changed) == ("/properties/a: left out comes back as null", True)
    assert (str(kept), kept.changed) == (f"/properties/b/additionalProperties: {OPEN}", False)
    assert str(Loss("", "x", False)) == "#: x"
    assert trial(adapt({"type": "string"}, "generic")) == Trial()


SHOP = record({
    "kind": {"enum": ["a", "b", "c"]}, "count": {"type": "integer", "minimum": 1, "maximum": 9}, "note": TEXT, "name": {"type": "string", "maxLength": 5},
    "lines": {"type": "array", "maxItems": 4, "items": record({"id": {"type": "string", "pattern": "^[A-Z]{2}-\\d+$"}, "price": {"type": "number", "minimum": 0}}, ["id"])},
    "either": {"anyOf": [{"type": "boolean"}, record({"x": {"type": "string", "format": "date"}})]}, "tags": {"type": "object", "additionalProperties": {"type": "string"}}},
    ["kind", "lines"])


def sabotaged(provider, change):
    """An adapter with a mistake that it does not know of: the plan is changed, and no note says so."""
    adapted = adapt(SHOP, provider, absent="object")
    assert trial(adapted).losses == []
    adapted.plan = copy.deepcopy(adapted.plan)
    change(adapted.plan["properties"])
    return trial(adapted).losses


def last(node, kind):
    return next(part for part in (node, *node.get("anyOf", ())) if part.get("type") == kind)


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
@pytest.mark.parametrize("change, place, what", [
    (lambda parts: parts["kind"]["enum"].remove("b"), "/properties/kind", '"b" cannot be given'),
    (lambda parts: last(parts["count"], "integer").update(maximum=8), "/properties/count", "9 cannot be given"),
    (lambda parts: last(parts["name"], "string").update(maxLength=4), "/properties/name", "5 characters cannot be given"),
    (lambda parts: parts["lines"].update(maxItems=3), "/properties/lines", "4 items cannot be given"),
    (lambda parts: parts["lines"]["items"]["properties"].pop("price"), "/properties/lines/items/properties/price", '0, 1, 0.5 cannot be given'),
    (lambda parts: last(parts["either"], "object")["properties"].pop("x"), "/properties/either/anyOf/1/properties/x", '"2026-01-31" cannot be given'),
    (lambda parts: last(parts["tags"], "array").pop("x-brillq-restore"), "/properties/tags", None),
])
def test_a_mistake_that_no_note_mentions_is_found(provider, change, place, what):
    found = {loss.path: loss.what for loss in sabotaged(provider, change)}
    if what and place in found:
        assert what in found[place]
    else:  # OpenAI demands every property, so without one of them the object around it cannot be given
        assert any(place.startswith(path) or path.startswith(place) for path in found), found


def test_the_same_schema_gives_the_same_trial():
    first, second = (trial(adapt(json.loads(json.dumps(SHOP)), "openai")) for _ in range(2))
    assert first == second and first.tried > 20


def test_an_option_is_tried_with_what_sets_it_apart():
    """No property is required, so an object without its kind fits both options, and then ``oneOf`` takes none."""
    options = [{"type": "object", "properties": {"kind": {"const": kind}, name: {"type": "integer"}}} for kind, name in (("a", "x"), ("b", "y"))]
    found = trial(adapt(record({"part": {"oneOf": options}}, ["part"]), "anthropic"))
    assert found.untried == []
    assert [str(loss) for loss in found.losses] == [f"/properties/part/oneOf/{number}/additionalProperties: {OPEN}" for number in (0, 1)]


def test_a_reference_is_tried_where_it_stands():
    """The values belong to the options of the definition, and the places that refer to it are tried as well."""
    parts = {"a": {"$ref": "#/$defs/A"}, "b": {"type": "array", "items": {"$ref": "#/$defs/A"}}, "c": {"anyOf": [{"$ref": "#/$defs/A"}, {"type": "boolean"}]}}
    schema = record(parts, ["a"], **{"$defs": {"A": {"anyOf": [{"type": "string"}, {"type": "integer"}]}}})
    found = trial(adapt(schema, "openai"))
    assert found.untried == [] and found.losses == []


# ------------------------------------------------------------------ what cannot be tried


@pytest.mark.parametrize("schema, untried", [
    (record({"a": False, "b": TEXT}), ["/properties/a"]),
    ({"type": "array", "items": False, "minItems": 1}, ["#"]),
    ({"type": "array", "prefixItems": [{"type": "string"}, False, {"type": "integer"}]}, ["/prefixItems/1"]),
    ({"type": "array", "uniqueItems": True, "minItems": 3, "items": {"type": "boolean"}}, ["#"]),
    ({"$ref": "#/$defs/A", "$defs": {"A": record({"b": {"$ref": "#/$defs/A"}}, ["b"])}}, ["#"]),  # a loop without an end
    ({"$ref": "#/$defs/B", "$defs": {"A": record({"b": {"$ref": "#/$defs/B"}}, ["b"]), "B": {"anyOf": [{"$ref": "#/$defs/A"}, {"type": "null"}]}}}, []),
])
def test_places_for_which_no_value_exists(schema, untried):
    assert trial(adapt(schema, "openai")).untried == untried


def test_a_schema_that_accepts_nothing_is_named():
    """Such schemas are in use: every measure is required, and each option forbids the others."""
    shape = record({"radius": {"type": "number"}, "side": {"type": "number"}}, ["radius", "side"],
                   oneOf=[{"required": ["radius"]}, {"required": ["side"]}])
    found = trial(adapt(record({"shape": shape}, ["shape"]), "anthropic"))
    assert found == Trial([], 0, ["#"])
    assert trial(adapt(record({"shape": shape}), "anthropic")).untried == ["/properties/shape"]


def test_a_trial_ends_after_a_fixed_amount_of_work(monkeypatch):
    module = sys.modules["brillq_schema.trial"]
    schema = record({f"p{number}": {"type": "object", "properties": {"a": {"type": "string"}}} for number in range(40)})
    whole = trial(adapt(schema, "openai"))
    assert whole.untried == [] and len(whole.losses) == 40
    monkeypatch.setattr(module, "MOST", 4_000)
    part = trial(adapt(schema, "openai"))
    assert part.untried[-1] == "what is left after 4,000 steps" and 0 < len(part.losses) < 40
    assert part == trial(adapt(schema, "openai"))


def test_what_is_nested_too_deeply_is_not_tried():
    schema = {"type": "string"}
    for _ in range(150):
        schema = {"type": "array", "items": schema}
    limit = sys.getrecursionlimit()
    adapted = adapt(schema, "anthropic")
    try:
        sys.setrecursionlimit(limit // 2)
        assert trial(adapted).untried[-1:] == ["what is nested too deeply"]
    finally:
        sys.setrecursionlimit(limit)


# ------------------------------------------------------------------ the values that are tried


WRONG = {"type": "string", "pattern": "(ab"}
WHY = "the pattern '(ab' cannot be checked: missing ), unterminated subpattern at position 0"
STRING = {"type": "string"}


@pytest.mark.parametrize("part, place", [
    (WRONG, ""), ({"anyOf": [WRONG, {"type": "integer"}]}, "/anyOf/0"), ({"anyOf": [WRONG, STRING]}, ""), ({"type": "array", "items": WRONG}, "/items"),
    ({"type": "array", "items": WRONG, "minItems": 1}, ""), ({"type": "string", "not": {"pattern": "(ab"}}, ""),
    ({"type": "object", "patternProperties": {"(ab": STRING}}, "/additionalProperties"), ({"type": "object", "additionalProperties": WRONG}, "/additionalProperties"),
    ({"type": "object", "patternProperties": {"(ab": STRING}, "additionalProperties": False, "minProperties": 1}, ""),
    ({"type": "object", "propertyNames": {"pattern": "(ab"}, "additionalProperties": STRING}, "/additionalProperties")])
def test_a_pattern_that_cannot_be_checked_stops_nothing_but_its_own_place(part, place):
    """The reason stands beside the place, and what is lost elsewhere is found as in any other schema."""
    for provider in ALL:
        found = trial(adapt(record({"a": part, "b": {"type": "object", "properties": {"x": STRING}}}), provider))
        assert found.untried == [f"/properties/a{place}: {WHY}"], provider
        assert {loss.path: loss.what for loss in found.losses} == {"/properties/b/additionalProperties": OPEN}, provider
        assert trial(adapt(record({"a": part, "b": STRING}, ["a"]), provider)).untried == [f"/properties/a{place}: {WHY}" if place else f"#: {WHY}"], provider


def test_a_pattern_that_tells_which_option_an_answer_took_keeps_it_from_being_read():
    """OpenAI and Gemini get a tuple as a list whose items are the first or the second of its schemas."""
    first, second = (f"/properties/a/prefixItems/{number}: {WHY}" for number in (0, 1))
    for provider, untried in (("openai", [first, second]), ("anthropic", [second]), ("gemini", [first, second])):
        assert trial(adapt(record({"a": {"type": "array", "prefixItems": [STRING, WRONG]}, "b": STRING}), provider)).untried == untried


def test_no_text_is_sought_for_a_very_long_pattern():
    for repeated, untried in ((4990, []), (5010, ["/properties/a"])):
        found = trial(adapt(record({"a": {"type": "string", "pattern": f"^{'ab' * repeated}$"}, "b": TEXT}), "anthropic"))
        assert found.untried == untried and found.tried


@pytest.mark.parametrize("schema, untried", [
    ({"type": "array", "items": {"type": "string", "enum": []}}, ["/items"]), ({"type": "array", "prefixItems": [STRING], "items": False}, []), ({"type": "array", "items": False}, []),
    ({"type": "array", "prefixItems": [{"const": 1}], "items": {"const": 1}, "uniqueItems": True}, ["/items"]),
    ({"type": "object", "additionalProperties": {"type": "integer", "minimum": 2, "maximum": 1}}, ["/additionalProperties"]), (record({}), [])])
def test_items_and_further_properties_without_a_value_are_named(schema, untried):
    assert trial(adapt(schema, "anthropic")).untried == untried


@pytest.mark.parametrize("pattern", [
    r"^[A-Z]{2}-\d+$", r"^(draft|final)$", r"^#(?:[0-9a-f]{3}){1,2}$", r"^\+?[1-9]\d{6,14}$", r"^(?=.*\d)(?=.*[a-z])(?=.*[A-Z]).{8,}$", r"^(?!x)[a-z]+$",
    r"^\p{L}+$", r"^[^\s@]+@[^\s@]+\.[a-z]{2,}$", r"^\x41\u0042\cJ?$", r"^a|b$", r"^(?<year>\d{4})-(0[1-9]|1[0-2])$", r"^.{3}$", r"^[\w.-]*$"])
def test_a_text_is_found_for_a_pattern(pattern):
    found = trial(adapt({"type": "string", "pattern": pattern}, "anthropic"))
    assert found.untried == [] and found.tried and not found.losses


def test_a_text_is_found_for_every_format():
    module = sys.modules["brillq_schema.trial"]
    for name, text in module.TEXTS.items():
        assert validate(text, {"type": "string", "format": name}) == [], name


@pytest.mark.parametrize("schema, value", [
    (record({"a": {"type": "integer"}, "b": {"type": "integer"}}, ["a"], dependentRequired={"a": ["b"]}), {"a": 0, "b": 0}),
    (record({"a": TEXT, "b": TEXT, "c": TEXT}, minProperties=3), {"a": "a", "b": "a", "c": "a"}),
    (record({"kind": {"enum": ["a", "b"]}, "x": TEXT}, ["kind"], **{"if": {"properties": {"kind": {"const": "a"}}}, "then": {"required": ["x"]}}), None),
    ({"type": "array", "uniqueItems": True, "minItems": 3, "items": {"type": "integer"}}, None),
    ({"type": "array", "contains": {"const": 7}, "minContains": 2, "items": {"type": "integer"}, "minItems": 3}, None),
    ({"type": "integer", "multipleOf": 7, "exclusiveMinimum": 7, "maximum": 20}, 14),
    ({"oneOf": [{"type": "integer", "multipleOf": 2}, {"type": "integer", "multipleOf": 3}]}, None),
    ({"type": "object", "propertyNames": {"pattern": "^x"}, "additionalProperties": {"type": "boolean"}, "minProperties": 1}, None),
    *(({"type": "array", "uniqueItems": True, "minItems": 2, "items": item}, None) for item in (
        {"type": "number", "multipleOf": 0.5}, {"type": "boolean"}, {"type": "string", "pattern": "^[ab]{2}$"}, record({"n": {"type": "integer"}}, ["n"]),
        {"type": "array", "items": {"type": "integer"}, "minItems": 1})),
])
def test_values_that_need_more_than_one_rule(schema, value):
    """Companions, a number of properties, items that differ: a value is found for every place."""
    module = sys.modules["brillq_schema.trial"]
    explorer = module._Explorer(adapt(schema, "anthropic"))
    first = explorer.first([(explorer.source, "")])
    assert validate(first, schema) == [] and (value is None or first == value)
    assert trial(adapt(schema, "anthropic")).untried == []


# ------------------------------------------------------------------ one report for all providers


MIXED = record({"id": {"type": "integer"}, "note": TEXT, "size": {"enum": ["S", 1]}, "open": {"type": "object", "properties": {"a": {"type": "string"}}},
                "first": {"const": None}}, ["id", "first"])


def test_the_report_in_plain_values():
    found = summary({provider: adapt(MIXED, provider) for provider in ALL})
    assert [found[provider]["takes"] for provider in ALL] == ["adapted", "adapted", "no"]
    openai = found["openai"]
    assert openai["rules"] == {"enforced": ["#: additionalProperties", "/properties/size: enum", "/properties/first: const"],
                               "reshaped": ["#: required"], "checked after": [], "without a form": []}
    assert openai["losses"] == [{"path": "/properties/note", "what": "left out comes back as null", "changed": True},
                                {"path": "/properties/open/additionalProperties", "what": OPEN, "changed": False}]
    assert openai["limits"]["depth"] == (2, 10) and openai["untried"] == openai["warnings"] == openai["problems"] == []
    assert found["gemini"]["losses"] == [] and found["gemini"]["problems"] == ["/properties/first: a value that is always null cannot be expressed for gemini"]
    assert summary({"anthropic": adapt(record({"a": {"type": "string"}}, ["a"]), "anthropic")})["anthropic"]["takes"] == "as it is"
    assert json.loads(json.dumps(found)) and matrix(found)[0] == ["takes the schema", "adapted", "adapted", "no"]
    assert matrix(found)[-3:-1] == [["cannot be given", "1 place", "1 place", "-"], ["comes back changed", "1 place", "nothing", "-"]]


def test_only_rules_are_counted_and_gemini_has_no_word_for_closed():
    """Unknown words and limits that forbid nothing are no rules; what has no effect, or what the enum says, cannot be broken."""
    schema = record({"a": {"type": "integer", "minLength": 3, "minimum": 1, "readOnly": True, "x-form": {"row": 1}},
                     "b": {"enum": ["x", "long"], "minLength": 2, "contentMediaType": "text/plain"},
                     "c": {"type": "array", "items": record({"d": {"type": "string", "minLength": 0}}, additionalProperties=True), "minItems": 0}}, ["a", "b"])
    found = summary({provider: adapt(schema, provider) for provider in ALL})
    every = ["#: required", "#: additionalProperties", "/properties/a: minLength", "/properties/a: minimum", "/properties/b: enum", "/properties/b: minLength"]
    after = {"openai": [], "anthropic": ["/properties/a: minimum"], "gemini": ["#: additionalProperties"]}
    for provider in ALL:
        named = found[provider]["rules"]
        assert named["checked after"] == after[provider] and sorted(rule for rules in named.values() for rule in rules) == sorted(every), provider
    picture = draw({provider: adapt(schema, provider) for provider in ALL}).svg("light")
    assert "no word for it at this provider, checked here" in picture
    for provider, answer in (("gemini", '{"a": 1, "b": "long", "e": 2}'), ("anthropic", '{"a": 0, "b": "long"}')):
        assert len(adapt(schema, provider).parse(answer)[1]) == 1


def test_a_rule_without_a_form_is_named_once():
    adapted = {"openai": adapt(record({"size": {"enum": [{"w": 2}]}}, ["size"]), "openai")}
    assert summary(adapted)["openai"]["rules"]["without a form"] == ["/properties/size: enum"]
    assert [row[:2] for row in rows_of(adapted)].count(("/properties/size", "enum")) == 1


def test_many_places_with_the_same_loss_are_one_line():
    found = [{"path": f"/properties/p{number}", "what": "x"} for number in range(6)] + [{"path": "#", "what": "y"}]
    assert [*grouped(found)] == ["/properties/p0, /properties/p1, /properties/p2, /properties/p3 and 2 more: x", "#: y"]


def test_check_prints_the_report_and_fails_when_a_provider_cannot_take_the_schema(tmp_path, capsys):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(MIXED), encoding="utf-8")
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].split() == [*ALL]
    assert out[1].split() == ["takes", "the", "schema", "adapted", "adapted", "no"]
    assert "  lost /properties/note: left out comes back as null" in out
    assert any(line.startswith("gemini: ") and line.endswith("PROBLEMS") for line in out)
    assert main(["check", str(path), "--provider", "openai", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert [*found] == ["openai"] and found["openai"]["takes"] == "adapted" and len(found["openai"]["losses"]) == 2
    assert main(["check", str(path), "--provider", "openai", "--absent", "object", "--json"]) == 0
    assert [loss["what"] for loss in json.loads(capsys.readouterr().out)["openai"]["losses"]] == [OPEN]


def test_check_says_what_it_could_not_try(tmp_path, capsys):
    path = tmp_path / "schema.json"
    path.write_text(json.dumps(record({"a": {"type": "integer", "minimum": 3, "maximum": 2}})), encoding="utf-8")
    assert main(["check", str(path), "--provider", "anthropic"]) == 0
    assert "  not tried: /properties/a" in capsys.readouterr().out.splitlines()


def test_adapt_and_validate_take_the_sign_for_what_is_left_out(tmp_path, capsys):
    path, answer = tmp_path / "schema.json", tmp_path / "answer.json"
    path.write_text(json.dumps(record({"note": TEXT})), encoding="utf-8")
    assert main(["adapt", str(path), "--provider", "openai", "--absent", "object"]) == 0
    assert "absent" in json.loads(capsys.readouterr().out)["$defs"]
    answer.write_text('{"note": {"absent": true}}', encoding="utf-8")
    command = ["validate", str(answer), "--schema", str(path), "--provider", "openai"]
    assert main([*command, "--absent", "object"]) == 0
    assert main(command) == 1


def test_the_picture_and_the_page_show_the_losses():
    adapted = {provider: adapt(MIXED, provider) for provider in ALL}
    page = report(adapted)
    assert "At a glance" in page and "left out comes back as null" in page and "comes back changed" in page
    picture = draw(adapted).svg("light")
    assert "2 losses" in picture and "1 loss" in picture
