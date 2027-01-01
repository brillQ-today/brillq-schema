"""The built-in tour: one order schema, three providers, and an answer brought back to the original shape."""

from __future__ import annotations

import textwrap

from . import __version__
from ._console import (
    bad,
    heading,
    item,
    ok,
    paint,
    save_report,
    say,
    table,
    title,
    try_it,
    verdict,
    welcome,
)
from .adapt import adapt
from .compare import grouped, matrix, summary

NAME = "brillQ Schema"
TAGLINE = "One JSON Schema, every model provider. Every constraint enforced, checked or reported."
COMMANDS = [
    ("brillq-schema demo", "a short tour on built-in sample data, no setup needed"),
    ("brillq-schema check order.schema.json", "who takes the schema, what holds each rule, what is lost"),
    ("brillq-schema adapt order.schema.json --provider openai", "the version one provider accepts"),
    ("brillq-schema validate answer.json --schema order.schema.json --provider openai", "check an answer"),
    ("brillq-schema --help", "every command and option"),
]
SCHEMA = {
    "type": "object",
    "properties": {
        "customer_email": {"type": "string", "format": "email"},
        "delivery_date": {"type": "string", "format": "date"},
        "items": {"type": "array", "minItems": 1, "maxItems": 20, "items": {
            "type": "object",
            "properties": {"sku": {"type": "string", "pattern": "^[A-Z]{3}-[0-9]{4}$"},
                           "quantity": {"type": "integer", "minimum": 1, "maximum": 99}},
            "required": ["sku", "quantity"], "additionalProperties": False}},
        "note": {"type": ["string", "null"], "maxLength": 200},
        "priority": {"enum": ["standard", "express"], "default": "standard"},
    },
    "required": ["customer_email", "items"],
    "additionalProperties": False,
}
GOOD = '{"customer_email": "anna@example.com", "delivery_date": null, "items": [{"sku": "ABC-1234", "quantity": 2}], "note": null, "priority": null}'
WRONG = '{"customer_email": "anna@example.com", "delivery_date": null, "items": [{"sku": "abc-12", "quantity": 0}], "note": null, "priority": "express"}'


def intro() -> int:
    return welcome(NAME, __version__, TAGLINE, COMMANDS)


def run(report: str | None = None) -> int:
    title(NAME, TAGLINE, "demo")
    say("An order schema with what real schemas have: optional fields, a date format, a pattern")
    say("for the product code, limits on quantity and list length, a default value.")
    say("Every provider accepts a different part of it, and some drop the rest without a word.")

    heading("What becomes of it at each provider")
    adapted = {provider: adapt(SCHEMA, provider) for provider in ("openai", "anthropic", "gemini")}
    found = summary(adapted)
    table([["", *(paint(provider, "bold") for provider in found)], *matrix(found)])
    for change in adapted["anthropic"].changes[:2]:
        item(f"anthropic  {change}")
    first, *more = textwrap.wrap(str(next(change for change in adapted["openai"].changes if change.keyword == "required")), 80)
    item(f"openai     {first}")
    for line in more:
        say(f"               {line}")
    for loss in grouped(found["openai"]["losses"]):
        item(f"openai     lost {loss}")
    say("  A constraint a provider does not enforce is written into the description for the model,")
    say("  and checked by this library when the answer comes back. Losses are found by trying: values")
    say("  go into the form of each provider and back. OpenAI has one word, null, for an empty note")
    say('  and for none. adapt(SCHEMA, "openai", absent="object") gives it a second one.')

    heading("Answers come back in the provider's shape")
    openai = adapted["openai"]
    value, errors = openai.parse(GOOD)
    ok("3 nulls came: 2 stood for fields left out and are gone, the note may be null and stays")
    _, errors = openai.parse(WRONG)
    for error in errors:
        bad(f"a wrong answer is caught: {error.path} {error.message}")

    verdict("One schema in your code. Three providers. Every constraint enforced or checked.")
    if report:
        from . import visual

        save_report(report, visual.draw(adapted, found), visual.report(adapted, found))
    try_it("brillq-schema check your.schema.json", "brillq-schema adapt your.schema.json --provider gemini")
    return 0 if value and len(errors) == 2 else 1
