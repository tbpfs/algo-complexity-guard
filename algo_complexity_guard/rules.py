"""Rule catalog (ALG-001..ALG-007) mapped to Purple Maple Press Ch.01-Ch.07 & Guide."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "zh-TW", "zh-CN")
_BASE_LEARN_URL = "https://ai-purplemaple.com/learn"


def normalize_locale(raw: str | None) -> str:
    """Normalize supported locale tags while rejecting unknown locales fail-closed."""
    if raw is None:
        return "en"
    cleaned = raw.strip()
    low = cleaned.lower().replace("_", "-")
    if low == "en":
        return "en"
    if low in ("zh-tw", "zh-hant"):
        return "zh-TW"
    if low in ("zh-cn", "zh-hans"):
        return "zh-CN"
    raise ValueError(
        f"Unsupported locale '{raw}'. Expected one of: {', '.join(SUPPORTED_LOCALES)}"
    )


def _chapter_urls(ch_file: str) -> dict[str, str]:
    return {
        "en": f"{_BASE_LEARN_URL}/en/{ch_file}",
        "zh-TW": f"{_BASE_LEARN_URL}/{ch_file}",
        "zh-CN": f"{_BASE_LEARN_URL}/zh-cn/{ch_file}",
    }


def _guide_urls() -> dict[str, str]:
    slug = "guides/ai-coding-algorithm-traps.html"
    return {
        "en": f"{_BASE_LEARN_URL}/en/{slug}",
        "zh-TW": f"{_BASE_LEARN_URL}/{slug}",
        "zh-CN": f"{_BASE_LEARN_URL}/zh-cn/{slug}",
    }


@dataclass(frozen=True)
class RuleSpec:
    """Metadata and 30/70 concise reference card for one complexity anti-pattern."""

    rule_id: str
    slug: str
    title: str
    chapter: str
    bad_complexity: str
    good_complexity: str
    default_confidence: str
    summary: str
    fix_hint: str
    bad_snippet: str
    good_snippet: str
    learn_urls: dict[str, str]
    guide_urls: dict[str, str]

    def to_dict(self, locale: str = "en") -> dict[str, Any]:
        loc = normalize_locale(locale)
        return {
            "rule_id": self.rule_id,
            "slug": self.slug,
            "title": self.title,
            "chapter": self.chapter,
            "bad_complexity": self.bad_complexity,
            "good_complexity": self.good_complexity,
            "default_confidence": self.default_confidence,
            "summary": self.summary,
            "fix_hint": self.fix_hint,
            "bad_snippet": self.bad_snippet,
            "good_snippet": self.good_snippet,
            "learn_url": self.learn_urls[loc],
            "guide_url": self.guide_urls[loc],
            "learn_urls": dict(self.learn_urls),
            "guide_urls": dict(self.guide_urls),
        }


_GUIDE_URLS = _guide_urls()

RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        rule_id="ALG-001",
        slug="front-insert-or-quadratic-list-rebuild",
        title="Head Insertion or Quadratic List Re-Concatenation in Loop",
        chapter="Ch.01 Arrays & Lists",
        bad_complexity="O(n^2)",
        good_complexity="O(n)",
        default_confidence="high",
        summary=(
            "Calling list.insert(0, item) or reassigning xs = xs + [item] inside a loop "
            "shifts or copies the entire array on every iteration, turning linear collection "
            "into O(n^2) work."
        ),
        fix_hint="Append and reverse once, use list += [...] (in-place extend), or use collections.deque.appendleft().",
        bad_snippet="for x in items:\n    out.insert(0, x)",
        good_snippet="dq = deque()\nfor x in items:\n    dq.appendleft(x)",
        learn_urls=_chapter_urls("ch01.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-002",
        slug="fifo-list-pop-zero-in-loop",
        title="FIFO list.pop(0) Inside Loop",
        chapter="Ch.02 Stacks & Queues",
        bad_complexity="O(n^2)",
        good_complexity="O(n)",
        default_confidence="high",
        summary=(
            "Using list.pop(0) as a queue shifts every remaining element left on each dequeue. "
            "Under large queues or BFS waves, throughput collapses quadratically."
        ),
        fix_hint="Replace list with collections.deque and call q.popleft() for O(1) dequeue.",
        bad_snippet="while queue:\n    item = queue.pop(0)",
        good_snippet="queue = deque(queue)\nwhile queue:\n    item = queue.popleft()",
        learn_urls=_chapter_urls("ch02.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-003",
        slug="loop-invariant-sort-or-compile",
        title="Repeated Loop-Invariant Sort or Object Compilation Inside Loop",
        chapter="Ch.03 Search, Sort & Loop Invariants",
        bad_complexity="O(n^2 log n)",
        good_complexity="O(n log n)",
        default_confidence="high",
        summary=(
            "Calling sorted(), .sort(), or re.compile() on loop-invariant targets repeats "
            "expensive O(m log m) sorting or pattern compilation on every iteration."
        ),
        fix_hint="Hoist invariant sorting, bisect indexes, and re.compile() outside the loop.",
        bad_snippet="for q in queries:\n    idx = sorted(pool).index(q)",
        good_snippet="ordered = sorted(pool)\nfor q in queries:\n    i = bisect_left(ordered, q)",
        learn_urls=_chapter_urls("ch03.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-004",
        slug="linear-membership-scan-in-loop",
        title="Linear Membership Scan (in / .index / .remove) in Loop",
        chapter="Ch.04 Hash Tables & BST",
        bad_complexity="O(n * m)",
        good_complexity="O(n + m)",
        default_confidence="high",
        summary=(
            "Scanning a list or tuple with `in`, `not in`, `.index()`, or `.remove()` inside a "
            "loop degrades lookup from O(1) to O(m), creating silent O(n * m) bottlenecks."
        ),
        fix_hint="Materialize a set or dict outside the loop for O(1) average hash lookups.",
        bad_snippet="return [x for x in stream if x in allowlist]",
        good_snippet="allow_set = set(allowlist)\nreturn [x for x in stream if x in allow_set]",
        learn_urls=_chapter_urls("ch04.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-005",
        slug="unguarded-recursive-graph-traversal",
        title="Recursive Graph Traversal Without Visited Guard",
        chapter="Ch.05 Graph Traversal & OOP",
        bad_complexity="O(b^d) / Cycle Risk",
        good_complexity="O(V + E)",
        default_confidence="medium",
        summary=(
            "Recursing over graph[node] or adj.get(node) neighbors without tracking visited "
            "nodes risks infinite cycles or exponential re-exploration on DAGs."
        ),
        fix_hint="Track visited nodes in a set before recursing or switch to an iterative deque BFS.",
        bad_snippet="def walk(u):\n    for v in graph[u]:\n        walk(v)",
        good_snippet="def walk(u, seen):\n    for v in graph[u]:\n        if v not in seen:\n            seen.add(v); walk(v, seen)",
        learn_urls=_chapter_urls("ch05.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-006",
        slug="uncached-overlapping-recursion",
        title="Uncached Overlapping Multi-Branch Recursion",
        chapter="Ch.06 Dynamic Programming & Memoization",
        bad_complexity="O(2^n)",
        good_complexity="O(n)",
        default_confidence="high",
        summary=(
            "Making 2+ recursive calls over shifted indices or scalar subproblems without "
            "@functools.cache or a memo table recomputes identical subtrees exponentially."
        ),
        fix_hint="Add @functools.cache / @lru_cache or rewrite as bottom-up dynamic programming.",
        bad_snippet="def fib(n):\n    return n if n < 2 else fib(n - 1) + fib(n - 2)",
        good_snippet="@cache\ndef fib(n):\n    return n if n < 2 else fib(n - 1) + fib(n - 2)",
        learn_urls=_chapter_urls("ch06.html"),
        guide_urls=_GUIDE_URLS,
    ),
    RuleSpec(
        rule_id="ALG-007",
        slug="full-sort-for-topk-slice",
        title="Full O(n log n) Sort Only to Slice Top-K",
        chapter="Ch.07 Heaps & Top-K",
        bad_complexity="O(n log n)",
        good_complexity="O(n log k)",
        default_confidence="medium",
        summary=(
            "Sorting an entire collection only to take [:k] or [-k:] discards most of the work "
            "when k << n, especially inside streaming or batched ranking paths."
        ),
        fix_hint="Use heapq.nsmallest(k, items) or heapq.nlargest(k, items) for small k.",
        bad_snippet="top5 = sorted(scores, reverse=True)[:5]",
        good_snippet="top5 = heapq.nlargest(5, scores)",
        learn_urls=_chapter_urls("ch07.html"),
        guide_urls=_GUIDE_URLS,
    ),
)

RULES_BY_ID: dict[str, RuleSpec] = {rule.rule_id: rule for rule in RULES}


def export_rules_json() -> dict[str, Any]:
    """Build deterministic JSON payload matching specs/rules.json."""
    return {
        "schema_version": "1.0",
        "tool": "algo-complexity-guard",
        "supported_locales": list(SUPPORTED_LOCALES),
        "rules": [r.to_dict("en") for r in RULES],
    }
