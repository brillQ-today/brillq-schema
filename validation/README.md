# Measured on other people's data

The schemas, the marks and the reference tools come from the projects named below. brillQ ran the measurement. `run.py` repeats it.

## What was asked

1. Does `validate()` follow the JSON Schema standard?
2. Does it agree with the marks on real schemas?
3. Does the provider's own SDK take a schema from `adapt()` as it is?
4. Does a valid answer come back unchanged, and is an invalid one reported?

## Whose data and tools

| Source | What it is | Version | Licence |
|---|---|---|---|
| [JSON-Schema-Test-Suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite) | conformance tests of the JSON Schema project | commit `e050c44` | MIT |
| [MaskBench](https://github.com/guidance-ai/jsonschemabench) of JSONSchemaBench ([Geng et al., 2025](https://arxiv.org/abs/2501.10868)) | 11,306 real schemas from GitHub, Kubernetes, Snowplow, tool definitions and other places, with instances marked valid or invalid | commit `9a94995` | none stated, so nothing is copied here |
| [jsonschema](https://github.com/python-jsonschema/jsonschema) | the validator to compare with | 4.26.0 | MIT |
| SDKs of [OpenAI](https://github.com/openai/openai-python), [Anthropic](https://github.com/anthropics/anthropic-sdk-python) and [Google](https://github.com/googleapis/python-genai), and [pydantic-ai](https://github.com/pydantic/pydantic-ai) | referees: what they make of a schema before they send it | 3.76.1, 2.25.0, 3.12.0, 2.85.0 | Apache 2.0; pydantic-ai MIT |

## How it was measured

- **Two halves.** A hash of the file name splits the real schemas. One half served to find defects in the library. Every figure on real schemas below is from the other half: 5,660 schemas with 18,445 instances. 4,902 of the schemas have instances.
- **Referees.** A schema counts as taken when the SDK of the provider finds nothing to add, move, drop or refuse. For OpenAI, pydantic-ai must also call it fit for `strict`.
- **Round trip.** An encoder that shares no code with the library writes each instance in the shape of the adapted schema, as a perfect model would. `jsonschema` checks that it fits. `Adapted.parse` reads it back.
- **Baselines.** The schema as it is, the schema as the provider's SDK prepares it, and the same with every answer checked by `jsonschema` against the original schema.
- Ranges in brackets are 95% Wilson intervals.

## Results

**Conformance.** "No verdict" means that the tool says it cannot check the schema.

| Tests of the suite | n | brillQ Schema: right, wrong, no verdict | jsonschema: right, wrong, no verdict |
|---|---:|---:|---:|
| draft 2020-12, required | 1,383 | 1,335, 2, 46 | 1,373, 4, 6 |
| draft 2020-12, formats | 849 | 849, 0, 0 | 680, 169, 0 |
| draft 2020-12, optional | 185 | 174, 9, 2 | 126, 41, 18 |
| drafts 4, 6, 7 and 2019-09 | 6,187 | 6,055, 2, 130 | 5,820, 366, 1 |

**Real schemas with every instance right.** The referees take the schema, every valid instance can be written and is accepted, and no invalid value is handed on. n = 4,902.

| | OpenAI | Anthropic | Gemini |
|---|---:|---:|---:|
| schema as it is | 8.4% (7.6-9.2) | 9.8% (9.0-10.6) | 1.0% (0.8-1.4) |
| prepared by the provider's SDK | 53.7% (52.3-55.1) | 48.5% (47.1-49.9) | 32.3% (31.0-33.6) |
| the same, answers checked by jsonschema | 53.9% (52.5-55.3) | 60.2% (58.8-61.5) | 32.3% (31.0-33.6) |
| **adapted by brillQ Schema** | **74.3%** (73.1-75.5) | **75.2%** (74.0-76.4) | **79.0%** (77.8-80.1) |

**The steps behind it**

| | OpenAI | Anthropic | Gemini |
|---|---:|---:|---:|
| adapted without a problem, of 5,660 schemas | 4,327 = 76.4% | 4,423 = 78.1% | 4,260 = 75.3% |
| of these, taken by the referees as they are | all | all | all |
| valid instances that can be written | 5,038 of 5,426 = 92.8% | 5,113 of 5,517 = 92.7% | 5,354 of 5,355 |
| of these, wrongly reported | 0 | 0 | 1 |
| invalid instances that fit the adapted schema | 291 of 8,419 = 3.5% | 2,358 of 8,572 = 27.5% | 1,011 of 8,245 = 12.3% |
| invalid instances that `parse` hands on as they are | 0 | 0 | 0 |

`validate()` gave the marked verdict for 18,428 of 18,445 instances. It gave no verdict for 16 and a wrong one for 1. The marks were made with the `jsonschema` package, so that package agrees with all of them by construction.

## What it misses

- **A quarter of the real schemas cannot be expressed.** `adapt` lists the reasons. The most common ones for OpenAI are objects with arbitrary properties (694 schemas), values of any type (523) and arrays with items of any type (312). A Snowplow event has `"attributes": {}`, which allows any value.
- **Objects are closed.** For OpenAI and Anthropic a valid answer cannot contain a property that the schema does not list. Some such answers are slips in the data: `{"name": "ibmq_armonk", "available": true, "pending_jobs ": 5}` has a space too many in a listed name, like 93 of the 388 that cannot be written for OpenAI.
- **Null or left out.** Where the schema allows both, OpenAI's shape cannot tell them apart. 77 valid answers came back with a null more.
- **Some mistakes disappear.** Null for an optional property means "left out" in OpenAI's shape, so the value that comes back is valid. This happened to 162, 17 and 15 invalid instances.
- **Limits of earlier models.** 288 of the 4,423 schemas adapted for Anthropic have more than 24 optional properties or more than 16 with several types. Models up to version 5.5 refuse them, later ones publish no number. `adapt` lists this as a warning, and the figures above count these schemas as taken.
- **References to other documents** are refused with an error, and nothing is downloaded. These are all the cases without a verdict in the suite. The wrong verdicts are numbers with more digits than a float holds and vocabularies switched off by a schema of their own.

## Limits of the measurement

- No provider was called. An SDK shows what it would send, not what the server accepts. Google's SDK lets a value without a type pass, and Anthropic's SDK a recursive reference. The library reports both, because the definition of the Gemini API and the documentation of Anthropic exclude them.
- No model was asked. How often a model follows a rule in a description is not measured.
- A model (Llama 3.1 70B) wrote the instances, and two validators had to agree on each mark. The marks are not human judgement.
- Gemini stands for the field `responseSchema`. The field `responseJsonSchema` was not measured.

## The rules of the providers, compared every week

The measurement above is pinned, so that its figures change only with the code. The rules of the providers do change. `rules.py` compares them with what is published on that day, and [GitHub runs it every week](https://github.com/brillQ-today/brillq-schema/actions/workflows/providers.yml):

| Provider | What is read | What is compared |
|---|---|---|
| OpenAI | the [validator](https://github.com/openai/openai-java/blob/main/openai-java-core/src/main/kotlin/com/openai/core/JsonSchemaValidator.kt) in the official Java SDK | the six limits of size, and the keywords |
| Anthropic | the documentation: [rules of a schema](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules) and [earlier models](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/earlier-models) | every sentence about a supported or refused feature, the string formats, and two limits |
| Google | the [definition of the Gemini API](https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta) | the fields and types of `Schema` |

A rule that differs, or that is not found any more, turns the run red. So does a provider of which nothing could be read. A second job gives the adapted form of all 11,306 schemas to the latest version of each SDK and names the first ones that an SDK would change or refuse. For OpenAI it also checks the form that the Java validator asks for: exactly one of `type`, `anyOf` and `$ref`, and one type, alone or with null.

## Repeat it

```bash
pip install -e . -r validation/requirements.txt    # Python 3.13
python validation/run.py            # measures and writes results.json
python validation/run.py --check    # exit code 1 when a figure differs from results.json
python validation/rules.py          # compares the rules with what the providers publish today
python validation/rules.py --schemas    # gives every adapted schema to the installed SDKs
```

The first run downloads about 20 MB. A run takes about two minutes on four cores. `--half development` prints the figures of the other half.
