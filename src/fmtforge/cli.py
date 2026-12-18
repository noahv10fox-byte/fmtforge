"""Command-line interface for fmtforge."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .engine import (
    SUPPORTED_PIECES,
    SUPPORTED_WIDTHS,
    EngineError,
    FormatPlan,
    WriteSpec,
    build_plan,
    find_offsets,
    parse_leak,
)
from .simulator import verify_payload


def _parse_int(text: str) -> int:
    try:
        return int(text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from exc


def _parse_write(text: str) -> WriteSpec:
    if "=" not in text:
        raise argparse.ArgumentTypeError(f"write must use ADDR=VALUE syntax, got {text!r}")
    address_text, value_text = text.split("=", 1)
    if not address_text or not value_text:
        raise argparse.ArgumentTypeError(f"write must use ADDR=VALUE syntax, got {text!r}")
    try:
        address = int(address_text, 0)
        value = int(value_text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"write must use integer ADDR=VALUE, got {text!r}"
        ) from exc
    return WriteSpec(address=address, value=value)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fmtforge",
        description="Generate guarded %n format-string payloads and simulate them offline.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser(
        "generate",
        help="generate a payload for one or more memory writes",
        description=(
            "Build a classic positional format-string payload. Each --write "
            "value is split into 16-bit pieces by default and written with %hn."
        ),
    )
    generate.add_argument(
        "--offset",
        type=_parse_int,
        required=True,
        help="stack argument index of the first packed address (1-based)",
    )
    generate.add_argument(
        "--write",
        dest="writes",
        type=_parse_write,
        action="append",
        required=True,
        metavar="ADDR=VALUE",
        help="target address and value, in decimal or 0x hex; repeatable",
    )
    generate.add_argument(
        "--arch",
        type=int,
        choices=(32, 64),
        default=64,
        help="pointer size of the target architecture (default: 64)",
    )
    generate.add_argument(
        "--width",
        type=int,
        choices=SUPPORTED_WIDTHS,
        default=4,
        help="number of value bytes written per target (default: 4)",
    )
    generate.add_argument(
        "--piece",
        type=int,
        choices=SUPPORTED_PIECES,
        default=2,
        help="bytes per %%n-family write: 1=%%hhn, 2=%%hn, 4=%%n (default: 2)",
    )
    generate.add_argument(
        "--output",
        choices=("repr", "hex", "raw", "json"),
        default="repr",
        help="payload output format (default: repr)",
    )
    generate.add_argument(
        "--max-count",
        type=_parse_int,
        default=None,
        metavar="N",
        help="reject plans that would print more than N bytes in total",
    )
    generate.add_argument(
        "--check",
        action="store_true",
        help="evaluate the payload on a simulated memory image and verify all writes",
    )

    find = subparsers.add_parser(
        "find-offset",
        help="find where a marker value lands in leaked %%p output",
        description="Locate argument offsets for a marker value in a leaked pointer list.",
    )
    find.add_argument("leak", help="leaked token list, @FILE or - for stdin")
    find.add_argument(
        "--marker", required=True, type=_parse_int, help="marker value in decimal or hex"
    )
    find.add_argument("--arch", type=int, choices=(32, 64), default=64, help="target pointer size")
    find.add_argument("--json", action="store_true", help="emit JSON")
    return parser


def _apply_width(writes: list[WriteSpec], width: int) -> tuple[WriteSpec, ...]:
    return tuple(
        WriteSpec(address=write.address, value=write.value, width=width) for write in writes
    )


def _render_report(plan: FormatPlan) -> list[str]:
    return [
        f"length = {len(plan.payload)} bytes",
        f"chunks = {len(plan.chunks)}",
        f"format = {plan.format_string}",
    ]


def _check_lines(
    payload: bytes, plan: FormatPlan, writes: Sequence[WriteSpec]
) -> tuple[bool, list[str]]:
    report = verify_payload(payload, plan, writes)
    if not report.ok:
        detail = report.error or "simulated writes do not match the request"
        return False, [f"check: FAILED ({detail})"]
    lines = ["check: OK"]
    for index, check in enumerate(report.checks):
        lines.append(
            f"target {index}: 0x{check.address:0{plan.arch // 4}x} "
            f"({check.width} bytes) = 0x{int.from_bytes(check.expected, 'little'):x}"
        )
    if report.simulation is not None:
        lines.append(f"printed_bytes = {report.simulation.output_count}")
        lines.append(f"write_events = {len(report.simulation.write_events)}")
    return True, lines


def _json_report(
    plan: FormatPlan,
    writes: Sequence[WriteSpec],
    check_lines: list[str],
) -> dict[str, object]:
    report = verify_payload(plan.payload, plan, writes) if check_lines else None
    data: dict[str, object] = {
        "arch": plan.arch,
        "offset": plan.offset,
        "piece": plan.piece,
        "pointer_size": plan.pointer_size,
        "specifier": plan.specifier,
        "length": len(plan.payload),
        "format_string": plan.format_string,
        "payload_hex": plan.payload.hex(),
        "chunks": [
            {
                "address": chunk.address,
                "value": chunk.value,
                "piece": chunk.piece,
                "write_index": chunk.write_index,
            }
            for chunk in plan.chunks
        ],
        "writes": [
            {"address": write.address, "value": write.value, "width": write.width}
            for write in writes
        ],
    }
    if report is not None:
        data["check"] = {
            "ok": report.ok,
            "error": report.error,
            "printed_bytes": (
                report.simulation.output_count if report.simulation is not None else None
            ),
            "write_events": (
                len(report.simulation.write_events) if report.simulation is not None else None
            ),
            "targets": [
                {
                    "address": check.address,
                    "width": check.width,
                    "expected": check.expected.hex(),
                    "actual": check.actual.hex(),
                    "ok": check.ok,
                }
                for check in report.checks
            ],
        }
    return data


def _run_generate(args: argparse.Namespace) -> int:
    writes = _apply_width(args.writes, args.width)
    try:
        plan = build_plan(
            writes,
            offset=args.offset,
            arch=args.arch,
            piece=args.piece,
            max_count=args.max_count,
        )
        valid = True
        check_lines: list[str] = []
        if args.check:
            if args.output == "raw":
                print("error: --check cannot be combined with --output raw", file=sys.stderr)
                return 2
            valid, check_lines = _check_lines(plan.payload, plan, writes)
    except EngineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not valid:
        if args.output == "json":
            print(json.dumps(_json_report(plan, writes, check_lines)))
        for line in check_lines:
            print(line, file=sys.stderr)
        return 1

    if args.output == "raw":
        sys.stdout.buffer.write(plan.payload)
        sys.stdout.buffer.flush()
        return 0

    if args.output == "json":
        print(json.dumps(_json_report(plan, writes, check_lines if args.check else []), indent=2))
        return 0

    if args.output == "hex":
        print(plan.payload.hex())
        if args.check:
            print("\n".join(check_lines), file=sys.stderr)
        return 0

    print(f"payload = {plan.payload!r}")
    for line in _render_report(plan):
        print(line)
    if args.check:
        for line in check_lines:
            print(line)
    return 0


def _run_find_offset(args: argparse.Namespace) -> int:
    source = args.leak
    if source == "-":
        buffer = getattr(sys.stdin, "buffer", None)
        text = (
            buffer.read().decode("utf-8", errors="replace")
            if buffer is not None
            else sys.stdin.read()
        )
    elif source.startswith("@"):
        try:
            text = Path(source[1:]).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"error: cannot read {source[1:]}: {exc.strerror or exc}", file=sys.stderr)
            return 2
    else:
        text = source
    tokens = parse_leak(text)
    try:
        offsets = find_offsets(tokens, args.marker, arch=args.arch)
    except EngineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(
            json.dumps(
                {
                    "marker": f"0x{args.marker:x}",
                    "arch": args.arch,
                    "token_count": len(tokens),
                    "offsets": offsets,
                }
            )
        )
    elif offsets:
        print("offsets: " + " ".join(str(offset) for offset in offsets))
    else:
        print("no matching offset found")
    return 0 if offsets else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "generate":
        return _run_generate(args)
    if args.command == "find-offset":
        return _run_find_offset(args)
    parser.error("unknown command")  # pragma: no cover - argparse enforces choices
    return 2
