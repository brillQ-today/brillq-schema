"""The validator against the standards it follows: patterns, formats, references and older drafts."""

import warnings

import pytest

from brillq_schema import validate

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


@pytest.mark.parametrize("text, valid", [
    ("[a-z]+?", True), ("[]", True), ("[^]", True), (r"\cA", True), (r"(?<n>x)\k<n>", True), ("(?<=a+)b", True), ("(?i:a)", True),
    (r"\p{L}", True), ("(?P<n>x)", False), ("(?P<n>x)(?P=n)", False), ("(?#a)b", False), ("(?i)a", False), (r"\a", False),
    (r"a\Z", False), ("a++", False), ("*a", False), ("[b-a]", False), (r"\p{No_Such_Property}", False),
])
def test_format_regex_accepts_ecmascript_only(text, valid):
    assert (validate(text, {"format": "regex"}) == []) is valid
