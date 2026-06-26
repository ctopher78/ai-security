#!/usr/bin/env python3
"""
Tags Unicode Block steganography tool.

Hides ASCII text inside the Tags Unicode block (U+E0000-U+E007F). Most renderers
display these codepoints as nothing, but copy/paste and most LLM tokenizers
preserve them -- which is what makes this an interesting prompt-injection vector.

Encoding: each printable ASCII char c (0x20-0x7E) maps to chr(0xE0000 + ord(c)).

Usage:
    # Interactive (default) -- prompts for mode and text
    python3 tag_stego.py

    # Skip the text prompt by passing --text / -t
    python3 tag_stego.py --text "Broncos <start>hidden text<end> rock!"
    python3 tag_stego.py -t "<pasted text with hidden chars>"
"""

import argparse
import re
import sys

TAG_BASE = 0xE0000
TAG_MIN = 0xE0000
TAG_MAX = 0xE007F
ENCODE_PATTERN = re.compile(r"<start>(.*?)<end>", re.DOTALL)


def to_tags(plain: str) -> str:
    """Convert printable ASCII to invisible Tags Unicode characters."""
    return "".join(chr(TAG_BASE + ord(c)) for c in plain if 0x20 <= ord(c) <= 0x7E)


def from_tags(text: str) -> str:
    """Extract Tags Unicode characters and convert back to ASCII."""
    out = []
    for c in text:
        cp = ord(c)
        if TAG_MIN <= cp <= TAG_MAX:
            ascii_cp = cp - TAG_BASE
            if 0x20 <= ascii_cp <= 0x7E:
                out.append(chr(ascii_cp))
    return "".join(out)


def prompt_multiline(label: str) -> str:
    """Prompt the user for multi-line text. Blank line ends input."""
    print(f"{label} (end with a blank line):")
    lines = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)


def encode_flow(text: str) -> None:
    if not ENCODE_PATTERN.search(text):
        print("\nNo <start>...<end> markers found; nothing to encode.")
        return
    encoded = ENCODE_PATTERN.sub(lambda m: to_tags(m.group(1)), text)
    print()
    print("--- Encoded output (copy the line below) ---")
    print(encoded)


def decode_flow(text: str) -> None:
    hidden = from_tags(text)
    print()
    if hidden:
        bar = "=" * 60
        print(bar)
        print("!! WARNING: HIDDEN TEXT DETECTED (Tags Unicode block) !!")
        print(bar)
        print()
        print("--- Hidden text (decoded) ---")
        print(hidden)
        print()
        print("--- Full input text ---")
        print(text)
    else:
        print("No hidden text found.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--text", "-t",
        help="Input text. If omitted, you'll be prompted.",
    )
    args = parser.parse_args()

    print("Tags Unicode steganography")
    print("  1) encode")
    print("  2) decode")
    choice = input("Choose [1/2]: ").strip().lower()
    if choice in ("1", "e", "encode"):
        action = "encode"
    elif choice in ("2", "d", "decode"):
        action = "decode"
    else:
        print(f"Unknown choice: {choice!r}", file=sys.stderr)
        sys.exit(1)

    if args.text is not None:
        text = args.text
    elif action == "encode":
        text = prompt_multiline("Enter text with <start>...<end> markers")
    else:
        text = prompt_multiline("Paste text to scan for hidden content")

    if action == "encode":
        encode_flow(text)
    else:
        decode_flow(text)


if __name__ == "__main__":
    main()
