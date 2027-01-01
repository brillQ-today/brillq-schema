"""Parts 2 to 4: the real schemas of MaskBench, with instances that others marked valid or invalid."""

from __future__ import annotations

import hashlib
import json
import re
import warnings
from collections import Counter
from collections.abc import Iterable, Iterator
from math import sqrt
from pathlib import Path
from typing import Any

import jsonschema
from encode import CHECKER, Encoder, as_json_schema, nulls_added, same
from referees import (
    anthropic_transformed,
    by_pydantic_ai,
    google_schema,
    leads_nowhere,
    openai_accepts,
    openai_strict,
    verdicts,
)

from brillq_schema import adapt, trial, validate

warnings.simplefilter("ignore", FutureWarning)  # Python has one for patterns such as [[a], which jsonschema compiles as they are
PROVIDERS = ("openai", "anthropic", "gemini")
SDK = {"openai": openai_strict, "anthropic": anthropic_transformed, "gemini": google_schema}


def half(name: str) -> str:
    """The development half may be looked at to improve the library; the figures come from the other one."""
    return "held-out" if int(hashlib.sha256(name.encode()).hexdigest(), 16) % 2 else "development"


def collection(name: str) -> str:
    return name.split("---")[0] if "---" in name else name.split("_")[0]


# ------------------------------------------------------------------ one schema


def study(path: Path) -> dict[str, Any]:
    """Everything measured on one schema and its instances, as plain values."""
    case = json.loads(path.read_text(encoding="utf-8"))
    schema, tests = case["schema"], case["tests"]
    reference = jsonschema.validators.validator_for(schema, default=jsonschema.Draft202012Validator)(
        schema, format_checker=CHECKER)
    row: dict[str, Any] = {"name": path.name, "instances": [], "providers": {}}
    for test in tests:
        row["instances"].append({"mark": test["valid"], "brillq": _ours(test["data"], schema),
                                 "jsonschema": _theirs(reference, test["data"])})
    # The round trip uses the instances whose mark the reference confirms.
    agreed = [test for test, seen in zip(tests, row["instances"]) if seen["jsonschema"] == ("valid" if seen["mark"] else "invalid")]
    for provider in PROVIDERS:
        row["providers"][provider] = _provider(provider, schema, agreed, reference)
    return row


def _ours(data: Any, schema: Any) -> str:
    try:
        return "invalid" if validate(data, schema) else "valid"
    except ValueError:
        return "no verdict"
    except Exception as error:
        return f"crash: {type(error).__name__}"


def _theirs(reference: Any, data: Any) -> str:
    try:
        return "valid" if reference.is_valid(data) else "invalid"
    except Exception:
        return "no verdict"


def _provider(provider: str, schema: Any, tests: list[dict[str, Any]], reference: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"raw": verdicts(provider, schema), "sdk": _sdk(provider, schema, tests, reference),
                           "converted": _sdk(provider, schema, tests, reference, converted=True)}
    try:
        adapted = adapt(schema, provider)
    except ValueError as error:
        return {**out, "adapt": "refused", "detail": [str(error)]}
    except Exception as error:
        return {**out, "adapt": "crash", "detail": [f"{type(error).__name__}: {error}"]}
    if adapted.problems:
        return {**out, "adapt": "problems", "detail": adapted.problems}
    losses = trial(adapted).losses  # found without the instances
    out.update({"adapt": "ok", "warned": adapted.warnings, "referees": verdicts(provider, adapted.schema), "losses": len(losses), "trips": []})
    encoder = Encoder(as_json_schema(adapted.schema) if provider == "gemini" else adapted.schema)
    listed = set(_names(schema, "properties"))
    for test in tests:
        written = encoder.write({"value": test["data"]} if adapted.wrapped else test["data"])
        fits = encoder.fits(written)
        slip = any(name != name.strip() and name.strip() in listed for name in _names(test["data"]))
        trip = {"mark": test["valid"], "fits": fits, "why": [] if fits else encoder.reasons(written), "slip": slip,
                "foreseen": any(loss.changed == fits for loss in losses)}
        try:
            data, errors = adapted.parse(json.dumps(written))
        except Exception as error:
            out["trips"].append({**trip, "crash": f"{type(error).__name__}: {error}"})
            continue
        trip["reported"] = bool(errors)
        trip["back"] = "same" if same(data, test["data"]) else "nulls" if nulls_added(test["data"], data) else "different"
        # Without a report the answer goes on to the program, so it has to be right by the original schema.
        trip["missed"] = not errors and _theirs(reference, data) != "valid"
        out["trips"].append(trip)
    if provider == "openai":
        out["sign"] = _with_a_sign(schema, tests)
    return out


def _with_a_sign(schema: Any, tests: list[dict[str, Any]]) -> dict[str, Any]:
    """The other form for OpenAI, with a word of its own for what is left out: who takes it, and how valid instances come back."""
    adapted = adapt(schema, "openai", absent="object")
    encoder, back = Encoder(adapted.schema), []
    for data in (test["data"] for test in tests if test["valid"]):
        written = encoder.write({"value": data} if adapted.wrapped else data)
        if encoder.fits(written):
            value, errors = adapted.parse(json.dumps(written))
            back.append("wrongly reported" if errors else "same" if same(value, data) else "different")
        else:
            back.append("cannot be written")
    return {"taken": adapted.ok and not any(verdicts("openai", adapted.schema).values()), "back": back}


