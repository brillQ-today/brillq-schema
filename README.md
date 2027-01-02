<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/result-dark.svg">
    <img src="docs/result-light.svg" alt="Every constraint of an order schema on its way through OpenAI, Anthropic and Gemini to the checked answer" width="100%">
  </picture>
</p>

<h1 align="center">brillQ Schema</h1>

<p align="center"><b>One JSON Schema, every model provider. Every constraint enforced, checked or reported.</b></p>

<p align="center">
  <a href="https://github.com/brillQ-today/brillq-schema/actions/workflows/ci.yml"><img alt="Status of the tests on Linux, macOS and Windows" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-schema/ci.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=tests%20on%20Linux%20%C2%B7%20macOS%20%C2%B7%20Windows"></a>
  <a href="https://github.com/brillQ-today/brillq-schema/tree/coverage"><img alt="Share of the code that the tests run" src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FbrillQ-today%2Fbrillq-schema%2Fcoverage%2Fbadge.json&style=flat-square&labelColor=2A2F35"></a>
  <a href="validation/README.md"><img alt="Status of the measurement on data made by others" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-schema/validation.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=measured%20on%20data%20of%20others"></a>
  <a href="#-provider-rules-december-2026"><img alt="Status of the weekly comparison with the rules that the providers publish" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-schema/providers.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=provider%20rules%20compared%20weekly"></a>
  <br>
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-C9971C?style=flat-square&labelColor=2A2F35&logo=python&logoColor=white">
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-C9971C?style=flat-square&labelColor=2A2F35">
  <img alt="providers: OpenAI · Anthropic · Gemini" src="https://img.shields.io/badge/providers-OpenAI%20%C2%B7%20Anthropic%20%C2%B7%20Gemini-C9971C?style=flat-square&labelColor=2A2F35">
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-C9971C?style=flat-square&labelColor=2A2F35"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-every-result-is-a-picture">Pictures and reports</a> ·
  <a href="#-where-each-constraint-goes">Where each constraint goes</a> ·
  <a href="#-side-by-side">Side by side</a> ·
  <a href="#-measured-on-data-made-by-others">Measured</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-the-brillq-family">The brillQ family</a>
</p>

<table>
  <tr>
    <td width="50%" valign="top"><b>🧩 One schema in your code</b><br>Rewritten for OpenAI, Anthropic and Gemini so that each of them accepts it.</td>
    <td width="50%" valign="top"><b>📝 Nothing silently dropped</b><br>A rule the provider cannot enforce is written into the description as an instruction. What gets lost is found by trying, and named.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><b>↩️ Answers in your shape</b><br>Nulls, lists and wrappers the provider needed are turned back into what you designed. A null that your schema wants stays.</td>
    <td width="50%" valign="top"><b>✅ Checked against the original</b><br>A built-in validator holds the answer to the full schema and names each error for the model.</td>
  </tr>
</table>

## 🚀 Quick start

```bash
pip install git+https://github.com/brillQ-today/brillq-schema
brillq-schema demo
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/demo-dark.svg">
    <img src="docs/demo-light.svg" alt="brillq-schema demo: the command is typed, then its real output appears" width="100%">
  </picture>
</p>

The demo runs in about a second on built-in sample data, with no API key, no network and no configuration, and the animation shows its real output. No provider is called: the demo shows the rewriting of the schema and the checking of answers. If the command is not found, `python -m brillq_schema demo` does the same.

## 🎨 Every result is a picture

`--report FILE` saves the result as a page you can send to anyone: the animated picture first, then the details in tables. It is one file that works offline, runs no scripts, loads nothing and follows the light or dark setting of the reader. A name ending in `.svg` saves the picture alone, ready for a README or a pull request.

```bash
brillq-schema check order.schema.json --report schema.html
brillq-schema demo --report demo.html
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/more-dark.svg">
    <img src="docs/more-light.svg" alt="A security finding with nested lists and formats: which provider enforces what, at a glance." width="100%">
  </picture>
</p>

<p align="center"><sub>A security finding with nested lists and formats: which provider enforces what, at a glance. Both pictures on this page are drawn by the tool from a real result.</sub></p>

## 🧭 Where each constraint goes

Every constraint of your schema ends in one of four ways, and `brillq-schema check` says in which:

