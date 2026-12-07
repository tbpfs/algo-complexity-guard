# Changelog

All notable changes to `algo-complexity-guard` will be documented in this file.

## [0.1.0] - 2026-12-07

### Added
- Zero-dependency Python 3.10+ static AST complexity linter (`ALG-001`..`ALG-007`) covering loops, comprehensions, scope-aware container type inference, divide-and-conquer/tree exclusions, inline `# algo-guard: ignore` pragmas, and 1-to-1 canonical tutorial deep links.
- Empirical Big-O scaling curve fitter (`fit_scaling_curve`) with log-log slope `alpha`, adjacent equivalent doubling ratios, semi-log `O(2^n)` detection, and constant-time jitter handling.
- Calibrated built-in reference benchmark suite (`run_builtin_benchmark`) with fresh per-repeat input construction outside timing and CLI-only isolated subprocess target benchmarker (`--target file.py:func`).
- Zero-dependency JSON-RPC 2.0 Stdio MCP server (`5` safe tools with sandboxed `algo_scan_path`, `512 KiB` source cap, and `1..20` repeats clamp).
- Machine-readable `specs/rules.json`, scale-aware `SKILL.md`, `AGENTS.md`, architecture SVG, and cross-platform CI (`ubuntu-latest` & `windows-latest`, Python `3.10` & `3.12`).
