import argparse
import io
import json
import sys

from scripts.recon.lib import output as lib_output


def _parse(*argv):
    p = argparse.ArgumentParser()
    lib_output.add_output_args(p)
    return p.parse_args(argv)


def test_emit_json_routes_to_json(capsys):
    args = _parse("--json")
    lib_output.emit(args, {"a": 1}, lambda d: print("PRETTY"))
    captured = capsys.readouterr()
    assert "PRETTY" not in captured.out
    assert json.loads(captured.out) == {"a": 1}


def test_emit_default_routes_to_pretty(capsys):
    args = _parse()
    lib_output.emit(args, {"a": 1}, lambda d: print(f"PRETTY:{d['a']}"))
    captured = capsys.readouterr()
    assert "PRETTY:1" in captured.out
