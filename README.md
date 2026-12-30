<p align="center">
  <img src="docs/banner.png" alt="brillQ Schema" width="100%">
</p>

<p align="center">
  <b>One JSON Schema, every model provider. No constraint lost on the way.</b>
</p>

<p align="center">
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-D22128?logo=apache&logoColor=white"></a>
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-2EA043">
  <img alt="Tested on Linux, macOS and Windows" src="https://img.shields.io/badge/tested%20on-Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-0969DA?logo=githubactions&logoColor=white">
  <img alt="providers: OpenAI · Anthropic · Gemini" src="https://img.shields.io/badge/providers-OpenAI%20%C2%B7%20Anthropic%20%C2%B7%20Gemini-1B9AAA">
</p>

<p align="center">
  <a href="#-what-it-does">What it does</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-provider-rules-december-2026">Provider rules</a> ·
  <a href="#-the-validator">The validator</a>
</p>

<p align="center">
  <sub>Python library and command line tool by <a href="https://brillq.today">brillQ</a></sub>
</p>

## 💡 In plain words

Structured outputs and strict tool calling promise that a model's answer fits your JSON Schema. But each provider accepts a different part of JSON Schema: one wants every property required, another drops numeric limits and patterns, a third has no references and no null type. A schema that works with one provider fails with the next, or is quietly weakened, and nobody notices until a wrong answer gets through.

brillQ Schema lets you keep one schema. It rewrites it for OpenAI, Anthropic and Gemini so that each accepts it, moves every constraint a provider cannot enforce into the description as a plain instruction, turns the provider's answer back into the shape you designed, and checks it against the full original schema. No constraint is silently lost.

Use it whenever the same structured output or tool must work with more than one model provider.

## ✨ What it does

What it does with each schema and each answer:

- 🧩 **Adapted schema** that the provider accepts: optional properties become required and nullable for OpenAI, maps become key and value lists where `additionalProperties` must be false, `oneOf` becomes `anyOf`, `allOf` is merged, references are inlined for Gemini, null types become `nullable`.
- 📝 **Constraints moved, not deleted:** every keyword a provider does not accept is written into the property description as a plain instruction ("Constraints: at least 1; at most 100.").
- ↩️ **Answer restored:** nulls that only stood for omitted properties are removed, key and value lists turn back into objects, a wrapped root is unwrapped.
- ✅ **Answer validated** against the original schema with a built-in JSON Schema validator, so the constraints the provider could not enforce are still enforced.
- 📏 **Limits checked** before sending: OpenAI's 5000 properties, 10 levels of nesting, 1000 enum values and 120,000 characters.

## 🚀 Quick start

<p align="center">
  <img src="docs/demo.gif" alt="brillq-schema demo: the command is typed, then its real output appears" width="100%">
</p>

```bash
pip install brillq-schema
brillq-schema demo
```

That is all it takes to see it work. The demo runs in about a second on built-in sample data, with no API key, no network and no configuration, and the animation above shows its real output. No provider is called: the demo shows the rewriting of the schema and the checking of answers. If the command is not found, `python -m brillq_schema demo` does the same.

## 📦 Install

```bash
pip install brillq-schema
```

Python 3.10 or newer, no dependencies. pydantic models are accepted directly.

Run `brillq-schema` without arguments for an overview and `brillq-schema --help` for every option. Output is coloured on a terminal (set `NO_COLOR=1` to switch that off). Wrong input gets a one-line message and exit code 2, not a traceback.

## 📖 Usage

```python
from brillq_schema import adapt, as_tool

adapted = adapt(OrderModel, "openai")          # dict, JSON text or pydantic model
response = client.responses.create(
    model=MODEL,
    input=messages,
    text={"format": {"type": "json_schema", "name": "order", "schema": adapted.schema, "strict": True}},
)
order, errors = adapted.parse(response.output_text)   # restored to the original shape and validated
if errors:
    ...  # send the errors back to the model, or reject the answer

tool, adapted = as_tool("create_order", "Create an order", OrderModel, "anthropic")
```

