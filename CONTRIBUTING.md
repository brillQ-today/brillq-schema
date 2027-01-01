# Contributing to brillQ Schema

Problems, ideas, measurements and pull requests are welcome, in English or Polish.

## Tell us something

- **Something is wrong?** [Open an issue](https://github.com/brillQ-today/brillq-schema/issues/new/choose) with the smallest example that shows it. The schema (cut down as far as possible), the provider and its exact error message make a complete report.
- **A security problem?** Not in an issue, please: [SECURITY.md](SECURITY.md) says how.
- **You measured it on your own data?** There is a form for that. Results that make us look bad are as useful as good ones.
- **A larger change?** Open an issue first, so that we agree on the direction before you spend time on it.

## Good places to start

- **A schema that a provider rejects after `adapt`**, with the provider's message.
- **A rule that a provider changed**, with a link to its documentation (`adapt.py`). `python validation/rules.py` shows what the providers publish today.
- **An answer that comes back in another shape** than the original schema wants.

## Set up

You need Python 3.10 or newer and git.

```bash
git clone https://github.com/brillQ-today/brillq-schema
cd brillq-schema
python -m venv .venv
source .venv/bin/activate                    # on Windows: .venv\Scripts\activate
python -m pip install --upgrade pip          # dependency groups need pip 25.1 or newer
python -m pip install -e . --group dev
```

## Check your change

```bash
python -m pytest                             # about 20 seconds
ruff check .                                 # style
mypy --strict src                            # types
```

```bash
python -m coverage run -m pytest             # lines and branches that no test reaches
python -m coverage combine
python -m coverage report
```

GitHub runs the same checks for every pull request, on Linux with Python 3.10 to 3.15 and on Windows and macOS with Python 3.13, and runs the library [together with the nine others](https://github.com/brillQ-today/brillQ-today/tree/main/integration). The share of lines and branches that the tests run has to stay at 99% or more; the [coverage page](https://github.com/brillQ-today/brillq-schema/tree/coverage) shows every file.

## What we look for

- **A test that fails without your change**, with data that you made up or that may be published.
- **No dependencies.** The library uses the standard library only. Tools for tests and style belong in the `dev` group of `pyproject.toml`.
- **Messages that a person can act on.** Wrong input gets one line that says what to do and exit code 2, not a traceback.
- **Honest figures.** A number in the README comes from a run that others can repeat, and it says on which data.
- **Plain words** in names, messages and documents.

## Where things are

| | |
|---|---|
| [`adapt.py`](src/brillq_schema/adapt.py) | Adapting one JSON Schema to the rules of each model provider |
| [`cli.py`](src/brillq_schema/cli.py) | Command line interface |
| [`compare.py`](src/brillq_schema/compare.py) | What becomes of a schema at each provider: who takes it, what holds each rule, what is lost, how near the limits are |
| [`formats.py`](src/brillq_schema/formats.py) | The formats that JSON Schema names, each checked by the grammar of its own standard |
| [`patterns.py`](src/brillq_schema/patterns.py) | The regular expressions of JSON Schema (the ECMAScript dialect with Unicode) as Python ones |
| [`references.py`](src/brillq_schema/references.py) | Where the references of a schema lead: base URIs, anchors, pointers and dynamic anchors |
| [`restore.py`](src/brillq_schema/restore.py) | Between the shape of the original schema and that of a provider: reading answers back, and writing values |
| [`trial.py`](src/brillq_schema/trial.py) | What a schema loses at a provider, found by writing values and reading them back |
| [`validate.py`](src/brillq_schema/validate.py) | A JSON Schema validator (draft 2020-12 core, validation and format vocabularies), standard library only |
| [`visual.py`](src/brillq_schema/visual.py) | The picture and the report of one schema at every provider: which constraint holds, and which one travels as words |
| [`validation/`](validation) | measurements on data made by others: `run.py` on real schemas, `recordings.py` on recorded exchanges with the APIs, `rules.py` on the rules that the providers publish |
| [`skills/`](skills) | the skill that teaches coding agents to use the library |
| [`tests/`](tests) | the tests; `test_console.py` and `test_report.py` are the same in every brillQ library |
| `_console.py`, `_stage.py` | terminal output and drawing, the same files in all ten brillQ libraries: please open an issue before you change them |

## Licence of contributions

What you contribute is published under the [Apache License 2.0](LICENSE), like the rest of the project (section 5 of the licence). Please send only work that you may give under it.
