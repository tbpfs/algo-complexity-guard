# Scale-Aware Algorithmic Complexity Instructions (`AGENTS.md`)

When writing or reviewing Python code in this workspace, do not settle for naive implementations that pass tiny 5-item unit tests while hiding `O(n^2)` or `O(2^n)` blowups.

## Workflow
1. Run `algo_scan_code` or `algo_scan_path` (`algo-complexity-guard scan .`) on modified Python modules.
2. Apply **scale-aware engineering judgment**:
   - **Tiny bounded inputs (`n <= 50`)**: Keep code simple and readable; if a helper intentionally inspects a small fixed list, keep short tuple literals (`<= 4`) or document with `# algo-guard: ignore ALG-XXX`.
   - **Unbounded streams, queues, graph walks, or hot loops**: Refactor `ALG-001..ALG-007` findings to `deque`, `set`/`dict`, hoisted `sorted`/`bisect`/`re.compile`, `visited` guards, `@functools.cache`/DP, or `heapq`.
3. Whenever claiming a speed improvement, verify empirical scaling via `algo_fit_curve` or `algo-complexity-guard bench`.