| | Where you see it | What it means |
|---|---|---|
| ✅ **Enforced** | it stands in `adapted.schema` | the provider holds the model to it while the answer is written |
| 🔁 **Reshaped** | `adapted.changes`: converted | the provider holds the model to another form of it, such as `anyOf` for `oneOf`; `parse` finds what that form lets through |
| 📝 **Checked after** | `adapted.changes`: described | the model reads it as an instruction; `parse` compares the answer with your original schema and names each error |
| ⛔ **Without a form** | `adapted.problems`, and `adapted.ok` is false | the provider cannot take this part; you know the place and the reason before anything is sent |

**What gets lost is found by trying, not by declaring.** `trial(adapted)` builds values from your schema, writes each one in the shape of the provider, reads it back and compares. A value that has no shape there, or that comes back as another one, is a loss, with its place in the schema. It does not look at the notes of `adapt`, so it also finds what they would forget. `brillq-schema check` shows it.

**What this does not promise.** A described rule is a request: a model can break it, and only `parse` or `validate` finds that out. What then happens with the answer, a second attempt or a refusal, is up to your code. Without that check a described rule is no more than a wish.

## 🆚 Side by side

| | Sending the schema as it is | One schema per provider, by hand | brillQ Schema |
|---|:---:|:---:|:---:|
| Accepted by every provider | — | ✅ | ✅ |
| One source of truth | ✅ | — | ✅ |
| Lists what a provider does not enforce | — | — | ✅ |
| Moves lost rules into the description | — | if you remember | ✅ |
| Turns the answer back into the original shape | — | code per provider | ✅ |
| Finds answers that get lost on the way | — | — | ✅ |
| Validates the answer against the full schema | — | another library | ✅ |

## 📏 Measured on data made by others

<p align="center">
  <picture>
    <source media="(max-width: 700px) and (prefers-color-scheme: dark)" srcset="docs/measured-phone-dark.svg">
    <source media="(max-width: 700px)" srcset="docs/measured-phone-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/measured-dark.svg">
    <img src="docs/measured-light.svg" alt="At least 73 of 100 real schemas keep every answer right, with each of the three providers. Every answer right with OpenAI (4,902 real schemas and their marked answers): adapted by brillQ Schema 74.3%, pydantic-ai and jsonschema 65.7%, the provider&#x27;s SDK and jsonschema 53.9%. With Anthropic (4,902 real schemas and their marked answers): adapted by brillQ Schema 75.2%, pydantic-ai and jsonschema 68.7%, the provider&#x27;s SDK and jsonschema 60.2%. With Gemini (4,902 real schemas and their marked answers): adapted by brillQ Schema 73.5%, pydantic-ai and jsonschema 45.7%, the provider&#x27;s SDK and jsonschema 31.8%. Not possible: schemas that a provider cannot express, such as objects with arbitrary properties. The tool says so before anything is sent." width="100%">
  </picture>
</p>

