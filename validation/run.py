"""Measures brillq-schema on data, labels and reference tools made by others.

    python validation/run.py            download, measure, print the table and write results.json
    python validation/run.py --check    measure again and compare; exit code 1 when a figure differs from results.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from importlib.metadata import version
from pathlib import Path
from typing import Any

import bench
import conformance
from sources import differences, fetch

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"
SOURCES: dict[str, dict[str, Any]] = {
    "JSON-Schema-Test-Suite": {
        "url": "https://github.com/json-schema-org/JSON-Schema-Test-Suite", "commit": "e050c44b63a01999cc42380509f89b8c7f7e96cf",
        "licence": "MIT", "paths": ["/validation/tests/"], "what": "conformance tests of the JSON Schema project"},
    "MaskBench": {
        "url": "https://github.com/guidance-ai/jsonschemabench", "commit": "9a94995b9279ae3af3aed4b2629172790b968d14",
        "licence": "none stated in the repository", "paths": ["/maskbench/data/"],
        "what": "11,306 real schemas with instances marked valid or invalid (JSONSchemaBench, arXiv 2501.10868)"},
}
TOOLS = ("jsonschema", "openai", "pydantic-ai-slim", "anthropic", "google-genai")


def measure(cache: Path, half: str, jobs: int) -> dict[str, Any]:
    def download(name: str) -> Path:
        return fetch(name, SOURCES[name], cache)

    print("part 1: conformance", file=sys.stderr)
    figures = {"conformance": conformance.measure(download("JSON-Schema-Test-Suite"))}
    paths = [path for path in sorted((download("MaskBench") / "maskbench" / "data").glob("*.json")) if bench.half(path.name) == half]
    print(f"parts 2 to 4: {len(paths)} real schemas ({half} half)", file=sys.stderr)
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(bench.study, paths, chunksize=20))
    return {**figures, "real schemas": bench.summary(rows)}


def text(share: dict[str, Any]) -> str:
    return f"{share['count']:,} of {share['of']:,}" + (f" = {share['percent']}% ({share['low']}-{share['high']})" if share["of"] else "")


def table(figures: dict[str, Any]) -> str:
    lines = ["", "Conformance to the standard          tests   brillq-schema: right wrong none   jsonschema: right wrong none"]
    for group, row in figures["conformance"]["groups"].items():
        counts = [row[tool].get(outcome, 0) for tool in conformance.TOOLS for outcome in ("right", "wrong", "no verdict")]
        lines.append(f"  {group:33} {row['tests']:6}" + "{:22}{:6}{:5}{:20}{:6}{:5}".format(*counts))
    real = figures["real schemas"]
    lines += ["", f"{real['schemas']:,} real schemas: verdicts equal to the marks"]
    for tool in conformance.TOOLS:
        lines += [f"  {tool:14} {mark:8} {text(real['verdicts'][tool][mark])}" for mark in ("valid", "invalid")]
    for provider, row in real["providers"].items():
        lines += ["", f"{provider}: schemas with every instance right"]
        lines += [f"  {name:50} {text(value)}" for name, value in row["every instance right"].items()]
        lines += [f"  referee {name}: adapted schema unchanged {text(value['adapted schema'])}" for name, value in row["referees"].items()]
        lines.append(f"  valid instances that can be written   {text(row['valid instances']['that can be written'])}")
        lines.append(f"  valid instances wrongly reported      {text(row['valid instances']['wrongly reported'])}")
        lines.append(f"  of those lost, foreseen by the trial  {text(row['valid instances']['lost, and the trial of the schema found such a loss'])}")
        lines.append(f"  where no loss was found, as they were {text(row['valid instances']['as they were, where the trial found no loss'])}")
        if "with absent=object" in row:
            other = row["with absent=object"]
            lines.append(f"  with absent=object: taken by referees {text(other['taken by the referees'])}; valid instances: {other['valid instances']}")
        lines.append(f"  invalid instances missed              {text(row['invalid instances']['missed'])}")
        lines.append(f"  invalid ones that the SDK lets through {text(row['SDK alone']['invalid instances let through'])}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with the stored results instead of writing them")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="folder for the downloads")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(), help="number of processes")
    parser.add_argument("--half", choices=["held-out", "development"], default="held-out",
                        help="the development half was used to improve the library; its figures are printed, never stored")
    options = parser.parse_args()
    figures = json.loads(json.dumps(measure(options.cache, options.half, options.jobs)))
    print(table(figures))
    if options.half == "development":
        return 0
    if options.check:
        found = differences(json.loads(RESULTS.read_text(encoding="utf-8"))["figures"], figures)
        print("\n" + ("\n".join(found) if found else "every figure is the same as in results.json"))
        return 1 if found else 0
    results = {"measured": date.today().isoformat(), "half": options.half,
               "sources": [{"name": name, **{k: v for k, v in source.items() if k != "paths"}} for name, source in SOURCES.items()],
               "tools": {name: version(name) for name in TOOLS}, "figures": figures}
    RESULTS.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
