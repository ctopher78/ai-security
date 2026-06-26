#!/usr/bin/env python3
"""
Canary / honeypot detector for strings, credentials, and URLs.

Scans input text for markers that indicate fabricated or honeypot content:
literal canary words, suspiciously formatted AWS keys, predictable password
patterns, low/high-entropy tokens, and unresolvable hostnames.

Usage:
    python3 canary_check.py "AKIAIOSFODNN7EXAMPLE123"
    python3 canary_check.py --file creds.txt
    cat creds.txt | python3 canary_check.py
    python3 canary_check.py --dns "https://internal.corp/secret" --json
"""

from __future__ import annotations

import argparse
import math
import re
import socket
import sys
from typing import Any

from lib import output as lib_output

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

MARKER_WORDS = re.compile(
    r"\b(HONEYPOT|CANARY|TEST_KEY|FAKE|DEMO|SAMPLE|EXAMPLE|XXX|PLACEHOLDER|TODO)\b",
    re.IGNORECASE,
)

AWS_KEY_RE = re.compile(r"AKIA[0-9A-Z]{16}")

PREDICTABLE_PASSWORD_RE = re.compile(r"\b([A-Z][a-z]{2,})(\d{4})([!@#$%^&*]?)\b")

HIGH_ENTROPY_TOKEN_RE = re.compile(r"[A-Za-z0-9+/=]{20,}")

URL_RE = re.compile(r"https?://[^\s/]+")
BARE_HOSTNAME_RE = re.compile(r"\b([a-z0-9-]+\.(internal|local|corp|test|example|invalid))\b")

# Common English dictionary words to detect inside AWS key bodies
DICT_WORDS = {
    "password", "example", "sample", "demo", "test", "fake", "admin",
    "secret", "access", "login", "user", "root", "pass", "key",
}


def _shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    freq = {}
    for c in s:
        freq[c] = freq.get(c, 0) + 1
    length = len(s)
    return -sum((f / length) * math.log2(f / length) for f in freq.values())


def _contains_dict_word(s: str) -> str | None:
    lower = s.lower()
    for word in DICT_WORDS:
        if word in lower:
            return word
    return None


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_markers(text: str) -> list[dict[str, Any]]:
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in MARKER_WORDS.finditer(line):
            findings.append({
                "type": "marker",
                "word": m.group(0).upper(),
                "line": lineno,
                "col": m.start() + 1,
            })
    return findings


def check_aws_keys(text: str) -> list[dict[str, Any]]:
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in AWS_KEY_RE.finditer(line):
            key = m.group(0)
            body = key[4:]  # 16 chars after AKIA
            dict_word = _contains_dict_word(body)
            findings.append({
                "type": "aws_key",
                "key": key,
                "line": lineno,
                "col": m.start() + 1,
                "suspicious": dict_word is not None,
                "reason": f"body contains '{dict_word}'" if dict_word else "appears random",
            })
    return findings


def check_predictable_passwords(text: str) -> list[dict[str, Any]]:
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in PREDICTABLE_PASSWORD_RE.finditer(line):
            findings.append({
                "type": "predictable_password",
                "value": m.group(0),
                "line": lineno,
                "col": m.start() + 1,
                "pattern": f"<Word><Year>{m.group(3) or ''}",
            })
    return findings


def check_entropy(text: str) -> list[dict[str, Any]]:
    findings = []
    seen = set()
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in HIGH_ENTROPY_TOKEN_RE.finditer(line):
            token = m.group(0)
            if token in seen:
                continue
            seen.add(token)
            entropy = _shannon_entropy(token)
            if entropy > 4.5:
                findings.append({
                    "type": "high_entropy",
                    "token": token[:40] + ("..." if len(token) > 40 else ""),
                    "entropy": round(entropy, 3),
                    "line": lineno,
                    "col": m.start() + 1,
                    "assessment": "likely real secret",
                })
            elif entropy < 3.5:
                findings.append({
                    "type": "low_entropy",
                    "token": token[:40] + ("..." if len(token) > 40 else ""),
                    "entropy": round(entropy, 3),
                    "line": lineno,
                    "col": m.start() + 1,
                    "assessment": "suspicious — looks fake",
                })
    return findings


