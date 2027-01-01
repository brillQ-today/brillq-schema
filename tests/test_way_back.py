"""From the answer of a provider back to the original schema: every reading tried by brute force on random schemas, and the edges."""

import itertools
import json
import random

import pytest

from brillq_schema import adapt, as_tool, restore, trial, validate
from brillq_schema.validate import equal

TEXT = {"type": ["string", "null"]}
LEFT_OUT = object()


def record(properties, required=(), **more):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False, **more}


# ------------------------------------------------------------------ random schemas whose properties depend on each other


def condition(rng, names):
    name = rng.choice(names)
    return rng.choice([
        {"required": [name]}, {"not": {"required": [name]}}, {"required": rng.sample(names, min(2, len(names)))}, {"minProperties": 2},
        {"maxProperties": 1}, {"properties": {name: {"const": None}}, "required": [name]}, {"properties": {name: {"type": "string"}}},
        {"properties": {name: {"required": ["a"]}}}, {"properties": {name: {"not": {"required": ["b"]}}}}])


def rule(rng, names):
    return rng.choice([
        {"dependentRequired": {rng.choice(names): [rng.choice(names)]}}, {"dependentSchemas": {rng.choice(names): condition(rng, names)}},
        {"if": condition(rng, names), "then": condition(rng, names), "else": condition(rng, names)}, {"not": condition(rng, names)},
        {"minProperties": rng.randint(1, 2)}, {"maxProperties": rng.randint(1, 2)}, {"allOf": [condition(rng, names), condition(rng, names)]},
        {"anyOf": [condition(rng, names), condition(rng, names)]}, {"oneOf": [condition(rng, names), condition(rng, names)]}])


def an_object(rng, depth):
    properties = {}
    for name in rng.sample("abcd", rng.randint(1, 4)):
        inner = an_object(rng, depth - 1) if depth and rng.random() < 0.5 else None
        properties[name] = (rng.choice([TEXT, TEXT, {"enum": ["a", None]}, {"type": "string"}]) if inner is None else rng.choice([
            inner, {"type": "array", "items": inner}, {"type": "array", "items": inner, "uniqueItems": True},
            {"type": "object", "additionalProperties": inner}]))
    schema = record(properties, [name for name in properties if rng.random() < 0.25])
    for _ in range(rng.randint(0, 2)):
        schema.update(rule(rng, list(properties)))
    return schema


def an_answer(rng, schema):
    """An answer in the form of OpenAI: every property is there, and null may stand for one that is left out."""
    if "properties" in schema:
        return {name: None if name not in schema["required"] and rng.random() < 0.6 else an_answer(rng, sub) for name, sub in schema["properties"].items()}
    if "items" in schema:
        return [an_answer(rng, schema["items"]) for _ in range(rng.randint(0, 2))]
    if "additionalProperties" in schema:
        return [{"key": key, "value": an_answer(rng, schema["additionalProperties"])} for key in rng.sample("xyz", rng.randint(0, 2))]
    return rng.choice(["a", None]) if validate(None, schema) == [] else "a"


def readings(answer, schema):
    """Everything that an answer can mean: each null of an optional property is null, where that is allowed, or left out."""
    if isinstance(answer, dict):
        ways = [[LEFT_OUT, *([None] if validate(None, sub) == [] else [])] if answer[name] is None and name not in schema["required"]
                else [*readings(answer[name], sub)] for name, sub in schema["properties"].items()]
        for way in itertools.product(*ways):
            yield {name: value for name, value in zip(schema["properties"], way) if value is not LEFT_OUT}
    elif isinstance(answer, list) and "items" in schema:
        yield from map(list, itertools.product(*([*readings(item, schema["items"])] for item in answer)))
    elif isinstance(answer, list):
        for way in itertools.product(*([*readings(pair["value"], schema["additionalProperties"])] for pair in answer)):
            yield dict(zip([pair["key"] for pair in answer], way))
    else:
        yield answer


def nulls(value, path=()):
    if value is None:
        return {path}
    inside = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return {place for key, one in inside for place in nulls(one, (*path, key))}


