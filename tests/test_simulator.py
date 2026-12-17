from __future__ import annotations

import pytest

from fmtforge.engine import WriteSpec, build_plan
from fmtforge.simulator import (
    MemoryFault,
    SimMemory,
    SimulationError,
    simulate,
    verify_payload,
)


def test_sim_memory_sparse_defaults_and_writes() -> None:
    memory = SimMemory(fill=0xFF)
    assert memory.read(0x1000, 3) == b"\xff\xff\xff"
    memory.write(0x1000, b"\x01\x02")
    assert memory.read(0x0FFF, 4) == b"\xff\x01\x02\xff"
    with pytest.raises(ValueError, match="fill"):
        SimMemory(256)
    with pytest.raises(MemoryFault):
        memory.write(-1, b"\x00")
    with pytest.raises(MemoryFault):
        memory.read(-1, 1)
    with pytest.raises(MemoryFault):
        memory.read(0, -1)


def test_simulate_and_verify_single_write() -> None:
    writes = [WriteSpec(0x404060, 0x41424344, width=4)]
    plan = build_plan(writes, offset=6)
    report = verify_payload(plan.payload, plan, writes)

    assert report.ok
    assert report.error is None
    assert report.simulation is not None
    assert report.simulation.output_count == 0x4344
    assert len(report.simulation.write_events) == 2
    assert report.simulation.memory.read(0x404060, 4) == b"\x44\x43\x42\x41"
    assert all(check.ok for check in report.checks)
    assert report.checks[0].expected == b"\x44\x43\x42\x41"


def test_verify_wide_and_piece_one() -> None:
    writes = [WriteSpec(0x5000, 0x1122334455667788, width=8)]
    plan = build_plan(writes, offset=2)
    report = verify_payload(plan.payload, plan, writes)
    assert report.ok
    assert report.simulation is not None
    assert report.simulation.memory.read(0x5000, 8) == bytes.fromhex("8877665544332211")

    hhn_writes = [WriteSpec(0x6000, 0xAABBCCDD, width=4)]
    hhn_plan = build_plan(hhn_writes, offset=1, piece=1)
    hhn_report = verify_payload(hhn_plan.payload, hhn_plan, hhn_writes)
    assert hhn_report.ok
    assert hhn_report.simulation is not None
    assert hhn_report.simulation.memory.read(0x6000, 4) == b"\xdd\xcc\xbb\xaa"
    assert hhn_report.simulation.output_count == 0xDD


def test_verify_piece_four_and_zero_value() -> None:
    writes = [WriteSpec(0x7000, 0, width=4), WriteSpec(0x7004, 5, width=4)]
    plan = build_plan(writes, offset=4, piece=4)
    report = verify_payload(plan.payload, plan, writes)
    assert report.ok
    assert report.simulation is not None
    assert report.simulation.memory.read(0x7000, 8) == b"\x00\x00\x00\x00\x05\x00\x00\x00"


def test_verify_multiple_writes_32bit() -> None:
    writes = [
        WriteSpec(0x0804A000, 0xCAFEBABE, width=4),
        WriteSpec(0x0804A010, 0x00000000, width=4),
    ]
    plan = build_plan(writes, offset=8, arch=32)
    report = verify_payload(plan.payload, plan, writes)
    assert report.ok
    assert report.simulation is not None
    assert report.simulation.memory.read(0x0804A000, 4) == bytes.fromhex("bebafeca")
    assert report.simulation.memory.read(0x0804A010, 4) == b"\x00\x00\x00\x00"


def test_simulate_handles_literal_percent_and_plain_c() -> None:
    writes = [WriteSpec(0x8000, 1, width=1)]
    plan = build_plan(writes, offset=1, piece=1)
    header = len(plan.chunks) * plan.pointer_size
    payload = plan.payload[:header] + b"AB%%%c%1$hhn"
    result = simulate(payload, plan)
    assert result.output_count == 4
    assert result.memory.read(0x8000, 1) == b"\x04"


def test_tampered_payload_detected() -> None:
    writes = [WriteSpec(0x404060, 0x41424344, width=4)]
    plan = build_plan(writes, offset=6)
    tampered = plan.payload.replace(b"%16706c", b"%16705c")
    report = verify_payload(tampered, plan, writes)
    assert not report.ok
    assert report.error is None
    assert report.checks[0].ok is False
    assert any(not check.ok for check in report.checks)


def test_tampered_format_string_error_is_reported() -> None:
    writes = [WriteSpec(0x404060, 1, width=4)]
    plan = build_plan(writes, offset=6)
    header = len(plan.chunks) * plan.pointer_size
    report = verify_payload(plan.payload[:header] + b"%6$ln", plan, writes)
    assert not report.ok
    assert report.checks == ()
    assert report.simulation is None
    assert report.error is not None
    assert "unsupported" in report.error


def test_truncated_payload_error() -> None:
    writes = [WriteSpec(0x404060, 1, width=4)]
    plan = build_plan(writes, offset=6)
    with pytest.raises(SimulationError, match="shorter"):
        simulate(b"\x00", plan)


def test_argument_index_outside_table() -> None:
    writes = [WriteSpec(0x404060, 1, width=1)]
    plan = build_plan(writes, offset=10, piece=1)
    header = len(plan.chunks) * plan.pointer_size
    with pytest.raises(SimulationError, match="outside the address table"):
        simulate(plan.payload[:header] + b"%9$hhn", plan)
    with pytest.raises(SimulationError, match="outside the address table"):
        simulate(plan.payload[:header] + b"%11$hhn", plan)


def test_invalid_conversions() -> None:
    writes = [WriteSpec(0x404060, 1, width=1)]
    plan = build_plan(writes, offset=1, piece=1)
    header = len(plan.chunks) * plan.pointer_size
    for fmt in (b"%q", b"%0c", b"%"):
        with pytest.raises(SimulationError):
            simulate(plan.payload[:header] + fmt, plan)


def test_randomized_plans_always_verify() -> None:
    import random

    rng = random.Random(2026)
    for _ in range(120):
        arch = rng.choice([32, 64])
        piece = rng.choice([1, 2, 4])
        widths = [w for w in (1, 2, 4, 8) if w % piece == 0]
        width = rng.choice(widths)
        count = rng.randint(1, 3)
        base = rng.randrange(0x1000, 0x70000, 0x20)
        writes = []
        for index in range(count):
            address = base + index * 0x10
            value = rng.randrange(0, 1 << (8 * width))
            writes.append(WriteSpec(address, value, width))
        plan = build_plan(writes, offset=rng.randint(1, 20), arch=arch, piece=piece)
        report = verify_payload(plan.payload, plan, writes)
        assert report.ok, (writes, arch, piece)


def test_fuzz_simulator_format_strings() -> None:
    import random

    writes = [WriteSpec(0x4000, 0x41424344, width=4)]
    plan = build_plan(writes, offset=2)
    header = len(plan.chunks) * plan.pointer_size
    rng = random.Random(99)
    alphabet = "%hnc$0123456789q$AB\x00"
    for _ in range(400):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        try:
            result = simulate(plan.payload[:header] + text.encode("latin-1"), plan)
        except SimulationError:
            continue
        assert result.output_count >= 0
