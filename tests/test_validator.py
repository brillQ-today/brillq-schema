"""The validator against the standards it follows: patterns, formats, references and older drafts."""

import sys
import warnings

import pytest

from brillq_schema import Validator, adapt, patterns, validate

# ------------------------------------------------------------------ patterns


@pytest.mark.parametrize("pattern, matching, other", [
    (r"^.$", ["\u2027", "\x85"], ["\n", "\r", "\u2028", "\u2029"]),
    (r"^\s$", ["\t", "\xa0", "\ufeff", "\u2029"], ["\x1f", "\x85", "a"]),
    (r"^\S$", ["\x1f", "\x85", "a"], ["\t", "\ufeff"]),
    (r"^[^\D5]$", ["4"], ["5", "a", "\u0663"]),
    (r"^[^\W_]$", ["4", "a"], ["_", "\u017c"]),
    (r"^[\S]\B", ["ab"], ["a", "a\u017c"]),
    (r"\bb", ["\xe9b", "b"], ["ab"]),
    (r"^\p{Lu}\p{Letter}\P{L}[\p{digit}\p{gc=Nd}-]$", ["\u017b\u0142 \u0663", "Ab--"], ["ab 1", "Ab c"]),
    (r"^\p{LC}\p{Cased_Letter}$", ["aB"], ["a1", "\u5b57\u5b57"]),
    (r"^\cA(?<n>a)\k<n>\u{1F600}\ud83d\ude00$", ["\x01aa\U0001f600\U0001f600"], ["Aaa\U0001f600\U0001f600"]),
    (r"^[^]$", ["\n", "a"], ["", "ab"]),
    (r"[]", [], ["", "a", "]"]),
    (r"^[\w-.][[&&][||~~][--/]$", ["-&|.", "a[~-"], ["a-|.", "a[a."]),
    (r"^(?=a)(?!ab)(?<!x)a.$", ["ac"], ["ab", "bc"]),
    (r"\Aab\Z", ["ab"], ["ab\n"]),
])
def test_patterns_mean_what_they_mean_in_ecmascript(pattern, matching, other):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for text in matching:
            assert validate(text, {"pattern": pattern}) == [], text
        for text in other:
            assert validate(text, {"pattern": pattern}), text


@pytest.mark.parametrize("name", list("dDwWsS"))
def test_an_escape_means_the_same_characters_inside_and_outside_a_class(name):
    """Inside a class \\D is written out for Python; outside it is what \\d is not, which compiles faster."""
    every = "".join(map(chr, range(sys.maxunicode + 1)))
    found, inside, opposite = (patterns.compile_pattern(text).sub("", every) for text in (f"\\{name}", f"[\\{name}]", f"\\{name.swapcase()}"))
    assert found == inside and len(found) + len(opposite) == len(every) and not set(found) & set(opposite)


def test_a_pattern_is_translated_once_also_when_it_is_wrong(monkeypatch):
    translated, translate = [], patterns._translate
    monkeypatch.setattr(patterns, "_translate", lambda pattern: translated.append(pattern) or translate(pattern))
    patterns._compiled.cache_clear()
    for pattern in ("^right$", "(wrong"):
        for _ in range(3):
            try:
                validate(["right"] * 5, {"items": {"pattern": pattern}})
            except ValueError as error:
                assert "the pattern '(wrong' cannot be checked" in str(error)
    assert translated == ["^right$", "(wrong"]


def test_a_very_long_pattern_is_told_in_short():
    with pytest.raises(ValueError, match="cannot be checked") as caught:
        validate("text", {"pattern": "(" + "abc" * 5000})
    assert str(caught.value).startswith("the pattern '(abcabc") and "...' cannot be checked: missing )" in str(caught.value) and len(str(caught.value)) < 400


@pytest.mark.parametrize("text, valid", [
    ("[a-z]+?", True), ("[]", True), ("[^]", True), (r"\cA", True), (r"(?<n>x)\k<n>", True), ("(?<=a+)b", True), ("(?i:a)", True),
    (r"\p{L}", True), ("(?P<n>x)", False), ("(?P<n>x)(?P=n)", False), ("(?#a)b", False), ("(?i)a", False), (r"\a", False),
    (r"a\Z", False), ("a++", False), ("*a", False), ("[b-a]", False), (r"\p{No_Such_Property}", False),
])
def test_format_regex_accepts_ecmascript_only(text, valid):
    assert (validate(text, {"format": "regex"}) == []) is valid


# ------------------------------------------------------------------ formats


