"""Smoke test: every top-level script in scripts/ responds to --help."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"


def _discover_scripts() -> list[Path]:
    return sorted(
        p for p in SCRIPTS_DIR.rglob("*.py")
        if p.name != "__init__.py" and "__pycache__" not in p.parts
        and p.parent.name != "lib"
    )


@pytest.mark.parametrize("script", _discover_scripts(), ids=lambda p: p.name)
def test_help_exits_zero(script: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, (
        f"{script.name} --help exited {result.returncode}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "usage" in result.stdout.lower() or "usage" in result.stderr.lower()
