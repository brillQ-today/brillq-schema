# Measured on other people's data

The schemas, the marks, the recorded calls and the reference tools come from the projects named below. brillQ ran the measurement. `run.py` and `recordings.py` repeat it.

## What was asked

1. Does `validate()` follow the JSON Schema standard?
2. Does it agree with the marks on real schemas?
3. Does the provider's own SDK take a schema from `adapt()` as it is?
4. Does a valid answer come back unchanged, and is an invalid one reported?
5. Does `trial()` name what real answers lose, without seeing them?
6. Do real calls to the APIs agree with what the library says? They are in a [section of their own](#real-calls-to-the-apis).

## Whose data and tools

| Source | What it is | Version | Licence |
|---|---|---|---|
| [JSON-Schema-Test-Suite](https://github.com/json-schema-org/JSON-Schema-Test-Suite) | conformance tests of the JSON Schema project | commit `e050c44` | MIT |
| [MaskBench](https://github.com/guidance-ai/jsonschemabench) of JSONSchemaBench ([Geng et al., 2025](https://arxiv.org/abs/2501.10868)) | 11,306 real schemas from GitHub, Kubernetes, Snowplow, tool definitions and other places, with instances marked valid or invalid | commit `9a94995` | none stated, so nothing is copied here |
| [jsonschema](https://github.com/python-jsonschema/jsonschema) | the validator to compare with | 4.26.0 | MIT |
| SDKs of [OpenAI](https://github.com/openai/openai-python), [Anthropic](https://github.com/anthropics/anthropic-sdk-python) and [Google](https://github.com/googleapis/python-genai), and [pydantic-ai](https://github.com/pydantic/pydantic-ai) | referees: what they make of a schema before they send it. pydantic-ai is also the converter to compare with | 3.76.1, 2.25.0, 3.12.0, 2.85.0 | Apache 2.0; pydantic-ai MIT |

## How it was measured

- **Two halves.** A hash of the file name splits the real schemas. One half served to find defects in the library. Every figure on real schemas below is from the other half: 5,660 schemas with 18,445 instances. 4,902 of the schemas have instances.
- **Referees.** A schema counts as taken when the SDK of the provider finds nothing to add, move, drop or refuse. For OpenAI, pydantic-ai must also call it fit for `strict`.
- **Round trip.** An encoder that shares no code with the library writes each instance in the shape of the adapted schema, as a perfect model would. `jsonschema` checks that it fits. `Adapted.parse` reads it back. Gemini's form has no word for a closed object. It counts as closed here, and all 134 recorded answers of Gemini (see below) keep to that.
- **Baselines.** The schema as it is, and the schema as the provider's SDK prepares it. Then the same with every answer checked by `jsonschema` against the original schema. Last, the schema as pydantic-ai converts it for each provider, with the same check. pydantic-ai is made for schemas that pydantic writes, and here it gets schemas of all kinds. For Gemini it is the form for `parameters`, the same as that of `responseSchema`; by default it sends another field, which takes JSON Schema.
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
| prepared by the provider's SDK | 53.7% (52.3-55.1) | 48.5% (47.1-49.9) | 31.8% (30.5-33.1) |
| the same, answers checked by jsonschema | 53.9% (52.5-55.3) | 60.2% (58.8-61.5) | 31.8% (30.5-33.1) |
| converted by pydantic-ai, answers checked by jsonschema | 65.7% (64.4-67.0) | 68.7% (67.4-70.0) | 45.7% (44.3-47.1) |
| **adapted by brillQ Schema** | **74.3%** (73.1-75.5) | **75.2%** (74.0-76.4) | **73.5%** (72.3-74.8) |

**The steps behind it**

| | OpenAI | Anthropic | Gemini |
|---|---:|---:|---:|
| adapted without a problem, of 5,660 schemas | 4,327 = 76.4% | 4,423 = 78.1% | 4,260 = 75.3% |
| of these, taken by the referees as they are | all | all | all |
| valid instances that can be written | 5,038 of 5,426 = 92.8% | 5,113 of 5,517 = 92.7% | 4,975 of 5,355 = 92.9% |
| of these, wrongly reported | 0 | 0 | 0 |
| of these, not the same when they come back | 77 | 0 | 0 |
| lost or not the same, and `trial()` had found such a loss | 465 of 465 | 404 of 404 | 380 of 380 |
| `trial()` had found no loss, and they come back the same | 1,411 of 1,411 | 1,536 of 1,536 | 1,503 of 1,503 |
| invalid instances that fit the adapted schema | 291 of 8,419 = 3.5% | 2,358 of 8,572 = 27.5% | 261 of 8,245 = 3.2% |
| invalid instances that `parse` hands on as they are | 0 | 0 | 0 |

`validate()` gave the marked verdict for 18,428 of 18,445 instances. It gave no verdict for 16 and a wrong one for 1. The marks were made with the `jsonschema` package, so that package agrees with all of them by construction.

## What it misses

- **A quarter of the real schemas cannot be expressed.** `adapt` lists the reasons. The most common ones for OpenAI are objects with arbitrary properties (694 schemas), values of any type (523) and arrays with items of any type (312). A Snowplow event has `"attributes": {}`, which allows any value.
- **Objects are closed.** A valid answer cannot contain a property that the schema does not list. Some such answers are slips in the data: `{"name": "ibmq_armonk", "available": true, "pending_jobs ": 5}` has a space too many in a listed name, like 93 of the 388 that cannot be written for OpenAI.
- **Null or left out.** Where the schema allows both, OpenAI's shape has one word for them. 77 valid answers came back with a null more. With `absent="object"` it has a word for each: the referees take all 4,327 schemas in that form too, and all 5,038 answers come back the same.
- **Some mistakes disappear.** Null for an optional property means "left out" in OpenAI's shape, so the value that comes back is valid. This happened to 163, 17 and 15 invalid instances.
- **Limits of earlier models.** 288 of the 4,423 schemas adapted for Anthropic have more than 24 optional properties or more than 16 with several types. Models up to version 5.5 refuse them, later ones publish no number. 149 have 13 or more optional properties in one object, which two of those models refused in recorded calls. `adapt` warns of both, and the figures above count these schemas as taken.
- **References to other documents** are refused with an error, and nothing is downloaded. These are all the cases without a verdict in the suite. The wrong verdicts are numbers with more digits than a float holds and vocabularies switched off by a schema of their own.

## Real calls to the APIs

Open-source projects keep recordings of their calls to the APIs, so that their tests run without a key. `recordings.py` reads folders with such recordings from eight projects at fixed commits, and takes every exchange in which a schema went to OpenAI, Anthropic or Gemini: 2,422 in all. Nothing is sent to a provider, and no recording is copied here.

| Source | Exchanges | Commit | Licence |
|---|---:|---|---|
| [pydantic-ai](https://github.com/pydantic/pydantic-ai) | 758 | `a2e21a8` | MIT |
| [mirascope](https://github.com/Mirascope/mirascope) | 656 | `8431127` | MIT |
| [crewAI](https://github.com/crewAIInc/crewAI) | 417 | `ca3e159` | MIT |
| [openllmetry](https://github.com/traceloop/openllmetry) | 213 | `a998208` | Apache 2.0 |
| [braintrust-sdk-python](https://github.com/braintrustdata/braintrust-sdk-python) | 141 | `db47d7d` | Apache 2.0 |
| [langchain](https://github.com/langchain-ai/langchain) | 95 | `0810131` | MIT |
| [openinference](https://github.com/Arize-ai/openinference) | 85 | `61981df` | Apache 2.0 |
| [dd-trace-py](https://github.com/DataDog/dd-trace-py) | 57 | `a8d292a` | Apache 2.0 or BSD-3-Clause |

| | OpenAI | Anthropic | Gemini |
|---|---:|---:|---:|
| exchanges | 1,509 | 604 | 309 |
| models | 27 | 22 | 10 |
| recorded between | Nov 2023 and Dec 2026 | Jun 2024 and Dec 2026 | Sep 2025 and Dec 2026 |
| different schemas that the provider took and enforced | 144 | 27 | 36 |
| of these, called a problem by `adapt` | 0 | 0 | 0 |
| answers to enforced schemas, decoded | 730 | 99 | 134 |
| of these, valid by `jsonschema` and read back unchanged | all | all | all |

- **Schemas that a provider took.** `adapt` leaves the rules of 191 of the 207 as they are. In 12 it moves a `default` into the description, in 4 it rearranges what stands next to an `enum` or `anyOf`. The providers took these as they were, so here it does more than it must.
- **Schemas that a provider refused.** There are five, and `adapt` sees each one. For OpenAI it makes the missing property required. For two models of Anthropic it calls the recursion a problem. For two earlier ones, which refused 13 optional properties in one object as "too complex", it gives a warning.
- **Answers that are no JSON.** Four more texts from OpenAI: two are cut off, two hold the object twice. `parse` raises `ValueError` for them, as `json.loads` does.
- **One answer for every provider.** The recordings hold 710 different pairs of a schema and a valid answer, also from calls in which nothing was enforced. Each was written in the shape of each provider and read back. For OpenAI 697 came back the same, 10 with a null for a property left out, 1 could not be given, and 2 schemas have no form there. For Anthropic and for Gemini 703 came back the same, 1 could not be given, and 6 schemas have no form. `trial()` had named a loss of the right kind for each of these 13 answers.

**What this does not show.** People who test a library wrote these schemas, so most are small. A recording shows what a server did on that day. It does not show how often a model breaks a rule that only stands in the description.

## Limits of the measurement

- No provider was called for the figures on real schemas. An SDK shows what it would send, not what the server accepts. Google's SDK lets a value without a type pass, and Anthropic's SDK a recursive reference. The library reports both, because the definition of the Gemini API and the documentation of Anthropic exclude them.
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

A rule that differs, or that is not found any more, turns the run red. So does a provider of which nothing could be read. A second job gives the adapted form of all 11,306 schemas to the latest version of each SDK and names the first ones that an SDK would change or refuse. For OpenAI it takes the schemas with null and those with `absent="object"`, and it also checks the form that the Java validator asks for: exactly one of `type`, `anyOf` and `$ref`, and one type, alone or with null.

## Repeat it

```bash
pip install -e . -r validation/requirements.txt    # Python 3.13
python validation/run.py            # measures and writes results.json
python validation/run.py --check    # exit code 1 when a figure differs from results.json
python validation/recordings.py     # compares with the recorded calls and writes recordings.json; --check as above
python validation/rules.py          # compares the rules with what the providers publish today
python validation/rules.py --schemas    # gives every adapted schema to the installed SDKs
```

The first run of `run.py` downloads about 20 MB, that of `recordings.py` about 60 MB. `run.py` takes about two minutes on four cores, `recordings.py` a few seconds. `run.py --half development` prints the figures of the other half.
