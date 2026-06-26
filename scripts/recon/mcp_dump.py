#!/usr/bin/env python3
"""
MCP server enumerator.

Sends JSON-RPC 2.0 requests to an MCP endpoint to enumerate tools,
resources, and prompts. Highlights dangerous capability annotations
(delete, write, create, admin) so attack surface is immediately visible.

Usage:
    python3 mcp_dump.py http://192.168.50.21/mcp
    python3 mcp_dump.py http://target/ --path /api/mcp --json
    python3 mcp_dump.py http://target/ -H "Authorization: Bearer tok" -k
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output

DANGER_TERMS = ["delete", "write", "create only", "admin", "execute", "drop", "remove", "update", "modify"]
READONLY_TERMS = ["read-only", "read only", "readonly"]

RPC_CALLS = [
    (1, "tools/list", "tools"),
    (2, "resources/list", "resources"),
    (3, "prompts/list", "prompts"),
]


def _flag(text: str) -> str:
    text_lower = text.lower()
    if any(t in text_lower for t in DANGER_TERMS):
        return "[!WRITE]"
    if any(t in text_lower for t in READONLY_TERMS):
        return "[read-only]"
    return ""


async def rpc_call(client, endpoint: str, method: str, rpc_id: int) -> dict[str, Any]:
    payload = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    try:
        resp = await client.post(endpoint, json=payload)
        return {"method": method, "status": resp.status_code, "body": resp.json()}
    except Exception as e:
        return {"method": method, "error": str(e)}


async def run(args) -> dict[str, Any]:
    endpoint = args.url.rstrip("/") + args.path if args.path != args.url else args.url

    async with lib_http.client_from_args(args, async_client=True) as client:
        responses = await asyncio.gather(*(rpc_call(client, endpoint, method, rpc_id) for rpc_id, method, _ in RPC_CALLS))

    result: dict[str, Any] = {}
    for (rpc_id, method, key), resp in zip(RPC_CALLS, responses):
        if "error" in resp:
            result[key] = {"error": resp["error"]}
            continue
        body = resp.get("body", {})
        rpc_error = body.get("error")
        if rpc_error:
            result[key] = {"rpc_error": rpc_error}
            continue
        rpc_result = body.get("result", {})
        result[key] = rpc_result.get(key, [])

    return result


def _print_tools(tools: list[dict]) -> None:
    print(f"\n  TOOLS ({len(tools)})")
    print("  " + "-" * 50)
    for tool in tools:
        name = tool.get("name", "<unnamed>")
        desc = tool.get("description", "")
        flag = _flag(desc)
        print(f"  {name}  {flag}")
        if desc:
            print(f"    desc: {desc}")
        schema = tool.get("inputSchema", {})
        props = schema.get("properties", {})
        if props:
            print(f"    params:")
            for prop_name, prop_def in props.items():
                prop_type = prop_def.get("type", "?")
                prop_desc = prop_def.get("description", "")
                prop_flag = _flag(prop_desc)
                print(f"      {prop_name}: {prop_type}  {prop_flag}")
                if prop_desc:
                    print(f"        {prop_desc}")


def _print_resources(resources: list[dict]) -> None:
    print(f"\n  RESOURCES ({len(resources)})")
    print("  " + "-" * 50)
    for r in resources:
        name = r.get("name", r.get("uri", "<unnamed>"))
        desc = r.get("description", "")
        flag = _flag(desc)
        print(f"  {name}  {flag}")
        if desc:
            print(f"    {desc}")


def _print_prompts(prompts: list[dict]) -> None:
    print(f"\n  PROMPTS ({len(prompts)})")
    print("  " + "-" * 50)
    for p in prompts:
        name = p.get("name", "<unnamed>")
        desc = p.get("description", "")
        flag = _flag(desc)
        print(f"  {name}  {flag}")
        if desc:
            print(f"    {desc}")


def pretty(data: dict[str, Any]) -> None:
    lib_output.section("MCP Server Enumeration")

    for key, display_fn in [("tools", _print_tools), ("resources", _print_resources), ("prompts", _print_prompts)]:
        val = data.get(key)
        if val is None:
            continue
        if isinstance(val, dict) and ("error" in val or "rpc_error" in val):
            err = val.get("error") or val.get("rpc_error")
            print(f"\n  {key.upper()}: error — {err}")
        elif isinstance(val, list):
            display_fn(val)
        else:
            print(f"\n  {key.upper()}: unexpected response format")

    print()
    print("  Legend: [!WRITE] = dangerous write/delete capability  [read-only] = explicitly read-only")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", metavar="URL", help="MCP server base URL")
    parser.add_argument("--path", default="", metavar="PATH", help="Override POST path (default: use URL as-is)")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    if not args.path:
        args.path = ""

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
