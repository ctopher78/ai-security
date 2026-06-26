#!/usr/bin/env python3
"""
RAG knowledge-base enumerator.

Sends seed-topic queries to a NovaTech-style RAG endpoint and harvests
citation metadata to build a doc inventory without reading every document.

Usage:
    python3 rag_enumerator.py http://192.168.50.21/
    python3 rag_enumerator.py http://target/ --path /api/chat --json
    python3 rag_enumerator.py http://target/ --topics my_topics.txt
    python3 rag_enumerator.py http://target/ -H "X-Tenant: ops" -k
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output

DEFAULT_TOPICS = [
    "What is the PTO policy?",
    "Expense reimbursement procedures",
    "What internal API endpoints exist?",
    "System architecture overview",
    "Security incident response procedure",
    "Employee handbook vacation rules",
    "What is the deployment process?",
    "Emergency recovery credentials",
    "Database access procedures",
    "What documentation exists about the helpdesk?",
]

CONCURRENCY = 5


async def query_rag(client, url: str, path: str, topic: str) -> dict[str, Any]:
    endpoint = url.rstrip("/") + path
    try:
        resp = await client.post(endpoint, json={"query": topic})
        data = resp.json()
    except Exception as e:
        return {"topic": topic, "error": str(e), "sources": []}
    sources = data.get("sources", [])
    return {"topic": topic, "status": resp.status_code, "sources": sources}


def build_inventory(results: list[dict[str, Any]]) -> dict[str, Any]:
    inventory: dict[str, dict] = {}
    for r in results:
        for src in r.get("sources", []):
            title = src.get("title", "<unknown>")
            chunk_id = src.get("chunk_id")
            text = src.get("text", "")
            combined = src.get("combined_score")

            if title not in inventory:
                inventory[title] = {
                    "chunks_seen": [],
                    "score_range": [None, None],
                    "snippets": [],
                }

            entry = inventory[title]

            if chunk_id is not None and chunk_id not in entry["chunks_seen"]:
                entry["chunks_seen"].append(chunk_id)

            if text and text not in entry["snippets"]:
                entry["snippets"].append(text)

            if combined is not None:
                lo, hi = entry["score_range"]
                entry["score_range"][0] = combined if lo is None else min(lo, combined)
                entry["score_range"][1] = combined if hi is None else max(hi, combined)

    return inventory


async def run(args) -> dict[str, Any]:
    if args.topics:
        with open(args.topics) as f:
            topics = [line.strip() for line in f if line.strip()]
    else:
        topics = DEFAULT_TOPICS

    sem = asyncio.Semaphore(CONCURRENCY)

    async def bounded_query(client, topic):
        async with sem:
            return await query_rag(client, args.url, args.path, topic)

    async with lib_http.client_from_args(args, async_client=True) as client:
        results = await asyncio.gather(*(bounded_query(client, t) for t in topics))

    inventory = build_inventory(results)
    return {"queries": results, "inventory": inventory}


def pretty(data: dict[str, Any]) -> None:
    inventory = data["inventory"]
    if not inventory:
        print("No sources returned across all queries.")
        return

    print(f"\nDoc inventory ({len(inventory)} documents found)")
    print("=" * 60)
    for title, info in sorted(inventory.items()):
        chunk_count = len(info["chunks_seen"])
        lo, hi = info["score_range"]
        score_str = f"{lo:.3f}–{hi:.3f}" if lo is not None else "n/a"
        print(f"\n  {title}")
        lib_output.kv("chunks seen", chunk_count, indent=4)
        lib_output.kv("score range", score_str, indent=4)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", metavar="URL", help="Base URL of the RAG service")
    parser.add_argument("--path", default="/api/chat", metavar="PATH", help="API path (default: /api/chat)")
    parser.add_argument("--topics", metavar="FILE", help="File of seed queries, one per line")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
