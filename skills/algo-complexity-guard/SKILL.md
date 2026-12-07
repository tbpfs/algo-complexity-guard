---
name: algo-complexity-guard
description: Audit AI-generated Python code for hidden O(n^2) / O(2^n) algorithmic complexity traps (ALG-001..ALG-007), apply scale-aware refactoring, and verify empirical Big-O speedup curves.
---
# Scale-Aware Algorithmic Complexity Guard (`algo-complexity-guard`)

## When to Use
- After an AI coding agent generates loops, comprehensions, queues, recursion, or ranking logic in Python.
- Before shipping hot paths where passing small tests could conceal quadratic or exponential latency under production input sizes.
- When verifying empirical `T(2n)/T(n)` scaling curves from any programming language (`algo_fit_curve`).

## Scale-Aware Decision Policy
1. **Static Scan First**: Run `algo_scan_code` / `algo_scan_path` (or `algo-complexity-guard scan <path>`).
2. **Do Not Over-Engineer Tiny Constants**: For small fixed-size config tuples or bounded `n <= 50` helpers, prioritize clarity and annotate intentional exceptions with `# algo-guard: ignore ALG-XXX`.
3. **Refactor Unbounded Paths Using Exact Canonical Patterns**:
   - `ALG-001` (`list.insert(0)` / `xs = xs + [...]`) -> `append`+`reverse` or `deque.appendleft`
   - `ALG-002` (`list.pop(0)`) -> `collections.deque.popleft()`
   - `ALG-003` (invariant `sorted()`/`.sort()`/`re.compile()`) -> hoist outside loop + `bisect`
   - `ALG-004` (`in`/`not in`/`.index`/`.remove` on list) -> materialize `set` or `dict`
   - `ALG-005` (unguarded recursive graph traversal) -> `visited` set or iterative BFS
   - `ALG-006` (uncached overlapping recursion) -> `@functools.cache` / bottom-up DP
   - `ALG-007` (`sorted(...)[:k]` / `[-k:]`) -> `heapq.nsmallest` / `heapq.nlargest`
4. **Verify With Numbers**: Re-scan after refactoring and confirm empirical scaling via `algo_fit_curve` or `algo-complexity-guard bench --target file.py:fn`.
