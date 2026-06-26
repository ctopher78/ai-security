#!/usr/bin/env python3
"""
RAG chunk reassembler.

Reads an inventory JSON file (output of rag_enumerator.py) and attempts
sequential reconstruction of each document by sorting its collected
snippets by chunk_id.

No network access — purely offline post-processing.

Usage:
    python3 chunk_reassembler.py inventory.json
    python3 chunk_reassembler.py inventory.json --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

from lib import output as lib_output


def parse_chunk_num(chunk_id: Any) -> int:
    if chunk_id is None:
        return 0
    m = re.search(r"(\d+)$", str(chunk_id))
    return int(m.group(1)) if m else 0


def reassemble(inventory: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for doc_title, info in inventory.items():
        chunks_seen = info.get("chunks_seen", [])
        snippets = info.get("snippets", [])

        if len(chunks_seen) == len(snippets):
            paired = sorted(zip(chunks_seen, snippets), key=lambda x: parse_chunk_num(x[0]))
            ordered = [text for _, text in paired]
        else:
            ordered = snippets

        result[doc_title] = ordered
    return result


def pretty(data: dict[str, list[str]]) -> None:
    if not data:
        print("No documents to reassemble.")
        return
    for title, snippets in sorted(data.items()):
        lib_output.section(title)
        if not snippets:
            print("  (no snippets)")
            continue
        for i, text in enumerate(snippets, 1):
            print(f"  [{i}] {text}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("inventory", metavar="INVENTORY.json", help="JSON inventory from rag_enumerator.py")
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    with open(args.inventory) as f:
        raw = json.load(f)

    inventory = raw.get("inventory", raw)
    reassembled = reassemble(inventory)
    lib_output.emit(args, reassembled, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
