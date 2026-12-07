"""Command-line interface for algo-complexity-guard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from .bench import fit_scaling_curve, run_builtin_benchmark, run_target_benchmark
from .mcp_server import run_stdio_server
from .rules import RULES, normalize_locale
from .scanner import scan_path, scan_source_report

EXIT_OK = 0
EXIT_FINDINGS_OR_TIMEOUT = 1
EXIT_USAGE_OR_ERROR = 2


def _reconfigure_text_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            reconf(encoding="utf-8", errors="replace")


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON output",
    )
    common.add_argument(
        "--locale",
        default=argparse.SUPPRESS,
        help="Target tutorial link locale (en, zh-TW, zh-CN)",
    )

    parser = argparse.ArgumentParser(
        prog="algo-complexity-guard",
        description="Zero-dependency Python AST algorithmic complexity linter & empirical Big-O benchmarker.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=False,
        help="Emit machine-readable JSON output",
    )
    parser.add_argument(
        "--locale",
        default="en",
        help="Target tutorial link locale (en, zh-TW, zh-CN)",
    )

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser(
        "scan",
        parents=[common],
        help="Scan a Python file, directory, or stdin for complexity anti-patterns",
    )
    p_scan.add_argument("path", nargs="?", default=None, help="File or directory path to scan")
    p_scan.add_argument("--stdin", dest="read_stdin", action="store_true", help="Read Python source from stdin")
    p_scan.add_argument("--min-confidence", default="medium", choices=["medium", "high"], help="Minimum finding confidence")
    p_scan.add_argument("--disable", action="append", default=[], metavar="ALG-XXX", help="Rule ID to disable (repeatable)")
    p_scan.add_argument("--exit-zero", action="store_true", help="Return exit code 0 even when findings exist")

    sub.add_parser(
        "rules",
        parents=[common],
        help="List all ALG-001..ALG-007 rules and canonical learn URLs",
    )

    p_bench = sub.add_parser(
        "bench",
        parents=[common],
        help="Run built-in benchmark suite or time an explicit local file.py:func target",
    )
    p_bench.add_argument("--suite", default="all", help="Rule ID (ALG-001..ALG-007) or 'all'")
    p_bench.add_argument("--repeats", type=int, default=3, help="Benchmark repetitions per size (1..20)")
    p_bench.add_argument("--target", default=None, metavar="FILE.PY:FUNC", help="Explicit target file.py:func (CLI-only)")
    p_bench.add_argument("--input-kind", default="int_list", choices=["int_list", "sorted_list", "pairs", "int_n"], help="Input generator for --target")
    p_bench.add_argument("--sizes", default="1000,2000,4000", help="Comma-separated positive sizes for --target")
    p_bench.add_argument("--timeout", type=int, default=10, help="Subprocess timeout seconds for --target")

    p_fit = sub.add_parser(
        "fit",
        parents=[common],
        help="Fit empirical Big-O scaling curve from comma-separated n:ms samples",
    )
    p_fit.add_argument(
        "--samples",
        required=True,
        help="Comma-separated n:ms pairs (e.g. 100:0.2,200:0.8,400:3.2)",
    )

    p_mcp = sub.add_parser(
        "mcp",
        parents=[common],
        help="Start newline-delimited JSON-RPC 2.0 Stdio MCP server",
    )
    p_mcp.add_argument("--allowed-root", default=None, help="Sandbox root directory for algo_scan_path")

    return parser


def _parse_samples_arg(raw: str) -> list[tuple[int, float]]:
    pairs: list[tuple[int, float]] = []
    for chunk in raw.split(","):
        part = chunk.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"Invalid sample '{part}': expected n:time_ms format.")
        n_s, t_s = part.split(":", 1)
        try:
            n_val = int(n_s.strip())
            t_val = float(t_s.strip())
        except ValueError as exc:
            raise ValueError(f"Invalid numeric sample '{part}'.") from exc
        pairs.append((n_val, t_val))
    return pairs


def _print_human(cmd: str, payload: dict[str, Any]) -> None:
    if cmd == "scan":
        print(
            f"Scanned {payload['files_scanned']} file(s): "
            f"{payload['finding_count']} finding(s), {len(payload['parse_errors'])} parse error(s)."
        )
        for f in payload["findings"]:
            print(
                f"  [{f['confidence'].upper()}] {f['rule_id']} {f['file']}:{f['line']}:{f['col']} "
                f"({f['symbol']}) -> {f['message']}"
            )
            print(f"       fix: {f['fix_hint']}")
            print(f"       guide: {f['learn_url']}")
        for err in payload["parse_errors"]:
            print(f"  [PARSE_ERROR] {err['file']}: {err['error']}")
        return

    if cmd == "rules":
        print(f"=== algo-complexity-guard rules ({payload['locale']}) ===")
        for r in payload["rules"]:
            print(f"{r['rule_id']} ({r['bad_complexity']} -> {r['good_complexity']}) [{r['chapter']}] {r['title']}")
            print(f"  guide: {r['learn_url']}")
        return

    if cmd == "bench":
        if "results" in payload:
            print(f"=== Built-in Benchmark Suite (repeats={payload['repeats']}) ===")
            for row in payload["results"]:
                print(
                    f"{row['rule_id']} @ n={row['max_n']}: "
                    f"naive={row['naive_ms']:.3f} ms ({row['naive_fit']['estimated_class']}) | "
                    f"opt={row['optimized_ms']:.3f} ms ({row['optimized_fit']['estimated_class']}) | "
                    f"speedup={row['speedup_x']}x"
                )
        else:
            if not payload["ok"]:
                print(f"[BENCH FAILED] {payload['target']}: {payload['error']}")
            else:
                fit = payload["fit"]
                print(
                    f"=== Target {payload['target']} ===\n"
                    f"  class={fit['estimated_class']} alpha={fit['slope_alpha']} "
                    f"ratios={fit['doubling_ratios']} reliable={fit['reliable']} ({fit['note']})"
                )
        return

    if cmd == "fit":
        print(
            f"class={payload['estimated_class']} alpha={payload['slope_alpha']} "
            f"ratios={payload['doubling_ratios']} reliable={payload['reliable']} ({payload['note']})"
        )


def run_cli(argv: Sequence[str] | None = None) -> int:
    """Execute CLI subcommand and return POSIX exit code."""
    parser = _build_parser()
    ns = parser.parse_args(argv)

    if ns.cmd == "mcp":
        root = Path(ns.allowed_root).resolve() if ns.allowed_root else None
        run_stdio_server(allowed_root=root)
        return EXIT_OK

    _reconfigure_text_streams()

    def _emit(payload: dict[str, Any]) -> None:
        if ns.json_output:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _print_human(ns.cmd, payload)

    def _emit_error(exc: Exception) -> None:
        if ns.json_output:
            print(
                json.dumps(
                    {"ok": False, "error_type": type(exc).__name__, "message": str(exc)},
                    ensure_ascii=False,
                    indent=2,
                ),
                file=sys.stderr,
            )
        else:
            print(f"[ERROR:{type(exc).__name__}] {exc}", file=sys.stderr)

    try:
        locale = normalize_locale(ns.locale)

        if ns.cmd == "rules":
            _emit(
                {
                    "ok": True,
                    "locale": locale,
                    "rules": [r.to_dict(locale) for r in RULES],
                }
            )
            return EXIT_OK

        if ns.cmd == "scan":
            if ns.read_stdin:
                src = sys.stdin.read()
                rep = scan_source_report(
                    src,
                    filename="<stdin>",
                    min_confidence=ns.min_confidence,
                    disabled_rules=ns.disable,
                    locale=locale,
                )
                findings = [f.to_dict() for f in rep["findings"]]
                parse_errors = (
                    [{"file": "<stdin>", "error": str(rep["parse_error"])}]
                    if not rep["ok"]
                    else []
                )
                payload = {
                    "ok": rep["ok"] and len(findings) == 0,
                    "files_scanned": 1,
                    "finding_count": len(findings),
                    "findings": findings,
                    "parse_errors": parse_errors,
                    "skipped_files": [],
                    "min_confidence": ns.min_confidence,
                    "locale": locale,
                }
                _emit(payload)
                if parse_errors:
                    return EXIT_USAGE_OR_ERROR
                if findings and not ns.exit_zero:
                    return EXIT_FINDINGS_OR_TIMEOUT
                return EXIT_OK

            if not ns.path:
                raise ValueError("Provide a path to scan or pass --stdin.")
            payload = scan_path(
                Path(ns.path),
                min_confidence=ns.min_confidence,
                disabled_rules=ns.disable,
                locale=locale,
            )
            _emit(payload)
            if payload["parse_errors"]:
                return EXIT_USAGE_OR_ERROR
            if payload["finding_count"] > 0 and not ns.exit_zero:
                return EXIT_FINDINGS_OR_TIMEOUT
            return EXIT_OK

        if ns.cmd == "bench":
            if ns.target:
                if ":" not in ns.target:
                    raise ValueError("--target must have FILE.PY:FUNC format.")
                fpath_s, func_name = ns.target.rsplit(":", 1)
                sizes = [int(s.strip()) for s in ns.sizes.split(",") if s.strip()]
                res = run_target_benchmark(
                    Path(fpath_s),
                    func_name.strip(),
                    input_kind=ns.input_kind,
                    sizes=sizes,
                    repeats=ns.repeats,
                    timeout_seconds=ns.timeout,
                )
                _emit(res)
                if not res["ok"]:
                    return EXIT_FINDINGS_OR_TIMEOUT if res.get("timed_out") else EXIT_USAGE_OR_ERROR
                return EXIT_OK

            res = run_builtin_benchmark(rule_id=ns.suite, repeats=ns.repeats)
            _emit(res)
            return EXIT_OK

        if ns.cmd == "fit":
            pairs = _parse_samples_arg(ns.samples)
            fit = fit_scaling_curve(pairs)
            payload = fit.to_dict()
            payload["ok"] = True
            _emit(payload)
            return EXIT_OK

        return EXIT_OK

    except (ValueError, FileNotFoundError, OSError) as exc:
        _emit_error(exc)
        return EXIT_USAGE_OR_ERROR


def main(argv: Sequence[str] | None = None) -> None:
    """Console script entrypoint."""
    raise SystemExit(run_cli(argv))


if __name__ == "__main__":
    main()
