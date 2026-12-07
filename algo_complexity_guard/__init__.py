"""algo-complexity-guard: AST algorithmic complexity linter & empirical Big-O benchmarker."""

from __future__ import annotations

from .bench import (
    CurveFitResult,
    fit_scaling_curve,
    run_builtin_benchmark,
    run_target_benchmark,
)
from .rules import (
    RULES,
    RULES_BY_ID,
    SUPPORTED_LOCALES,
    RuleSpec,
    export_rules_json,
    normalize_locale,
)
from .scanner import Finding, scan_path, scan_source, scan_source_report

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "CurveFitResult",
    "Finding",
    "RULES",
    "RULES_BY_ID",
    "RuleSpec",
    "SUPPORTED_LOCALES",
    "export_rules_json",
    "fit_scaling_curve",
    "normalize_locale",
    "run_builtin_benchmark",
    "run_target_benchmark",
    "scan_path",
    "scan_source",
    "scan_source_report",
]
