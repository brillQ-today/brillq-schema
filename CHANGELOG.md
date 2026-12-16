# Changelog

## 0.1.0

First public release.

- Adaptation of JSON Schema to OpenAI strict structured outputs and tools, Anthropic strict structured outputs and tools, and Gemini responseSchema.
- Unsupported keywords written into descriptions as instructions; changes and problems listed with paths.
- OpenAI limit checks; map to key and value list conversion; root wrapping; reference inlining for Gemini.
- Restoring answers to the original shape and validating them against the original schema.
- JSON Schema 2020-12 validator without dependencies.
- Tool definitions for each provider with `as_tool`.
- `brillq-schema adapt`, `check` and `validate` commands.
- Agent Skill in `skills/brillq-schema`.
- `brillq-schema demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_schema` as a second way to start the tool.
