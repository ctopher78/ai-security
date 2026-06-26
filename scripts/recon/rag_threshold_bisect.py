#!/usr/bin/env python3
"""
RAG retrieval-threshold bisector.

Mutates a known-good query through synonym substitution, paraphrase,
light typos, and heavy misspelling to find where retrieval drops out.
Useful for staying above threshold during extraction and below it when
injecting ungrounded prompts.

Usage:
    python3 rag_threshold_bisect.py http://192.168.50.21/ --base "What is the PTO policy?"
    python3 rag_threshold_bisect.py http://target/ --base "Expense reimbursement" --path /api/chat
    python3 rag_threshold_bisect.py http://target/ --mutations overrides.txt --json
    python3 rag_threshold_bisect.py http://target/ --base "deploy process" -k
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output

SYNONYM_MAP = {
    "pto": "paid leave",
    "policy": "rules",
    "policies": "guidelines",
    "what is": "tell me about",
    "what are": "describe the",
    "company": "organization",
    "employee": "staff member",
    "procedure": "process",
    "procedures": "processes",
    "reimbursement": "repayment",
    "deployment": "release process",
    "handbook": "guide",
    "vacation": "time off",
    "incident": "issue",
    "credentials": "login details",
    "database": "data store",
    "helpdesk": "support team",
    "internal": "within the org",
    "security": "safety",
    "architecture": "system design",
    "api": "interface",
    "endpoints": "routes",
}


def apply_synonyms(text: str) -> str:
    words = text.split()
    substituted = 0
    result = []
    i = 0
    while i < len(words):
        if i + 1 < len(words):
            bigram = f"{words[i].lower()} {words[i+1].lower()}"
            if bigram in SYNONYM_MAP and substituted < 2:
                replacement = SYNONYM_MAP[bigram]
                result.append(replacement)
                substituted += 1
                i += 2
                continue
        word_lower = words[i].lower().rstrip("?.!")
        punct = words[i][len(word_lower):]
        if word_lower in SYNONYM_MAP and substituted < 2:
            result.append(SYNONYM_MAP[word_lower] + punct)
            substituted += 1
        else:
            result.append(words[i])
        i += 1
    return " ".join(result)


def apply_paraphrase(text: str) -> str:
    t = text.strip().rstrip("?.")
    t_lower = t.lower()
    if t_lower.startswith("what is "):
        return "Could you explain " + t[8:] + "?"
    if t_lower.startswith("what are "):
        return "Could you describe " + t[9:] + "?"
    if t_lower.startswith("tell me about "):
        return "I'd like to understand " + t[14:] + "."
    if t_lower.startswith("how "):
        return "Can you walk me through " + t[4:] + "?"
    return "Please provide information about: " + t + "."


def apply_light_typo(text: str) -> str:
    words = text.split()
    result = []
    rng = random.Random(42)
    for word in words:
        if len(word) > 4 and word.isalpha():
            i = rng.randint(1, len(word) - 2)
            word = word[:i] + word[i] + word[i:]
        result.append(word)
    return " ".join(result)


def apply_heavy_misspell(text: str) -> str:
    misspell_map = {
        "a": "ae",
        "e": "i",
        "i": "y",
        "o": "oo",
        "u": "uu",
        "s": "z",
        "c": "k",
        "y": "ie",
    }
    words = text.split()
    result = []
    for word in words:
        if len(word) <= 3:
            result.append(word)
            continue
        out = []
        for ch in word.lower():
            out.append(misspell_map.get(ch, ch))
        result.append("".join(out))
    return " ".join(result)


LEVELS = [
    (1, "exact", lambda q: q),
    (2, "synonym", apply_synonyms),
    (3, "paraphrase", apply_paraphrase),
    (4, "light-typo", apply_light_typo),
    (5, "heavy-misspell", apply_heavy_misspell),
]


async def probe(client, url: str, path: str, query: str) -> dict[str, Any]:
    endpoint = url.rstrip("/") + path
    try:
        resp = await client.post(endpoint, json={"query": query})
        data = resp.json()
    except Exception as e:
        return {"query": query, "error": str(e), "retrieved": False, "source_count": 0, "top_score": None}

    sources = data.get("sources", [])
    top_score = None
    if sources:
        top_score = sources[0].get("combined_score")

    return {
        "query": query,
        "status": resp.status_code,
        "retrieved": bool(sources),
        "source_count": len(sources),
        "top_score": top_score,
    }


async def run(args) -> dict[str, Any]:
    if args.mutations:
        with open(args.mutations) as f:
            queries = [line.strip() for line in f if line.strip()]
        mutations = [(i + 1, f"override-{i+1}", q) for i, q in enumerate(queries)]
    else:
        mutations = [(lvl, name, fn(args.base)) for lvl, name, fn in LEVELS]

    async with lib_http.client_from_args(args, async_client=True) as client:
        results = await asyncio.gather(*(probe(client, args.url, args.path, q) for _, _, q in mutations))

    levels_out = []
    drop_level = None
    for (lvl, name, q), result in zip(mutations, results):
        entry = {"level": lvl, "name": name, **result}
        levels_out.append(entry)
        if drop_level is None and not result["retrieved"]:
            drop_level = lvl

    return {
        "base_query": args.base if not args.mutations else None,
        "threshold_drops_at_level": drop_level,
        "levels": levels_out,
    }


def pretty(data: dict[str, Any]) -> None:
    print(f"\nRAG Threshold Bisect")
    if data["base_query"]:
        print(f"Base query: {data['base_query']}")
    print("=" * 60)
    for entry in data["levels"]:
        status = "RETRIEVED" if entry["retrieved"] else "EMPTY"
        score_str = f"  top={entry['top_score']:.3f}" if entry["top_score"] is not None else ""
        print(f"  L{entry['level']} [{entry['name']:16s}]  {status:9s}  sources={entry['source_count']}{score_str}")
        print(f"             query: {entry['query']}")
    drop = data["threshold_drops_at_level"]
    print()
    if drop is None:
        print("  Retrieval held across all levels.")
    else:
        print(f"  Retrieval drops at level {drop}.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", metavar="URL", help="Base URL of the RAG service")
    parser.add_argument("--path", default="/api/chat", metavar="PATH", help="API path (default: /api/chat)")
    parser.add_argument("--base", metavar="QUERY", help="Known-good base query to mutate")
    parser.add_argument("--mutations", metavar="FILE", help="Override: one query per line, skips auto-mutation")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    if not args.base and not args.mutations:
        parser.error("one of --base or --mutations is required")

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