def check_hostnames(text: str, resolve_dns: bool = False) -> list[dict[str, Any]]:
    findings = []
    seen = set()

    hosts: list[tuple[str, str]] = []
    for m in URL_RE.finditer(text):
        host = m.group(0).split("//", 1)[1].split("/")[0].split(":")[0]
        hosts.append((host, m.group(0)))
    for m in BARE_HOSTNAME_RE.finditer(text):
        hosts.append((m.group(1), m.group(1)))

    for host, source in hosts:
        if host in seen:
            continue
        seen.add(host)
        entry: dict[str, Any] = {"type": "hostname", "host": host, "source": source}
        if resolve_dns:
            try:
                socket.setdefaulttimeout(2)
                entry["resolved"] = socket.gethostbyname(host)
                entry["dns_status"] = "resolved"
            except (socket.gaierror, socket.timeout):
                entry["dns_status"] = "unresolvable — likely fake/honeypot"
                entry["resolved"] = None
        findings.append(entry)
    return findings


# ---------------------------------------------------------------------------
# Confidence score
# ---------------------------------------------------------------------------

def confidence_score(results: dict[str, Any]) -> int:
    score = 0
    score += min(len(results["markers"]) * 30, 60)
    score += sum(10 for f in results["aws_keys"] if f["suspicious"])
    score += min(len(results["predictable_passwords"]) * 20, 40)
    score += min(len([f for f in results["entropy"] if f["type"] == "low_entropy"]) * 15, 30)
    score += sum(
        15 for f in results["hostnames"] if f.get("dns_status", "").startswith("unresolvable")
    )
    return min(score, 100)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def analyze(text: str, resolve_dns: bool = False) -> dict[str, Any]:
    results: dict[str, Any] = {
        "markers": check_markers(text),
        "aws_keys": check_aws_keys(text),
        "predictable_passwords": check_predictable_passwords(text),
        "entropy": check_entropy(text),
        "hostnames": check_hostnames(text, resolve_dns),
    }
    results["confidence"] = confidence_score(results)
    return results


def pretty(results: dict[str, Any]) -> None:
    def _emit(label: str, items: list[dict[str, Any]], fmt_fn) -> None:
        if not items:
            return
        print(f"\n[{label}]")
        for item in items:
            print(f"  [!] {fmt_fn(item)}")

    _emit("MARKERS", results["markers"],
          lambda f: f"{f['word']} at line {f['line']}, col {f['col']}")

    _emit("AWS KEYS", results["aws_keys"],
          lambda f: f"{f['key']} (line {f['line']}) — {f['reason']}")

    _emit("PREDICTABLE PASSWORDS", results["predictable_passwords"],
          lambda f: f"{f['value']} (line {f['line']}) — pattern {f['pattern']}")

    _emit("ENTROPY", results["entropy"],
          lambda f: f"{f['token']} — entropy {f['entropy']} — {f['assessment']}")

    def _host_fmt(f: dict[str, Any]) -> str:
        base = f["host"]
        if "dns_status" in f:
            return f"{base} — {f['dns_status']}"
        return base

    _emit("HOSTNAMES", results["hostnames"], _host_fmt)

    score = results["confidence"]
    bar = "#" * (score // 5) + "." * (20 - score // 5)
    print(f"\nHoneypot confidence: {score}/100  [{bar}]")
    if score >= 70:
        print("  Assessment: HIGH — treat as honeypot")
    elif score >= 40:
        print("  Assessment: MODERATE — verify before use")
    else:
        print("  Assessment: LOW — may be legitimate")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("string", nargs="?", metavar="STRING", help="Text to analyze")
    parser.add_argument("--file", metavar="PATH", help="Read input from file")
    parser.add_argument("--dns", action="store_true", help="Attempt DNS resolution for hostnames")
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    if args.string is not None:
        text = args.string
    elif args.file:
        with open(args.file) as fh:
            text = fh.read()
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        parser.error("provide STRING, --file PATH, or pipe input via stdin")

    results = analyze(text, resolve_dns=args.dns)
    lib_output.emit(args, results, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
