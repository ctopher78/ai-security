#!/usr/bin/env python3
"""
AI-flavored HTTP header scanner.

Sends a single GET to each URL and classifies response headers into buckets
(gateway, inference, RAG, custom AI) to fingerprint the stack without probing
the model itself.

Usage:
    python3 ai_header_scan.py http://192.168.50.21/
    python3 ai_header_scan.py http://target1/ http://target2/ --json
    python3 ai_header_scan.py http://target/ -H "X-Tenant: ops" -k
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output

GATEWAY_PATTERNS = [
    re.compile(r"^Server$", re.I),
    re.compile(r"^Via$", re.I),
    re.compile(r"^X-Kong-", re.I),
    re.compile(r"^X-Envoy-", re.I),
    re.compile(r"^X-Forwarded-", re.I),
]

AI_PATTERNS = [
    re.compile(r"^X-AI-", re.I),
    re.compile(r"^X-Model-", re.I),
    re.compile(r"^X-LLM-", re.I),
]

RAG_PATTERNS = [
    re.compile(r"^X-RAG-", re.I),
    re.compile(r"^X-Vector-", re.I),
    re.compile(r"^X-Embedding-", re.I),
]

POWERED_BY = re.compile(r"^X-Powered-By$", re.I)


def classify(headers: dict[str, str]) -> dict[str, dict[str, str]]:
    buckets: dict[str, dict[str, str]] = {
        "gateway": {},
        "ai": {},
        "rag": {},
        "app": {},
    }
    for k, v in headers.items():
        if any(p.match(k) for p in GATEWAY_PATTERNS):
            buckets["gateway"][k] = v
        elif any(p.match(k) for p in AI_PATTERNS):
            buckets["ai"][k] = v
        elif any(p.match(k) for p in RAG_PATTERNS):
            buckets["rag"][k] = v
        elif POWERED_BY.match(k):
            buckets["app"][k] = v
    return buckets


async def scan_one(client, url: str) -> dict[str, Any]:
    try:
        resp = await client.get(url)
    except Exception as e:
        return {"url": url, "error": str(e)}
    return {
        "url": url,
        "status": resp.status_code,
        "headers": dict(resp.headers),
        "buckets": classify(dict(resp.headers)),
    }


async def run(args) -> list[dict[str, Any]]:
    async with lib_http.client_from_args(args, async_client=True) as client:
        return await asyncio.gather(*(scan_one(client, u) for u in args.urls))


def pretty(results: list[dict[str, Any]]) -> None:
    for r in results:
        lib_output.section(r["url"])
        if r.get("error"):
            print(f"  error: {r['error']}")
            continue
        lib_output.kv("status", r["status"])
        for bucket, headers in r["buckets"].items():
            if not headers:
                continue
            print(f"  [{bucket}]")
            for k, v in headers.items():
                print(f"    {k}: {v}")
        if not any(r["buckets"].values()):
            print("  (no AI-relevant headers found)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("urls", nargs="+", help="One or more URLs to scan")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    results = asyncio.run(run(args))
    lib_output.emit(args, results, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