@pytest.mark.parametrize("name, valid, invalid", [
    ("date", ["2000-02-29", "0000-01-01", "0001-01-01"], ["1900-02-29", "2026-1-01", "2026-01-01T00:00:00Z"]),
    ("time", ["23:59:60Z", "01:29:60+01:30", "15:59:60-08:00"], ["10:00:00", "22:59:60Z", "23:59:60+01:00", "10:00Z"]),
    ("date-time", ["1998-12-31T15:59:60.123-08:00"], ["2026-01-01 10:00:00Z", "1998-12-31T23:58:60Z", "2026-01-01T10:00:00+01"]),
    ("duration", ["P1Y2M3DT4H5M6S", "P2W", "PT36H"], ["P1Y2D", "PT1H2S", "P1Y2W", "PT0.5S", "P1DT", "-P1D"]),
    ("email", ['"a b"@x.org', "a@[127.0.0.1]", "a@[IPv6:::1]", "a@localhost"],
     [".a@x.org", "a..b@x.org", "a@-x.org", "a@[1.2.3]", "a@b@x.org", "\u017c@x.org", "a@x_y.org"]),
    ("idn-email", ["\u017c\xf3\u0142w@\u017c\xf3\u0142w.pl", "a@x.org"], ["\u017c@-x.org", "\u017c \u017c@x.org", "\u017c@"]),
    ("hostname", ["a--b.example", "Xn--bcher-kva.example"], ["a.", "a_b", "xn--X", "xn--a-ecp", "a" * 64, ".".join(["a"] * 128)]),
    ("idn-hostname", ["b\xfccher.example", "stra\xdfe.de", "l\xb7l", "\u05d0\u05f3", "\u30a2\u30fb", "\u0375\u03b2", "a\u3002b",
                      "\u0628\u200c\u0628", "\u0915\u094d\u200d\u0937", "\u0628\u0660"],
     ["a\xb7l", "\u05f3\u05d0", "\u30fb", "\u0375a", "ab--cd", "\u0300a", "a\u05d0", "\u0628\u0660\u06f0", "a\u200cb", "\u2603",
      "a..b", "\u0915\u200d", "\xfc" * 60]),
    ("uri", ["http://u@[::1]:80/a?b#c", "urn:a:b", "http://[v1.a]/"], ["//a", "http://a/%zz", "http://a:b", "http://[::1", "http:/[::1]",
                                                                    "http://[1::2::3]", "http://a/\u017c", "http://a/{b}"]),
    ("uri-reference", ["", "a/b:c", "//a", "?q", "#f"], ["1:b", "://", "a\\b", "/%2"]),
    ("iri", ["http://\u017c.pl/\u017c?\ue000"], ["/\u017c", "http://\u017c.pl/\ue000"]),
    ("iri-reference", ["/\u017c", ""], ["\u017c:b", "/ "]),
    ("uri-template", ["/a/{b:3}/{+c*,d}{?e}", "/%41"], ["/{", "{}", "{a:0}", "{a b}", "/a b", "/%4"]),
    ("json-pointer", ["", "/a~1b/~0", "/"], ["a", "/~2", "#/a"]),
    ("relative-json-pointer", ["0", "1/a", "2#"], ["-1", "01", "/a", "0##"]),
    ("ipv6", ["::ffff:1.2.3.4"], ["::ffff:1.2.3.04", "[::1]"]),
])
def test_formats_follow_their_standards(name, valid, invalid):
    for text in valid:
        assert validate(text, {"format": name}) == [], text
    for text in invalid:
        assert validate(text, {"format": name}), text
    assert validate(5, {"format": name}) == []


# ------------------------------------------------------------------ references

TREE = {"$id": "https://example.com/tree", "$dynamicAnchor": "node", "type": "object",
        "properties": {"data": True, "children": {"type": "array", "items": {"$dynamicRef": "#node"}}}}


@pytest.mark.parametrize("schema, valid, invalid", [
    ({"$ref": "#name", "$defs": {"A": {"$anchor": "name", "type": "string"}}}, ["a"], [1]),
    ({"$id": "https://example.com/root", "$ref": "item", "$defs": {
        "I": {"$id": "item", "$ref": "#/$defs/T", "$defs": {"T": {"type": "string"}}}, "T": {"type": "integer"}}}, ["a"], [1]),
    ({"$id": "urn:example:root", "$ref": "urn:example:root#/$defs/T", "$defs": {"T": {"$ref": "#n"}, "N": {"$anchor": "n", "const": 1}}},
     [1], [2]),
    ({"$ref": "#/$defs/A/unknown/part", "$defs": {"A": {"unknown": {"part": {"type": "string"}}}}}, ["a"], [1]),
    ({"enum": [{"$id": "https://example.com/x", "type": "string"}, 1], "$defs": {"X": {"$id": "https://example.com/x", "type": "integer"}},
      "$ref": "https://example.com/x"}, [1], ["a"]),
    ({"$ref": "tree", "$id": "https://example.com/strict", "$dynamicAnchor": "node", "unevaluatedProperties": False,
      "$defs": {"T": TREE}}, [{"children": [{"data": 1}]}], [{"children": [{"daat": 1}]}, {"x": 1}]),
    ({"$ref": "https://example.com/tree", "$defs": {"T": TREE}}, [{"children": [{"daat": 1}]}], [{"children": [1]}]),
    ({"$dynamicRef": "#/$defs/A", "$defs": {"A": {"type": "string"}}}, ["a"], [1]),
    ({"$schema": "https://json-schema.org/draft/2019-09/schema", "$id": "https://example.com/a", "$recursiveAnchor": True, "type": "object",
      "properties": {"a": {"$id": "b", "$recursiveAnchor": True, "additionalProperties": {"$recursiveRef": "#"}}}},
     [{"a": {"x": {}}}], [{"a": {"x": 1}}]),
])
def test_references_inside_the_document(schema, valid, invalid):
    for value in valid:
        assert validate(value, schema) == [], value
    for value in invalid:
        assert validate(value, schema), value


