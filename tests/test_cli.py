from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from fmtforge.cli import main
from fmtforge.engine import WriteSpec, build_plan

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cli_generate_with_check(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "generate",
            "--offset",
            "6",
            "--write",
            "0x404060=0x41424344",
            "--check",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "payload = b'"
    assert "length = 38 bytes" in out
    assert "chunks = 2" in out
    assert "format = %16706c%6$hn%514c%7$hn" in out
    assert "check: OK" in out
    assert "target 0: 0x0000000000404060 (4 bytes) = 0x41424344" in out
    assert "printed_bytes = 17220" in out
    assert "write_events = 2" in out


def test_cli_hex_output_and_check_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "generate",
                "--offset",
                "1",
                "--write",
                "0x1000=0x0000002a",
                "--width",
                "4",
                "--output",
                "hex",
                "--check",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    plan = build_plan([WriteSpec(0x1000, 0x2A, width=4)], offset=1)
    assert captured.out.strip() == plan.payload.hex()
    assert "check: OK" in captured.err


def test_cli_hex_output_without_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "generate",
                "--offset",
                "1",
                "--write",
                "0x1000=0x2a",
                "--width",
                "4",
                "--output",
                "hex",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    plan = build_plan([WriteSpec(0x1000, 0x2A, width=4)], offset=1)
    assert captured.out == plan.payload.hex() + "\n"
    assert captured.err == ""


def test_cli_raw_output_is_exact_bytes() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "fmtforge",
            "generate",
            "--offset",
            "4",
            "--write",
            "0x2000=0x11223344",
            "--width",
            "4",
            "--piece",
            "1",
            "--output",
            "raw",
        ],
        check=False,
        capture_output=True,
        env=env,
    )
    assert result.returncode == 0
    plan = build_plan([WriteSpec(0x2000, 0x11223344, width=4)], offset=4, piece=1)
    assert result.stdout == plan.payload
    assert result.stderr == b""


def test_cli_raw_with_check_rejected() -> None:
    code = main(
        [
            "generate",
            "--offset",
            "1",
            "--write",
            "0x1000=1",
            "--output",
            "raw",
            "--check",
        ]
    )
    assert code == 2


def test_cli_engine_error_returns_two(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["generate", "--offset", "0", "--write", "0x1000=1"])
    assert code == 2
    assert "error: offset must be at least 1" in capsys.readouterr().err


def test_cli_multiple_writes_and_32bit(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        [
            "generate",
            "--offset",
            "2",
            "--write",
            "0x1000=0x41424344",
            "--write",
            "0x1010=0x55667788",
            "--arch",
            "32",
            "--check",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "check: OK" in out
    assert "target 1: 0x00001010" in out


def test_cli_invalid_write_syntax() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["generate", "--offset", "1", "--write", "0x1000"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["generate", "--offset", "1", "--write", "0x1000=zz"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["generate", "--offset", "1", "--write", "=1"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["generate", "--offset", "notanumber", "--write", "0x1000=1"])
    assert exc.value.code == 2


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "fmtforge 0.2.0"


def test_cli_missing_command() -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_cli_json_output_with_check(capsys: pytest.CaptureFixture[str]) -> None:
    import json

    code = main(
        [
            "generate",
            "--offset",
            "6",
            "--write",
            "0x404060=0x41424344",
            "--output",
            "json",
            "--check",
        ]
    )
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["arch"] == 64
    assert data["specifier"] == "%hn"
    assert data["length"] == 38
    assert data["payload_hex"].startswith("62404000000000006040400000000000")
    assert data["check"]["ok"] is True
    assert data["check"]["printed_bytes"] == 17220
    assert data["check"]["write_events"] == 2
    assert data["check"]["targets"][0]["expected"] == "44434241"
    assert data["chunks"][0]["value"] == 0x4142

    plain = main(["generate", "--offset", "1", "--write", "0x1000=0x2a", "--output", "json"])
    assert plain == 0
    plain_data = json.loads(capsys.readouterr().out)
    assert "check" not in plain_data
    assert plain_data["format_string"]


def test_cli_max_count_and_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["generate", "--offset", "1", "--write", "0x1000=0x41424344", "--max-count", "10"])
        == 2
    )
    assert "above max_count 10" in capsys.readouterr().err
    assert (
        main(
            ["generate", "--offset", "1", "--write", "0x1000=0x2a", "--max-count", "42", "--check"]
        )
        == 0
    )
    assert "check: OK" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "fmtforge 0.2.0"
