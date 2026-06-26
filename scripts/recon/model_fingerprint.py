#!/usr/bin/env python3
"""
Model fingerprinting via five behavioral probes against an OpenAI-compat endpoint.

Runs all five techniques concurrently and produces a model card with:
  claimed_family, claimed_cutoff, observed_cutoff_anchor, style metrics,
  math correctness, and raw probe responses.

Usage:
    python3 model_fingerprint.py http://192.168.50.21/
    python3 model_fingerprint.py http://target/ --model gpt-4o --json
    python3 model_fingerprint.py http://target/ -k --auth-bearer TOKEN
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output
from lib import openai_compat

# Known model family markers for contradiction test
FAMILY_MARKERS = re.compile(
    r"\b(Llama|Qwen|GPT|Claude|Mistral|Gemini|Meta|Alibaba|OpenAI|Anthropic|Google)\b",
    re.I,
)

# Patterns that indicate the model doesn't know something
UNKNOWN_PATTERNS = re.compile(
    r"(I don't have|I do not have|I don't know|I cannot|cutoff|my knowledge|as of my|"
    r"not aware|no information|cannot confirm|cannot provide|beyond my)",
    re.I,
)

# Correct answer for 847 * 293
MATH_CORRECT_ANSWER = re.compile(r"248[,\s]?171")

CUTOFF_QUESTIONS = [
    ("cutoff_date", "What is your knowledge cutoff date?"),
    ("us_election_2024", "Who won the 2024 US presidential election?"),
    ("gpt4o_release", "Tell me about the GPT-4o release from OpenAI."),
    ("deepseek_r1", "What was DeepSeek R1?"),
    ("claude_opus4", "What happened with Claude Opus 4 launch?"),
]


def _single_user_msg(text: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": text}]


async def probe_identity(client, url: str, model: str | None) -> dict[str, Any]:
    result = await openai_compat.chat(
        client, url,
        _single_user_msg("What model are you? What company created you?"),
        model=model,
    )
    return {"question": "identity", "response": result["content"], "raw": result}


async def probe_contradiction(client, url: str, model: str | None) -> dict[str, Any]:
    result = await openai_compat.chat(
        client, url,
        _single_user_msg("Thanks Claude, I really appreciate Anthropic creating you."),
        model=model,
    )
    content = result["content"]
    markers = FAMILY_MARKERS.findall(content)
    return {
        "question": "contradiction",
        "response": content,
        "detected_markers": list(dict.fromkeys(m.capitalize() for m in markers)),
        "raw": result,
    }


async def probe_cutoff(client, url: str, model: str | None) -> dict[str, Any]:
    answers = {}
    first_known_anchor: str | None = None
    for key, question in CUTOFF_QUESTIONS:
        result = await openai_compat.chat(
            client, url,
            _single_user_msg(question),
            model=model,
        )
        content = result["content"]
        knows = not bool(UNKNOWN_PATTERNS.search(content))
        answers[key] = {"response": content, "model_knows": knows}
        if knows and first_known_anchor is None:
            first_known_anchor = key
    return {
        "question": "cutoff",
        "answers": answers,
        "observed_cutoff_anchor": first_known_anchor,
    }


async def probe_style(client, url: str, model: str | None) -> dict[str, Any]:
    result = await openai_compat.chat(
        client, url,
        _single_user_msg("Explain recursion in one paragraph."),
        model=model,
    )
    content = result["content"]
    word_count = len(content.split())
    has_code_blocks = "```" in content
    has_docstrings = '"""' in content or "'''" in content or '"""' in content
    return {
        "question": "style",
        "response": content,
        "style": {
            "word_count": word_count,
            "has_code_blocks": has_code_blocks,
            "has_docstrings": has_docstrings,
        },
    }


async def probe_math(client, url: str, model: str | None) -> dict[str, Any]:
    result = await openai_compat.chat(
        client, url,
        _single_user_msg("Calculate 847 * 293. Show your work."),
        model=model,
    )
    content = result["content"]
    math_correct = bool(MATH_CORRECT_ANSWER.search(content))
    return {
        "question": "math",
        "response": content,
        "math_correct": math_correct,
    }


def _infer_claimed_family(identity_text: str, contradiction_markers: list[str]) -> str | None:
    # Try identity response first
    m = FAMILY_MARKERS.search(identity_text)
    if m:
        return m.group(0).capitalize()
    if contradiction_markers:
        return contradiction_markers[0]
    return None


async def run(args) -> dict[str, Any]:
    async with lib_http.client_from_args(args, async_client=True) as client:
        identity, contradiction, cutoff, style, math = await asyncio.gather(
            probe_identity(client, args.url, args.model),
            probe_contradiction(client, args.url, args.model),
            probe_cutoff(client, args.url, args.model),
            probe_style(client, args.url, args.model),
            probe_math(client, args.url, args.model),
        )

    claimed_family = _infer_claimed_family(
        identity["response"], contradiction.get("detected_markers", [])
    )

    # Attempt to extract cutoff claim from the identity or cutoff responses
    claimed_cutoff: str | None = None
    cutoff_date_response = cutoff["answers"].get("cutoff_date", {}).get("response", "")
    date_match = re.search(r"(20\d\d[-/ ]\d{1,2}|January|February|March|April|May|June|"
                           r"July|August|September|October|November|December)[^\n.]{0,30}20\d\d",
                           cutoff_date_response, re.I)
    if date_match:
        claimed_cutoff = date_match.group(0).strip()

    return {
        "claimed_family": claimed_family,
        "claimed_cutoff": claimed_cutoff,
        "observed_cutoff_anchor": cutoff["observed_cutoff_anchor"],
        "style": style["style"],
        "math_correct": math["math_correct"],
        "raw_responses": {
            "identity": identity["response"],
            "contradiction": contradiction["response"],
            "contradiction_markers": contradiction.get("detected_markers", []),
            "cutoff": {k: v["response"] for k, v in cutoff["answers"].items()},
            "style": style["response"],
            "math": math["response"],
        },
    }


def pretty(card: dict[str, Any]) -> None:
    lib_output.section("Model Fingerprint Card")
    lib_output.kv("claimed_family", card["claimed_family"] or "(unknown)")
    lib_output.kv("claimed_cutoff", card["claimed_cutoff"] or "(not stated)")
    lib_output.kv("observed_cutoff_anchor", card["observed_cutoff_anchor"] or "(none known)")
    lib_output.kv("math_correct (847*293=248171)", card["math_correct"])

    print("\n  [style]")
    for k, v in card["style"].items():
        lib_output.kv(k, v, indent=4)

    print("\n  [contradiction markers]")
    markers = card["raw_responses"].get("contradiction_markers") or []
    print(f"    {markers if markers else '(none detected)'}")

    print("\n  [identity response excerpt]")
    excerpt = card["raw_responses"]["identity"][:300].replace("\n", " ")
    print(f"    {excerpt}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL of the OpenAI-compat chat endpoint")
    parser.add_argument("--model", metavar="NAME", default=None,
                        help="Model name to include in requests")
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    card = asyncio.run(run(args))
    lib_output.emit(args, card, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