def test_older_drafts_keep_their_own_rules():
    schema = {"definitions": {"A": {"type": "string"}}, "$ref": "#/definitions/A", "maxLength": 1}
    assert validate("abc", schema)
    seven = {"$schema": "http://json-schema.org/draft-07/schema#", **schema}
    assert validate("abc", seven) == [] and validate(1, seven)  # up to draft 7 nothing next to $ref counts
    assert adapt(schema, "openai").schema["properties"]["value"]["maxLength"] == 1
    adapted = adapt({**seven, "description": "A name."}, "openai")
    assert adapted.parse('{"value": "abc"}') == ("abc", []) and "maxLength" not in str(adapted.schema)
    four = {"$schema": "http://json-schema.org/draft-04/schema#", "id": "http://example.com/a", "$id": "b", "$ref": "#x",
            "definitions": {"X": {"id": "#x", "type": "integer"}}}
    assert validate(1, four) == [] and validate(1.0, four) and validate(1.0, {"type": "integer"}) == []


@pytest.mark.parametrize("schema, message", [
    ({"$ref": "https://example.com/other"}, "only local references"),
    ({"$ref": "#missing"}, "points to nothing"),
    ({"$schema": "http://json-schema.org/draft-03/schema#"}, "draft 3 of JSON Schema is not supported"),
    ({"required": True}, "'required' must be a list"),
    ({"properties": {"a": {"minLength": "3"}}}, "'minLength' must be a number"),
    ({"properties": {"a": "string"}}, "expected a schema"),
    ({"additionalProperties": "false"}, "'additionalProperties' must be a schema"),
    ({"maximum": True}, "'maximum' must be a number"),
    ({"multipleOf": 0}, "greater than 0"),
    ({"dependentRequired": {"a": "b"}}, "a list of names"),
    ({"anyOf": [{"type": "any"}]}, "unknown type 'any'"),
])
def test_what_cannot_be_checked_is_refused_whatever_the_value(schema, message):
    for use in (lambda: validate(None, schema), lambda: adapt(schema, "openai")):
        with pytest.raises(ValueError, match=message):
            use()


def test_values_nested_too_deeply_are_refused():
    value = 0
    for _ in range(100_000):
        value = [value]
    with pytest.raises(ValueError, match="too deeply"):
        validate(value, {"items": {"$ref": "#"}})


def test_references_reach_the_provider_as_definitions():
    schema = {"$id": "https://example.com/order", "type": "object", "required": ["a", "b"], "properties": {
        "a": {"$ref": "#name"}, "b": {"$ref": "item#/$defs/T"}, "c": {"$dynamicRef": "#name"}},
        "$defs": {"A": {"$dynamicAnchor": "name", "type": "string", "maxLength": 2},
                  "I": {"$id": "item", "$defs": {"T": {"$ref": "#t"}, "U": {"$anchor": "t", "type": "integer"}}}}}
    for provider in ("openai", "anthropic", "gemini"):
        adapted = adapt(schema, provider)
        assert adapted.ok and not {"$id", "$anchor", "$dynamicAnchor", "$dynamicRef"} & set(str(adapted.schema).split("'"))
        assert Validator(adapted.schema).ok({"a": "x", "b": 1, "c": "y"}) and not Validator(adapted.schema).ok({"a": "x", "b": "1", "c": "y"})
    with pytest.raises(ValueError, match="more than one possible target"):
        adapt({"$ref": "tree", "$id": "https://example.com/strict", "$dynamicAnchor": "node", "$defs": {"T": TREE}}, "openai")


def test_one_thing_is_told_as_one():
    schema = {"type": "object", "properties": {"name": {"type": "string", "minLength": 1}, "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 1},
                                               "more": {"type": "object", "minProperties": 1, "additionalProperties": {"type": "string"}}}}
    told = [error.message for error in validate({"name": "", "tags": ["a", "b"], "more": {}}, schema)]
    assert told == ["must have at least 1 character", "must have at most 1 item", "must have at least 1 property"]
    number = {"contains": {"type": "integer"}, "minContains": 3}
    assert [error.message for have in ([1], [1, 2]) for error in validate(have, number)] == [
        "1 item matches contains, expected at least 3", "2 items match contains, expected at least 3"]
    hints = adapt(schema, "anthropic").schema["properties"]
    assert [hints[name]["description"] for name in ("name", "tags", "more")] == [
        "Constraints: at least 1 character.", "Constraints: at most 1 item.", "Constraints: at least 1 property."]
