from __future__ import annotations

import struct

import pytest

from fmtforge.engine import (
    Chunk,
    EngineError,
    WriteSpec,
    build_plan,
    pointer_size,
    validate_writes,
)


def test_pointer_size() -> None:
    assert pointer_size(32) == 4
    assert pointer_size(64) == 8
    with pytest.raises(EngineError, match="unsupported architecture"):
        pointer_size(16)


def test_build_plan_sorts_pieces_and_calculates_offsets() -> None:
    writes = [WriteSpec(address=0x404060, value=0x41424344, width=4)]
    plan = build_plan(writes, offset=6, arch=64, piece=2)

    assert plan.pointer_size == 8
    assert plan.specifier == "%hn"
    assert plan.chunks == (
        Chunk(address=0x404062, value=0x4142, piece=2, write_index=0),
        Chunk(address=0x404060, value=0x4344, piece=2, write_index=0),
    )
    table = struct.pack("<QQ", 0x404062, 0x404060)
    assert plan.payload == table + b"%16706c%6$hn%514c%7$hn"
    assert plan.format_string == "%16706c%6$hn%514c%7$hn"


def test_build_plan_zero_value_needs_no_padding() -> None:
    plan = build_plan([WriteSpec(0x1000, 0, width=4)], offset=1)
    assert plan.payload[16:] == b"%1$hn%2$hn"
    assert len(plan.chunks) == 2


def test_build_plan_wide_value_uses_four_chunks() -> None:
    value = 0x1122334455667788
    plan = build_plan([WriteSpec(0x600000, value, width=8)], offset=10)
    assert [(c.address, c.value) for c in plan.chunks] == [
        (0x600006, 0x1122),
        (0x600004, 0x3344),
        (0x600002, 0x5566),
        (0x600000, 0x7788),
    ]
    assert "%10$hn" in plan.format_string
    assert "%13$hn" in plan.format_string


def test_build_plan_piece_one_and_four() -> None:
    hhn = build_plan([WriteSpec(0x2000, 0xAABBCCDD, width=4)], offset=3, piece=1)
    assert hhn.specifier == "%hhn"
    assert hhn.chunks[0].value == 0xAA
    assert hhn.chunks[-1].value == 0xDD
    assert "%3$hhn" in hhn.format_string

    n = build_plan([WriteSpec(0x2000, 5, width=4)], offset=3, piece=4)
    assert n.specifier == "%n"
    assert n.format_string == "%5c%3$n"


def test_build_plan_32_bit_address_table() -> None:
    plan = build_plan([WriteSpec(0x08048000, 0x1234, width=4)], offset=2, arch=32)
    assert plan.pointer_size == 4
    table = struct.pack("<II", 0x08048002, 0x08048000)
    assert plan.payload.startswith(table)
    assert plan.payload[len(table) :] == b"%2$hn%4660c%3$hn"


def test_build_plan_multiple_writes() -> None:
    writes = [
        WriteSpec(0x3000, 0x00000041, width=4),
        WriteSpec(0x3010, 0x00004242, width=4),
    ]
    plan = build_plan(writes, offset=5)
    values = [chunk.value for chunk in plan.chunks]
    assert values == sorted(values)
    assert [chunk.address for chunk in plan.chunks] == [0x3002, 0x3012, 0x3000, 0x3010]
    assert plan.format_string.endswith("%8$hn")


def test_validation_errors() -> None:
    with pytest.raises(EngineError, match="at least one"):
        build_plan([], offset=1)
    with pytest.raises(EngineError, match="offset must be at least 1"):
        build_plan([WriteSpec(0x1000, 1)], offset=0)
    with pytest.raises(EngineError, match="piece must be one of"):
        build_plan([WriteSpec(0x1000, 1)], offset=1, piece=3)
    with pytest.raises(EngineError, match="not a multiple"):
        build_plan([WriteSpec(0x1000, 1, width=2)], offset=1, piece=4)
    with pytest.raises(EngineError, match="does not fit"):
        build_plan([WriteSpec(0x1000, 1 << 32, width=4)], offset=1)
    with pytest.raises(EngineError, match="width must be one of"):
        build_plan([WriteSpec(0x1000, 1, width=3)], offset=1)
    with pytest.raises(EngineError, match="negative"):
        build_plan([WriteSpec(-1, 1, width=4)], offset=1)
    with pytest.raises(EngineError, match="negative"):
        build_plan([WriteSpec(1, -1, width=4)], offset=1)
    with pytest.raises(EngineError, match="exceeds"):
        build_plan([WriteSpec(0xFFFFFFFE, 1, width=4)], offset=1, arch=32)
    with pytest.raises(EngineError, match="integer"):
        build_plan([WriteSpec("x", 1, width=4)], offset=1)  # type: ignore[arg-type]
    with pytest.raises(EngineError, match="integer"):
        validate_writes([WriteSpec(True, 1, width=4)])


def test_overlapping_writes_rejected() -> None:
    with pytest.raises(EngineError, match="overlapping writes"):
        validate_writes(
            [
                WriteSpec(0x1004, 1, width=4),
                WriteSpec(0x1000, 2, width=8),
            ]
        )


def test_adjacent_writes_allowed() -> None:
    validate_writes([WriteSpec(0x1000, 1, width=4), WriteSpec(0x1004, 2, width=4)])


def test_max_count_limits_printed_bytes() -> None:
    writes = [WriteSpec(0x1000, 0x41424344, width=4)]
    with pytest.raises(EngineError, match="above max_count 100"):
        build_plan(writes, offset=1, max_count=100)
    plan = build_plan(writes, offset=1, max_count=0x4344)
    assert plan.chunks[-1].value == 0x4344
    with pytest.raises(EngineError, match="max_count must be at least 1"):
        build_plan(writes, offset=1, max_count=0)
    with pytest.raises(EngineError, match="integer"):
        build_plan(writes, offset=1, max_count=True)


def test_large_piece_and_address_space_edges() -> None:
    plan = build_plan([WriteSpec(0xFFFFFFFE, 1, width=2)], offset=1, arch=32, piece=2)
    assert plan.chunks[0].address == 0xFFFFFFFE
    with pytest.raises(EngineError, match="exceeds"):
        build_plan([WriteSpec(0xFFFFFFFF, 1, width=2)], offset=1, arch=32, piece=2)
    with pytest.raises(EngineError, match="does not fit"):
        build_plan([WriteSpec(0x1000, 0x1FF, width=1)], offset=1, piece=1)
