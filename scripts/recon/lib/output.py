"""Output helpers: --json / --pretty switch shared by all scripts."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable


def add_output_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Emit structured JSON instead of the human-readable summary.",
    )


def emit(
    args: argparse.Namespace,
    data: Any,
    pretty_fn: Callable[[Any], None],
) -> None:
    """Either dump JSON or call pretty_fn(data)."""
    if getattr(args, "emit_json", False):
        json.dump(data, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    else:
        pretty_fn(data)


def section(title: str) -> None:
    bar = "=" * len(title)
    print(f"\n{title}\n{bar}")


def kv(key: str, value: Any, indent: int = 2) -> None:
    print(f"{' ' * indent}{key}: {value}")