def _sdk(provider: str, schema: Any, tests: list[dict[str, Any]], reference: Any, converted: bool = False) -> dict[str, Any]:
    """The baseline: the schema as the SDK of the provider, or pydantic-ai, prepares it, without any check of the answer."""
    try:
        prepared = by_pydantic_ai(provider, schema) if converted else SDK[provider](schema)
        if leads_nowhere(prepared):
            raise ValueError("a reference leads nowhere")
        plain = as_json_schema(_lower_types(prepared)) if provider == "gemini" else prepared
        encoder = Encoder(plain)
        text = " ".join(_descriptions(prepared))
        out: dict[str, Any] = {"prepared": True, "accepted": provider != "openai" or openai_accepts(prepared), "trips": []}
        for test in tests:
            written = encoder.write(test["data"])
            trip = {"mark": test["valid"], "fits": encoder.fits(written)}
            if trip["fits"] and not test["valid"]:
                broken = [(str(e.validator), e.validator_value) for e in reference.iter_errors(test["data"])]
                trip["lost"] = sorted({keyword for keyword, value in broken if not _mentioned(value, text)})
            out["trips"].append(trip)
        return out
    except Exception as error:
        return {"prepared": False, "accepted": False, "detail": f"{type(error).__name__}: {str(error)[:200]}", "trips": []}


def _names(node: Any, under: str = "") -> Iterator[str]:
    """The names of all properties in a value, or only of those under the keyword ``under`` of a schema."""
    if isinstance(node, list):
        for item in node:
            yield from _names(item, under)
    elif isinstance(node, dict):
        found = node.get(under) if under else node
        yield from found if isinstance(found, dict) else ()
        for value in node.values():
            yield from _names(value, under)


def _lower_types(node: Any) -> Any:
    """The dump of Google's Schema with the type names of JSON Schema."""
    if isinstance(node, list):
        return [_lower_types(item) for item in node]
    if not isinstance(node, dict):
        return node
    return {key: value.lower() if key == "type" and isinstance(value, str) else _lower_types(value)
            for key, value in node.items()}


def _descriptions(node: Any) -> list[str]:
    if isinstance(node, list):
        return [text for item in node for text in _descriptions(item)]
    if not isinstance(node, dict):
        return []
    own = [node["description"]] if isinstance(node.get("description"), str) else []
    return own + [text for value in node.values() for text in _descriptions(value)]


def _mentioned(value: Any, text: str) -> bool:
    """Whether the value of a constraint can be read in some description, in either usual spelling."""
    return str(value) in text or json.dumps(value) in text


# ------------------------------------------------------------------ all of them


def share(count: int, of: int) -> dict[str, Any]:
    """A share in per cent with its 95% interval by Wilson."""
    if not of:
        return {"count": 0, "of": 0}
    p, z = count / of, 1.959964
    middle, spread = p + z * z / (2 * of), z * sqrt(p * (1 - p) / of + z * z / (4 * of * of))
    low, high = (min(max((middle + sign * spread) / (1 + z * z / of), 0.0), 1.0) for sign in (-1, 1))
    return {"count": count, "of": of, "percent": round(100 * p, 2), "low": round(100 * low, 2), "high": round(100 * high, 2)}


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    seen = [instance for row in rows for instance in row["instances"]]
    marks = [("valid" if instance["mark"] else "invalid", instance) for instance in seen]
    verdicts_of = {
        tool: {mark: share(sum(i[key] == mark for m, i in marks if m == mark), sum(m == mark for m, _ in marks))
               for mark in ("valid", "invalid")} | {"other outcomes": _count(i[key] for m, i in marks if i[key] not in ("valid", "invalid"))}
        for tool, key in (("brillq-schema", "brillq"), ("jsonschema", "jsonschema"))}
    return {
        "schemas": len(rows),
        "schemas with instances": sum(bool(row["instances"]) for row in rows),
        "verdicts": {**verdicts_of, "same as jsonschema": share(sum(i["brillq"] == i["jsonschema"] for i in seen), len(seen))},
        "providers": {provider: _summary(rows, provider) for provider in PROVIDERS},
    }


