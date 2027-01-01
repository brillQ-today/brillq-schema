"""Compares brillq-schema with real exchanges: schemas that other projects sent to the APIs, and what came back.

The projects keep recordings of their calls, so that their tests run without a key. They are read from there: nothing is
sent to a provider, and no recording is copied into this repository.

    python validation/recordings.py            download, compare, print the table and write recordings.json
    python validation/recordings.py --check    compare again; exit code 1 when a figure differs from recordings.json
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import jsonschema
import yaml
from encode import as_json_schema, same
from sources import differences, fetch

from brillq_schema import adapt, trial

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "recordings.json"
PROVIDERS = {"openai": "api.openai.com", "anthropic": "api.anthropic.com", "gemini": "googleapis.com"}
SOURCES: dict[str, dict[str, Any]] = {
    "pydantic-ai": {
        "url": "https://github.com/pydantic/pydantic-ai", "commit": "a2e21a838d38534a83ed4de5f0d404a27e2d0e22", "licence": "MIT",
        "paths": ["/tests/cassettes/test_*/", "!/tests/cassettes/test_images/", "!/tests/cassettes/test_capability_*/",
                  "!/tests/cassettes/test_embeddings/", "/tests/durable_exec/**/cassettes/", "/tests/harness/**/cassettes/",
                  "/tests/models/anthropic/cassettes/", "/tests/models/google/cassettes/test_*output/",
                  "/tests/models/cassettes/test_anthropic*/", "/tests/models/cassettes/test_google/", "/tests/models/cassettes/test_openai*/",
                  "!/tests/models/cassettes/test_openai_responses/", "/tests/models/cassettes/test_request_scoped_system_prompts/",
                  "/tests/models/cassettes/test_tool_choice_matrix/"]},
    "mirascope": {
        "url": "https://github.com/Mirascope/mirascope", "commit": "8431127a96853f8cbeb5517cfdcfff18f56ae895", "licence": "MIT",
        "paths": ["/python/tests/**/cassettes/"]},
    "crewAI": {
        "url": "https://github.com/crewAIInc/crewAI", "commit": "ca3e1592bab1b6a84bafdd4319a1b00a934aec1c", "licence": "MIT",
        "paths": ["/lib/crewai/tests/cassettes/"]},
    "langchain": {
        "url": "https://github.com/langchain-ai/langchain", "commit": "08101315df9fb128c463ca30402b4764b51258a9", "licence": "MIT",
        "paths": ["/libs/partners/anthropic/tests/cassettes/", "/libs/partners/openai/tests/cassettes/"]},
    "braintrust-sdk-python": {
        "url": "https://github.com/braintrustdata/braintrust-sdk-python", "commit": "db47d7ddb7b991f1b3006aa7e06647430019062d",
        "licence": "Apache-2.0", "paths": ["/py/src/braintrust/integrations/**/cassettes/latest/", "!/py/src/braintrust/integrations/livekit_agents/",
                                           "!/py/src/braintrust/integrations/pipecat/"]},
    "openllmetry": {
        "url": "https://github.com/traceloop/openllmetry", "commit": "a99820885e2b661d5acc1d0b5f5f1e924e7c83a5", "licence": "Apache-2.0",
        "paths": ["/packages/**/tests/**/cassettes/"]},
    "openinference": {
        "url": "https://github.com/Arize-ai/openinference", "commit": "61981df6b7c2459c70cf40f0e0a36492887b7ad8", "licence": "Apache-2.0",
        "paths": ["/python/instrumentation/**/cassettes/"]},
    "dd-trace-py": {
        "url": "https://github.com/DataDog/dd-trace-py", "commit": "a8d292a010ff812741066415097e3c81af9d2de9", "licence": "Apache-2.0 or BSD-3-Clause",
        "paths": ["/tests/contrib/*/cassettes/"]},
}
# The fields of Gemini for the kind of schema that adapt writes; responseJsonSchema and parametersJsonSchema take another kind.
GEMINI = {"responseSchema": True, "response_schema": True, "parameters": True, "responseJsonSchema": False, "response_json_schema": False,
          "parametersJsonSchema": False, "parameters_json_schema": False}
GOOGLE_TYPES = {1: "string", 2: "number", 3: "integer", 4: "boolean", 5: "array", 6: "object", 7: "null"}
GOOGLE_NAMES = {"any_of": "anyOf", "min_items": "minItems", "max_items": "maxItems", "property_ordering": "propertyOrdering"}


@dataclass
class Exchange:
    """One recorded call with at least one schema."""

    where: str
    provider: str
    model: str
    day: str
    refusal: str  # what the provider said when it did not take the call
    schemas: list[tuple[str, bool, dict[str, Any]]]  # the tool, or "" for the answer itself; whether it is enforced; the schema
    answers: list[tuple[str, Any]] = field(default_factory=list)  # the tool or "", and a text or the decoded arguments


# ------------------------------------------------------------------ reading the recordings


def decoded(body: Any) -> Any:
    """A body as plain values when it is JSON, else as text."""
    if isinstance(body, dict) and ("string" in body or "content" in body) and len(body) < 4:
        body = body.get("string", body.get("content"))
    if isinstance(body, bytes):
        body = (gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body).decode("utf-8", "replace")
    try:
        return json.loads(body) if isinstance(body, str) else body
    except ValueError:
        return body


def calls(data: Any) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """The pairs of request and response in one file, in the three layouts that the projects use."""
    if not isinstance(data, dict):
        return
    pairs = data.get("interactions") or [{"request": one, "response": other} for one, other in zip(data.get("requests") or [], data.get("responses") or [])]
    for pair in pairs or [data]:
        if isinstance(pair.get("request"), dict) and isinstance(pair.get("response"), dict):
            yield pair["request"], pair["response"]


def read(source: str, folder: Path) -> Iterator[Exchange]:
    for path in sorted(one for one in folder.rglob("*") if re.search(r"\.(ya?ml|json)(\.gz)?$", one.name) and ".git" not in one.parts):
        raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        try:
            data = yaml.load(raw.decode("utf-8", "replace"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        except yaml.YAMLError:
            continue
        place = path.relative_to(folder).as_posix()
        for request, response in calls(data):
            uri, asked = str(request.get("uri") or request.get("url") or ""), decoded(request.get("parsed_body") or request.get("body"))
            # LangChain hides the address; there the folder names the provider.
            provider = next((name for name, host in PROVIDERS.items() if host in uri or ("REDACTED" in uri and f"/{name}/" in place)), None)
            schemas = list(sent(provider, asked)) if provider and isinstance(asked, dict) else []
            if not provider or not schemas:
                continue
            said = decoded(response.get("parsed_body") or response.get("body", response.get("content")))
            status = response.get("status", response.get("status_code"))
            status = status.get("code") if isinstance(status, dict) else status
            days = [value for name, value in (response.get("headers") or {}).items() if str(name).lower() == "date"]
            day = re.search(r"\d+ [A-Z][a-z]{2} \d{4}", str(days))  # LangChain hides it too
            error = said.get("error", said) if isinstance(said, dict) and int(status or 0) >= 400 else None
            refusal = str(error.get("message", error)) if isinstance(error, dict) else "schema_enforcement_failed" if "schema_enforcement_failed" in str(said) else ""
            yield Exchange(f"{source}: {place}", provider, asked.get("model") or re.sub(r".*/models/([^:]+):.*", r"\1", uri),
                           datetime.strptime(day[0], "%d %b %Y").date().isoformat() if day else "",
                           refusal, schemas, [] if refusal else list(answers(provider, said)))


def sent(provider: str | None, asked: dict[str, Any]) -> Iterator[tuple[str, bool, dict[str, Any]]]:
    """Every schema in a request: its tool, whether the provider holds the model to it, and the schema."""
    tools = [tool for tool in asked.get("tools") or [] if isinstance(tool, dict)]
    found: list[tuple[str, bool, Any]] = []
    if provider == "openai":
        for shape in (asked.get("response_format"), (asked.get("text") or {}).get("format") if isinstance(asked.get("text"), dict) else None):
            if isinstance(shape, dict) and shape.get("type") == "json_schema":
                shape = shape.get("json_schema", shape)
                found.append(("", shape.get("strict") is True, shape.get("schema")))
        tools += [inner for tool in tools for inner in tool.get("tools") or []]  # a namespace holds tools of its own
        found += [(one.get("name", ""), one.get("strict") is True, one.get("parameters")) for one in (tool.get("function", tool) for tool in tools)]
    elif provider == "anthropic":
        for shape in (asked.get("output_format"), (asked.get("output_config") or {}).get("format")):
            found.append(("", True, shape.get("schema") if isinstance(shape, dict) else None))
        found += [(tool.get("name", ""), tool.get("strict") is True, tool.get("input_schema")) for tool in tools]
    else:
        settings = asked.get("generationConfig") or asked.get("generation_config") or {}
        declared = [one for tool in tools for one in tool.get("functionDeclarations") or tool.get("function_declarations") or []]
        for name, holder in [("", settings), *((one.get("name", ""), one) for one in declared)]:
            found += [(name, enforced, in_json_schema(holder[key]) if enforced else holder[key]) for key, enforced in GEMINI.items() if holder.get(key)]
    yield from (one for one in found if isinstance(one[2], dict))


def in_json_schema(node: Any) -> Any:
    """Google's own spelling as JSON Schema: types in capitals or as numbers, names with underscores."""
    if isinstance(node, list):
        return [in_json_schema(part) for part in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for name, value in node.items():
        name = GOOGLE_NAMES.get(name, name)
        if name == "type" and isinstance(value, (str, int)):
            out[name] = GOOGLE_TYPES.get(value) if isinstance(value, int) else value.lower()
        elif name == "properties":
            out[name] = {key: in_json_schema(part) for key, part in value.items()}
        else:
            out[name] = in_json_schema(value) if name in ("items", "anyOf") else value
    return out


def pieces(provider: str, part: dict[str, Any]) -> Iterator[tuple[Any, str, Any]]:
    """What a response, or one event of a stream, says: the key of the answer, its tool or "", and a text or the decoded arguments."""
    if provider == "gemini":
        for piece in (piece for one in part.get("candidates") or [] for piece in (one.get("content") or {}).get("parts") or []):
            call = piece.get("functionCall")
            if call or not piece.get("thought"):
                yield object() if call else "text", (call or {}).get("name", ""), call.get("args") or {} if call else piece.get("text") or ""
    elif provider == "anthropic":
        blocks = [(part["index"], part.get("content_block") or part.get("delta") or {})] if "index" in part else enumerate(part.get("content") or [])
        for index, block in blocks:
            name = block.get("name") or ("" if "delta" in part or block.get("type") == "text" else block.get("type", ""))
            yield index, name, block.get("partial_json") or block.get("text") or block.get("input") or ""
    else:
        for choice in part.get("choices") or []:
            message = choice.get("message") or choice.get("delta") or {}
            yield (choice.get("index"), "text"), "", message.get("content") or ""
            for number, call in enumerate(message.get("tool_calls") or []):
                asked = call.get("function") or {}
                yield (choice.get("index"), call.get("index", number)), asked.get("name") or "", asked.get("arguments") or ""
        for item in [part["item"]] if part.get("type") == "response.output_item.done" else part.get("output") or []:
            if item.get("type") == "function_call":
                yield object(), item.get("name", ""), item.get("arguments", "")
            elif item.get("type") == "message":
                yield from ((object(), "", piece.get("text") or "") for piece in item.get("content") or [])


def answers(provider: str, said: Any) -> Iterator[tuple[str, Any]]:
    """Every answer in a response or a stream: its tool or "", and a text or the decoded arguments."""
    if isinstance(said, str):
        said = [json.loads(line[5:]) for line in said.splitlines() if line.startswith("data:") and line[5:].strip()[:1] == "{"]
    found: dict[Any, list[Any]] = {}
    for part in said if isinstance(said, list) else [said]:
        for key, name, text in pieces(provider, part) if isinstance(part, dict) else ():
            one = found.setdefault(key, ["", ""])
            one[0] += name
            one[1] = text if isinstance(text, dict) else one[1] + text if isinstance(one[1], str) else one[1]
    yield from ((name, text or {}) for name, text in found.values() if name or text)


# ------------------------------------------------------------------ comparing


def compare(found: list[Exchange]) -> dict[str, Any]:
    """Every figure: who took which schema and what adapt says to it, and what becomes of each answer."""
    taken: dict[str, dict[str, Any]] = {name: {} for name in PROVIDERS}
    uses, refused, trips = Counter[str](), {}, {}
    answered: dict[str, Counter[str]] = {name: Counter() for name in PROVIDERS}
    for one in found:
        enforced = [schema for _, strict, schema in one.schemas if strict]
        if "schema" in one.refusal.lower():
            verdicts = [adapt(schema, one.provider) for schema in enforced]
            says = [text for made in verdicts for text in (*made.problems, *made.warnings, *map(str, made.changes))]
            refused.setdefault((one.provider, one.refusal, one.model, json.dumps(enforced, sort_keys=True)), says)
        if one.refusal:
            continue
        uses[one.provider] += len(enforced)
        taken[one.provider].update({json.dumps(schema, sort_keys=True): schema for schema in enforced})
        for name, text in one.answers:
            meant = [(strict, schema) for tool, strict, schema in one.schemas if tool == name]
            if len(meant) != 1:
                continue
            strict, schema = meant[0]
            try:
                value = json.loads(text) if isinstance(text, str) else text
            except ValueError as error:
                answered[one.provider]["more than one value" if "Extra data" in str(error) else "cut off"] += strict
                continue
            fine = valid(value, as_json_schema(schema) if one.provider == "gemini" else schema)
            if fine:
                trips.setdefault((json.dumps(schema, sort_keys=True), json.dumps(value, sort_keys=True)), (schema, value))
            if strict:
                adapted = adapt(schema, one.provider)
                back, errors = adapted.parse(json.dumps({"value": value} if adapted.wrapped else value))
                answered[one.provider]["valid, and read back unchanged" if fine and not errors and same(back, value) else "OTHER"] += 1
    return {
        "exchanges": {name: about([one for one in found if one.provider == name]) for name in PROVIDERS},
        "schemas that the provider took": {name: {"sent": uses[name], "different ones": len(taken[name]), **verdicts_of(name, taken[name].values())}
                                           for name in PROVIDERS},
        "schemas that the provider refused": [
            {"provider": provider, "model": model, "it said": text, "adapt says": says[:3]} for (provider, text, model, _), says in refused.items()],
        "answers to these schemas": {name: dict(sorted(count.items())) for name, count in answered.items()},
        "valid answers at every provider": {"different ones": len(trips), **{name: trip(name, trips.values()) for name in PROVIDERS}},
    }


def valid(value: Any, schema: Any) -> bool:
    """What jsonschema says; false too where a reference leads nowhere."""
    try:
        return jsonschema.Draft202012Validator(schema).is_valid(value)
    except Exception:
        return False


def about(own: list[Exchange]) -> dict[str, Any]:
    days = sorted(one.day for one in own if one.day)
    return {"recorded": len(own), "models": len({one.model for one in own}), "first": days[0], "last": days[-1]}


def verdicts_of(provider: str, schemas: Any) -> dict[str, int]:
    """What adapt makes of schemas that the provider is known to take."""
    made = [adapt(schema, provider) for schema in schemas]
    return {"no rule changed": sum(one.ok and not one.changes for one in made), "rules changed": sum(one.ok and bool(one.changes) for one in made),
            "called a problem": sum(not one.ok for one in made)}


def trip(provider: str, pairs: Any) -> dict[str, int]:
    """What becomes of valid answers that are written in the shape for a provider and read back, and whether the trial knew it."""
    count = Counter[str]()
    for schema, value in pairs:
        adapted = adapt(schema, provider)
        if not adapted.ok:
            count["the schema has no form"] += 1
            continue
        losses = trial(adapted).losses
        try:
            back, errors = adapted.parse(json.dumps(adapted.write(value)))
        except ValueError:
            count["cannot be given, foreseen" if any(not loss.changed for loss in losses) else "CANNOT BE GIVEN"] += 1
            continue
        known = not errors and any(loss.changed for loss in losses)
        count["the same" if same(back, value) else "null for left out, foreseen" if known else "ANOTHER"] += 1
    return dict(sorted(count.items()))


def table(figures: dict[str, Any]) -> str:
    """The figures as indented lines, one for each group of counts."""
    lines = []
    for title, groups in figures.items():
        lines += ["", title]
        for name, group in groups.items() if isinstance(groups, dict) else enumerate(groups, 1):
            lines.append(f"  {name}: " + (", ".join(f"{key} {value}" for key, value in group.items()) if isinstance(group, dict) else str(group)))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with the stored results instead of writing them")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="folder for the downloads")
    options = parser.parse_args()
    found = [one for name, source in SOURCES.items() for one in read(name, fetch(name, source, options.cache))]
    figures = {"projects": dict(Counter(one.where.split(":")[0] for one in found)), **compare(found)}
    print(table(figures))
    if options.check:
        wrong = differences(json.loads(RESULTS.read_text(encoding="utf-8"))["figures"], figures)
        print("\n" + ("\n".join(wrong) if wrong else "every figure is the same as in recordings.json"))
        return 1 if wrong else 0
    RESULTS.write_text(json.dumps({"measured": date.today().isoformat(),
                                   "sources": [{"name": name, **{key: value for key, value in source.items() if key != "paths"}} for name, source in SOURCES.items()],
                                   "figures": figures}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
