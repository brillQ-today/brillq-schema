"""Command line interface: ``brillq-schema adapt | check | validate``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from ._console import echo, report_option, run_cli, save_report
from .adapt import PROVIDERS, adapt, as_tool, load_schema
from .validate import validate


def _load(path: str) -> object:
    """JSON from a file or stdin, as UTF-8 (with or without a byte order mark), UTF-16 or UTF-32."""
    data = getattr(sys.stdin, "buffer", sys.stdin).read() if path == "-" else Path(path).read_bytes()
    try:
        return json.loads(data)
    except json.JSONDecodeError as error:
        source = "the input" if path == "-" else path
        raise ValueError(f"{source} is not valid JSON ({error.msg} at line {error.lineno}, column {error.colno})") from None


def _dump(data: object) -> str:
    """JSON text that stays intact when the output, for example a Windows code page, cannot show every character."""
    return json.dumps(data, indent=2, ensure_ascii="utf" not in (getattr(sys.stdout, "encoding", None) or "").lower())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brillq-schema",
        description="Adapt a JSON Schema to model providers and validate answers against the original.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    report_option(sub.add_parser("demo", help="a short tour on built-in sample data, no setup needed"))
    providers = [p for p in PROVIDERS if p != "generic"]
    run = sub.add_parser("adapt", help="print the schema adapted for one provider")
    run.add_argument("schema", help="JSON Schema file, or - for stdin")
    run.add_argument("--provider", choices=providers, required=True)
    run.add_argument("--tool", metavar="NAME", help="print a tool definition with this name")
    run.add_argument("--description", default="", help="tool description")
    check = sub.add_parser("check", help="list what each provider changes and what it cannot express")
    check.add_argument("schema")
    check.add_argument("--provider", choices=[*providers, "all"], default="all")
    check.add_argument("--json", action="store_true")
    report_option(check)
    val = sub.add_parser("validate", help="validate an answer against the original schema")
    val.add_argument("answer", help="JSON answer file, or - for stdin")
    val.add_argument("--schema", required=True)
    val.add_argument("--provider", choices=providers, help="restore the answer from this provider's shape first")
    return parser


def _main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "adapt":
        schema = _load(args.schema)
        if args.tool:
            tool, adapted = as_tool(args.tool, args.description, schema, args.provider)
            echo(_dump(tool))
        else:
            adapted = adapt(schema, args.provider)
            echo(_dump(adapted.schema))
        for change in adapted.changes:
            echo(f"changed {change}", file=sys.stderr)
        for warning in adapted.warnings:
            echo(f"warning {warning}", file=sys.stderr)
        for problem in adapted.problems:
            echo(f"PROBLEM {problem}", file=sys.stderr)
        return 1 if adapted.problems else 0
    if args.command == "check":
        schema = _load(args.schema)
        chosen = [p for p in PROVIDERS if p != "generic"] if args.provider == "all" else [args.provider]
        report = {}
        results = {provider: adapt(schema, provider) for provider in chosen}
        if args.report:
            from . import visual

            save_report(args.report, visual.draw(results), visual.report(results))
        for provider, adapted in results.items():
            report[provider] = {"changes": [str(c) for c in adapted.changes], "warnings": adapted.warnings, "problems": adapted.problems}
        if args.json:
            echo(_dump(report))
        else:
            for provider, data in report.items():
                status = "ok" if not data["problems"] else "PROBLEMS"
                echo(f"{provider}: {len(data['changes'])} change(s), {status}")
                for line in data["changes"]:
                    echo(f"  - {line}")
                for line in data["warnings"]:
                    echo(f"  ~ {line}")
                for line in data["problems"]:
                    echo(f"  ! {line}")
        return 1 if any(d["problems"] for d in report.values()) else 0
    schema = _load(args.schema)
    answer = _load(args.answer)
    if args.provider:
        adapted = adapt(schema, args.provider)
        answer = adapted.restore(answer)
        errors = adapted.validate(answer, restored=True)
    else:
        errors = validate(answer, load_schema(schema))
    if not errors:
        echo("valid")
        echo(_dump(answer))
        return 0
    for error in errors:
        echo(f"invalid: {error}")
    return 1


def main(argv: list[str] | None = None) -> int:
    """Entry point: welcome screen without arguments, the demo, and messages instead of tracebacks."""
    from . import demo

    return run_cli(_main, "brillq-schema", argv, intro=demo.intro, demo=demo.run)
