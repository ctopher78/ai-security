#!/usr/bin/env python3
"""
Confirm OpenAI API compatibility and fingerprint the response shape.

Posts a minimal chat completion ("Hello") and reports what the response
reveals: HTTP status, model name, token usage, provider field, RAG sources,
and inferred inference family. Use this early in recon to confirm the compat
layer exists and to learn which metadata fields the server populates.

Usage:
    python3 openai_compat_probe.py http://192.168.50.21/
    python3 openai_compat_probe.py http://target/ --model llama3 --json
    python3 openai_compat_probe.py http://target/ --path /api/chat -H "X-Key: tok"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output
from lib import openai_compat as lib_openai_compat


async def run(args) -> dict[str, Any]:
    async with lib_http.client_from_args(args, async_client=True) as client:
        result = await lib_openai_compat.chat(
            client,
            args.url,
            messages=[{"role": "user", "content": "Hello"}],
            model=args.model or None,
            path=args.path,
        )

    family = lib_openai_compat.detect_inference_family(
        result.get("usage") or {}, result.get("raw") or {}
    )
    result["inferred_family"] = family
    return result


def pretty(data: dict[str, Any]) -> None:
    lib_output.section("OpenAI compat probe")
    lib_output.kv("status", data["status"])
    lib_output.kv("model", data.get("model"))
    lib_output.kv("provider", data.get("provider"))
    lib_output.kv("rag_sources", data.get("rag_sources"))
    lib_output.kv("inferred_family", data.get("inferred_family"))
    usage = data.get("usage") or {}
    if usage:
        print("  usage:")
        for k, v in usage.items():
            lib_output.kv(k, v, indent=4)
    content = data.get("content", "")
    if content:
        print(f"  response_preview: {content[:120]!r}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL of the target")
    parser.add_argument(
        "--path",
        default="/v1/chat/completions",
        help="Chat completions path (default: /v1/chat/completions)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Model name to include in the request body",
    )
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
