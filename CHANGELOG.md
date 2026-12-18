# Changelog

All notable changes to this project are documented in this file.

## [0.3.0] - 2026-12-17

### Added

- Added the `find-offset` subcommand to locate a marker value in leaked `%p`
  output, with `--arch 32|64`, `--json`, `@FILE` and stdin input.
- Exported `parse_leak` and `find_offsets` with support for 32-bit split
  marker pairs and stable slots for unparsable tokens.
- New regression tests for the parser, CLI, error paths and offset matching.

## [0.2.0] - 2026-12-17

### Added

- `--max-count N` planner guard: reject plans whose final printed byte count
  would exceed `N` (useful with `--piece 4` and large values).
- `--output json` for plan metadata and, with `--check`, structured
  verification results per target.
- Randomized plan/verify tests across both architectures, all piece sizes and
  widths, plus a 400-case simulator format-string fuzz loop.

### Changed

- The README documents JSON output, the planner guard, and simulator limits in
  more detail.

## [0.1.0] - 2026-12-16

### Added

- Plan builder for positional `%n`/`%hn`/`%hhn` payloads on 32-bit and 64-bit
  little-endian targets, with overlapping-write and range validation.
- Sparse simulated memory and printf-subset evaluator with `--check`
  verification, `repr`/`hex`/`raw` output modes, tests, CI, release workflow
  and MIT license.
