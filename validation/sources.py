"""The data of others at a fixed commit, and the comparison of what was measured with what is stored."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def fetch(name: str, source: dict[str, Any], cache: Path) -> Path:
    """The files of one source at its pinned commit; git checks that they are the right ones."""
    folder = cache / f"{name}-{source['commit'][:12]}"

    def git(*arguments: str) -> str:
        return subprocess.run(["git", "-C", str(folder), *arguments], check=True, stdout=subprocess.PIPE, text=True).stdout.strip()

    if not (folder / ".git" / "complete").exists():
        folder.mkdir(parents=True, exist_ok=True)
        git("init", "--quiet")
        git("config", "core.longpaths", "true")
        git("config", "remote.origin.url", source["url"])
        git("sparse-checkout", "set", "--no-cone", *source["paths"])
        git("fetch", "--quiet", "--depth", "1", "--filter=blob:none", source["url"], source["commit"])
        git("checkout", "--quiet", "--force", "FETCH_HEAD")
        (folder / ".git" / "complete").touch()
    if git("rev-parse", "HEAD") != source["commit"] or git("status", "--porcelain"):
        raise SystemExit(f"{folder} is not {source['commit']} any more: delete it and run again")
    return folder


def leaves(node: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield from leaves(value, f"{path} > {key}" if path else str(key))
    else:
        yield path, node


def differences(stored: dict[str, Any], measured: dict[str, Any]) -> list[str]:
    before, after = dict(leaves(stored)), dict(leaves(measured))
    return [f"{path}: {before.get(path, 'nothing')} is stored, {after.get(path, 'nothing')} was measured"
            for path in {**before, **after} if before.get(path, "nothing") != after.get(path, "nothing")]
