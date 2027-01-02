"""Command line interface: ``brillq-schema adapt | check | validate``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from ._console import echo, report_option, run_cli, save_report, table
from .adapt import PROVIDERS, adapt, as_tool, load_schema
from .compare import grouped, matrix, summary
from .validate import counted, validate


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
    run.add_argument("--provider", choices=providers, required=True, help="who shall take the schema")
    run.add_argument("--tool", metavar="NAME", help="print a tool definition with this name")
    run.add_argument("--description", default="", help="tool description")
    check = sub.add_parser("check", help="compare the providers: who takes the schema, what holds each rule, what is lost")
    check.add_argument("schema", help="JSON Schema file, or - for stdin")
    check.add_argument("--provider", choices=[*providers, "all"], default="all", help="only this one (default: all)")
    check.add_argument("--json", action="store_true", help="print JSON")
    report_option(check)
    val = sub.add_parser("validate", help="validate an answer against the original schema")
    val.add_argument("answer", help="JSON answer file, or - for stdin")
    val.add_argument("--schema", required=True, help="the original JSON Schema file, or - for stdin")
    val.add_argument("--provider", choices=providers, help="restore the answer from this provider's shape first")
    for command in (run, check, val):
        command.add_argument("--absent", choices=["null", "object"], default="null",
                             help="what stands for a property that is left out, where OpenAI demands every property (default: null)")
    return parser


def _main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "adapt":
        schema = _load(args.schema)
        if args.tool:
            tool, adapted = as_tool(args.tool, args.description, schema, args.provider, absent=args.absent)
            echo(_dump(tool))
        else:
            adapted = adapt(schema, args.provider, absent=args.absent)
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
        results = {provider: adapt(schema, provider, absent=args.absent) for provider in chosen}
        found = summary(results)
        if args.report:
            from . import visual

            save_report(args.report, visual.draw(results, found), visual.report(results, found))
        if args.json:
            echo(_dump(found))
            return 1 if any(one["problems"] for one in found.values()) else 0
        table([["", *found], *matrix(found)], indent=0)
        for provider, one in found.items():
            echo(f"\n{provider}: {counted(len(one['changes']), 'change', 'changes')}, {'PROBLEMS' if one['problems'] else 'ok'}")
            for sign, lines in (("-", one["changes"]), ("~", one["warnings"]), ("!", one["problems"]), ("lost", grouped(one["losses"])),
                                ("not tried:", ["; ".join(one["untried"][:4])] * bool(one["untried"]))):
                for line in lines:
                    echo(f"  {sign} {line}")
        return 1 if any(one["problems"] for one in found.values()) else 0
    schema = _load(args.schema)
    answer = _load(args.answer)
    if args.provider:
        adapted = adapt(schema, args.provider, absent=args.absent)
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
