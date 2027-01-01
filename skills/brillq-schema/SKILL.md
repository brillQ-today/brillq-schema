---
name: brillq-schema
description: Make one JSON Schema work for structured outputs and tool calling with OpenAI, Anthropic and Gemini using brillq-schema, and validate model answers against the full schema. Use when defining structured outputs or tool parameters, when a provider rejects a schema, when switching providers, or when answers must be checked for constraints the provider ignores.
license: Apache-2.0
compatibility: Requires Python 3.10+ and the brillq-schema package (pip install git+https://github.com/brillQ-today/brillq-schema).
---

# One schema for every provider

## Steps

1. Write the schema once, as a pydantic model or a JSON Schema file. Use the constraints the data really has (patterns, bounds, unique items); do not simplify them for a provider.
2. See what becomes of it at each provider:
   ```bash
   brillq-schema check schema.json
   ```
   Fix anything listed as a problem (for example recursion for Anthropic or Gemini) before going further; the exit code is 1 as long as there is one. A line that begins with `lost` names answers that the provider cannot give or that come back as other ones: decide whether that matters. A line that begins with `~` is a warning: only some models of that provider refuse it.
3. In code, send the adapted schema:
   ```python
   from brillq_schema import adapt
   adapted = adapt(schema, "openai")   # or "anthropic", "gemini"
   # use adapted.schema in the request
   data, errors = adapted.parse(answer_text)
   ```
   Where `check` says `left out comes back as null` for OpenAI and the program needs the difference, use `adapt(schema, "openai", absent="object")`.
4. If `errors` is not empty, send the error messages back to the model once and ask for a corrected answer; reject the answer if it fails again.
5. For tools use `tool, adapted = as_tool(name, description, schema, provider)`. Before calling the real function, read and check the arguments with `adapted.parse(arguments)`, as JSON text or already decoded. Call it only when there are no errors.
6. Write examples for the prompt, and earlier answers in a conversation, in the shape of the provider: `adapted.write(value)`.

## Rules

- Never trust the provider alone for constraints that were moved into descriptions; always run `parse` or `validate`. A described constraint is a request to the model, nothing more.
- If a provider refuses a schema that `check` calls ok, its rules have probably changed: `python validation/rules.py` in the repository compares them with what the providers publish.
- Keep the original schema in the repository; adapted schemas are generated.

## Show the result to a person

Save it as a page with a picture on top, one file that works offline, and give the person its path:

```bash
brillq-schema check order.schema.json --report schema.html
```

A name ending in `.svg` saves the picture alone.
