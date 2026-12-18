"""Tests for 0.3.0 features."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fmtforge.cli import main
from fmtforge.engine import EngineError, find_offsets, parse_leak


def test_v030_parse_leak_and_find_offsets() -> None:
    tokens = parse_leak("(nil) 0x1 0x41414141 0x7f, garbage")
    assert tokens == [None, 1, 0x41414141, 0x7F, None]
    assert find_offsets(tokens, 0x41414141) == [3]
    assert find_offsets(tokens, 0x41414141, arch=64) == [3]
    split = parse_leak("0x41414141 0x1 0x0")
    assert find_offsets(split, 0x0000000141414141, arch=32) == [1]
    assert find_offsets(split, 0x9999) == []
    with pytest.raises(EngineError):
        find_offsets(tokens, 1, arch=16)


def test_v030_find_offset_cli(tmp_path: Path, capsys) -> None:
    assert main(["find-offset", "(nil) 0x41414141 0x7f", "--marker", "0x41414141"]) == 0
    assert "offsets: 2" in capsys.readouterr().out
    assert main(["find-offset", "(nil) 0x41414141", "--marker", "0x41414141", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["offsets"] == [2] and payload["arch"] == 64
    leak = tmp_path / "leak.txt"
    leak.write_text("0x41414141 0x41414141\n", encoding="utf-8")
    assert main(["find-offset", "@" + str(leak), "--marker", "0x41414141"]) == 0
    assert "offsets: 1 2" in capsys.readouterr().out
    assert main(["find-offset", "@" + str(tmp_path / "missing.txt"), "--marker", "1"]) == 2
    capsys.readouterr()
    assert main(["find-offset", "0x1 0x2", "--marker", "0x99"]) == 1
    assert "no matching offset" in capsys.readouterr().out
    monkeypatch_data = "0x41414141"
    assert main(["find-offset", monkeypatch_data, "--marker", "0x41414141", "--arch", "32"]) == 0
    capsys.readouterr()
