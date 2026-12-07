"""Zero-dependency JSON-RPC 2.0 Stdio MCP Server (5 safe tools, zero arbitrary execution)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from typing import Any, Callable

from .bench import fit_scaling_curve, run_builtin_benchmark
from .rules import RULES, normalize_locale
from .scanner import (
    DEFAULT_MAX_FILES,
    DEFAULT_MAX_SOURCE_BYTES,
    scan_path,
    scan_source,
)

SUPPORTED_PROTOCOLS: tuple[str, ...] = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "algo-complexity-guard", "version": "0.1.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "algo_scan_code",
        "title": "Scan Python Source For Complexity Traps",
        "description": (
            "Statically inspect Python source code via AST for ALG-001..ALG-007 complexity "
            "anti-patterns without executing code. Supports inline `# algo-guard: ignore` pragmas."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string", "description": "Python source code to inspect (max 512 KiB)."},
                "filename": {"type": "string", "description": "Optional display filename (default '<string>')."},
                "min_confidence": {"type": "string", "enum": ["medium", "high"]},
                "disabled_rules": {"type": "array", "items": {"type": "string"}},
                "locale": {"type": "string", "enum": ["en", "zh-TW", "zh-CN"]},
            },
            "required": ["source"],
            "additionalProperties": False,
        },
    },
    {
        "name": "algo_scan_path",
        "title": "Scan Repository Path For Complexity Traps",
        "description": (
            "Statically inspect a Python file or directory inside the allowed workspace root "
            "for ALG-001..ALG-007 without executing code or traversing symlinks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File or directory path inside allowed root."},
                "min_confidence": {"type": "string", "enum": ["medium", "high"]},
                "disabled_rules": {"type": "array", "items": {"type": "string"}},
                "locale": {"type": "string", "enum": ["en", "zh-TW", "zh-CN"]},
                "max_files": {"type": "integer", "minimum": 1, "maximum": 1000},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "algo_list_rules",
        "title": "List Algorithmic Complexity Rules (ALG-001..ALG-007)",
        "description": (
            "List all 7 complexity anti-pattern rules with Big-O comparisons, concise fix hints, "
            "and canonical Purple Maple Press tutorial URLs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "locale": {"type": "string", "enum": ["en", "zh-TW", "zh-CN"]},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "algo_benchmark_builtin",
        "title": "Run Built-In Reference Big-O Benchmarks",
        "description": (
            "Execute safe, built-in naive-vs-optimized benchmarks for one or all 7 rules "
            "and return measured ms, speedup ratio, and curve fits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "rule_id": {"type": "string", "description": "ALG-001..ALG-007 or 'all' (default 'all')."},
                "repeats": {"type": "integer", "minimum": 1, "maximum": 20},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "algo_fit_curve",
        "title": "Fit Empirical Big-O Curve From Timings",
        "description": (
            "Language-agnostic pure-math Big-O classifier: fit log-log slope alpha, doubling "
            "ratios, and exponential checks from >= 3 strictly increasing (n, time_ms) points."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "samples": {
                    "type": "array",
                    "minItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "n": {"type": "integer", "minimum": 1},
                            "time_ms": {"type": "number", "exclusiveMinimum": 0},
                        },
                        "required": ["n", "time_ms"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["samples"],
            "additionalProperties": False,
        },
    },
]

_TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOLS}


class _InvalidParamsError(ValueError):
    """Mapped to JSON-RPC -32602."""


def _rpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_ok(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "structuredContent": data,
        "isError": False,
    }


def _tool_domain_error(exc: Exception) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": str(exc)}],
        "structuredContent": {
            "ok": False,
            "error_type": type(exc).__name__,
            "message": str(exc),
        },
        "isError": True,
    }


def _validate_allowed_keys(args: dict[str, Any], schema: dict[str, Any]) -> None:
    allowed = set((schema.get("properties") or {}).keys())
    extra = sorted(set(args.keys()) - allowed)
    if extra:
        raise _InvalidParamsError(f"Unexpected parameter(s): {', '.join(extra)}")


def _require_str(
    args: dict[str, Any],
    key: str,
    *,
    required: bool = False,
    default: str | None = None,
) -> str | None:
    if key not in args or args[key] is None:
        if required:
            raise _InvalidParamsError(f"Missing required string parameter '{key}'.")
        return default
    val = args[key]
    if not isinstance(val, str):
        raise _InvalidParamsError(f"Parameter '{key}' must be a string.")
    return val


def _require_int(
    args: dict[str, Any],
    key: str,
    *,
    default: int,
    minimum: int = 1,
    maximum: int | None = None,
) -> int:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if not isinstance(val, int) or isinstance(val, bool) or val < minimum:
        raise _InvalidParamsError(f"Parameter '{key}' must be an integer >= {minimum}.")
    if maximum is not None and val > maximum:
        raise _InvalidParamsError(f"Parameter '{key}' must be <= {maximum}.")
    return int(val)


def _require_str_list(args: dict[str, Any], key: str) -> list[str]:
    if key not in args or args[key] is None:
        return []
    val = args[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise _InvalidParamsError(f"Parameter '{key}' must be an array of strings.")
    return list(val)


def _execute_tool(
    name: str,
    args: dict[str, Any],
    *,
    allowed_root: Path,
) -> dict[str, Any]:
    spec = _TOOL_MAP.get(name)
    if spec is None:
        raise _InvalidParamsError(f"Unknown tool: {name}")
    _validate_allowed_keys(args, spec["inputSchema"])

    if name == "algo_scan_code":
        source = _require_str(args, "source", required=True)
        filename = _require_str(args, "filename", default="<string>") or "<string>"
        min_conf = _require_str(args, "min_confidence", default="medium") or "medium"
        disabled = _require_str_list(args, "disabled_rules")
        locale = _require_str(args, "locale", default="en") or "en"
        assert source is not None
        try:
            findings = scan_source(
                source,
                filename=filename,
                min_confidence=min_conf,
                disabled_rules=disabled,
                locale=locale,
                max_source_bytes=DEFAULT_MAX_SOURCE_BYTES,
            )
            return _tool_ok(
                {
                    "ok": len(findings) == 0,
                    "file": filename,
                    "finding_count": len(findings),
                    "findings": [f.to_dict() for f in findings],
                }
            )
        except (ValueError, SyntaxError, RecursionError) as exc:
            return _tool_domain_error(exc)

    if name == "algo_scan_path":
        raw_path = _require_str(args, "path", required=True)
        min_conf = _require_str(args, "min_confidence", default="medium") or "medium"
        disabled = _require_str_list(args, "disabled_rules")
        locale = _require_str(args, "locale", default="en") or "en"
        max_files = _require_int(args, "max_files", default=DEFAULT_MAX_FILES, minimum=1, maximum=1000)
        assert raw_path is not None
        try:
            res = scan_path(
                Path(raw_path),
                min_confidence=min_conf,
                disabled_rules=disabled,
                locale=locale,
                allowed_root=allowed_root,
                max_files=max_files,
            )
            return _tool_ok(res)
        except (ValueError, FileNotFoundError, OSError) as exc:
            return _tool_domain_error(exc)

    if name == "algo_list_rules":
        locale = _require_str(args, "locale", default="en") or "en"
        try:
            eff_loc = normalize_locale(locale)
            return _tool_ok(
                {
                    "ok": True,
                    "locale": eff_loc,
                    "rules": [r.to_dict(eff_loc) for r in RULES],
                }
            )
        except ValueError as exc:
            return _tool_domain_error(exc)

    if name == "algo_benchmark_builtin":
        rule_id = _require_str(args, "rule_id", default="all")
        repeats = _require_int(args, "repeats", default=3, minimum=1, maximum=20)
        try:
            return _tool_ok(run_builtin_benchmark(rule_id=rule_id, repeats=repeats))
        except ValueError as exc:
            return _tool_domain_error(exc)

    if name == "algo_fit_curve":
        raw_samples = args.get("samples")
        if not isinstance(raw_samples, list) or len(raw_samples) < 3:
            raise _InvalidParamsError("'samples' must be an array of at least 3 {n, time_ms} objects.")
        pairs: list[tuple[int, float]] = []
        for entry in raw_samples:
            if not isinstance(entry, dict):
                raise _InvalidParamsError("Each item in 'samples' must be an object with 'n' and 'time_ms'.")
            n_val = entry.get("n")
            t_val = entry.get("time_ms")
            if not isinstance(n_val, int) or isinstance(n_val, bool):
                raise _InvalidParamsError("Sample field 'n' must be an integer.")
            if isinstance(t_val, bool) or not isinstance(t_val, (int, float)):
                raise _InvalidParamsError("Sample field 'time_ms' must be a number.")
            pairs.append((int(n_val), float(t_val)))
        try:
            fit = fit_scaling_curve(pairs)
            payload = fit.to_dict()
            payload["ok"] = True
            return _tool_ok(payload)
        except ValueError as exc:
            return _tool_domain_error(exc)

    raise _InvalidParamsError(f"Unknown tool: {name}")


def handle_request(
    req: Any,
    *,
    allowed_root: Path | None = None,
) -> dict[str, Any] | None:
    """Handle one parsed JSON-RPC 2.0 request or notification cleanly."""
    if not isinstance(req, dict):
        return _rpc_error(None, -32600, "Invalid Request: expected JSON object.")

    is_notification = "id" not in req
    req_id = req.get("id")
    if req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return None if is_notification else _rpc_error(req_id, -32600, "Invalid JSON-RPC 2.0 request.")

    method = req["method"]
    raw_params = req.get("params")
    if raw_params is None:
        params: dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return None if is_notification else _rpc_error(req_id, -32602, "Invalid params: expected object.")

    if is_notification or method.startswith("notifications/"):
        return None

    if method == "initialize":
        client_proto = params.get("protocolVersion")
        negotiated = (
            client_proto
            if isinstance(client_proto, str) and client_proto in SUPPORTED_PROTOCOLS
            else DEFAULT_PROTOCOL_VERSION
        )
        return _rpc_result(
            req_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _rpc_error(req_id, -32602, "Invalid params: 'name' must be a non-empty string.")
        raw_args = params.get("arguments")
        if raw_args is None:
            args: dict[str, Any] = {}
        elif isinstance(raw_args, dict):
            args = raw_args
        else:
            return _rpc_error(req_id, -32602, "Invalid params: 'arguments' must be an object.")

        eff_root = (
            Path(allowed_root).resolve()
            if allowed_root is not None
            else Path(os.environ.get("ALGO_GUARD_ALLOWED_ROOT") or Path.cwd()).resolve()
        )
        try:
            tool_result = _execute_tool(name, args, allowed_root=eff_root)
        except _InvalidParamsError as exc:
            return _rpc_error(req_id, -32602, str(exc))
        return _rpc_result(req_id, tool_result)

    return _rpc_error(req_id, -32601, f"Method not found: {method}")


def run_stdio_server(*, allowed_root: Path | None = None) -> None:
    """Run newline-delimited UTF-8 JSON-RPC 2.0 MCP server over binary stdio."""
    root = (
        Path(allowed_root).resolve()
        if allowed_root is not None
        else Path(os.environ.get("ALGO_GUARD_ALLOWED_ROOT") or Path.cwd()).resolve()
    )
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        raw_line = stdin.readline()
        if not raw_line:
            break
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped.decode("utf-8"))
        except Exception as exc:
            resp: dict[str, Any] | None = _rpc_error(None, -32700, f"Parse error: {exc}")
        else:
            try:
                resp = handle_request(req, allowed_root=root)
            except Exception as exc:
                rid = req.get("id") if isinstance(req, dict) else None
                resp = None if rid is None else _rpc_error(rid, -32603, f"Internal error: {exc}")
        if resp is not None:
            payload = (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
            stdout.write(payload)
            stdout.flush()


def main(argv: list[str] | None = None) -> None:
    """Console script entrypoint for `algo-complexity-guard-mcp`."""
    import argparse

    parser = argparse.ArgumentParser(description="algo-complexity-guard stdio MCP server")
    parser.add_argument(
        "--allowed-root",
        default=None,
        help="Sandbox root directory for algo_scan_path (defaults to ALGO_GUARD_ALLOWED_ROOT or cwd)",
    )
    ns = parser.parse_args(argv)
    root = Path(ns.allowed_root).resolve() if ns.allowed_root else None
    run_stdio_server(allowed_root=root)


if __name__ == "__main__":
    main()