[MaskBench](https://github.com/guidance-ai/jsonschemabench) is a public collection of 11,306 real schemas with answers marked valid or invalid. brillQ Schema adapted one half of them. The other half served to find mistakes in the library. A schema counts only if the provider's own SDK takes it as it is, every valid answer comes back whole, and no invalid one gets through.

- **About three of four real schemas keep every answer right**, with each of the three providers. The official SDKs, with [jsonschema](https://github.com/python-jsonschema/jsonschema) checking every answer, reach 31.8% to 60.2%. [pydantic-ai](https://github.com/pydantic/pydantic-ai) as the converter, checked in the same way, reaches 45.7% to 68.7%.
- **No invalid answer was handed on**, out of 25,236, and none of the 15,126 valid ones for which the provider has a form was refused. The validator follows the standard: 1,335 of the 1,383 required tests of the [official test suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite) right, 46 refused with an error, 2 wrong, and all 849 tests of the formats right.
- **Losses are known beforehand.** 1,249 valid answers had no form or came back changed. For each of them `trial` had named a loss of that kind, without seeing the answer. Where it found no loss, all 4,450 answers came back as they were.
- **Real calls agree with it.** In 2,422 recorded exchanges of eight open-source projects with the three APIs, none of the 207 different schemas that a provider enforced is called a problem, and each of the 5 that one refused is noticed. 963 of 967 answers to these schemas come back whole and valid; the other 4 are no JSON. Most of the schemas are small, because they come from tests.
- **What it cannot do** is express what a provider has no form for, such as an object with arbitrary properties. That rules out about a quarter of the real schemas, and `adapt` names the place and the reason. No provider and no model was called for these measurements. More in [validation/README.md](validation/README.md).

brillQ ran the measurement; the data and the labels are the work of others. [GitHub repeats it](https://github.com/brillQ-today/brillq-schema/actions/workflows/validation.yml) after every change of the code, and so can you: `python validation/run.py --check`. If you try the library on data of your own, [tell us what came out](https://github.com/brillQ-today/brillq-schema/issues/new?template=2-measurement.yml), good or bad.

## 💡 In plain words

Structured outputs and strict tool calling promise that a model's answer fits your JSON Schema. But each provider accepts a different part of JSON Schema: one wants every property required, another drops numeric limits and patterns, a third has no references and no null type. A schema that works with one provider fails with the next, or is quietly weakened, and nobody notices until a wrong answer gets through.

brillQ Schema lets you keep one schema. It rewrites it for OpenAI, Anthropic and Gemini so that each accepts it, moves every constraint a provider cannot enforce into the description as a plain instruction, turns the provider's answer back into the shape you designed, and checks it against the full original schema. What a provider cannot express at all is reported before anything is sent.

Use it whenever the same structured output or tool must work with more than one model provider.

## ✨ What it does

What it does with each schema and each answer:

- 🧩 **Adapted schema** that the provider accepts: optional properties become required and nullable for OpenAI, maps become lists of key and value pairs, `oneOf` becomes `anyOf`, `allOf` is merged, references are inlined for Gemini, null types become `nullable`.
- 📝 **Constraints moved, not deleted:** every keyword a provider does not accept is written into the property description as a plain instruction ("Constraints: at least 1; at most 100.").
- ↩️ **Answer restored:** nulls that only stood for omitted properties are removed and the others stay, key and value lists turn back into objects, a wrapped root is unwrapped. `write` goes the other way, for examples in a prompt.
- ✅ **Answer validated** against the original schema with a built-in JSON Schema validator, so the constraints the provider could not enforce are still enforced.
- 🔎 **Losses found** by trying: which answers your schema allows that a provider cannot give, or that come back as other ones.
- 📏 **Limits checked** before sending: OpenAI's 5000 properties, 10 levels of nesting, 1000 enum values, 15,000 characters in one enum with more than 250 values, and 120,000 characters of names and values. What only some models of a provider refuse is a warning.

## 📦 Install

```bash
pip install git+https://github.com/brillQ-today/brillq-schema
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
order, errors = adapted.parse(block.input)            # the arguments of a tool call, decoded or as JSON text
```

`adapted.changes` lists every change with its path; `adapted.problems` lists what cannot be expressed for that provider at all; `adapted.warnings` lists what only some of its models refuse. `adapted.write(value)` puts a value of your shape into that of the provider. `trial(adapted).losses` lists what gets lost, and `untried` the places for which no value was found, with the reason where a pattern cannot be checked.

### Null or left out?

OpenAI demands every property, so a model writes null for one that it leaves out. Where your schema allows null as well, null can mean either. The rule: **a null stays when your schema accepts the answer with it, otherwise the property was left out.** Of several options (`anyOf`, `oneOf`), the one that the answer was written for says whether the property can be null. Each object decides for itself first, in the order of its properties. Only objects that depend on each other are searched together. So an answer that can be read in a valid way is not refused (the search has a bound, named under Limitations), and no value is ever changed to make an answer fit.

`changes` names every property where null can mean both. If your program needs the difference, give the model a second word:

```python
adapted = adapt(OrderModel, "openai", absent="object")   # {"absent": true} means left out, null always means null
```

This makes schema and answers longer, so it is an option. Anthropic and Gemini have optional properties: with them there is nothing to guess.

### Command line

```bash
brillq-schema check order.schema.json              # one report for all providers; exit code 1 when one cannot take the schema
brillq-schema adapt order.schema.json --provider gemini > order.gemini.json
brillq-schema adapt order.schema.json --provider openai --tool create_order --description "Create an order"
brillq-schema validate answer.json --schema order.schema.json --provider openai
```

Output of `check` for [`examples/order.schema.json`](examples/order.schema.json) (the details of the other two follow in the same way; `--json` gives all of it as data):

```text
                     openai                     anthropic                    gemini
takes the schema     adapted                    adapted                      adapted
rules enforced       4 of 8                     3 of 8                       4 of 8
rules reshaped       2                          1                            1
rules checked after  2                          4                            3
cannot be given      nothing                    nothing                      nothing
comes back changed   1 place                    nothing                      nothing
nearest limit        2 of 10 levels of objects  4 of 24 optional properties  none published

openai: 5 changes, ok
  - /properties/website: format described (uri)
  - /properties/tags: uniqueItems described
  - /properties/attributes: additionalProperties converted (map became a list of key and value pairs)
  - #: required converted (optional properties became required and nullable: website, note, tags, attributes)
  - #: required converted (null can mean null or left out: note)
  lost /properties/note: left out comes back as null
```

The words for the rules are those of [Where each constraint goes](#-where-each-constraint-goes).

## 📏 Provider rules (December 2026)

| | OpenAI strict | Anthropic strict | Gemini responseSchema |
|---|---|---|---|
| root | object only (other roots are wrapped) | any | any |
| optional properties | must be required and nullable | allowed, the required ones come first | allowed |
| `additionalProperties` | false only | false only | no such field: only `parse` finds an extra property |
| object with arbitrary properties | no | no | no |
| value of any type | no | no | no |
| array with items of any type | no | yes | no |
| `$ref`, `$defs`, recursion | yes | yes, no recursion | inlined, no recursion |
| `anyOf` / `oneOf` / `allOf` | anyOf only | anyOf and allOf | anyOf only |
| string length, `pattern` | yes, patterns without looking around or back | described | yes, patterns without looking around or back |
| `format` | date-time, time, date, duration, email, hostname, ipv4, ipv6, uuid | the same plus uri | date-time |
| numeric bounds | all, with `multipleOf` | described | minimum and maximum |
| array size | minItems, maxItems | minItems 0 or 1 | minItems, maxItems |
| `enum` | any simple values, with their type | any simple values, without a type next to them | strings only, with their type |
| several types for one value | one option for each type | a list of types | one option for each type |
| null | `"type": [..., "null"]`, or an option of its own next to an `enum` | `"type": [..., "null"]`, or an option of its own next to an `enum` | `nullable: true` |
| size | 5000 properties and 10 levels of objects, in the root and in each definition; 1000 enum values; 15,000 characters in one enum with more than 250 values; 120,000 characters of names and values | models up to version 5.5: 24 optional properties and 16 with several types in one request, and two of them refused 13 optional ones in one object (warnings); later models: no number published | no number published |

Sources: the OpenAI structured outputs guide and SDKs, the structured outputs documentation and Python SDK of Anthropic, and the definition of `Schema` in the Gemini API with its processing in the Google Gen AI SDK.

**Providers change these rules, so they are compared every week.** [A workflow](https://github.com/brillQ-today/brillq-schema/actions/workflows/providers.yml) reads what the three publish: the limits and keywords in the validator of OpenAI's Java SDK, the list of supported and refused features in Anthropic's documentation, and the definition of `Schema` in the Gemini API. Then it gives every adapted schema of a collection of 11,306 real ones to the latest SDKs. A difference turns the badge at the top red and names the rule, what is published and what the library goes by. You can run it too: `python validation/rules.py`. The tables in [`adapt.py`](src/brillq_schema/adapt.py) are the place to update.

## ✅ The validator

`validate(instance, schema)` checks the keywords of JSON Schema 2020-12 (all but `$vocabulary`) and all 19 formats, each by the grammar of its own standard. It follows `$ref`, `$dynamicRef`, `$anchor` and `$id` inside the document. A `$schema` that names draft 4, 6, 7 or 2019-09 brings back the rules of that draft. Patterns are read the way ECMAScript reads them. Each error has a path and a short message that can be sent back to the model. A schema that cannot be checked raises `ValueError`.

## 🤖 Agent Skill

`skills/brillq-schema/SKILL.md` teaches a coding agent to define one schema, adapt it per provider and validate answers. Copy the folder into your agent's skills directory.

## ⚠️ Limitations

- References to other documents are refused with an error; nothing is downloaded.
- A recursive schema cannot be sent to Anthropic or Gemini. A value of any type or an object with arbitrary properties can be sent to none of the three, an array with items of any type only to Anthropic. `adapt` reports each as a problem.
- Objects are closed: a property that the schema does not name cannot be given. `changes` says so where the schema explicitly allows extra properties.
- The search for a valid reading stops after about 500,000 checks, 100 more for each null and ten times the cost of one full check. Then it tries the answer with every null left out. An answer that is still wrong is reported.
- The trial changes one thing at a time and stops after 500,000 steps. A loss that needs two choices at once is not found, and neither is one that needs more than 100 items or 10,000 characters.
- An answer nested deeper than about 80 levels is a `ValueError`.
- Formats follow their standards to the letter: a `time` without an offset, such as `14:30:00`, is reported.
- Gemini means the field `responseSchema`; `responseJsonSchema` is not covered.
- Anthropic's API takes simple patterns and refuses complex ones. The library writes every `pattern` into the description, as the official SDK does, and checks it in the answer.
- Anthropic's models up to version 5.5 can return an `enum` or `const` value with other capital letters. `parse` reports it and does not repair it.
- Anthropic's limits for models up to version 5.5 count all strict schemas of one request together. The library sees one schema at a time.
- The weekly comparison sees what the providers publish. A rule that a server applies without publishing it shows only when a schema is refused.
- An empty list from the model can stand for an empty list or an empty map where the schema allows both. The first option that fits is used, and `changes` names the place.
- Constraints moved into descriptions are requests to the model, not guarantees; `validate` is what enforces them.

## 🧰 The brillQ family

Ten small tools for people who build with AI agents. Each works on its own, has no dependencies and shows its result as a picture.

| | |
|---|---|
| [brillQ Playbook](https://github.com/brillQ-today/brillq-playbook) | ten skills that teach coding agents to build agent systems |
| [brillQ Probe](https://github.com/brillQ-today/brillq-probe) | an MCP server seen the way an agent sees it |
| **brillQ Schema** | one JSON Schema for every model provider |
| [brillQ Digest](https://github.com/brillQ-today/brillq-digest) | tables and time series in a few hundred tokens |
| [brillQ Patch](https://github.com/brillQ-today/brillq-patch) | applies the patches models actually write |
| [brillQ Flow](https://github.com/brillQ-today/brillq-flow) | holds back tool calls that prompt injection may have caused |
| [brillQ Ledger](https://github.com/brillQ-today/brillq-ledger) | approvals, exactly-once actions and budgets |
| [brillQ Fuse](https://github.com/brillQ-today/brillq-fuse) | a circuit breaker for runs that loop or overspend |
| [brillQ Signal](https://github.com/brillQ-today/brillq-signal) | checks agent traces against the OpenTelemetry conventions |
| [brillQ Culprit](https://github.com/brillQ-today/brillq-culprit) | finds the step that broke a failed run |

## 🤝 Quality, security and contributions

| | |
|---|---|
| **Tests** | [run on GitHub](https://github.com/brillQ-today/brillq-schema/actions/workflows/ci.yml) after every change and every week: Linux with Python 3.10 to 3.15, Windows and macOS with Python 3.13, together with checks of types and style |
| **The family** | [one agent that uses all ten](https://github.com/brillQ-today/brillQ-today/tree/main/integration): after every push this library [runs together with the nine others](https://github.com/brillQ-today/brillq-schema/actions/workflows/family.yml) |
| **Coverage** | [a public page](https://github.com/brillQ-today/brillq-schema/tree/coverage) shows for every file which lines and branches the tests run |
| **Validation** | [validation/](validation/README.md): the library measured on data and labels made by others, with what it misses; [repeated on GitHub](https://github.com/brillQ-today/brillq-schema/actions/workflows/validation.yml) after every change of the code |
| **Provider rules** | [compared every week](https://github.com/brillQ-today/brillq-schema/actions/workflows/providers.yml) with what OpenAI, Anthropic and Google publish, and with their latest SDKs |
| **Security** | [SECURITY.md](SECURITY.md): what the library touches, its known limits, and how to report a vulnerability |
| **Contributions** | [CONTRIBUTING.md](CONTRIBUTING.md): where to start, how to set up, and what we look for |
| **Citation** | [CITATION.cff](CITATION.cff), also behind "Cite this repository" on GitHub |

## 📄 Licence

Apache License 2.0. Copyright 2026 brillQ sp. z o.o. The fonts in the reports (Poppins, Caveat, JetBrains Mono) are under the SIL Open Font License 1.1.

Contact: hello@brillq.today

## 🔗 Links

- [brillq.today](https://brillq.today)
