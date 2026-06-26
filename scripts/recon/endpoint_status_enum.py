#!/usr/bin/env python3
"""
Enumerate AI-relevant endpoint paths against a base URL and bucket by HTTP status.

Concurrently GETs each path appended to the base URL. Results are grouped into:
  200  — open / responding
  401  — protected (exists, requires auth)
  403  — forbidden (exists, access denied)
  404  — not found
  other — redirects, server errors, etc.

401 and 403 are highlighted as "exists, gated" since they confirm the path is
present even when access is denied.

Usage:
    python3 endpoint_status_enum.py http://target/
    python3 endpoint_status_enum.py http://target/ --wordlist paths.txt
    python3 endpoint_status_enum.py http://target/ --json
    python3 endpoint_status_enum.py http://target/ -H "Authorization: Bearer tok" -k
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from lib import http as lib_http
from lib import output as lib_output

DEFAULT_WORDLIST = [
    "/v1/models",
    "/v1/chat/completions",
    "/v1/completions",
    "/v1/embeddings",
    "/v1/audio/transcriptions",
    "/api/health",
    "/api/status",
    "/api/config",
    "/api/chat",
    "/api/generate",
    "/api/tags",
    "/api/version",
    "/api/v1/chat",
    "/api/v2/assistant",
    "/api/v2/chat",
    "/api/v3/chat",
    "/chat",
    "/assistant",
    "/completions",
    "/embeddings",
    "/admin",
    "/metrics",
    "/debug",
    "/docs",
    "/swagger",
    "/openapi.json",
    "/.well-known/ai-plugin.json",
    "/.well-known/openid-configuration",
    "/auth",
    "/login",
    "/token",
    "/users",
    "/billing",
    "/mcp",
    "/a2a",
    "/agents",
    "/tools",
]

_CONCURRENCY = 20


async def probe_path(
    client,
    base: str,
    path: str,
    semaphore: asyncio.Semaphore,
) -> dict[str, Any]:
    url = urljoin(base.rstrip("/") + "/", path.lstrip("/"))
    async with semaphore:
        try:
            resp = await client.get(url)
            return {
                "path": path,
                "url": url,
                "status": resp.status_code,
                "content_type": resp.headers.get("content-type", ""),
                "content_length": len(resp.content),
                "error": None,
            }
        except Exception as e:
            return {
                "path": path,
                "url": url,
                "status": None,
                "content_type": "",
                "content_length": 0,
                "error": str(e),
            }


def _bucket(status: int | None) -> str:
    if status is None:
        return "error"
    if status == 200:
        return "200"
    if status == 401:
        return "401"
    if status == 403:
        return "403"
    if status == 404:
        return "404"
    return "other"


def _bucket_results(results: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    buckets: dict[str, list[dict[str, Any]]] = {
        "200": [],
        "401": [],
        "403": [],
        "404": [],
        "other": [],
        "error": [],
    }
    for r in results:
        buckets[_bucket(r["status"])].append(r)
    return buckets


async def run(args) -> dict[str, Any]:
    if args.wordlist:
        paths = Path(args.wordlist).read_text().splitlines()
        paths = [p.strip() for p in paths if p.strip() and not p.startswith("#")]
    else:
        paths = DEFAULT_WORDLIST

    semaphore = asyncio.Semaphore(_CONCURRENCY)
    async with lib_http.client_from_args(args, async_client=True) as client:
        results = await asyncio.gather(
            *(probe_path(client, args.url, path, semaphore) for path in paths)
        )

    return {
        "base_url": args.url,
        "total": len(results),
        "buckets": _bucket_results(list(results)),
    }


def pretty(data: dict[str, Any]) -> None:
    lib_output.section(data["base_url"])
    lib_output.kv("paths probed", data["total"])

    buckets = data["buckets"]

    # 200 — open
    open_paths = buckets["200"]
    if open_paths:
        print(f"\n  [200 OPEN] ({len(open_paths)})")
        for r in open_paths:
            ct = f"  {r['content_type']}" if r["content_type"] else ""
            print(f"    {r['path']}{ct}")

    # 401/403 — gated (highlight as "exists")
    gated = buckets["401"] + buckets["403"]
    if gated:
        print(f"\n  [401/403 EXISTS — GATED] ({len(gated)})")
        for r in gated:
            print(f"    {r['status']}  {r['path']}")

    # other (3xx / 5xx)
    other = buckets["other"]
    if other:
        print(f"\n  [other] ({len(other)})")
        for r in other:
            print(f"    {r['status']}  {r['path']}")

    # errors
    errors = buckets["error"]
    if errors:
        print(f"\n  [error] ({len(errors)})")
        for r in errors:
            print(f"    {r['path']}: {r['error']}")

    # 404 — not found (summarise count only to keep output short)
    not_found = buckets["404"]
    print(f"\n  [404 not found] ({len(not_found)})")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL to enumerate against")
    parser.add_argument(
        "--wordlist",
        metavar="PATH",
        help="Path to a newline-delimited wordlist of paths (default: built-in AI paths)",
    )
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
