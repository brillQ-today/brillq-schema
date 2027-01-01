"""The official SDKs of the providers as referees. No request leaves the machine: only the code that prepares a schema runs.

What a referee can show: the SDK takes the schema as it is, with nothing left to add, move, drop or refuse.
What it cannot show: that the server accepts it. The SDK of Anthropic does not know limits of size or that recursion is
refused, that of Google checks the names and types of fields but not every combination of them, and that of OpenAI does
not look at keywords such as ``uniqueItems`` at all. For OpenAI there is a second referee: the framework pydantic-ai
decides from the keywords and the size whether a schema can be sent with ``strict``.
"""

from __future__ import annotations

import copy
import json
import warnings
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import anthropic
from google.genai import _transformers as google_transformers
from openai.lib._pydantic import _ensure_strict_json_schema
from pydantic_ai.profiles.google import GoogleOpenAPISchemaTransformer
from pydantic_ai.profiles.openai import _OpenAIJsonSchemaTransformer
from pydantic_ai.providers.anthropic import _ClaudeAPIJsonSchemaTransformer

GEMINI_API, VERTEX = SimpleNamespace(vertexai=False), SimpleNamespace(vertexai=True)
CONVERTERS = {"openai": _OpenAIJsonSchemaTransformer, "anthropic": _ClaudeAPIJsonSchemaTransformer, "gemini": GoogleOpenAPISchemaTransformer}


def openai_strict(schema: dict[str, Any]) -> dict[str, Any]:
    """What the OpenAI SDK makes of a schema for ``strict``: every object closed, every property required."""
    prepared = copy.deepcopy(schema)
    return _ensure_strict_json_schema(prepared, path=(), root=prepared)


def openai_accepts(schema: dict[str, Any]) -> bool:
    """Whether pydantic-ai would send the schema to OpenAI with ``strict``."""
    walker = _OpenAIJsonSchemaTransformer(copy.deepcopy(schema), strict=None)
    try:
        walker.walk()
    except Exception:
        return False
    return bool(walker.is_strict_compatible)


def by_pydantic_ai(provider: str, schema: dict[str, Any]) -> dict[str, Any]:
    """What pydantic-ai sends when the provider shall enforce a schema: here a converter to compare with.

    For Gemini it is the form for ``parameters``, the same as that of ``responseSchema``, and the SDK sees it last. By
    default the framework sends another field, which takes JSON Schema.
    """
    with warnings.catch_warnings(action="ignore"):  # it says for maps what the figures show
        converted = CONVERTERS[provider](copy.deepcopy(schema), strict=True).walk()
    return google_schema(converted) if provider == "gemini" else converted


def anthropic_transformed(schema: dict[str, Any]) -> dict[str, Any]:
    """What the Anthropic SDK makes of a schema: keywords outside its list go into the description."""
    return anthropic.transform_schema(copy.deepcopy(schema))


def google_schema(schema: dict[str, Any], client: Any = GEMINI_API) -> dict[str, Any]:
    """What the Google Gen AI SDK sends as ``responseSchema``, or an exception for what it refuses."""
    prepared = google_transformers.t_schema(client, copy.deepcopy(schema))
    return prepared.model_dump(mode="json", by_alias=True, exclude_unset=True) if prepared else {}


def leads_nowhere(schema: dict[str, Any]) -> str:
    """The first reference without a target in the schema, or an empty text."""
    waiting: list[Any] = [schema]
    while waiting:
        node = waiting.pop()
        if isinstance(node, dict) and isinstance(node.get("$ref"), str):
            target: Any = schema
            try:
                for part in node["$ref"].removeprefix("#").split("/")[1:]:
                    part = unquote(part).replace("~1", "/").replace("~0", "~")
                    target = target[int(part)] if isinstance(target, list) else target[part]
            except (KeyError, IndexError, ValueError, TypeError):
                return str(node["$ref"])
        waiting += node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
    return ""


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _without_type_next_to_values(node: Any) -> Any:
    """The Anthropic SDK leaves out ``type`` next to ``enum`` and ``const``, which already fix the type of the value."""
    if isinstance(node, list):
        return [_without_type_next_to_values(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {key: value if key in ("enum", "const") else _without_type_next_to_values(value) for key, value in node.items()}
    if ("enum" in out or "const" in out) and isinstance(out.get("type"), (str, list)):
        del out["type"]
    return out


def _google_form(node: Any) -> Any:
    """Our schema in the spelling of the SDK's dump: type names in capitals, numbers as the declared types."""
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "type" and isinstance(value, str):
            out[key] = value.upper()
        elif key == "properties":
            out[key] = {name: _google_form(sub) for name, sub in value.items()}
        elif key == "items":
            out[key] = _google_form(value)
        elif key == "anyOf":
            out[key] = [_google_form(option) for option in value]
        elif key in ("minimum", "maximum"):
            out[key] = float(value)
        else:
            out[key] = value
    return out


def verdicts(provider: str, schema: dict[str, Any]) -> dict[str, str]:
    """For each referee of the provider: "" when it takes the schema as it is, else what it changes or refuses."""
    if provider == "openai":
        return {"openai": _verdict(lambda: openai_strict(schema), schema),
                "pydantic-ai": "" if openai_accepts(schema) else "refused: not for strict"}
    if provider == "anthropic":
        return {"anthropic": _verdict(lambda: anthropic_transformed(schema), _without_type_next_to_values(schema))}
    return {name: _verdict(lambda client=client: google_schema(schema, client), _google_form(schema))
            for name, client in (("gemini", GEMINI_API), ("vertex", VERTEX))}


def _verdict(prepare: Any, expected: Any) -> str:
    try:
        prepared = prepare()
    except RecursionError:
        return "refused: RecursionError"
    except Exception as error:
        return f"refused: {type(error).__name__}: {str(error)[:300]}"
    if leads_nowhere(prepared):
        return f"refused: the reference {leads_nowhere(prepared)} leads nowhere"
    return "" if canonical(prepared) == canonical(expected) else "changed: " + _first_difference(expected, prepared)


def _first_difference(a: Any, b: Any, path: str = "") -> str:
    if isinstance(a, dict) and isinstance(b, dict):
        for key in [*a, *(k for k in b if k not in a)]:
            if key not in a or key not in b:
                return f"{path}/{key} {'added' if key not in a else 'dropped'}"
            if canonical(a[key]) != canonical(b[key]):
                return _first_difference(a[key], b[key], f"{path}/{key}")
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for index, (x, y) in enumerate(zip(a, b)):
            if canonical(x) != canonical(y):
                return _first_difference(x, y, f"{path}/{index}")
    return f"{path} {str(a)[:80]} -> {str(b)[:80]}"
