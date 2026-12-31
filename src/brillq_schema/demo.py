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

NAME = "brillQ Schema"
TAGLINE = "One JSON Schema, every model provider. Every constraint enforced, checked or reported."
COMMANDS = [
    ("brillq-schema demo", "a short tour on built-in sample data, no setup needed"),
    ("brillq-schema check order.schema.json", "what each provider changes and what it cannot express"),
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
            "required": ["sku", "quantity"]}},
        "note": {"type": "string", "maxLength": 200},
        "priority": {"enum": ["standard", "express"], "default": "standard"},
    },
    "required": ["customer_email", "items"],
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

    heading("What each provider needs changed")
    adapted = {provider: adapt(SCHEMA, provider) for provider in ("openai", "anthropic", "gemini")}
    rows = []
    for provider, result in adapted.items():
        kinds = sorted({str(change).split(": ", 1)[1].split(" ")[0] for change in result.changes})
        rows.append((paint(provider, "bold"), f"{len(result.changes)} changes", paint(", ".join(kinds), "dim")))
    table(rows)
    for change in adapted["anthropic"].changes[:3]:
        item(f"anthropic  {change}")
    for change in adapted["openai"].changes[-1:]:
        first, *more = textwrap.wrap(str(change), 80)
        item(f"openai     {first}")
        for line in more:
            say(f"               {line}")
    say("  A constraint a provider does not enforce is written into the description for the model,")
    say("  and checked by this library when the answer comes back.")

    heading("Answers come back in the provider's shape")
    openai = adapted["openai"]
    value, errors = openai.parse(GOOD)
    ok("strict mode sent null for the 3 optional fields; the original shape is restored and valid")
    _, errors = openai.parse(WRONG)
    for error in errors:
        bad(f"a wrong answer is caught: {error.path} {error.message}")

    verdict("One schema in your code. Three providers. Every constraint enforced or checked.")
    if report:
        from . import visual

        save_report(report, visual.draw(adapted), visual.report(adapted))
    try_it("brillq-schema check your.schema.json", "brillq-schema adapt your.schema.json --provider gemini")
    return 0 if value and len(errors) == 2 else 1
