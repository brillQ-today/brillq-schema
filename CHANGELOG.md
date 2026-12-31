# Changelog

## 0.1.0

First public release.

- Adaptation of JSON Schema to OpenAI strict structured outputs and tools, Anthropic strict structured outputs and tools, and Gemini responseSchema.
- Unsupported keywords written into descriptions as instructions; changes and problems listed with paths.
- OpenAI limit checks: properties, nesting, enum values, the characters of one long enum, and all characters. What only some models of a provider refuse is listed as a warning.
- Map to key and value list conversion; root wrapping; reference inlining for Gemini; the type of its values next to an `enum`; one option for each type where a provider takes only one.
- A weekly comparison of the provider rules with what OpenAI, Anthropic and Google publish and with their latest SDKs (`validation/rules.py`).
- Restoring answers to the original shape and validating them against the original schema.
- JSON Schema validator without dependencies: draft 2020-12, the rules of drafts 4, 6, 7 and 2019-09, and all 19 formats.
- Tool definitions for each provider with `as_tool`.
- `brillq-schema adapt`, `check` and `validate` commands.
- Agent Skill in `skills/brillq-schema`.
- `brillq-schema demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_schema` as a second way to start the tool.
- Visual reports: `brillq-schema check order.schema.json --report schema.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.
