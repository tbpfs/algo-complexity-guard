"""Offline unit tests for rules SSOT parity, CLI exit codes, and 5-tool MCP server."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from algo_complexity_guard.cli import (
    EXIT_FINDINGS_OR_TIMEOUT,
    EXIT_OK,
    EXIT_USAGE_OR_ERROR,
    run_cli,
)
from algo_complexity_guard.mcp_server import handle_request
from algo_complexity_guard.rules import export_rules_json


class RulesCliMcpTests(unittest.TestCase):
    def test_specs_rules_json_matches_code_ssot(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        spec_file = repo_root / "specs" / "rules.json"
        self.assertTrue(spec_file.is_file(), "Missing specs/rules.json")
        on_disk = json.loads(spec_file.read_text(encoding="utf-8"))
        self.assertEqual(on_disk, export_rules_json())
        for r in on_disk["rules"]:
            self.assertIn("/learn/zh-cn/", r["learn_urls"]["zh-CN"])
            self.assertNotIn("/learn/zh-CN/", r["learn_urls"]["zh-CN"])

    def test_mcp_five_tools_and_security_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            outside = Path(tmp) / "secret.py"
            outside.write_text("x = 1\n", encoding="utf-8")

            listed = handle_request(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                allowed_root=root,
            )
            assert listed is not None
            names = [t["name"] for t in listed["result"]["tools"]]
            self.assertEqual(
                names,
                [
                    "algo_scan_code",
                    "algo_scan_path",
                    "algo_list_rules",
                    "algo_benchmark_builtin",
                    "algo_fit_curve",
                ],
            )

            # Escape attempt blocked
            esc = handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "algo_scan_path",
                        "arguments": {"path": str(outside)},
                    },
                },
                allowed_root=root,
            )
            assert esc is not None
            self.assertTrue(esc["result"]["isError"])

            # Bool-as-int and repeats > 20 rejected
            bad_rep = handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "algo_benchmark_builtin",
                        "arguments": {"repeats": 99},
                    },
                },
                allowed_root=root,
            )
            assert bad_rep is not None
            self.assertEqual(bad_rep["error"]["code"], -32602)

            bool_rep = handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "algo_benchmark_builtin",
                        "arguments": {"repeats": True},
                    },
                },
                allowed_root=root,
            )
            assert bool_rep is not None
            self.assertEqual(bool_rep["error"]["code"], -32602)

            # Oversized source rejected gracefully
            big = handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "algo_scan_code",
                        "arguments": {"source": "a = 1\n" * 100_000},
                    },
                },
                allowed_root=root,
            )
            assert big is not None
            self.assertTrue(big["result"]["isError"])

            # Pure curve fit works cleanly
            fit = handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {
                        "name": "algo_fit_curve",
                        "arguments": {
                            "samples": [
                                {"n": 100, "time_ms": 1.0},
                                {"n": 200, "time_ms": 4.0},
                                {"n": 400, "time_ms": 16.0},
                            ]
                        },
                    },
                },
                allowed_root=root,
            )
            assert fit is not None
            self.assertFalse(fit["result"]["isError"])
            self.assertEqual(fit["result"]["structuredContent"]["estimated_class"], "O(n^2)")

    def test_mcp_binary_stdio_roundtrip(self) -> None:
        payload = (
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + "\n"
            + json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "algo_list_rules", "arguments": {"locale": "zh-TW"}},
                }
            )
            + "\n"
        ).encode("utf-8")
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        repo_root = str(Path(__file__).resolve().parent.parent)
        proc = subprocess.run(
            [sys.executable, "-m", "algo_complexity_guard.mcp_server"],
            input=payload,
            capture_output=True,
            cwd=repo_root,
            env=env,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr.decode("utf-8", errors="replace"))
        self.assertNotIn(b"\r\n", proc.stdout)
        lines = [json.loads(ln.decode("utf-8")) for ln in proc.stdout.splitlines() if ln]
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(lines[1]["result"]["structuredContent"]["rules"]), 7)

    def test_cli_exit_codes_and_json_flag_positions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_file = Path(tmp) / "slow.py"
            bad_file.write_text("def f(xs):\n    while xs:\n        xs.pop(0)\n", encoding="utf-8")

            buf_out = io.StringIO()
            buf_err = io.StringIO()
            with mock.patch("sys.stdout", buf_out), mock.patch("sys.stderr", buf_err):
                c_find = run_cli(["--json", "scan", str(bad_file)])
            self.assertEqual(c_find, EXIT_FINDINGS_OR_TIMEOUT)
            self.assertEqual(json.loads(buf_out.getvalue())["finding_count"], 1)

            buf_out = io.StringIO()
            with mock.patch("sys.stdout", buf_out), mock.patch("sys.stderr", buf_err):
                c_zero = run_cli(["scan", "--json", "--exit-zero", str(bad_file)])
            self.assertEqual(c_zero, EXIT_OK)

            buf_out = io.StringIO()
            with mock.patch("sys.stdout", buf_out), mock.patch("sys.stderr", buf_err):
                c_err = run_cli(["rules", "--locale", "fr"])
            self.assertEqual(c_err, EXIT_USAGE_OR_ERROR)


if __name__ == "__main__":
    unittest.main()