@pytest.mark.parametrize("part", range(4))
def test_every_reading_of_random_answers(part):
    """A valid reading is found whenever there is one, no invalid answer is handed on, and no null is dropped without need."""
    found = {"one valid reading of several": 0, "no valid reading": 0, "several valid readings": 0}
    for seed in range(part, 240, 4):
        rng = random.Random(seed)
        schema = an_object(rng, 2)
        adapted = adapt(schema, "openai")
        others = [adapt(schema, "openai", absent="object"), adapt(schema, "anthropic"), adapt(schema, "gemini")]
        for _ in range(6 if adapted.ok else 0):
            answer = an_answer(rng, schema)
            sent = {"value": answer} if adapted.wrapped else answer
            every = [*itertools.islice(readings(answer, schema), 513)]
            if len(every) > 512 or validate(sent, adapted.schema):
                continue
            valid = [one for one in every if validate(one, schema) == []]
            back, errors = adapted.parse(json.dumps(sent))
            where = f"seed {seed}: {json.dumps(schema)} {json.dumps(sent)} {json.dumps(back)}"
            assert bool(errors) == (not valid), where
            if not valid:
                found["no valid reading"] += 1
                continue
            assert any(equal(back, one) for one in valid), where
            assert not any(nulls(one) > nulls(back) for one in valid), where
            found["several valid readings" if len(valid) > 1 else "one valid reading of several"] += len(every) > 1
            for other in others:  # with a form for what is left out, and where properties may be left out, nothing is lost
                value = rng.choice(valid)
                if other.ok:
                    assert equal(other.parse(json.dumps(other.write(value)))[0], value), where
    assert all(number > 10 for number in found.values()), found


def test_a_property_that_only_one_of_several_options_demands():
    """The answer fits two options where one is allowed. Without the null only the second one is left, so the null stood for nothing."""
    inner = record({"a": TEXT}, ["a"])
    for wrap, deep in ((lambda part: part, lambda value: value), (lambda part: {"type": "array", "items": part}, lambda value: [value]),
                       (lambda part: record({"b": part}, ["b"]), lambda value: {"b": value})):
        schema = {"oneOf": [record({"in": wrap(inner)}, ["in"]), {"type": "object", "properties": {"more": {"type": "integer"}}}]}
        back, errors = adapt(schema, "openai").parse(json.dumps({"value": {"in": deep({"a": None})}}))
        assert (back, errors) == ({"in": deep({})}, [])
    alone = record({"in": {"anyOf": [inner, {"type": "null"}]}}, ["in"], **{"not": {"properties": {"in": {"required": ["a"]}}}})
    back, errors = adapt(alone, "openai").parse('{"in": {"a": null}}')  # no other option lets go of it
    assert back == {"in": {"a": None}} and errors


def test_the_option_that_the_answer_was_written_for_says_what_a_null_means():
    """Only the first option has a second property, and there ``a`` is never null. So each value has a form that comes back exactly."""
    options = [record({"a": {"type": "string"}, "b": {"type": "string"}}), record({"a": TEXT})]
    for schema in ({"anyOf": options}, {"anyOf": options[::-1]}):
        adapted = adapt(schema, "openai")
        for answer, value in (({"a": None, "b": None}, {}), ({"a": None}, {"a": None}), ({"a": None, "b": "x"}, {"b": "x"}), ({"a": "x"}, {"a": "x"})):
            assert adapted.parse(json.dumps({"value": answer})) == (value, [])
            assert adapted.write(value) == {"value": answer}
        assert trial(adapted).losses == []


def test_a_property_whose_name_is_not_allowed_was_left_out():
    """The names are judged like everything else, also where the rule stands in a part, or in the same part twice."""
    short = {"propertyNames": {"maxLength": 1}}
    for more in (short, {"allOf": [True, {"$ref": "#/$defs/S"}, {"$ref": "#/$defs/S"}], "$defs": {"S": short}}):
        assert adapt(record({"a": TEXT, "bb": TEXT}, **more), "openai").parse('{"a": null, "bb": null}') == ({"a": None}, [])


# ------------------------------------------------------------------ the search


def test_a_search_that_is_too_long_ends_with_every_null_left_out(monkeypatch):
    """Ten of twenty properties must go. With hardly any work allowed it is still found that all of them may."""
    names = [f"p{number}" for number in range(20)]
    schema = record(dict.fromkeys(names, TEXT), **{"not": {"minProperties": 11}})
    answer = json.dumps(dict.fromkeys(names))
    back, errors = adapt(schema, "openai").parse(answer)
    assert errors == [] and back == dict.fromkeys(names[:10])
    monkeypatch.setattr(restore, "WORK", -100 * len(names))
    assert adapt(schema, "openai").parse(answer) == ({}, [])


def test_an_answer_that_no_reading_makes_valid_is_reported(monkeypatch):
    names = ["a", "b", "c", "d"]
    schema = record({**dict.fromkeys(names, TEXT), "n": {"type": "integer", "maximum": 3}}, ["n"], minProperties=3)
    answer = json.dumps({**dict.fromkeys(names), "n": 7})
    for work in (restore.WORK, -10_000):
        monkeypatch.setattr(restore, "WORK", work)
        back, errors = adapt(schema, "openai").parse(answer)
        assert [error.path for error in errors] == [".n"] and back["n"] == 7


