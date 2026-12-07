"""Offline unit tests for the static AST complexity scanner."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from algo_complexity_guard.scanner import scan_path, scan_source, scan_source_report


class ScannerTests(unittest.TestCase):
    def test_detects_all_seven_rules_precisely(self) -> None:
        samples = {
            "ALG-001": """
def bad_prepend(items):
    out = []
    for x in items:
        out.insert(0, x)
    return out
""",
            "ALG-001-concat": """
def bad_concat(items):
    out = []
    for x in items:
        out = out + [x]
    return out
""",
            "ALG-002": """
def bad_queue(q: list[int]):
    total = 0
    while q:
        total += q.pop(0)
    return total
""",
            "ALG-003": """
import re
def bad_invariant(pool, queries):
    hits = 0
    for q in queries:
        pat = re.compile(r"^\\d+$")
        ordered = sorted(pool)
        if pat.match(str(q)) and q in ordered:
            hits += 1
    return hits
""",
            "ALG-004": """
def bad_comp(stream, allow: list[int]):
    return [x for x in stream if x in allow]
""",
            "ALG-005": """
def walk_graph(graph, node):
    total = 1
    for nxt in graph[node]:
        total += walk_graph(graph, nxt)
    return total
""",
            "ALG-006": """
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)
""",
            "ALG-007": """
def top5(scores):
    return sorted(scores, reverse=True)[:5]
""",
        }
        for key, code in samples.items():
            expected = key.split("-")[0] + "-" + key.split("-")[1]
            with self.subTest(case=key):
                findings = scan_source(code)
                rule_ids = [f.rule_id for f in findings]
                self.assertIn(expected, rule_ids, msg=f"Missing {expected} in {findings}")

    def test_zero_false_positives_on_safe_idioms(self) -> None:
        safe_code = """
from collections import deque
from functools import cache

ALLOW_SET = {"a", "b", "c", "d", "e"}
FLAG_FROZEN = frozenset(["x", "y", "z", "w", "k"])
LOOKUP_DICT = {"k1": 1, "k2": 2, "k3": 3, "k4": 4, "k5": 5}

def merge_sort(arr):
    if len(arr) <= 1:
        return arr
    mid = len(arr) // 2
    left = merge_sort(arr[:mid])
    right = merge_sort(arr[mid:])
    return left + right

def tree_dfs(node):
    if node is None:
        return 0
    return 1 + tree_dfs(node.left) + tree_dfs(node.right)

def safe_loops(groups, lines: list[str], mapping: dict[int, str], items):
    acc = []
    for g in groups:
        ordered = sorted(g)
        acc += [len(ordered)]
    for x in sorted(items):
        if x in ("ok", "done") or x in (200, 201, 202, 204, 301, 302):
            continue
    for line in lines:
        s = line.strip()
        if "err" in s or b"warn" in b"warn log":
            continue
    for i in range(10):
        if i in range(20):
            _ = mapping.pop(0, None)
            _ = acc.pop(False)
            if i in ALLOW_SET or i in FLAG_FROZEN or i in LOOKUP_DICT or i in mapping.keys():
                pass
    rev = sorted(items)[::-1]
    tail = sorted(items)[1:]
    copy = sorted(items)[:]
    return acc, rev, tail, copy

def loop_with_nested_def(items):
    fns = []
    for _ in items:
        def helper(data):
            return len(data)
        fns.append(helper)
    return fns

@cache
def cached_fib(n: int) -> int:
    return n if n < 2 else cached_fib(n - 1) + cached_fib(n - 2)

def guarded_graph(adj, node, visited):
    visited.add(node)
    for nxt in adj[node]:
        if nxt not in visited:
            guarded_graph(adj, nxt, visited)
"""
        findings = scan_source(safe_code)
        self.assertEqual(findings, [], msg=f"Unexpected false positives: {findings}")

    def test_not_in_and_dict_values_flagged(self) -> None:
        code = """
def scan_vals(items, mapping: dict[str, list[int]]):
    vals = mapping.values()
    return [x for x in items if x not in vals]
"""
        findings = scan_source(code)
        self.assertTrue(any(f.rule_id == "ALG-004" and f.confidence == "high" for f in findings))

    def test_inline_pragma_suppression_and_min_confidence(self) -> None:
        code = """
def demo(q, allow):
    while q:
        q.pop(0)  # algo-guard: ignore ALG-002
    for x in q:
        if x in allow:
            return True
    return False
"""
        med_findings = scan_source(code, min_confidence="medium")
        self.assertEqual([f.rule_id for f in med_findings], ["ALG-004"])
        high_findings = scan_source(code, min_confidence="high")
        self.assertEqual(high_findings, [])

    def test_syntax_error_and_source_cap(self) -> None:
        bad_code = "def broken(:\n    pass\n"
        with self.assertRaises(SyntaxError):
            scan_source(bad_code)
        rep = scan_source_report(bad_code)
        self.assertFalse(rep["ok"])
        self.assertIsNotNone(rep["parse_error"])

        with self.assertRaises(ValueError):
            scan_source("x = 1\n" * 200, max_source_bytes=64)

    def test_scan_path_sandbox_and_locale_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            outside = Path(tmp) / "outside.py"
            outside.write_text("x = 1\n", encoding="utf-8")
            target = root / "sample.py"
            target.write_text(
                "def f(a):\n    while a:\n        a.pop(0)\n",
                encoding="utf-8",
            )
            res = scan_path(root, allowed_root=root, locale="zh-cn")
            self.assertEqual(res["finding_count"], 1)
            self.assertIn("/learn/zh-cn/ch02.html", res["findings"][0]["learn_url"])

            with self.assertRaises(ValueError):
                scan_path(outside, allowed_root=root)


if __name__ == "__main__":
    unittest.main()
