"""Sparse simulated memory and a small printf subset evaluator."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .engine import FormatPlan, WriteSpec


class SimulationError(ValueError):
    """Raised when the payload cannot be evaluated by the simulator."""


class MemoryFault(SimulationError):
    """Raised for invalid simulated memory accesses."""


@dataclass(frozen=True)
class WriteEvent:
    """One memory write performed while evaluating the format string."""

    argument_index: int
    address: int
    size: int
    value: int


@dataclass(frozen=True)
class SimulationResult:
    """Final state and write log from evaluating a payload."""

    output_count: int
    write_events: tuple[WriteEvent, ...]
    memory: SimMemory


@dataclass(frozen=True)
class TargetCheck:
    """Comparison of one requested write with the simulated memory."""

    address: int
    width: int
    expected: bytes
    actual: bytes
    ok: bool


@dataclass(frozen=True)
class VerificationReport:
    """Result of checking a payload against a simulated memory image."""

    ok: bool
    checks: tuple[TargetCheck, ...]
    simulation: SimulationResult | None
    error: str | None = None


class SimMemory:
    """A sparse byte-addressed memory filled with a known byte pattern."""

    def __init__(self, fill: int = 0xAA) -> None:
        if not 0 <= fill <= 0xFF:
            raise ValueError("fill must fit in one byte")
        self._fill = fill
        self._cells: dict[int, int] = {}

    def write(self, address: int, data: bytes) -> None:
        if address < 0:
            raise MemoryFault(f"negative memory address: {address}")
        for index, byte in enumerate(data):
            self._cells[address + index] = byte

    def read(self, address: int, size: int) -> bytes:
        if address < 0 or size < 0:
            raise MemoryFault("read address and size must not be negative")
        return bytes(self._cells.get(address + index, self._fill) for index in range(size))


def _parse_decimal(text: str, position: int) -> tuple[int | None, int]:
    end = position
    while end < len(text) and text[end].isdigit():
        end += 1
    if end == position:
        return None, position
    return int(text[position:end]), end


def _simulate_format(
    format_string: str,
    offset: int,
    addresses: tuple[int, ...],
) -> SimulationResult:
    memory = SimMemory()
    events: list[WriteEvent] = []
    count = 0
    index = 0
    length = len(format_string)

    def resolve(argument_index: int) -> int:
        slot = argument_index - offset
        if argument_index < 1 or slot < 0 or slot >= len(addresses):
            raise SimulationError(
                f"argument {argument_index} is outside the address table "
                f"(offset {offset}, entries {len(addresses)})"
            )
        return addresses[slot]

    while index < length:
        char = format_string[index]
        if char != "%":
            count += 1
            index += 1
            continue
        if index + 1 < length and format_string[index + 1] == "%":
            count += 1
            index += 2
            continue

        number, end = _parse_decimal(format_string, index + 1)
        if number is not None and end < length and format_string[end] == "$":
            argument_index = number
            cursor = end + 1
            if format_string.startswith("hhn", cursor):
                size = 1
                cursor += 3
            elif format_string.startswith("hn", cursor):
                size = 2
                cursor += 2
            elif cursor < length and format_string[cursor] == "n":
                size = 4
                cursor += 1
            else:
                raise SimulationError(f"unsupported positional conversion at offset {index}")
            address = resolve(argument_index)
            value = count & ((1 << (8 * size)) - 1)
            memory.write(address, value.to_bytes(size, "little"))
            events.append(
                WriteEvent(
                    argument_index=argument_index,
                    address=address,
                    size=size,
                    value=value,
                )
            )
            index = cursor
            continue

        width: int
        if number is None:
            if end >= length or format_string[end] != "c":
                raise SimulationError(f"unsupported conversion at offset {index}")
            width = 1
            cursor = end + 1
        else:
            if end >= length or format_string[end] != "c":
                raise SimulationError(f"unsupported conversion at offset {index}")
            width = number
            cursor = end + 1
        if width < 1:
            raise SimulationError("field width for %c must be at least 1")
        count += width
        index = cursor

    return SimulationResult(
        output_count=count,
        write_events=tuple(events),
        memory=memory,
    )


def simulate(payload: bytes, plan: FormatPlan) -> SimulationResult:
    """Evaluate a payload using the address table described by ``plan``."""

    header_length = len(plan.chunks) * plan.pointer_size
    if len(payload) < header_length:
        raise SimulationError("payload is shorter than its address table")
    addresses = tuple(
        int.from_bytes(
            payload[index * plan.pointer_size : (index + 1) * plan.pointer_size],
            "little",
        )
        for index in range(len(plan.chunks))
    )
    try:
        format_string = payload[header_length:].decode("latin-1")
    except UnicodeDecodeError as exc:  # pragma: no cover - latin-1 decodes all bytes
        raise SimulationError("payload format string is not decodable") from exc
    return _simulate_format(format_string, plan.offset, addresses)


def verify_payload(
    payload: bytes, plan: FormatPlan, writes: Sequence[WriteSpec]
) -> VerificationReport:
    """Check that evaluating ``payload`` performs every requested write."""

    try:
        simulation = simulate(payload, plan)
    except SimulationError as exc:
        return VerificationReport(
            ok=False,
            checks=(),
            simulation=None,
            error=str(exc),
        )

    checks: list[TargetCheck] = []
    for write in writes:
        expected = write.value.to_bytes(write.width, "little")
        actual = simulation.memory.read(write.address, write.width)
        checks.append(
            TargetCheck(
                address=write.address,
                width=write.width,
                expected=expected,
                actual=actual,
                ok=actual == expected,
            )
        )
    return VerificationReport(
        ok=bool(checks) and all(check.ok for check in checks),
        checks=tuple(checks),
        simulation=simulation,
        error=None,
    )
