# Changelog

All notable changes to this project are documented in this file.

## [0.1.0] - 2026-12-16

### Added

- `fmtforge generate` command that builds positional format-string payloads
  with `%hhn`, `%hn` or `%n` writes for 32-bit and 64-bit pointer layouts.
- Offset calculation for split write pieces, stack argument indexes and
  printed-byte padding.
- Validation for overlapping targets, values wider than the requested width
  and out-of-range addresses.
- `--check` mode that evaluates the payload on a sparse simulated memory and
  confirms every target contains the requested value.
- Output modes `repr`, `hex` and `raw`.
- Tests for payload planning, simulation, tampered payloads and CLI errors.
- CI, tag-driven release workflow and MIT license.
