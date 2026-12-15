# `algo-complexity-guard`

**English** · [Docs Site](https://tbpfs.github.io/algo-complexity-guard/) · [繁體中文說明頁](https://tbpfs.github.io/algo-complexity-guard/zh-hant.html)

**Zero-dependency Python AST algorithmic complexity linter (`ALG-001`..`ALG-007`), empirical Big-O scaling benchmarker, and 5-tool Stdio MCP server for AI coding agents.**

![algo-complexity-guard editorial studio hero](docs/images/hero.webp)

AI coding assistants know textbook algorithms, yet often optimize for "pass small unit tests quickly"—leaving hidden `O(n²)` or `O(2ⁿ)` bottlenecks (`list.pop(0)`, quadratic `in` lookups in loops, repeated `sorted()`/`re.compile()`, uncached overlapping recursion) that only blow up at production scale. `algo-complexity-guard` catches these traps statically via Python AST and verifies speedups empirically with `T(2n)/T(n)` scaling curves.

![algo-complexity-guard Architecture](assets/architecture.svg)

---

## Measured Built-In Benchmark Results (`repeats=5`, Python 3.10)

Every rule ships with reproducible naive-vs-optimized reference benchmarks (fresh copies built outside timing + warmup + median):

| Rule | Pattern | Max `n` | Naive Time (Measured Class) | Optimized Time (Measured Class) | Measured Speedup |
| :--- | :--- | :---: | :--- | :--- | :---: |
| `ALG-001` | `list.insert(0, x)` vs. `deque.appendleft` | `4,000` | `2.21 ms` (`O(n²)`, `α=1.91`) | `0.13 ms` (`O(n)`, `α=1.03`) | **`17.5x`** |
| `ALG-002` | `list.pop(0)` vs. `deque.popleft()` | `8,000` | `3.71 ms` (`O(n²)`, `α=1.84`) | `0.30 ms` (`O(n)`, `α=0.98`) | **`12.3x`** |
| `ALG-003` | Invariant `sorted()` in loop vs. hoisted | `600` | `2.21 ms` (`O(n²)`, `α=1.89`) | `0.035 ms` (`O(n)`, `α=1.08`) | **`63.4x`** |
| `ALG-004` | `x in list` in loop vs. `set` lookup | `2,000` | `13.31 ms` (`O(n²)`, `α=2.02`) | `0.089 ms` (`O(n)`, `α=1.09`) | **`149.1x`** |
| `ALG-005` | Unguarded DAG recursion vs. `visited` BFS | `22` | `5.43 ms` (`O(2ⁿ)`, `α=8.52`) | `0.004 ms` (`O(n)`) | **`1325.2x`** |
| `ALG-006` | Uncached `fib` vs. `@functools.cache` | `24` | `9.86 ms` (`O(2ⁿ)`, `α=9.94`) | `0.008 ms` (`O(n)`) | **`1217.3x`** |
| `ALG-007` | Full `sorted()[:5]` vs. `heapq.nlargest` | `80,000` | `4.66 ms` (`O(n log n)`, `α=1.11`) | `1.34 ms` (`O(n log k)`, `α=0.95`) | **`3.5x`** |

> Full interactive visualizers, proof walkthroughs, and 5 Spot-the-Bug AI PR drills live at **[Purple Maple Press — AI Coding Algorithm Traps](https://ai-purplemaple.com/learn/en/guides/ai-coding-algorithm-traps.html)** ([繁體中文](https://ai-purplemaple.com/learn/guides/ai-coding-algorithm-traps.html) · [简体中文](https://ai-purplemaple.com/learn/zh-cn/guides/ai-coding-algorithm-traps.html)).

---

## Rule Quick-Reference Cards (`ALG-001`..`ALG-007`)

Machine-readable catalog: [`specs/rules.json`](specs/rules.json)

### `ALG-001` — Head Insertion or Quadratic List Re-Concatenation in Loop (`O(n²)` -> `O(n)`)
Calling `list.insert(0, item)` or `xs = xs + [item]` inside a loop shifts or copies the backing array on every iteration. Use `collections.deque.appendleft()`, append-then-reverse, or in-place `+=`.  
*Interactive visualization & proof:* [Ch.01 Arrays & Lists](https://ai-purplemaple.com/learn/en/ch01.html)

### `ALG-002` — FIFO `list.pop(0)` Inside Loop (`O(n²)` -> `O(n)`)
Single-argument `list.pop(0)` shifts every remaining element left per dequeue (`dict.pop(0, default)` is excluded). Switch to `collections.deque.popleft()` for `O(1)` queue pops.  
*Interactive visualization & proof:* [Ch.02 Stacks & Queues](https://ai-purplemaple.com/learn/en/ch02.html)

### `ALG-003` — Loop-Invariant Sort or Expensive Compilation in Loop (`O(n² log n)` -> `O(n log n)`)
Calling `sorted()`, `.sort()`, or `re.compile()` on targets that do not depend on the loop variable repeats identical work every iteration. Hoist invariants outside the loop and pair with `bisect` when searching.  
*Interactive visualization & proof:* [Ch.03 Search & Sort](https://ai-purplemaple.com/learn/en/ch03.html)

### `ALG-004` — Linear Membership Scan (`in` / `not in` / `.index()` / `.remove()`) in Loop (`O(n*m)` -> `O(n+m)`)
Scanning lists or tuples inside loops or comprehensions degrades lookup to linear time. Materialize a `set` or `dict` outside the loop (`str`, `bytes`, `range`, and tiny `<= 8` constant literals are excluded).  
*Interactive visualization & proof:* [Ch.04 Hash Tables & BST](https://ai-purplemaple.com/learn/en/ch04.html)

### `ALG-005` — Recursive Graph Traversal Without Visited Guard (`O(b^d)` -> `O(V + E)`)
Recursing over `graph[u]` or `adj.get(u)` neighbors without tracking visited nodes risks infinite cycles or exponential DAG path re-walks. Add a `visited` set guard or iterative `deque` BFS.  
*Interactive visualization & proof:* [Ch.05 Graph Traversal & OOP](https://ai-purplemaple.com/learn/en/ch05.html)

### `ALG-006` — Uncached Overlapping Multi-Branch Recursion (`O(2ⁿ)` -> `O(n)`)
Functions with 2+ shifted recursive calls lacking `@functools.cache` / memo tables blow up exponentially (divide-and-conquer slices `arr[:mid]` and `.left`/`.right` tree walks are excluded). Add `@cache` or bottom-up DP.  
*Interactive visualization & proof:* [Ch.06 Dynamic Programming](https://ai-purplemaple.com/learn/en/ch06.html)

### `ALG-007` — Full `O(n log n)` Sort Only to Slice Top-K (`O(n log n)` -> `O(n log k)`)
Sorting an entire unsorted collection just to take `[:k]` or `[-k:]` wastes superlinear work when `k << n` (`[::-1]`, `[1:]`, and `[:]` are excluded). Use `heapq.nsmallest` / `heapq.nlargest`.  
*Interactive visualization & proof:* [Ch.07 Heaps & Top-K](https://ai-purplemaple.com/learn/en/ch07.html)

---

## 60-Second Quickstart

### Install (`Python >= 3.10`, zero dependencies)

```bash
git clone https://github.com/tbpfs/algo-complexity-guard.git
cd algo-complexity-guard
pip install -e . --no-deps --no-build-isolation
# Or run directly: python -m algo_complexity_guard --help
```

### CLI Usage

```bash
# Scan a directory or file (returns exit 1 when findings exist; add --exit-zero for advisory CI)
algo-complexity-guard scan src/

# Scan from stdin with JSON output and localized tutorial links (en | zh-TW | zh-CN)
cat snippet.py | algo-complexity-guard scan --stdin --json --locale en

# Suppress an intentional exception inline
# x in small_list  # algo-guard: ignore ALG-004

# Run built-in calibrated benchmark suite
algo-complexity-guard bench --suite all --repeats 5

# Fit Big-O scaling curve from timings recorded in ANY language
algo-complexity-guard fit --samples 1000:0.42,2000:1.68,4000:6.71

# Explicit CLI-only isolated subprocess timing of a local Python function
algo-complexity-guard bench --target module.py:my_fn --input-kind int_list --sizes 1000,2000,4000
```

---

## Connecting AI Coding Agents (Stdio MCP + `SKILL.md`)

Register the zero-dependency JSON-RPC 2.0 Stdio MCP server in your agent client (see [`examples/mcp-config.example.json`](examples/mcp-config.example.json)) and copy [`AGENTS.md`](AGENTS.md) or [`skills/algo-complexity-guard/SKILL.md`](skills/algo-complexity-guard/SKILL.md) into your repository.

### 5 Safe MCP Tools (Zero Arbitrary Code Execution)

| Tool | Purpose | Security Boundary |
| :--- | :--- | :--- |
| `algo_scan_code` | Static AST scan of Python snippet | `512 KiB` source cap, zero execution |
| `algo_scan_path` | Static AST scan of repo file/directory | Sandboxed to `ALGO_GUARD_ALLOWED_ROOT` / CWD; symlinks blocked |
| `algo_list_rules` | Return `ALG-001`..`ALG-007` catalog + canonical links | Read-only |
| `algo_benchmark_builtin` | Run built-in naive-vs-optimized suite | Repeats clamped `1..20` |
| `algo_fit_curve` | Language-agnostic `T(2n)/T(n)` curve fitter | Pure math only |

---

## Independent Open-Source Notice

`algo-complexity-guard` is an independent open-source project released under the [MIT License](LICENSE). It is not affiliated with or endorsed by xAI, SpaceX, OpenAI, Anthropic, or Google.