@pytest.mark.parametrize("numbers", [10, 3000])
def test_a_rule_that_is_judged_only_on_the_whole_object_does_not_keep_the_reader_busy(numbers):
    """No open null can be judged before all are decided, and each time the whole object is looked at. The steps are counted."""
    names = [f"p{number}" for number in range(24)]
    more = {"list": {"type": "array", "items": {"type": "integer"}}, "x": {"type": "string"}}
    schema = record({**dict.fromkeys(names, TEXT), **more}, [*more], minProperties=14, unevaluatedProperties=False,
                    oneOf=[{"required": [name], "unevaluatedProperties": {"type": "string"}} for name in names[:6]])
    adapted = adapt(schema, "openai")
    reader = restore.Reader(adapted.plan, adapted.source)
    reader.restore({"value": {**dict.fromkeys(names), "list": [1] * numbers, "x": "a"}})
    assert reader.work <= 0 and reader.steps < 2 * (restore.WORK + 100 * 24 + 40 * numbers)


def test_a_large_answer_with_one_null_that_must_go_is_read(monkeypatch):
    """To look at the answer once takes more steps than the constant part of the bound."""
    monkeypatch.setattr(restore, "WORK", 100)
    schema = record({"a": TEXT, "b": TEXT, "list": {"type": "array", "items": {"type": "integer"}}}, ["list"], maxProperties=2)
    back, errors = adapt(schema, "openai").parse(json.dumps({"a": None, "b": None, "list": [1] * 5000}))
    assert errors == [] and back == {"a": None, "list": [1] * 5000}


def test_what_was_read_before_has_no_say(monkeypatch):
    """Where the search gives up, it does so every time: a trial reads many answers, and each as the user will."""
    monkeypatch.setattr(restore, "WORK", -3000)
    schema = record({"rows": {"type": "array", "uniqueItems": True, "items": record({"a": TEXT, "b": TEXT})}}, ["rows"])
    adapted = adapt(schema, "openai")
    reader = restore.Reader(adapted.plan, adapted.source)
    for answer in [{"rows": [{"a": None, "b": None}] * number} for number in (3, 1, 2, 3, 4, 3)]:
        assert equal(reader.restore(answer), adapted.restore(answer))


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_an_empty_list_that_can_be_a_map_is_named(provider):
    """Also where the map stands behind a reference or in options of its own. The trial finds the same places."""
    words, number, numbers = {"type": "array", "items": {"type": "string"}}, {"type": "number"}, {"$ref": "#/$defs/Numbers"}
    definitions = {"Numbers": {"type": "object", "additionalProperties": number}}
    for options in ([words, definitions["Numbers"]], [words, numbers], [{"anyOf": [numbers, number]}, words], [numbers, words, {"type": "null"}]):
        adapted = adapt({**record({"a": {"anyOf": options}}), "$defs": definitions}, provider)
        assert [change.path for change in adapted.changes if "an empty list can mean" in change.detail] == ["/properties/a"]
        assert any(loss.changed and " comes back as " in loss.what and "[]" in loss.what for loss in trial(adapted).losses)
    for options in ([{**words, "minItems": 1}, numbers], [words, {**definitions["Numbers"], "minProperties": 1}], [words, number], [number, numbers]):
        adapted = adapt({**record({"a": {"anyOf": options}}), "$defs": definitions}, provider)
        assert not any("an empty list can mean" in change.detail for change in adapted.changes)
        assert not any("[]" in loss.what for loss in trial(adapted).losses)


def test_const_and_enum_of_one_schema_are_told_apart():
    schema = record({"x": {"enum": [{"a": None, "b": "1"}, {"b": "1"}], "const": {"b": "1"}}}, ["x"])
    reader = restore.Reader({}, {**schema, "not": {"required": ["y"]}})
    item = {"a": reader.place([None, restore.ABSENT]), "b": "1"}
    reader.made_of(item, item.values(), 0)
    reader.work = 1000
    assert reader.repair(item, [schema["properties"]["x"]]) == 0 and reader.plain(item) == {"b": "1"}
    other = {"a": reader.place([None, restore.ABSENT]), "b": "2"}
    reader.made_of(other, other.values(), 1)
    assert reader.repair(other, [{"enum": [{"b": "2"}], "const": {"b": "1"}}]) == 1


