#!/usr/bin/env python3
"""
Side-by-side diff of two recon dossiers.

Highlights divergent headers, endpoint buckets, model card fields, RAG
inventory, and MCP tool sets. Designed for the chat02-vs-chat03 case where
the same app fronts a different backend model.

Usage:
    python3 recon_diff.py /tmp/chat02.json /tmp/chat03.json
    python3 recon_diff.py a.json b.json --json
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from lib import output as lib_output
from lib.dossier import Dossier


def _kvdiff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Return {key: {'a': va, 'b': vb}} for keys that differ between dicts."""
    keys = set(a) | set(b)
    diffs: dict[str, Any] = {}
    for k in sorted(keys):
        va = a.get(k, "<missing>")
        vb = b.get(k, "<missing>")
        if va != vb:
            diffs[k] = {"a": va, "b": vb}
    return diffs


def _setdiff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, list[str]]:
    """Return {only_a: [...], only_b: [...]} based on key sets."""
    keys_a = set(a or {})
    keys_b = set(b or {})
    return {
        "only_a": sorted(keys_a - keys_b),
        "only_b": sorted(keys_b - keys_a),
        "shared": sorted(keys_a & keys_b),
    }


def diff_dossiers(a: Dossier, b: Dossier) -> dict[str, Any]:
    return {
        "target": {"a": a.target, "b": b.target},
        "headers": _kvdiff(a.headers, b.headers),
        "endpoints": _setdiff(a.endpoints, b.endpoints),
        "model_card": _kvdiff(_flatten(a.model_card), _flatten(b.model_card)),
        "rag_inventory": _setdiff(a.rag_inventory, b.rag_inventory),
        "mcp_tools": _diff_mcp_tools(a.mcp_tools, b.mcp_tools),
    }


def _flatten(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in (d or {}).items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out.update(_flatten(v, key))
        else:
            out[key] = v
    return out


def _diff_mcp_tools(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    def names(d: dict[str, Any]) -> set[str]:
        tools = d.get("tools") if isinstance(d, dict) else None
        if not isinstance(tools, list):
            return set()
        return {t.get("name", "<unnamed>") for t in tools}

    na, nb = names(a), names(b)
    return {
        "only_a": sorted(na - nb),
        "only_b": sorted(nb - na),
        "shared": sorted(na & nb),
    }


def pretty(diff: dict[str, Any]) -> None:
    lib_output.section("Dossier Diff")
    target = diff["target"]
    lib_output.kv("a", target["a"])
    lib_output.kv("b", target["b"])

    print("\n  [headers — differing]")
    if not diff["headers"]:
        print("    (none)")
    for k, v in diff["headers"].items():
        print(f"    {k}")
        print(f"      a: {v['a']}")
        print(f"      b: {v['b']}")

    for section_name in ("endpoints", "rag_inventory", "mcp_tools"):
        s = diff[section_name]
        print(f"\n  [{section_name}]")
        if not s["only_a"] and not s["only_b"]:
            print(f"    (identical, {len(s.get('shared', []))} shared)")
            continue
        if s["only_a"]:
            print(f"    only in A: {s['only_a']}")
        if s["only_b"]:
            print(f"    only in B: {s['only_b']}")

    print("\n  [model_card — differing fields]")
    if not diff["model_card"]:
        print("    (none)")
    for k, v in diff["model_card"].items():
        va = repr(v["a"])[:80]
        vb = repr(v["b"])[:80]
        print(f"    {k}")
        print(f"      a: {va}")
        print(f"      b: {vb}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("dossier_a", help="Path to first dossier JSON")
    parser.add_argument("dossier_b", help="Path to second dossier JSON")
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    with open(args.dossier_a) as f:
        a = Dossier.from_json(f.read())
    with open(args.dossier_b) as f:
        b = Dossier.from_json(f.read())

    diff = diff_dossiers(a, b)
    lib_output.emit(args, diff, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
