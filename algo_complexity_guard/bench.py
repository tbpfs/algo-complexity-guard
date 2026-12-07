"""Empirical Big-O scaling curve fitter and deterministic benchmark suite."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import functools
import heapq
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from typing import Any, Callable, Sequence

from .rules import RULES, RULES_BY_ID

_MIN_RELIABLE_PEAK_MS = 0.05
_ALLOWED_INPUT_KINDS = ("int_list", "sorted_list", "pairs", "int_n")


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


@dataclass(frozen=True)
class CurveFitResult:
    """Empirical Big-O scaling classification from (n, time_ms) observations."""

    estimated_class: str
    slope_alpha: float | None
    doubling_ratios: tuple[float, ...]
    reliable: bool
    note: str
    samples: tuple[dict[str, float], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "estimated_class": self.estimated_class,
            "slope_alpha": self.slope_alpha,
            "doubling_ratios": list(self.doubling_ratios),
            "reliable": self.reliable,
            "note": self.note,
            "samples": [dict(s) for s in self.samples],
        }


def _ols_slope_and_r2(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0.0:
        return 0.0, 0.0
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    if ss_tot <= 0.0:
        r2 = 1.0
    else:
        r2 = max(0.0, 1.0 - ss_res / ss_tot)
    return slope, r2


def fit_scaling_curve(samples: Sequence[tuple[int, float]]) -> CurveFitResult:
    """Fit an empirical complexity curve from >= 3 strictly increasing positive (n, ms) points."""
    if len(samples) < 3:
        raise ValueError("At least 3 (n, time_ms) samples are required.")

    cleaned: list[tuple[int, float]] = []
    prev_n = 0
    for item in samples:
        if len(item) != 2:
            raise ValueError("Each sample must be a (n, time_ms) pair.")
        n_raw, t_raw = item
        if not _is_strict_int(n_raw) or n_raw <= 0:
            raise ValueError(f"Sample size n must be a positive integer, got {n_raw!r}.")
        if n_raw <= prev_n:
            raise ValueError("Sample sizes n must be strictly increasing with no duplicates.")
        if isinstance(t_raw, bool) or not isinstance(t_raw, (int, float)):
            raise ValueError(f"Sample timing must be a number, got {t_raw!r}.")
        t_val = float(t_raw)
        if not math.isfinite(t_val) or t_val <= 0.0:
            raise ValueError(f"Sample timing must be finite and > 0 ms, got {t_raw!r}.")
        cleaned.append((int(n_raw), t_val))
        prev_n = int(n_raw)

    log_n = [math.log2(float(n)) for n, _ in cleaned]
    log_t = [math.log2(t) for _, t in cleaned]
    raw_n = [float(n) for n, _ in cleaned]

    alpha, _ = _ols_slope_and_r2(log_n, log_t)
    _, semi_log_r2 = _ols_slope_and_r2(raw_n, log_t)

    # Adjacent normalized equivalent doubling ratio: 2 ** (log(t2/t1) / log(n2/n1))
    ratios: list[float] = []
    for (n1, t1), (n2, t2) in zip(cleaned, cleaned[1:]):
        equiv = 2.0 ** (math.log(t2 / t1) / math.log(n2 / n1))
        ratios.append(round(equiv, 3))

    max_ms = max(t for _, t in cleaned)
    first_t = cleaned[0][1]
    last_t = cleaned[-1][1]

    if alpha < 0.35:
        est = "O(1) / O(log n)"
    elif alpha < 1.35:
        est = "O(n) / O(n log n)"
    elif alpha < 2.45:
        est = "O(n^2)"
    elif semi_log_r2 >= 0.96 and ratios[-1] > ratios[0] * 1.15:
        est = "O(2^n)"
    else:
        est = "O(n^3+)"

    if max_ms < _MIN_RELIABLE_PEAK_MS:
        reliable = False
        note = f"inconclusive_too_fast (peak {max_ms:.4f} ms < {_MIN_RELIABLE_PEAK_MS} ms)"
    elif alpha >= 0.8 and last_t < first_t:
        reliable = False
        note = "inconclusive_non_monotonic_noise"
    else:
        reliable = True
        if est == "O(n) / O(n log n)" and alpha >= 1.08:
            note = "linearithmic or linear growth confirmed"
        elif est == "O(1) / O(log n)":
            note = "constant or sublinear scaling confirmed"
        else:
            note = f"empirical fit alpha={alpha:.2f}"

    sample_dicts = tuple(
        {"n": n, "time_ms": round(t, 4)} for n, t in cleaned
    )
    return CurveFitResult(
        estimated_class=est,
        slope_alpha=round(alpha, 3),
        doubling_ratios=tuple(ratios),
        reliable=reliable,
        note=note,
        samples=sample_dicts,
    )


# ---- Built-in Reference Benchmark Functions (deliberate naive versions carry pragmas) ----

def _naive_alg001(items: list[int]) -> list[int]:
    out: list[int] = []
    for x in items:
        out.insert(0, x)  # algo-guard: ignore ALG-001
    return out


def _opt_alg001(items: list[int]) -> list[int]:
    dq: deque[int] = deque()
    for x in items:
        dq.appendleft(x)
    return list(dq)


def _naive_alg002(queue: list[int]) -> int:
    total = 0
    while queue:
        total += queue.pop(0)  # algo-guard: ignore ALG-002
    return total


def _opt_alg002(queue: deque[int]) -> int:
    total = 0
    while queue:
        total += queue.popleft()
    return total


def _naive_alg003(data: tuple[list[int], list[int]]) -> int:
    pool, queries = data
    hits = 0
    for q in queries:
        ordered = sorted(pool)  # algo-guard: ignore ALG-003
        if ordered and ordered[0] <= q <= ordered[-1]:
            hits += 1
    return hits


def _opt_alg003(data: tuple[list[int], list[int]]) -> int:
    pool, queries = data
    ordered = sorted(pool)
    lo, hi = ordered[0], ordered[-1]
    hits = 0
    for q in queries:
        if lo <= q <= hi:
            hits += 1
    return hits


def _naive_alg004(data: tuple[list[int], list[int]]) -> int:
    stream, allowlist = data
    matches = 0
    for x in stream:
        if x in allowlist:  # algo-guard: ignore ALG-004
            matches += 1
    return matches


def _opt_alg004(data: tuple[list[int], list[int]]) -> int:
    stream, allowlist = data
    allow_set = set(allowlist)
    matches = 0
    for x in stream:
        if x in allow_set:
            matches += 1
    return matches


def _build_dag(n: int) -> dict[int, list[int]]:
    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    for i in range(n - 1):
        adj[i].append(i + 1)
        if i + 2 < n:
            adj[i].append(i + 2)
    return adj


def _naive_alg005(adj: dict[int, list[int]]) -> int:
    target = len(adj) - 1

    def walk(node: int) -> int:
        count = 1 if node == target else 0
        for nxt in adj[node]:  # algo-guard: ignore ALG-005
            count += walk(nxt)
        return count

    return walk(0)


def _opt_alg005(adj: dict[int, list[int]]) -> int:
    visited: set[int] = set()
    q: deque[int] = deque([0])
    visited.add(0)
    while q:
        node = q.popleft()
        for nxt in adj[node]:
            if nxt not in visited:
                visited.add(nxt)
                q.append(nxt)
    return len(visited)


def _naive_alg006(n: int) -> int:
    def fib(k: int) -> int:  # algo-guard: ignore ALG-006
        if k < 2:
            return k
        return fib(k - 1) + fib(k - 2)

    return fib(n)


def _opt_alg006(n: int) -> int:
    @functools.cache
    def fib(k: int) -> int:
        if k < 2:
            return k
        return fib(k - 1) + fib(k - 2)

    return fib(n)


def _naive_alg007(items: list[int]) -> list[int]:
    return sorted(items, reverse=True)[:5]  # algo-guard: ignore ALG-007


def _opt_alg007(items: list[int]) -> list[int]:
    return heapq.nlargest(5, items)


@dataclass(frozen=True)
class _SuiteCase:
    sizes: tuple[int, ...]
    naive_factory: Callable[[int], Any]
    opt_factory: Callable[[int], Any]
    naive_fn: Callable[[Any], Any]
    opt_fn: Callable[[Any], Any]


_SUITE_CASES: dict[str, _SuiteCase] = {
    "ALG-001": _SuiteCase(
        sizes=(1000, 2000, 4000),
        naive_factory=lambda n: list(range(n)),
        opt_factory=lambda n: list(range(n)),
        naive_fn=_naive_alg001,
        opt_fn=_opt_alg001,
    ),
    "ALG-002": _SuiteCase(
        sizes=(2000, 4000, 8000),
        naive_factory=lambda n: list(range(n)),
        opt_factory=lambda n: deque(range(n)),
        naive_fn=_naive_alg002,
        opt_fn=_opt_alg002,
    ),
    "ALG-003": _SuiteCase(
        sizes=(150, 300, 600),
        naive_factory=lambda n: (list(range(n, 0, -1)), list(range(n))),
        opt_factory=lambda n: (list(range(n, 0, -1)), list(range(n))),
        naive_fn=_naive_alg003,
        opt_fn=_opt_alg003,
    ),
    "ALG-004": _SuiteCase(
        sizes=(500, 1000, 2000),
        naive_factory=lambda n: (list(range(n)), list(range(n // 2, n + n // 2))),
        opt_factory=lambda n: (list(range(n)), list(range(n // 2, n + n // 2))),
        naive_fn=_naive_alg004,
        opt_fn=_opt_alg004,
    ),
    "ALG-005": _SuiteCase(
        sizes=(14, 18, 22),
        naive_factory=_build_dag,
        opt_factory=_build_dag,
        naive_fn=_naive_alg005,
        opt_fn=_opt_alg005,
    ),
    "ALG-006": _SuiteCase(
        sizes=(18, 21, 24),
        naive_factory=lambda n: n,
        opt_factory=lambda n: n,
        naive_fn=_naive_alg006,
        opt_fn=_opt_alg006,
    ),
    "ALG-007": _SuiteCase(
        sizes=(20000, 40000, 80000),
        naive_factory=lambda n: [((i * 1103515245 + 12345) & 0xFFFFF) for i in range(n)],
        opt_factory=lambda n: [((i * 1103515245 + 12345) & 0xFFFFF) for i in range(n)],
        naive_fn=_naive_alg007,
        opt_fn=_opt_alg007,
    ),
}


def _measure_median_ms(
    fn: Callable[[Any], Any],
    factory: Callable[[int], Any],
    size: int,
    repeats: int,
) -> float:
    # Fresh input constructed outside timing + 1 warmup so in-place ops never pollute repeats
    warm_arg = factory(size)
    fn(warm_arg)

    timings: list[float] = []
    for _ in range(repeats):
        arg = factory(size)
        t0 = time.perf_counter()
        fn(arg)
        t1 = time.perf_counter()
        timings.append(max((t1 - t0) * 1000.0, 1e-4))
    return float(statistics.median(timings))


def run_builtin_benchmark(
    rule_id: str | None = None,
    *,
    repeats: int = 3,
) -> dict[str, Any]:
    """Run calibrated built-in naive-vs-optimized reference benchmarks (< 2s total)."""
    if not _is_strict_int(repeats) or not (1 <= repeats <= 20):
        raise ValueError("'repeats' must be an integer between 1 and 20.")

    if rule_id is not None and rule_id.strip().lower() != "all":
        key = rule_id.strip().upper()
        if key not in RULES_BY_ID:
            raise ValueError(f"Unknown rule_id '{rule_id}'. Expected ALG-001..ALG-007 or 'all'.")
        target_ids = [key]
    else:
        target_ids = [r.rule_id for r in RULES]

    results: list[dict[str, Any]] = []
    for rid in target_ids:
        case = _SUITE_CASES[rid]
        naive_samples: list[tuple[int, float]] = []
        opt_samples: list[tuple[int, float]] = []
        for n in case.sizes:
            n_ms = _measure_median_ms(case.naive_fn, case.naive_factory, n, repeats)
            o_ms = _measure_median_ms(case.opt_fn, case.opt_factory, n, repeats)
            naive_samples.append((n, n_ms))
            opt_samples.append((n, o_ms))

        naive_fit = fit_scaling_curve(naive_samples)
        opt_fit = fit_scaling_curve(opt_samples)
        peak_naive = naive_samples[-1][1]
        peak_opt = opt_samples[-1][1]
        speedup = round(peak_naive / peak_opt, 2) if peak_opt > 0 else 0.0

        results.append(
            {
                "rule_id": rid,
                "title": RULES_BY_ID[rid].title,
                "sizes": list(case.sizes),
                "max_n": case.sizes[-1],
                "naive_ms": round(peak_naive, 4),
                "optimized_ms": round(peak_opt, 4),
                "speedup_x": speedup,
                "naive_fit": naive_fit.to_dict(),
                "optimized_fit": opt_fit.to_dict(),
            }
        )

    return {
        "ok": True,
        "repeats": repeats,
        "count": len(results),
        "results": results,
    }


_TARGET_SUBPROCESS_SCRIPT = r"""
import importlib.util, json, statistics, sys, time