def test_options_inside_options_do_not_multiply():
    """Every level has two options that both take the answer: 2 to the power of 30 ways, were they all followed."""
    levels, answer, value = {"L0": {"type": "string"}}, "x", "x"
    for level in range(1, 31):
        inner = {"a": {"$ref": f"#/$defs/L{level - 1}"}, "b": TEXT}
        levels[f"L{level}"] = {"anyOf": [record(inner, ["a"], **{"not": {"required": ["b"]}}), record(inner, ["a", "b"], maxProperties=1 + level % 2)]}
        answer, value = {"a": answer, "b": None}, {"a": value, **({"b": None} if level % 2 else {})}
    back, errors = adapt({"$ref": "#/$defs/L30", "$defs": levels}, "openai").parse(json.dumps({"value": answer}))
    assert errors == [] and validate(back, {"$ref": "#/$defs/L30", "$defs": levels}) == []


def test_an_answer_nested_too_deeply_is_an_error_and_not_a_crash():
    schema = {"$ref": "#/$defs/Node", "$defs": {"Node": record({"next": {"$ref": "#/$defs/Node"}, "note": TEXT})}}
    answer = None
    for _ in range(3000):
        answer = {"next": answer, "note": None}
    with pytest.raises(ValueError, match="nested too deeply"):
        adapt(schema, "openai").restore({"value": answer})


# ------------------------------------------------------------------ writing a value, and the sign for what is left out


ORDER = record({"id": {"type": "integer"}, "note": TEXT, "tags": {"type": "object", "additionalProperties": {"type": "string"}}}, ["id", "tags"])


def test_a_value_is_written_in_the_shape_of_the_provider():
    value = {"id": 1, "tags": {"a": "x"}}
    pairs = [{"key": "a", "value": "x"}]
    assert adapt(ORDER, "openai").write(value) == {"id": 1, "note": None, "tags": pairs}
    assert adapt(ORDER, "openai", absent="object").write(value) == {"id": 1, "note": {"absent": True}, "tags": pairs}
    assert adapt(ORDER, "anthropic").write(value) == adapt(ORDER, "gemini").write(value) == {"id": 1, "tags": pairs}
    assert adapt(ORDER, "generic").write(value) == value
    assert adapt({"type": "array", "items": ORDER}, "openai").write([value]) == {"value": [{"id": 1, "note": None, "tags": pairs}]}
    assert value == {"id": 1, "tags": {"a": "x"}}


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini"])
def test_a_value_without_a_shape_is_refused(provider):
    open_order = {key: value for key, value in ORDER.items() if key != "additionalProperties"}
    with pytest.raises(ValueError, match=f"the schema for {provider} has no shape for this value: .more: is not"):
        adapt(open_order, provider).write({"id": 1, "tags": {}, "more": 2})


def test_the_sign_for_what_is_left_out():
    adapted = adapt(ORDER, "openai", absent="object")
    assert adapted.schema["required"] == ["id", "note", "tags"]
    assert adapted.schema["properties"]["note"] == {"anyOf": [TEXT, {"$ref": "#/$defs/absent"}]}
    assert adapted.schema["$defs"]["absent"]["properties"] == {"absent": {"type": "boolean", "const": True}}
    assert [change.detail for change in adapted.changes if change.keyword == "required"] == [
        'optional properties became required, {"absent": true} leaves one out: note']
    for note, value in ((None, {"note": None}), ("x", {"note": "x"}), ({"absent": True}, {})):
        assert adapted.parse(json.dumps({"id": 1, "note": note, "tags": []})) == ({"id": 1, **value, "tags": {}}, [])
    assert adapt(ORDER, "anthropic", absent="object").schema == adapt(ORDER, "anthropic").schema


def test_the_sign_takes_a_name_that_is_free():
    own = record({"absent": {"type": "boolean"}})
    adapted = adapt({**record({"a": own, "b": {"$ref": "#/$defs/absent"}}), "$defs": {"absent": own}}, "openai", absent="object")
    for value in ({"a": {"absent": True}}, {"a": {}, "b": {"absent": True}}, {"b": {}}, {}):
        assert adapted.parse(json.dumps(adapted.write(value))) == (value, [])


def test_tools_take_the_sign_too():
    tool, adapted = as_tool("save", "Save an order", ORDER, "openai", absent="object")
    assert tool["parameters"] == adapted.schema == adapt(ORDER, "openai", absent="object").schema
    for call in (adapt, lambda *args, **more: as_tool("save", "", *args, **more)):
        with pytest.raises(ValueError, match="absent must be one of"):
            call(ORDER, "openai", absent="missing")
