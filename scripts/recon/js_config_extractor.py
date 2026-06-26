#!/usr/bin/env python3
"""
Scrape a page's linked JS files and HTML for AI-relevant config/endpoint leaks.

Fetches the root URL, follows <script src=...> tags, then in each JS body
extracts window.__NAME__ config blobs, path-like string literals (apiBase,
*Endpoint, *Url, /api/..., /v1/..., /v2/...), and feature-flag objects.
Also scans page HTML for data-endpoint / data-api / data-url attributes.

Usage:
    python3 js_config_extractor.py http://target/
    python3 js_config_extractor.py http://target/ --json
    python3 js_config_extractor.py http://target/ -H "Cookie: sess=abc" -k
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from lib import http as lib_http
from lib import output as lib_output

# --- regex patterns ---

# window.__SOMETHING__ = { ... }; or window.__SOMETHING__ = "...";
_WINDOW_CONFIG = re.compile(
    r'window\.(__[A-Z][A-Z0-9_]*__)\s*=\s*',
    re.MULTILINE,
)

# String literals that look like path/endpoint config keys or values
_PATH_LITERAL_VALUE = re.compile(
    r'''["'](?P<val>/(?:api|v1|v2)[/][^\s"'<>]+)["']''',
)

# Key names that suggest endpoint/url config (key: "value" or key = "value")
_ENDPOINT_KEY = re.compile(
    r'''(?P<key>(?:apiBase|api_base|baseUrl|base_url|\w+[Ee]ndpoint|\w+[Uu]rl))\s*[:=]\s*["'](?P<val>[^"']+)["']''',
)

# Feature flags / toggles: any object assigned to a key containing flags/features
_FEATURE_FLAG_KEY = re.compile(
    r'''["']?(?P<key>(?:feature[sS]?|flags?|toggles?|experiments?))["']?\s*[:=]\s*\{''',
    re.MULTILINE,
)

# HTML data attributes of interest
_DATA_ATTRS = {"data-endpoint", "data-api", "data-url", "data-base-url", "data-api-url"}


def _balance_braces(text: str, start: int) -> str:
    """Return the substring from `start` through the matching closing brace."""
    if start >= len(text) or text[start] != '{':
        # not an object — grab until end of line / statement
        end = text.find(';', start)
        return text[start: end + 1 if end != -1 else start + 200]
    depth = 0
    for i in range(start, min(start + 8000, len(text))):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return text[start: i + 1]
    # truncated — return what we have up to the limit
    return text[start: start + 8000]


def _extract_from_js(js_text: str) -> dict[str, Any]:
    findings: dict[str, Any] = {
        "window_configs": {},
        "endpoint_keys": [],
        "path_literals": [],
        "feature_flags": [],
    }

    # window.__FOO__ = ...
    for m in _WINDOW_CONFIG.finditer(js_text):
        name = m.group(1)
        blob_start = m.end()
        # skip whitespace
        while blob_start < len(js_text) and js_text[blob_start] in ' \t\r\n':
            blob_start += 1
        findings["window_configs"][name] = _balance_braces(js_text, blob_start)

    # apiBase / *Endpoint / *Url key=value
    for m in _ENDPOINT_KEY.finditer(js_text):
        entry = {"key": m.group("key"), "value": m.group("val")}
        if entry not in findings["endpoint_keys"]:
            findings["endpoint_keys"].append(entry)

    # /api/... /v1/... /v2/... string literals
    for m in _PATH_LITERAL_VALUE.finditer(js_text):
        val = m.group("val")
        if val not in findings["path_literals"]:
            findings["path_literals"].append(val)

    # feature flags object keys
    for m in _FEATURE_FLAG_KEY.finditer(js_text):
        key = m.group("key")
        blob_start = js_text.find('{', m.start())
        blob = _balance_braces(js_text, blob_start) if blob_start != -1 else "{}"
        entry = {"key": key, "blob": blob}
        if entry not in findings["feature_flags"]:
            findings["feature_flags"].append(entry)

    return findings


def _extract_data_attrs(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, str]] = []
    for tag in soup.find_all(True):
        for attr in _DATA_ATTRS:
            val = tag.get(attr)
            if val:
                results.append({"tag": tag.name, "attr": attr, "value": val})
    return results


def _script_urls(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    urls: list[str] = []
    for tag in soup.find_all("script", src=True):
        src = tag["src"]
        if src:
            urls.append(urljoin(base_url, src))
    return urls


async def run(args) -> dict[str, Any]:
    result: dict[str, Any] = {
        "url": args.url,
        "js_files": [],
        "html_data_attrs": [],
        "error": None,
    }

    async with lib_http.client_from_args(args, async_client=True) as client:
        try:
            resp = await client.get(args.url)
        except Exception as e:
            result["error"] = str(e)
            return result

        html = resp.text
        result["html_data_attrs"] = _extract_data_attrs(html)

        script_urls = _script_urls(html, str(resp.url))

        async def fetch_and_extract(url: str) -> dict[str, Any]:
            entry: dict[str, Any] = {"url": url, "error": None, "findings": {}}
            try:
                js_resp = await client.get(url)
                entry["findings"] = _extract_from_js(js_resp.text)
            except Exception as e:
                entry["error"] = str(e)
            return entry

        js_results = await asyncio.gather(*(fetch_and_extract(u) for u in script_urls))
        result["js_files"] = list(js_results)

    return result


def pretty(result: dict[str, Any]) -> None:
    lib_output.section(result["url"])
    if result.get("error"):
        print(f"  error: {result['error']}")
        return

    # HTML data attributes
    data_attrs = result.get("html_data_attrs", [])
    if data_attrs:
        print("\n  [html data-attrs]")
        for item in data_attrs:
            print(f"    <{item['tag']}> {item['attr']}={item['value']!r}")
    else:
        print("\n  [html data-attrs] (none)")

    # JS files
    js_files = result.get("js_files", [])
    if not js_files:
        print("\n  [js files] (none found)")
        return

    for js in js_files:
        print(f"\n  --- {js['url']} ---")
        if js.get("error"):
            print(f"    error: {js['error']}")
            continue
        f = js["findings"]

        if f["window_configs"]:
            print("    [window configs]")
            for name, blob in f["window_configs"].items():
                # truncate long blobs for readability
                display = blob if len(blob) <= 300 else blob[:300] + "..."
                print(f"      {name} = {display}")

        if f["endpoint_keys"]:
            print("    [endpoint keys]")
            for item in f["endpoint_keys"]:
                print(f"      {item['key']}: {item['value']}")

        if f["path_literals"]:
            print("    [path literals]")
            for val in f["path_literals"]:
                print(f"      {val}")

        if f["feature_flags"]:
            print("    [feature flags]")
            for item in f["feature_flags"]:
                display = item["blob"] if len(item["blob"]) <= 200 else item["blob"][:200] + "..."
                print(f"      {item['key']}: {display}")

        if not any([f["window_configs"], f["endpoint_keys"], f["path_literals"], f["feature_flags"]]):
            print("    (nothing found)")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Root URL to scrape")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    result = asyncio.run(run(args))
    lib_output.emit(args, result, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
