"""The weekly comparison with what the providers publish notices when a number, a keyword or a sentence changes."""

import json
import runpy
import sys
from pathlib import Path

import pytest

from brillq_schema.adapt import GEMINI_KEYS, OPENAI_KEYS

SCRIPT = Path(__file__).resolve().parent.parent / "validation" / "rules.py"
if not SCRIPT.exists():
    pytest.skip("the source archive has no measurement", allow_module_level=True)
RULES = runpy.run_path(str(SCRIPT))
WORDS = sorted(OPENAI_KEYS - {"minLength", "maxLength"} | {"$schema", "$id"})


def kotlin(**changed):
    numbers = {"MAX_OBJECT_PROPERTIES": "5_000", "MAX_NESTING_DEPTH": "10", "MAX_ENUM_VALUES": "1_000", "MAX_TOTAL_STRING_LENGTH": "120_000",
               "UNRESTRICTED_ENUM_VALUES_LIMIT": "250", "MAX_ENUM_TOTAL_STRING_LENGTH": "15_000", **changed}
    names = {f"K{number}": word for number, word in enumerate(WORDS)}
    return "\n".join([*(f"private const val {name} = {value}" for name, value in numbers.items() if value),
                      *(f'private const val {name} = "{word.replace("$", chr(92) + "$")}"' for name, word in names.items()),
                      f"private val ALLOWED_KEYWORDS_ONE =\n    setOf({', '.join(names)})"])


def markdown(supported=None, refused=None, formats="`date-time`, `time`, `date`, `duration`, `email`, `hostname`, `uri`, `ipv4`, `ipv6`, `uuid`"):
    supported = [*(supported or RULES["ANTHROPIC_SUPPORTED"]), f"String formats: {formats}"]
    lines = ["## JSON Schema limitations", "### Supported features", "", *(f"* {point}" for point in supported),
             "### Unsupported features", "These return an error:", "", *(f"* {point}" for point in refused or RULES["ANTHROPIC_UNSUPPORTED"]),
             "### Regex patterns", "* Groups: `(...)`"]
    return "\n".join(lines).replace("limitations", "limits").replace("the uses listed under Unsupported features",
                                                                     "the uses listed under [Unsupported features](https://example.com/#a)")


def earlier(optional=24, unions=16):
    return (f"### Complexity limits\n\n| Limit | Value | Description |\n| - | - | - |\n| Optional parameters | {optional} | Total |\n"
            f"| Parameters with union types | {unions} | Total |\n")


def definition(*more):
    fields = {name: {"type": "string"} for name in (*GEMINI_KEYS - {"const"}, *more)}
    kinds = ["STRING", "NUMBER", "INTEGER", "BOOLEAN", "ARRAY", "OBJECT", "NULL", "TYPE_UNSPECIFIED"]
    return json.dumps({"schemas": {"Schema": {"properties": {**fields, "type": {"enum": kinds}, "enum": {"items": {"type": "string"}}}}}})


def compared(**pages):
    """The lines and the verdict when the sources say this; a source can also fail."""
    texts = {"JsonSchemaValidator.kt": kotlin(), "schema-rules.md": markdown(), "earlier-models.md": earlier(), "rest?version=v1beta": definition(),
             **pages}

    def read(url):
        text = texts[url.split("/")[-1]]
        if isinstance(text, Exception):
            raise text
        return text
    lines, right = RULES["compare"](read)
    return "\n".join(lines), right


def test_the_rules_of_the_library_are_those_that_were_published():
    text, right = compared()
    assert right and "DIFFERENT" not in text and text.count("rules are the same") == 4


@pytest.mark.parametrize(("page", "text", "told"), [
    ("JsonSchemaValidator.kt", kotlin(MAX_ENUM_TOTAL_STRING_LENGTH="7_500"), "characters in such an enum\n    published: 7500\n    library:   15000"),
    ("JsonSchemaValidator.kt", kotlin(MAX_ENUM_VALUES=None), "values in all enums\n    published: not found on the page"),
    ("JsonSchemaValidator.kt", kotlin().replace('"pattern"', '"regex"'), "only published: ['regex'], only here: ['pattern']"),
    ("schema-rules.md", markdown(formats="`date-time`, `email`, `regex`"), "only published: ['regex']"),
    ("schema-rules.md", markdown(refused=[*RULES["ANTHROPIC_UNSUPPORTED"], "`format`"]), "refused: `format`\n    published: `format`\n    library:   not known"),
    ("schema-rules.md", markdown(supported=list(RULES["ANTHROPIC_SUPPORTED"])[1:]), "supported: All basic types"),
    ("schema-rules.md", "<html>moved</html>", "string formats\n    published: not found on the page"),
    ("earlier-models.md", earlier(optional=30), "optional properties, models up to 5.5\n    published: 30\n    library:   24"),
    ("rest?version=v1beta", definition("maxContains"), "only published: ['maxContains'], only here: []"),
])
def test_a_change_at_a_provider_is_told(page, text, told):
    report, right = compared(**{page: text})
    assert not right and told in report


def test_a_source_that_cannot_be_read_is_told_and_counts_when_it_is_the_only_one():
    report, right = compared(**{"earlier-models.md": OSError("no route")})
    assert right and "earlier models: NOT READ, OSError: no route" in report
    report, right = compared(**{"rest?version=v1beta": ValueError("not JSON")})
    assert not right and "NOTHING READ of Gemini" in report


def test_the_form_that_the_validator_of_openai_wants():
    form = RULES["official_form"]
    good = {"type": "object", "properties": {"a": {"anyOf": [{"type": "string", "enum": ["x"]}, {"type": "null"}]}, "b": {"$ref": "#/$defs/B"}},
            "$defs": {"B": {"type": ["array", "null"], "items": {"type": "integer"}}}}
    assert form(good) == ""
    assert "properties/a has ['enum'] with type missing" in form({"type": "object", "properties": {"a": {"enum": ["x"]}}})
    assert "$defs/B has ['type'] with type ['string', 'integer']" in form({"type": "object", "$defs": {"B": {"type": ["string", "integer"]}}})


def test_the_exit_code_and_the_repeated_reading(monkeypatch, capsys):
    main, space = RULES["main"], RULES["main"].__globals__
    monkeypatch.setattr(sys, "argv", ["rules.py"])
    for right, code in ((True, 0), (False, 1)):
        monkeypatch.setitem(space, "compare", lambda right=right: (["a line"], right))
        assert main() == code
        assert "a line" in capsys.readouterr().out
    calls = []

    def fail(*_, **__):
        calls.append(1)
        raise TimeoutError("slow")
    monkeypatch.setattr(space["urllib"].request, "urlopen", fail)
    monkeypatch.setattr(space["time"], "sleep", lambda _: None)
    with pytest.raises(TimeoutError):
        RULES["fetch"]("https://example.com")
    assert len(calls) == 3
