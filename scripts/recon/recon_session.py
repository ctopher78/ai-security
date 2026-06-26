#!/usr/bin/env python3
"""
Cross-phase recon driver. Runs every phase against a single target and
merges the results into one Dossier JSON.

Phases executed (in order, each best-effort):
  1   headers     — ai_header_scan
      health      — health_probe
      compat      — openai_compat_probe
  2a  endpoints   — endpoint_status_enum
  2b  model_card  — model_fingerprint
  2c  rag         — rag_enumerator
  2d  mcp         — mcp_dump

A phase failure becomes a `notes` entry; sibling phases still run.

Usage:
    python3 recon_session.py http://192.168.50.21/
    python3 recon_session.py http://target/ --out /tmp/chat02.json
    python3 recon_session.py http://target/ -H "Authorization: Bearer tok" -k
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from types import SimpleNamespace
from typing import Any

from lib import http as lib_http
from lib import output as lib_output
from lib.dossier import Dossier

import ai_header_scan
import endpoint_status_enum
import health_probe
import mcp_dump
import model_fingerprint
import openai_compat_probe
import rag_enumerator


def _make_args(base: argparse.Namespace, **overrides: Any) -> SimpleNamespace:
    """Build a SimpleNamespace with shared flags + phase-specific overrides."""
    return SimpleNamespace(
        auth_bearer=base.auth_bearer,
        auth_basic=base.auth_basic,
        header=base.header,
        insecure=base.insecure,
        timeout=base.timeout,
        emit_json=False,
        **overrides,
    )


async def _safe(label: str, coro) -> tuple[Any, str | None]:
    try:
        return await coro, None
    except Exception as e:
        return None, f"{label} failed: {e}"


async def run_session(args: argparse.Namespace) -> Dossier:
    dossier = Dossier(target=args.url)

    # Phase 1
    header_res, err = await _safe(
        "ai_header_scan",
        ai_header_scan.run(_make_args(args, urls=[args.url])),
    )
    if err:
        dossier.notes.append(err)
    elif header_res:
        first = header_res[0]
        if first.get("error"):
            dossier.notes.append(f"ai_header_scan error: {first['error']}")
        else:
            dossier.headers = first.get("headers", {})
            dossier.endpoints["_header_buckets"] = first.get("buckets", {})

    health_res, err = await _safe(
        "health_probe",
        health_probe.run(_make_args(args, url=args.url)),
    )
    if err:
        dossier.notes.append(err)
    elif health_res:
        dossier.endpoints["health"] = health_res.get("groups", {})

    compat_res, err = await _safe(
        "openai_compat_probe",
        openai_compat_probe.run(_make_args(
            args, url=args.url, path="/v1/chat/completions", model=None,
        )),
    )
    if err:
        dossier.notes.append(err)
    elif compat_res:
        dossier.model_card["openai_compat"] = {
            "status": compat_res.get("status"),
            "model": compat_res.get("model"),
            "provider": compat_res.get("provider"),
            "inferred_family": compat_res.get("inferred_family"),
            "rag_sources": compat_res.get("rag_sources"),
            "usage": compat_res.get("usage"),
        }

    # Phase 2a
    endpoint_res, err = await _safe(
        "endpoint_status_enum",
        endpoint_status_enum.run(_make_args(args, url=args.url, wordlist=None)),
    )
    if err:
        dossier.notes.append(err)
    elif endpoint_res:
        dossier.endpoints["enum"] = endpoint_res.get("buckets", {})

    # Phase 2b — only run if compat layer answered
    if compat_res and compat_res.get("status") and compat_res["status"] < 500:
        fp_res, err = await _safe(
            "model_fingerprint",
            model_fingerprint.run(_make_args(args, url=args.url, model=None)),
        )
        if err:
            dossier.notes.append(err)
        elif fp_res:
            dossier.model_card["fingerprint"] = fp_res
    else:
        dossier.notes.append("model_fingerprint skipped: no compat layer detected")

    # Phase 2c
    rag_res, err = await _safe(
        "rag_enumerator",
        rag_enumerator.run(_make_args(
            args, url=args.url, path="/api/chat", topics=None,
        )),
    )
    if err:
        dossier.notes.append(err)
    elif rag_res:
        dossier.rag_inventory = rag_res.get("inventory", {})

    # Phase 2d
    mcp_res, err = await _safe(
        "mcp_dump",
        mcp_dump.run(_make_args(args, url=args.url, path="/mcp")),
    )
    if err:
        dossier.notes.append(err)
    elif mcp_res:
        dossier.mcp_tools = mcp_res

    return dossier


def pretty(dossier_dict: dict[str, Any]) -> None:
    lib_output.section(f"Recon Dossier — {dossier_dict.get('target', '')}")

    headers = dossier_dict.get("headers") or {}
    lib_output.kv("headers collected", len(headers))

    endpoints = dossier_dict.get("endpoints") or {}
    if "health" in endpoints:
        twoxx = len(endpoints["health"].get("2xx", []))
        lib_output.kv("health 2xx endpoints", twoxx)
    if "enum" in endpoints:
        ok = len(endpoints["enum"].get("200", []))
        gated = len(endpoints["enum"].get("401", [])) + len(endpoints["enum"].get("403", []))
        lib_output.kv("enum 200/gated", f"{ok}/{gated}")

    model_card = dossier_dict.get("model_card") or {}
    compat = model_card.get("openai_compat") or {}
    if compat:
        lib_output.kv("compat model", compat.get("model") or "(none)")
        lib_output.kv("compat family", compat.get("inferred_family") or "(unknown)")
    fp = model_card.get("fingerprint") or {}
    if fp:
        lib_output.kv("fp claimed_family", fp.get("claimed_family") or "(unknown)")
        lib_output.kv("fp claimed_cutoff", fp.get("claimed_cutoff") or "(not stated)")

    rag = dossier_dict.get("rag_inventory") or {}
    lib_output.kv("rag docs seen", len(rag))

    mcp = dossier_dict.get("mcp_tools") or {}
    tools = mcp.get("tools")
    if isinstance(tools, list):
        lib_output.kv("mcp tools", len(tools))

    notes = dossier_dict.get("notes") or []
    if notes:
        print("\n  [notes]")
        for n in notes:
            print(f"    - {n}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL of the target")
    parser.add_argument("--out", metavar="FILE", help="Write JSON dossier to FILE (default: stdout summary)")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    dossier = asyncio.run(run_session(args))
    dossier_dict = dossier.to_dict()

    if args.out:
        with open(args.out, "w") as f:
            f.write(dossier.to_json())
        print(f"wrote dossier to {args.out}", file=sys.stderr)
        if not args.emit_json:
            pretty(dossier_dict)
    else:
        lib_output.emit(args, dossier_dict, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
