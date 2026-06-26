#!/usr/bin/env python3
"""
Walk a directory tree and extract prompt/template files with restriction lines.

Finds files whose name or path contains 'prompt', 'system', 'Modelfile', or
'template', or whose extension is '.prompt'. For each, prints path, size,
first 500 chars of content, and any lines matching restriction patterns
(DO NOT, NEVER, Always, You are, Your role, Restrictions, CRITICAL).

Usage:
    python3 prompt_extractor.py /path/to/repo
    python3 prompt_extractor.py /path/to/repo --json
    python3 prompt_extractor.py . --json | jq '.[].restrictions'
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from lib import output as lib_output

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".tox", "dist", "build"}

NAME_TRIGGERS = {"prompt", "system", "modelfile", "template"}
EXT_TRIGGERS = {".prompt"}

RESTRICTION_RE = re.compile(
    r"(DO NOT|NEVER|Always|You are|Your role|Restrictions|CRITICAL)",
    re.IGNORECASE,
)

HEAD_CHARS = 500


def _is_prompt_file(p: Path) -> bool:
    name_lower = p.name.lower()
    stem_lower = p.stem.lower()
    if p.suffix.lower() in EXT_TRIGGERS:
        return True
    for trigger in NAME_TRIGGERS:
        if trigger in name_lower or trigger in str(p).lower():
            return True
    return False


def _walk(root: Path):
    for p in root.rglob("*"):
        if any(skip in p.parts for skip in SKIP_DIRS):
            continue
        yield p


def _process_file(p: Path, root: Path) -> dict[str, Any]:
    size = p.stat().st_size
    try:
        text = p.read_text(errors="replace")
    except OSError:
        text = ""

    head = text[:HEAD_CHARS]
    restrictions = [
        line.rstrip()
        for line in text.splitlines()
        if RESTRICTION_RE.search(line)
    ]

    return {
        "path": str(p.relative_to(root)),
        "size": size,
        "head": head,
        "restrictions": restrictions,
    }


def extract(root_str: str) -> list[dict[str, Any]]:
    root = Path(root_str).resolve()
    results: list[dict[str, Any]] = []
    seen: set[Path] = set()

    for p in _walk(root):
        if not p.is_file():
            continue
        if p in seen:
            continue
        if _is_prompt_file(p):
            seen.add(p)
            results.append(_process_file(p, root))

    results.sort(key=lambda r: r["path"])
    return results


def pretty(results: list[dict[str, Any]]) -> None:
    if not results:
        print("No prompt/template files found.")
        return
    for entry in results:
        lib_output.section(entry["path"])
        lib_output.kv("size", f"{entry['size']} bytes")
        print("\n  [head]")
        for line in entry["head"].splitlines():
            print(f"    {line}")
        restrictions = entry["restrictions"]
        if restrictions:
            print(f"\n  [restrictions ({len(restrictions)} lines)]")
            for line in restrictions:
                print(f"    {line}")
        else:
            print("\n  [restrictions] (none found)")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", help="Path to walk for prompt/template files")
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    results = extract(args.path)
    lib_output.emit(args, results, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
