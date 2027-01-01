# Security of brillQ Schema

brillQ Schema decides whether the answer of a model may go on into your program. A security problem here is an answer that passes although your schema forbids it.

## Report a vulnerability

Please do not open a public issue for it. Write to [hello@brillq.today](mailto:hello@brillq.today?subject=Security%20of%20brillq-schema), or use **Report a vulnerability** on the [security page](https://github.com/brillQ-today/brillq-schema/security) where GitHub shows that button.

A good report names the commit or version you used, the smallest input that shows the problem (made-up data, please), what happens, and what an attacker gains by it.

We aim to answer within five working days, to say whether we can repeat the problem and what happens next. The correction comes with a test that fails without it, and with your name in the changelog if you want it there. The date of publication is agreed with you.

## Versions we look after

The `main` branch and the latest release.

## What counts as a vulnerability

- `validate` or `parse` accepting a value that the original schema rejects;
- a constraint that `adapt` weakens or leaves out without naming it in `changes` or `problems`;
- a harmless schema and a small answer that keep the validator busy for long.

In every brillQ library also: a report page that runs a script or loads something, input that reaches the terminal as a control sequence, and a small input that keeps the tool busy without end or fills the memory.

## What it touches

| | |
|---|---|
| Network | none: a reference to another document is refused, never fetched |
| Files | reads the schema and the answer you name; writes the report you ask for |
| Programs | none |
| Environment | `NO_COLOR`, `FORCE_COLOR`, `CLICOLOR_FORCE` and `TERM` for the colours, `BRILLQ_DEBUG` to show full errors |
| Data run as code | never: no `eval`, `exec` or `pickle` |
| Other packages | none at run time |

## Known limits

These follow from how the library works. They are not vulnerabilities, and the [README](README.md) has more of them; ideas for narrowing them are welcome as ordinary [issues](https://github.com/brillQ-today/brillq-schema/issues).

- **Schemas have to come from someone you trust.** A `pattern` that repeats a repetition, such as `^(a+)+$`, can take very long on a text that was made for it, because Python's regular expressions work that way. Avoid such patterns where strangers write the text.
- **A constraint in a description is a request to the model.** Only `validate` and `parse` enforce it.
- **The search for the right reading has a bound.** A null can stand for null or for a property left out. Where many of them depend on each other, the search stops after a fixed amount of work. If it has found no valid reading by then, the answer is reported as wrong, never handed on.
- **Providers change what they accept.** The rules are compared every week with what the providers publish. In between, a schema that was adapted correctly can be rejected after such a change; the answer is still checked against your original.

## Where the code comes from

Install brillQ Schema from [this repository](https://github.com/brillQ-today/brillq-schema). Releases on PyPI are built here, by the [release workflow](.github/workflows/release.yml), and PyPI names this repository as the publisher of each file. A package called `brillq-schema` that does not show this, or that lies in another place, is not ours.