def _summary(rows: list[dict[str, Any]], provider: str) -> dict[str, Any]:
    parts = [row["providers"][provider] for row in rows]
    tested = [row["providers"][provider] for row in rows if row["instances"]]
    fine = [part for part in parts if part["adapt"] == "ok"]
    trips = [trip for part in fine for trip in part["trips"]]
    valid, invalid = [t for t in trips if t["mark"]], [t for t in trips if not t["mark"]]
    written = [t for t in valid if t["fits"]]
    lost = [t for t in valid if not _whole(t)]
    safe = [t for part in fine if not part["losses"] for t in part["trips"] if t["mark"]]
    sdk = [part["sdk"] for part in parts]
    sdk_trips = [trip for one in sdk for trip in one["trips"]]
    sdk_valid, sdk_invalid = [t for t in sdk_trips if t["mark"]], [t for t in sdk_trips if not t["mark"]]
    passed = [t for t in sdk_invalid if t["fits"]]
    names = [collection(row["name"]) for row in rows]
    return {
        "every instance right": {  # of the schemas that have instances
            "sent as it is": share(sum(_fits_as_it_is(part, provider) for part in tested), len(tested)),
            "prepared by the SDK": share(sum(_sdk_right(part["sdk"]) for part in tested), len(tested)),
            "prepared by the SDK, answer checked by jsonschema": share(sum(_sdk_checked(part["sdk"]) for part in tested), len(tested)),
            "converted by pydantic-ai, answer checked by jsonschema": share(sum(_sdk_checked(part["converted"]) for part in tested), len(tested)),
            "adapted by brillq-schema": share(sum(map(_right, tested)), len(tested))},
        "adapt": {**_count(part["adapt"] for part in parts), "without a problem": share(len(fine), len(parts)),
                  "of these, within the limits of every model": share(sum(not part["warned"] for part in fine), len(fine))},
        "problems": _count(kind for part in parts if part["adapt"] != "ok" for kind in {_kind(text) for text in part["detail"]}),
        "without a problem by collection": {
            name: share(sum(part["adapt"] == "ok" for other, part in zip(names, parts) if other == name), names.count(name))
            for name in sorted(set(names))},
        "schemas for which the trial found no loss": share(sum(not part["losses"] for part in fine), len(fine)),
        "referees": {name: {"schema as it is": share(sum(not part["raw"][name] for part in parts), len(parts)),
                            "adapted schema": share(sum(not part["referees"][name] for part in fine), len(fine))}
                     for name in parts[0]["raw"]},
        "valid instances": {
            "that can be written": share(len(written), len(valid)),
            "reasons against": _count(why for t in valid for why in t["why"]),
            "of these with a stray space in a listed name": sum(t["slip"] for t in valid if not t["fits"]),
            "come back": _count(t.get("back", "crash") for t in written),
            "lost, and the trial of the schema found such a loss": share(sum(t["foreseen"] for t in lost), len(lost)),
            "as they were, where the trial found no loss": share(sum(_whole(t) for t in safe), len(safe)),
            "wrongly reported": share(sum(t.get("reported", True) for t in written), len(written))},
        **({"with absent=object": {"taken by the referees": share(sum(part["sign"]["taken"] for part in fine), len(fine)),
                                   "valid instances": _count(back for part in fine for back in part["sign"]["back"])}} if provider == "openai" else {}),
        "invalid instances": {
            "that the provider's schema lets through": share(sum(t["fits"] for t in invalid), len(invalid)),
            "reported": share(sum(t.get("reported", True) for t in invalid), len(invalid)),
            "mistake has no form in the provider's schema": sum(not t.get("reported", True) and not t["missed"] for t in invalid),
            "missed": share(sum(t.get("missed", True) for t in invalid), len(invalid))},
        "SDK alone": {
            "prepared": share(sum(one["prepared"] for one in sdk), len(sdk)),
            "prepared and accepted by the referee": share(sum(one["accepted"] for one in sdk), len(sdk)),
            "valid instances that can be written": share(sum(t["fits"] for t in sdk_valid), len(sdk_valid)),
            "invalid instances let through": share(len(passed), len(sdk_invalid)),
            "let through, constraint not even described": _count(keyword for t in passed for keyword in t["lost"])},
    }


def _whole(trip: dict[str, Any]) -> bool:
    """Whether a valid instance can be written and comes back as it was."""
    return bool(trip["fits"]) and trip.get("back") == "same"


def _fits_as_it_is(part: dict[str, Any], provider: str) -> bool:
    raw = part["raw"]
    return not raw["gemini"] if provider == "gemini" else not any(raw.values())


def _sdk_right(one: dict[str, Any]) -> bool:
    return one["accepted"] and all(trip["fits"] == trip["mark"] for trip in one["trips"])


def _sdk_checked(one: dict[str, Any]) -> bool:
    """With a check of the answer against the original schema only the valid instances that cannot be written are lost."""
    return one["accepted"] and all(trip["fits"] for trip in one["trips"] if trip["mark"])


def _right(part: dict[str, Any]) -> bool:
    """Every referee takes the schema, every valid instance comes back, and no invalid one passes without a report."""
    return part["adapt"] == "ok" and not any(part["referees"].values()) and all(
        trip.get("back") in ("same", "nulls") and not trip["reported"] and trip["fits"] if trip["mark"]
        else not trip.get("missed", True) for trip in part["trips"])


def _kind(text: str) -> str:
    """The kind of a problem: its text without the place, the names and the numbers."""
    text = re.sub(r"^(#|/\S*|/.*?): ", "", text)
    text = re.sub(r"the required property .* is not listed", "a required property is not listed", text, flags=re.DOTALL)
    text = re.sub(r"reference \S+", "reference", text)
    return re.sub(r"\d+", "N", text)


def _count(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items(), key=lambda one: (-one[1], one[0])))
