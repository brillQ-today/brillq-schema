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