`adapted.changes` lists every change with its path; `adapted.problems` lists what cannot be expressed for that provider at all.

Command line:

```bash
brillq-schema check order.schema.json              # what each provider changes
brillq-schema adapt order.schema.json --provider gemini > order.gemini.json
brillq-schema adapt order.schema.json --provider openai --tool create_order --description "Create an order"
brillq-schema validate answer.json --schema order.schema.json --provider openai
```

Example output of `check`:

```text
openai: 4 change(s), ok
  - /properties/website: format described (uri)
  - /properties/tags: uniqueItems described
  - /properties/attributes: additionalProperties converted (map became a list of key and value pairs)
  - #: required converted (optional properties became required and nullable: website, tags, attributes)
anthropic: 5 change(s), ok
  - /properties/id: pattern described
  - /properties/quantity: minimum described
  - /properties/quantity: maximum described
  - /properties/tags: uniqueItems described
  - /properties/attributes: additionalProperties converted (map became a list of key and value pairs)
gemini: 2 change(s), ok
  - /properties/website: format described (uri)
  - /properties/tags: uniqueItems described
```

## 📏 Provider rules (December 2026)

| | OpenAI strict | Anthropic strict | Gemini responseSchema |
|---|---|---|---|
| root | object only (other roots are wrapped) | any | any |
| optional properties | must be required and nullable | allowed | allowed |
| `additionalProperties` | false only | false only | allowed |
| `$ref`, `$defs`, recursion | yes | yes | inlined, no recursion |
| `anyOf` / `oneOf` / `allOf` | anyOf only | anyOf and allOf | anyOf only |
| string length, `pattern` | yes | described | yes |
| `format` | date-time, time, date, duration, email, hostname, ipv4, ipv6, uuid | the same plus uri | date-time |
| numeric bounds | all, with `multipleOf` | described | minimum and maximum |
| array size | minItems, maxItems | minItems 0 or 1 | minItems, maxItems |
| `enum` | any simple values | any simple values | strings only |
| null | `"type": [..., "null"]` | `"type": [..., "null"]` | `nullable: true` |

Sources: the OpenAI structured outputs guide (supported schemas and limits), the schema transformation in the official Anthropic Python SDK, and the `Schema` type and schema processing in the official Google Gen AI SDK. Providers change these rules; the tables in `adapt.py` are the place to update.

## ✅ The validator

`validate(instance, schema)` covers the JSON Schema 2020-12 keywords used in practice: types, `enum`, `const`, string length, `pattern` and common formats, numeric bounds and `multipleOf`, array size, `uniqueItems`, `prefixItems`, `contains`, required and additional properties, `patternProperties`, `propertyNames`, `dependentRequired`, `dependentSchemas`, `unevaluatedProperties`, `unevaluatedItems`, `anyOf`, `oneOf`, `allOf`, `not`, `if`, `then`, `else` and local `$ref`. Each error has a path and a short message that can be sent back to the model.

## 🤖 Agent Skill

`skills/brillq-schema/SKILL.md` teaches a coding agent to define one schema, adapt it per provider and validate answers. Copy the folder into your agent's skills directory.

## ⚠️ Limitations

- Only local references (`#/...`) are resolved.
- A recursive schema cannot be sent to Gemini; `adapt` reports it as a problem.
- An object with arbitrary properties cannot be sent to OpenAI or Anthropic, nor a value of any type to OpenAI; `adapt` reports them as problems. Next to named properties, extra ones are closed off, and `changes` says so.
- An empty list from the model can stand for an empty list or an empty map when a property allows both; the first option that fits is used.
- Constraints moved into descriptions are requests to the model, not guarantees; `validate` is what enforces them.

## 📄 Licence

Apache License 2.0. Copyright 2026 brillQ sp. z o.o.

Contact: hello@brillq.today

## 🔗 Links

- [brillq.today](https://brillq.today)
- [PyPI](https://pypi.org/project/brillq-schema/)