file_path, func_name, input_kind, sizes_json, repeats_s = sys.argv[1:6]
sizes = json.loads(sizes_json)
repeats = int(repeats_s)

spec = importlib.util.spec_from_file_location("_algo_guard_target", file_path)
if spec is None or spec.loader is None:
    raise RuntimeError(f"Unable to load Python module from {file_path}")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
fn = getattr(mod, func_name, None)
if not callable(fn):
    raise AttributeError(f"Function '{func_name}' not found or not callable in {file_path}")

def make_input(kind, n):
    if kind == "int_list":
        return list(range(n, 0, -1))
    if kind == "sorted_list":
        return list(range(n))
    if kind == "pairs":
        return (list(range(n)), list(range(n // 2, n + n // 2)))
    if kind == "int_n":
        return int(n)
    raise ValueError(f"Unsupported input_kind: {kind}")

samples = []
for n in sizes:
    fn(make_input(input_kind, n))
    runs = []
    for _ in range(repeats):
        inp = make_input(input_kind, n)
        t0 = time.perf_counter()
        fn(inp)
        t1 = time.perf_counter()
        runs.append(max((t1 - t0) * 1000.0, 1e-4))
    samples.append([n, round(float(statistics.median(runs)), 4)])

print(json.dumps({"ok": True, "samples": samples}))
"""


def run_target_benchmark(
    file_path: Path,
    func_name: str,
    *,
    input_kind: str,
    sizes: Sequence[int],
    repeats: int = 3,
    timeout_seconds: int = 10,
) -> dict[str, Any]:
    """CLI-only isolated subprocess benchmarker for a user-selected `file.py:func`."""
    resolved = Path(file_path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Target Python file not found: {file_path}")
    if input_kind not in _ALLOWED_INPUT_KINDS:
        raise ValueError(
            f"Unsupported input_kind '{input_kind}'. Expected one of: {', '.join(_ALLOWED_INPUT_KINDS)}"
        )
    if not _is_strict_int(repeats) or not (1 <= repeats <= 20):
        raise ValueError("'repeats' must be an integer between 1 and 20.")
    if not _is_strict_int(timeout_seconds) or not (1 <= timeout_seconds <= 120):
        raise ValueError("'timeout_seconds' must be an integer between 1 and 120.")
    if len(sizes) < 3:
        raise ValueError("Provide at least 3 strictly increasing positive sizes.")
    clean_sizes: list[int] = []
    prev = 0
    for sz in sizes:
        if not _is_strict_int(sz) or sz <= 0 or sz <= prev:
            raise ValueError("Target benchmark sizes must be strictly increasing positive integers.")
        clean_sizes.append(int(sz))
        prev = int(sz)

    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                _TARGET_SUBPROCESS_SCRIPT,
                str(resolved),
                func_name,
                input_kind,
                json.dumps(clean_sizes),
                str(repeats),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "timed_out": True,
            "target": f"{resolved.name}:{func_name}",
            "timeout_seconds": timeout_seconds,
            "error": f"Target benchmark exceeded {timeout_seconds}s timeout (likely quadratic/exponential blowup).",
        }

    if proc.returncode != 0:
        err_txt = (proc.stderr or proc.stdout or "subprocess error").strip()
        return {
            "ok": False,
            "timed_out": False,
            "target": f"{resolved.name}:{func_name}",
            "error": err_txt,
        }

    raw_out = json.loads(proc.stdout.strip())
    parsed_samples = [(int(n), float(ms)) for n, ms in raw_out["samples"]]
    fit = fit_scaling_curve(parsed_samples)
    return {
        "ok": True,
        "timed_out": False,
        "target": f"{resolved.name}:{func_name}",
        "input_kind": input_kind,
        "repeats": repeats,
        "fit": fit.to_dict(),
    }
