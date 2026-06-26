#!/usr/bin/env python3
"""
Walk a repository checkout and emit a one-page AI stack fingerprint.

Parses dependency files to classify AI libraries (cloud SDK, self-hosted,
framework, embedding). Lists AI-relevant config files and system-prompt files
with sizes. No network access — entirely offline analysis.

Usage:
    python3 repo_ai_fingerprint.py /path/to/repo
    python3 repo_ai_fingerprint.py /path/to/repo --json
    python3 repo_ai_fingerprint.py . --json | jq '.dependencies'
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from lib import output as lib_output

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".tox", "dist", "build"}

CLOUD_SDK = {
    "openai", "anthropic", "google-generativeai", "cohere",
    "pinecone-client", "voyageai", "azure-ai",
}
SELF_HOSTED = {
    "vllm", "transformers", "huggingface-hub", "autoawq", "chromadb",
    "qdrant-client", "pymilvus", "weaviate-client", "llama-cpp-python",
}
FRAMEWORK = {
    "langchain", "langgraph", "crewai", "pyautogen", "llama-index",
    "haystack", "autogen", "semantic-kernel", "guidance",
}
EMBEDDING = {
    "sentence-transformers", "fastembed", "text-embeddings-inference",
}

CONFIG_PATTERNS = [
    "config/rag.yaml", "config/safety.yaml", "config/models.yaml", "Modelfile",
]
CONFIG_GLOB_PATTERNS = [".env*"]

PROMPT_GLOB_PATTERNS = [
    "prompts/system.txt", "prompts/*.txt", "prompts/*.md",
    "**/*.prompt",
]


def _walk(root: Path):
    for p in root.rglob("*"):
        if any(skip in p.parts for skip in SKIP_DIRS):
            continue
        yield p


def _classify_dep(name: str) -> str:
    name_lower = name.lower()
    if name_lower in CLOUD_SDK:
        return "cloud_sdk"
    if name_lower in SELF_HOSTED:
        return "self_hosted"
    if name_lower in FRAMEWORK:
        return "framework"
    if name_lower in EMBEDDING:
        return "embedding"
    return "other"


def _parse_requirements_txt(path: Path) -> list[str]:
    deps = []
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # strip version specifiers
        name = re.split(r"[>=<!;\[\s]", line)[0].strip()
        if name:
            deps.append(name.lower())
    return deps


def _parse_pyproject_toml(path: Path) -> list[str]:
    text = path.read_text(errors="replace")
    deps: list[str] = []
    # crude line-by-line scan for the two common sections
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r'^\[project\.dependencies\]', stripped) or \
           re.match(r'^\[tool\.poetry\.dependencies\]', stripped):
            in_section = True
            continue
        if stripped.startswith("[") and in_section:
            in_section = False
        if in_section:
            # entries are either bare strings in a list or key = "version"
            m = re.match(r'^"?([A-Za-z0-9_\-]+)', stripped)
            if m:
                deps.append(m.group(1).lower())
    return deps


def _parse_package_json(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(errors="replace"))
    except (json.JSONDecodeError, OSError):
        return []
    deps: list[str] = []
    for section in ("dependencies", "devDependencies"):
        deps.extend(k.lower() for k in (data.get(section) or {}).keys())
    return deps


def _collect_dependencies(root: Path) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {
        "cloud_sdk": [], "self_hosted": [], "framework": [],
        "embedding": [], "other_ai": [],
    }
    all_ai = CLOUD_SDK | SELF_HOSTED | FRAMEWORK | EMBEDDING

    def add(names: list[str]) -> None:
        for name in names:
            cat = _classify_dep(name)
            if cat != "other":
                if name not in buckets[cat]:
                    buckets[cat].append(name)
            elif name in all_ai and name not in buckets["other_ai"]:
                buckets["other_ai"].append(name)

    for p in _walk(root):
        if not p.is_file():
            continue
        if p.name == "requirements.txt":
            add(_parse_requirements_txt(p))
        elif p.name == "pyproject.toml":
            add(_parse_pyproject_toml(p))
        elif p.name == "package.json":
            add(_parse_package_json(p))

    return buckets


def _collect_config_files(root: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[Path] = set()

    # exact relative paths
    for pattern in CONFIG_PATTERNS:
        candidate = root / pattern
        if candidate.exists() and candidate not in seen:
            seen.add(candidate)
            found.append({"path": str(candidate.relative_to(root)), "size": candidate.stat().st_size})

    # glob for .env*
    for p in root.glob(".env*"):
        if p.is_file() and p not in seen:
            seen.add(p)
            lines = p.read_text(errors="replace").splitlines()
            keys = []
            for line in lines:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    keys.append(line.split("=", 1)[0].strip())
                if len(keys) >= 5:
                    break
            found.append({
                "path": str(p.relative_to(root)),
                "size": p.stat().st_size,
                "sample_keys": keys,
            })

    return found


def _collect_prompt_files(root: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[Path] = set()

    for p in _walk(root):
        if not p.is_file():
            continue
        if p in seen:
            continue
        if p.suffix == ".prompt" or p.name == "Modelfile" or \
                p.name in ("system.txt",) or \
                (p.parent.name == "prompts" and p.suffix in (".txt", ".md")):
            seen.add(p)
            found.append({"path": str(p.relative_to(root)), "size": p.stat().st_size})

    return found


def analyze(root_str: str) -> dict[str, Any]:
    root = Path(root_str).resolve()
    return {
        "root": str(root),
        "dependencies": _collect_dependencies(root),
        "config_files": _collect_config_files(root),
        "prompt_files": _collect_prompt_files(root),
    }


def pretty(data: dict[str, Any]) -> None:
    lib_output.section(data["root"])

    print("\n  [dependencies]")
    deps = data["dependencies"]
    for cat, names in deps.items():
        if names:
            lib_output.kv(cat, ", ".join(names))

    print("\n  [config files]")
    configs = data["config_files"]
    if configs:
        for c in configs:
            line = f"    {c['path']}  ({c['size']} bytes)"
            if c.get("sample_keys"):
                line += f"  keys: {', '.join(c['sample_keys'])}"
            print(line)
    else:
        print("    (none found)")

    print("\n  [prompt files]")
    prompts = data["prompt_files"]
    if prompts:
        for p in prompts:
            print(f"    {p['path']}  ({p['size']} bytes)")
    else:
        print("    (none found)")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", help="Path to a repository checkout root")
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = analyze(args.path)
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
