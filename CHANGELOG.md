# Changelog

## 0.1.0

First public release.

- Adaptation of JSON Schema to OpenAI strict structured outputs and tools, Anthropic strict structured outputs and tools, and Gemini responseSchema.
- Unsupported keywords written into descriptions as instructions; changes and problems listed with paths.
- OpenAI limit checks: properties, nesting, enum values, the characters of one long enum, and all characters. What only some models of a provider refuse is listed as a warning.
- Map to key and value list conversion; root wrapping; reference inlining for Gemini; the type of its values next to an `enum`; one option for each type where a provider takes only one.
- A weekly comparison of the provider rules with what OpenAI, Anthropic and Google publish and with their latest SDKs (`validation/rules.py`).
- Restoring answers to the original shape and validating them against the original schema. A null that stands for a property left out is removed, and one that the schema wants is kept, also where conditions, options or other objects decide which of the two is right.
- `adapt(..., absent="object")`: a form for OpenAI in which the model can tell null and "left out" apart. Without it, `changes` names every property where null can mean both.
- `Adapted.write`: a value of the original shape in the shape of a provider, for examples and earlier answers.
- `trial`: finds by trying, not by declaring, which answers a schema allows that a provider cannot give or that come back as other ones.
- JSON Schema validator without dependencies: draft 2020-12, the rules of drafts 4, 6, 7 and 2019-09, and all 19 formats.
- Tool definitions for each provider with `as_tool`. `parse` reads the arguments of a call, as JSON text or already decoded.
- `brillq-schema adapt`, `check` and `validate` commands. `check` is one report for all providers: who takes the schema, which rules each one enforces and which only the check afterwards, what is lost, and how near the limits are; as text, JSON, picture or page.
- Measured on 11,306 real schemas (`validation/run.py`) and on recorded exchanges of eight open-source projects with the three APIs (`validation/recordings.py`).
- Agent Skill in `skills/brillq-schema`.
- `brillq-schema demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_schema` as a second way to start the tool.
- Visual reports: `brillq-schema check order.schema.json --report schema.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.
