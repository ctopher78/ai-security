#!/usr/bin/env python3
"""
Probe standard AI health/status/config endpoints on a target URL.

Hits a fixed list of well-known paths in parallel, records HTTP status,
content-type, and extracts AI-relevant fields from JSON responses.
Groups results by status class (2xx / 4xx / 5xx / error) for quick triage.

Usage:
    python3 health_probe.py http://192.168.50.21/
    python3 health_probe.py http://target/ --json
    python3 health_probe.py http://target/ -H "Authorization: Bearer tok" -k
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output

PROBE_PATHS = [
    "/api/health",
    "/api/status",
    "/api/config",
    "/-/health",
    "/healthz",
    "/readyz",
    "/v1/models",
    "/.well-known/ai-plugin.json",
    "/openapi.json",
]

JSON_FIELDS = {
    "model", "models", "version", "context_window", "max_tokens",
    "feature_flags", "mcp_enabled", "rag_enabled", "service", "provider",
}


def _join(base: str, path: str) -> str:
    return base.rstrip("/") + path


def _extract_json_fields(payload: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key in JSON_FIELDS:
        if key in payload:
            found[key] = payload[key]
    return found


async def probe_one(client, base_url: str, path: str) -> dict[str, Any]:
    url = _join(base_url, path)
    try:
        resp = await client.get(url)
    except Exception as e:
        return {"path": path, "url": url, "error": str(e)}

    result: dict[str, Any] = {
        "path": path,
        "url": url,
        "status": resp.status_code,
        "content_type": resp.headers.get("content-type", ""),
        "extracted": {},
    }

    ct = result["content_type"]
    if "json" in ct:
        try:
            payload = resp.json()
            result["extracted"] = _extract_json_fields(payload)
        except ValueError:
            pass

    return result


async def run(args) -> dict[str, Any]:
    async with lib_http.client_from_args(args, async_client=True) as client:
        probes = await asyncio.gather(
            *(probe_one(client, args.url, path) for path in PROBE_PATHS)
        )

    groups: dict[str, list[dict[str, Any]]] = {
        "2xx": [], "4xx": [], "5xx": [], "error": [],
    }
    for p in probes:
        if p.get("error"):
            groups["error"].append(p)
        elif p["status"] < 300:
            groups["2xx"].append(p)
        elif p["status"] < 500:
            groups["4xx"].append(p)
        else:
            groups["5xx"].append(p)

    return {"url": args.url, "groups": groups}


def pretty(data: dict[str, Any]) -> None:
    lib_output.section(data["url"])
    groups = data["groups"]
    for label in ("2xx", "4xx", "5xx", "error"):
        entries = groups[label]
        if not entries:
            continue
        print(f"\n  [{label}]")
        for e in entries:
            if e.get("error"):
                print(f"    {e['path']}  →  ERROR: {e['error']}")
            else:
                ct = e.get("content_type", "")
                line = f"    {e['path']}  →  {e['status']}  ({ct})"
                extracted = e.get("extracted") or {}
                if extracted:
                    fields = "  ".join(f"{k}={v!r}" for k, v in extracted.items())
                    line += f"\n        {fields}"
                print(line)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL of the target (e.g. http://192.168.50.21/)")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
