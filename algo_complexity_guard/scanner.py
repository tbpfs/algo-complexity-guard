"""Static Python AST scanner for algorithmic complexity traps (ALG-001..ALG-007)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import io
import os
from pathlib import Path
import re
import tokenize
from typing import Any, Sequence

from .rules import RULES_BY_ID, normalize_locale

DEFAULT_MAX_SOURCE_BYTES = 524_288
DEFAULT_MAX_FILES = 500
DEFAULT_MAX_FILE_BYTES = 1_048_576
_SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules", "dist", "build"})

_CONFIDENCE_RANK = {"medium": 1, "high": 2}
_SUPPRESS_PRAGMA_RE = re.compile(r"#\s*algo-guard:\s*ignore\b(.*)$", re.IGNORECASE)
_RULE_TOKEN_RE = re.compile(r"\bALG-\d{3}\b", re.IGNORECASE)

_VISITED_TOKENS = ("visited", "seen", "vis", "explored", "marked", "in_stack")
_MEMO_NAMES = frozenset({"memo", "cache", "dp", "tbl", "table"})


@dataclass(frozen=True)
class Finding:
    """Single detected complexity anti-pattern."""

    rule_id: str
    file: str
    line: int
    col: int
    symbol: str
    confidence: str
    message: str
    fix_hint: str
    learn_url: str
    guide_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "file": self.file,
            "line": self.line,
            "col": self.col,
            "symbol": self.symbol,
            "confidence": self.confidence,
            "message": self.message,
            "fix_hint": self.fix_hint,
            "learn_url": self.learn_url,
            "guide_url": self.guide_url,
        }


def _validate_confidence(min_confidence: str) -> str:
    clean = min_confidence.strip().lower()
    if clean not in _CONFIDENCE_RANK:
        raise ValueError(
            f"Invalid min_confidence '{min_confidence}'. Expected 'high' or 'medium'."
        )
    return clean


def _validate_disabled_rules(disabled_rules: Sequence[str]) -> set[str]:
    disabled: set[str] = set()
    for item in disabled_rules:
        slug = item.strip().upper()
        if not slug:
            continue
        if slug not in RULES_BY_ID:  # algo-guard: ignore ALG-004
            raise ValueError(f"Unknown rule ID in disabled_rules: '{item}'")
        disabled.add(slug)
    return disabled


def _collect_suppressions(source: str) -> dict[int, set[str] | None]:
    """Extract inline `# algo-guard: ignore [ALG-XXX]` pragmas using Python tokenizer."""
    suppressions: dict[int, set[str] | None] = {}
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            if tok.type != tokenize.COMMENT:
                continue
            m = _SUPPRESS_PRAGMA_RE.search(tok.string)
            if not m:
                continue
            line_no = tok.start[0]
            tail = m.group(1)
            ids = {rid.upper() for rid in _RULE_TOKEN_RE.findall(tail)}
            suppressions[line_no] = ids if ids else None
    except (tokenize.TokenError, IndentationError):
        pass
    return suppressions


def _extract_target_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
    return names


def _collect_referenced_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
    return names


def _is_strict_zero(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
        and node.value == 0
    )


def _is_strict_int_const(node: ast.AST) -> int | None:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    ):
        return int(node.value)
    return None


def _type_from_annotation(ann: ast.AST | None) -> str:
    if ann is None:
        return "unknown"
    base = ann.value if isinstance(ann, ast.Subscript) else ann
    name = ""
    if isinstance(base, ast.Name):
        name = base.id
    elif isinstance(base, ast.Attribute):
        name = base.attr
    low = name.lower()
    if low in ("list", "sequence", "mutablesequence"):
        return "list"
    if low == "tuple":
        return "tuple"
    if low in ("set", "frozenset", "abstractset", "mutableset"):
        return "set"
    if low in ("dict", "mapping", "mutablemapping", "counter", "defaultdict", "ordereddict"):
        return "dict"
    if low == "deque":
        return "deque"
    if low == "str":
        return "str"
    if low == "bytes":
        return "bytes"
    if low == "range":
        return "range"
    return "unknown"


def _elem_type_from_annotation(ann: ast.AST | None) -> str:
    if not isinstance(ann, ast.Subscript):
        return "unknown"
    sl = ann.slice
    if isinstance(sl, ast.Tuple):
        if sl.elts:
            return _type_from_annotation(sl.elts[0])
        return "unknown"
    return _type_from_annotation(sl)


def _type_from_expr(
    expr: ast.AST,
    lookup: Any,
    fn_returns: dict[str, str] | None = None,
) -> str:
    if isinstance(expr, (ast.List, ast.ListComp)):
        return "list"
    if isinstance(expr, ast.Tuple):
        return "tuple"
    if isinstance(expr, (ast.Set, ast.SetComp)):
        return "set"
    if isinstance(expr, (ast.Dict, ast.DictComp)):
        return "dict"
    if isinstance(expr, ast.JoinedStr):
        return "str"
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        lt = _type_from_expr(expr.left, lookup, fn_returns)
        rt = _type_from_expr(expr.right, lookup, fn_returns)
        if lt == "set" or rt == "set":
            return "set"
    if isinstance(expr, ast.Constant):
        if isinstance(expr.value, str):
            return "str"
        if isinstance(expr.value, bytes):
            return "bytes"
        return "unknown"
    if isinstance(expr, ast.Name):
        return lookup(expr.id)
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id == "self":
        return lookup(f"self.{expr.attr}")
    if isinstance(expr, ast.Call):
        fn = expr.func
        if isinstance(fn, ast.Name):
            fname = fn.id
            if fname in ("list", "sorted"):
                return "list"
            if fname == "tuple":
                return "tuple"
            if fname in ("set", "frozenset"):
                return "set"
            if fname in ("dict", "Counter", "defaultdict", "OrderedDict"):
                return "dict"
            if fname == "deque":
                return "deque"
            if fname == "str":
                return "str"
            if fname == "bytes":
                return "bytes"
            if fname == "range":
                return "range"
            if fname == "reversed" and expr.args:
                return _type_from_expr(expr.args[0], lookup, fn_returns)
            if fn_returns and fname in fn_returns:
                return fn_returns[fname]
        elif isinstance(fn, ast.Attribute):
            if fn.attr in ("keys", "items"):
                return "set"
            if fn.attr == "values":
                return "list"
            if fn.attr in ("strip", "lstrip", "rstrip", "lower", "upper", "replace", "join", "format"):
                return "str"
            if fn.attr == "splitlines":
                return "list"
            if fn.attr in ("deque",):
                return "deque"
            if fn.attr in ("Counter", "defaultdict", "OrderedDict"):
                return "dict"
    return "unknown"


def _elem_type_from_expr(expr: ast.AST, lookup_elem: Any) -> str:
    if isinstance(expr, (ast.Tuple, ast.List, ast.Set)) and expr.elts:
        if all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in expr.elts):
            return "str"
        return "unknown"
    if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        elt = expr.elt
        if isinstance(elt, ast.Call) and isinstance(elt.func, ast.Attribute):
            if elt.func.attr in ("strip", "lower", "upper", "replace"):
                return "str"
        return "unknown"
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        lt = _elem_type_from_expr(expr.left, lookup_elem)
        if lt != "unknown":
            return lt
        return _elem_type_from_expr(expr.right, lookup_elem)
    if isinstance(expr, ast.Name):
        return lookup_elem(expr.id)
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id == "self":
        return lookup_elem(f"self.{expr.attr}")
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "reversed" and expr.args:
        return _elem_type_from_expr(expr.args[0], lookup_elem)
    return "unknown"


def _is_small_constant_literal(expr: ast.AST) -> bool:
    if not isinstance(expr, (ast.Tuple, ast.List, ast.Set)):
        return False
    if len(expr.elts) > 8:
        return False
    return all(isinstance(elt, ast.Constant) for elt in expr.elts)


def _is_cache_decorator(dec: ast.AST) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id in ("cache", "lru_cache")
    if isinstance(target, ast.Attribute):
        return target.attr in ("cache", "lru_cache")
    return False


def _call_targets_name(call: ast.Call, fn_name: str, inside_class: bool) -> bool:
    if isinstance(call.func, ast.Name) and call.func.id == fn_name:
        return True
    if (
        inside_class
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr == fn_name
    ):
        return True
    return False


def _expr_contains_slice(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.Slice) for sub in ast.walk(node))


def _expr_contains_tree_branch_attr(node: ast.AST) -> bool:
    return any(
        isinstance(sub, ast.Attribute) and sub.attr in ("left", "right")
        for sub in ast.walk(node)
    )


def _expr_has_arithmetic_shift(node: ast.AST) -> bool:
    return any(
        isinstance(sub, ast.BinOp) and isinstance(sub.op, (ast.Add, ast.Sub))
        for sub in ast.walk(node)
    )


def _is_topk_sorted_slice(sub: ast.Subscript) -> bool:
    if not isinstance(sub.value, ast.Call):
        return False
    fn = sub.value.func
    if not (isinstance(fn, ast.Name) and fn.id == "sorted"):
        return False
    sl = sub.slice
    if not isinstance(sl, ast.Slice):
        return False
    if sl.step is not None:
        step_val = _is_strict_int_const(sl.step)
        if step_val != 1:
            return False

    # Case 1: [:k] or [0:k] or [:N] (1 <= N <= 50)
    if sl.lower is None or _is_strict_zero(sl.lower):
        if sl.upper is None:
            return False  # excludes [:]
        upper_const = _is_strict_int_const(sl.upper)
        if upper_const is not None:
            return 1 <= upper_const <= 50
        return isinstance(sl.upper, (ast.Name, ast.Attribute, ast.BinOp, ast.Call))

    # Case 2: [-k:] or [-N:] (-50 <= -N <= -1)
    if sl.upper is None:
        if isinstance(sl.lower, ast.UnaryOp) and isinstance(sl.lower.op, ast.USub):
            operand_const = _is_strict_int_const(sl.lower.operand)
            if operand_const is not None:
                return 1 <= operand_const <= 50
            return isinstance(sl.lower.operand, (ast.Name, ast.Attribute, ast.BinOp, ast.Call))
        lower_const = _is_strict_int_const(sl.lower)
        if lower_const is not None:
            return -50 <= lower_const <= -1
    return False


class _ComplexityVisitor(ast.NodeVisitor):
    """AST visitor tracking scopes, loop depths, local/module types, and complexity traps."""

    def __init__(
        self,
        *,
        filename: str,
        suppressions: dict[int, set[str] | None],
        locale: str,
    ) -> None:
        self.filename = filename
        self.suppressions = suppressions
        self.locale = locale
        self.findings: list[Finding] = []
        self.scopes: list[dict[str, str]] = [{}]
        self.elem_scopes: list[dict[str, str]] = [{}]
        self.class_scope_indices: list[int] = []
        self.fn_return_types: dict[str, str] = {}
        self.symbol_stack: list[str] = ["<module>"]
        self.class_depth = 0
        self.loop_depth = 0
        self.loop_targets: list[set[str]] = []

    def _lookup_type(self, name: str) -> str:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return "unknown"

    def _lookup_elem_type(self, name: str) -> str:
        for scope in reversed(self.elem_scopes):
            if name in scope:
                return scope[name]
        return "unknown"

    def _set_type(self, name: str, typ: str, elem_typ: str = "unknown", *, class_attr: bool = False) -> None:
        idx = self.class_scope_indices[-1] if (class_attr and self.class_scope_indices) else -1
        if typ != "unknown":
            self.scopes[idx][name] = typ
        if elem_typ != "unknown":
            self.elem_scopes[idx][name] = elem_typ

    def _active_loop_target_names(self) -> set[str]:
        merged: set[str] = set()
        for group in self.loop_targets:
            merged.update(group)
        return merged

    def _emit(
        self,
        rule_id: str,
        node: ast.AST,
        *,
        confidence: str | None = None,
        detail: str = "",
    ) -> None:
        line = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0) + 1
        supp = self.suppressions.get(line, "__MISS__")
        if supp is None:
            return
        if isinstance(supp, set) and rule_id in supp:
            return

        spec = RULES_BY_ID[rule_id]
        eff_conf = confidence or spec.default_confidence
        msg = f"{spec.title} ({spec.bad_complexity} -> {spec.good_complexity})"
        if detail:
            msg = f"{msg}: {detail}"
        self.findings.append(
            Finding(
                rule_id=rule_id,
                file=self.filename,
                line=line,
                col=col,
                symbol=".".join(self.symbol_stack),
                confidence=eff_conf,
                message=msg,
                fix_hint=spec.fix_hint,
                learn_url=spec.learn_urls[self.locale],
                guide_url=spec.guide_urls[self.locale],
            )
        )

    def _record_target_type(self, target: ast.AST, value: ast.AST | None, ann: ast.AST | None = None) -> None:
        inferred = _type_from_annotation(ann)
        elem_inferred = _elem_type_from_annotation(ann)
        if inferred == "unknown" and value is not None:
            inferred = _type_from_expr(value, self._lookup_type, self.fn_return_types)
        if elem_inferred == "unknown" and value is not None:
            elem_inferred = _elem_type_from_expr(value, self._lookup_elem_type)
        if isinstance(target, ast.Name):
            self._set_type(target.id, inferred, elem_inferred)
        elif (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
        ):
            self._set_type(f"self.{target.attr}", inferred, elem_inferred, class_attr=True)

    def visit_Assign(self, node: ast.Assign) -> None:
        for tgt in node.targets:
            self._record_target_type(tgt, node.value)

        if self.loop_depth >= 1 and len(node.targets) == 1 and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Add):
            tgt = node.targets[0]
            tgt_name = tgt.id if isinstance(tgt, ast.Name) else (
                f"self.{tgt.attr}" if isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name) and tgt.value.id == "self" else None
            )
            if tgt_name is not None:
                left = node.value.left
                right = node.value.right
                left_name = left.id if isinstance(left, ast.Name) else (
                    f"self.{left.attr}" if isinstance(left, ast.Attribute) and isinstance(left.value, ast.Name) and left.value.id == "self" else None
                )
                right_name = right.id if isinstance(right, ast.Name) else (
                    f"self.{right.attr}" if isinstance(right, ast.Attribute) and isinstance(right.value, ast.Name) and right.value.id == "self" else None
                )
                other: ast.AST | None = None
                if left_name == tgt_name:
                    other = right
                elif right_name == tgt_name:
                    other = left
                if other is not None and _type_from_expr(other, self._lookup_type, self.fn_return_types) == "list":
                    self._emit("ALG-001", node, confidence="high", detail="re-concatenating list via `xs = xs + [...]` inside loop")

        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._record_target_type(node.target, node.value, node.annotation)
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.op, ast.Add) and isinstance(node.target, ast.Name):
            if _type_from_expr(node.value, self._lookup_type, self.fn_return_types) == "list" and self._lookup_type(node.target.id) == "unknown":
                self._set_type(node.target.id, "list")
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        # Iter is evaluated once before entering the loop
        self.visit(node.iter)
        if isinstance(node.target, ast.Name):
            elem_t = _elem_type_from_expr(node.iter, self._lookup_elem_type)
            if elem_t != "unknown":
                self._set_type(node.target.id, elem_t)
        self.loop_depth += 1
        self.loop_targets.append(_extract_target_names(node.target))
        try:
            self.visit(node.target)
            for stmt in node.body:
                self.visit(stmt)
            for stmt in node.orelse:
                self.visit(stmt)
        finally:
            self.loop_targets.pop()
            self.loop_depth -= 1

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.visit(node.iter)
        if isinstance(node.target, ast.Name):
            elem_t = _elem_type_from_expr(node.iter, self._lookup_elem_type)
            if elem_t != "unknown":
                self._set_type(node.target.id, elem_t)
        self.loop_depth += 1
        self.loop_targets.append(_extract_target_names(node.target))
        try:
            self.visit(node.target)
            for stmt in node.body:
                self.visit(stmt)
            for stmt in node.orelse:
                self.visit(stmt)
        finally:
            self.loop_targets.pop()
            self.loop_depth -= 1

    def visit_While(self, node: ast.While) -> None:
        self.loop_depth += 1
        self.loop_targets.append(set())
        try:
            self.visit(node.test)
            for stmt in node.body:
                self.visit(stmt)
            for stmt in node.orelse:
                self.visit(stmt)
        finally:
            self.loop_targets.pop()
            self.loop_depth -= 1

    def _visit_comprehension(self, node: ast.AST, generators: list[ast.comprehension], payload_nodes: list[ast.AST]) -> None:
        added_depths = 0
        try:
            for gen in generators:
                self.visit(gen.iter)
                if isinstance(gen.target, ast.Name):
                    elem_t = _elem_type_from_expr(gen.iter, self._lookup_elem_type)
                    if elem_t != "unknown":
                        self._set_type(gen.target.id, elem_t)
                self.loop_depth += 1
                self.loop_targets.append(_extract_target_names(gen.target))
                added_depths += 1
                self.visit(gen.target)
                for cond in gen.ifs:
                    self.visit(cond)
            for p in payload_nodes:
                self.visit(p)
        finally:
            for _ in range(added_depths):
                self.loop_targets.pop()
                self.loop_depth -= 1

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node, node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node, node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node, node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node, node.generators, [node.key, node.value])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw)

        saved_depth = self.loop_depth
        saved_targets = self.loop_targets
        self.loop_depth = 0
        self.loop_targets = []
        self.class_depth += 1
        self.symbol_stack.append(node.name)
        self.class_scope_indices.append(len(self.scopes))
        self.scopes.append({})
        self.elem_scopes.append({})
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self.elem_scopes.pop()
            self.scopes.pop()
            self.class_scope_indices.pop()
            self.symbol_stack.pop()
            self.class_depth -= 1
            self.loop_depth = saved_depth
            self.loop_targets = saved_targets

    def visit_Lambda(self, node: ast.Lambda) -> None:
        for d in node.args.defaults:
            self.visit(d)
        for d in node.args.kw_defaults:
            if d is not None:
                self.visit(d)

        saved_depth = self.loop_depth
        saved_targets = self.loop_targets
        self.loop_depth = 0
        self.loop_targets = []
        self.scopes.append({})
        self.elem_scopes.append({})
        try:
            self.visit(node.body)
        finally:
            self.elem_scopes.pop()
            self.scopes.pop()
            self.loop_depth = saved_depth
            self.loop_targets = saved_targets

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for d in node.args.defaults:
            self.visit(d)
        for d in node.args.kw_defaults:
            if d is not None:
                self.visit(d)

        ret_t = _type_from_annotation(node.returns)
        if ret_t != "unknown" and self.class_depth == 0:
            self.fn_return_types[node.name] = ret_t

        saved_depth = self.loop_depth
        saved_targets = self.loop_targets
        self.loop_depth = 0
        self.loop_targets = []
        self.symbol_stack.append(node.name)

        fn_scope: dict[str, str] = {}
        fn_elem_scope: dict[str, str] = {}
        all_args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        if node.args.vararg:
            all_args.append(node.args.vararg)
        if node.args.kwarg:
            all_args.append(node.args.kwarg)
        for arg in all_args:
            t = _type_from_annotation(arg.annotation)
            if t != "unknown":
                fn_scope[arg.arg] = t
            et = _elem_type_from_annotation(arg.annotation)
            if et != "unknown":
                fn_elem_scope[arg.arg] = et

        # Infer set/dict variables from method usage inside function body (e.g. visited.add(...))
        for stmt in node.body:
            for sub in self._iter_fn_body_nodes(stmt):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name):
                    rname = sub.func.value.id
                    if rname not in fn_scope:
                        if sub.func.attr in ("add", "discard", "intersection", "union"):
                            fn_scope[rname] = "set"
                        elif sub.func.attr in ("setdefault", "get"):
                            fn_scope[rname] = "dict"

        self.scopes.append(fn_scope)
        self.elem_scopes.append(fn_elem_scope)
        try:
            self._audit_function_recursion(node)
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self.elem_scopes.pop()
            self.scopes.pop()
            self.symbol_stack.pop()
            self.loop_depth = saved_depth
            self.loop_targets = saved_targets

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _iter_fn_body_nodes(self, root: ast.AST) -> list[ast.AST]:
        """Collect AST nodes inside a function body without crossing into nested defs."""
        collected: list[ast.AST] = []
        stack: list[ast.AST] = list(ast.iter_child_nodes(root))
        while stack:
            cur = stack.pop()
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            collected.append(cur)
            stack.extend(ast.iter_child_nodes(cur))
        return collected

    def _audit_function_recursion(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        inside_cls = self.class_depth > 0
        body_nodes: list[ast.AST] = []
        for stmt in node.body:
            body_nodes.append(stmt)
            body_nodes.extend(self._iter_fn_body_nodes(stmt))

        self_calls = [
            n
            for n in body_nodes
            if isinstance(n, ast.Call) and _call_targets_name(n, node.name, inside_cls)
        ]
        if not self_calls:
            return

        # ALG-005: recursive graph subscript/.get neighbor loop without visited guard
        neighbor_loops: list[ast.For | ast.AsyncFor] = []
        for n in body_nodes:
            if isinstance(n, (ast.For, ast.AsyncFor)):
                it = n.iter
                is_adj = isinstance(it, ast.Subscript) or (
                    isinstance(it, ast.Call)
                    and isinstance(it.func, ast.Attribute)
                    and it.func.attr == "get"
                )
                if is_adj:
                    neighbor_loops.append(n)

        if neighbor_loops:
            all_names = {
                n.id.lower() for n in body_nodes if isinstance(n, ast.Name)
            }
            all_args = {
                a.arg.lower()
                for a in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                )
            }
            has_visited_name = any(
                any(tok == name or tok in name for tok in _VISITED_TOKENS)
                for name in (all_names | all_args)
            )
            has_set_add = any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and n.func.attr == "add"
                for n in body_nodes
            )
            has_param_membership = any(
                isinstance(n, ast.Compare)
                and any(isinstance(op, (ast.In, ast.NotIn)) for op in n.ops)
                and any(isinstance(c, ast.Name) and c.id.lower() in all_args for c in n.comparators)
                for n in body_nodes
            )
            if not (has_visited_name or has_set_add or has_param_membership):
                self._emit(
                    "ALG-005",
                    neighbor_loops[0],
                    confidence="medium",
                    detail=f"recursive traversal in '{node.name}' lacks visited/seen guard",
                )

        # ALG-006: uncached overlapping multi-branch recursion (excluding D&C slices & tree left/right)
        if len(self_calls) >= 2:
            if any(_is_cache_decorator(d) for d in node.decorator_list):
                return
            has_memo = any(
                isinstance(n, ast.Name) and n.id.lower() in _MEMO_NAMES
                for n in body_nodes
            )
            if has_memo:
                return
            if any(
                _expr_contains_slice(c) or _expr_contains_tree_branch_attr(c)
                for c in self_calls
            ):
                return
            shifted_calls = [c for c in self_calls if _expr_has_arithmetic_shift(c)]
            if len(shifted_calls) >= 2:
                self._emit(
                    "ALG-006",
                    node,
                    confidence="high",
                    detail=f"'{node.name}' makes {len(self_calls)} overlapping recursive calls without @cache/memo",
                )

    def visit_Call(self, node: ast.Call) -> None:
        if self.loop_depth >= 1:
            active_targets = self._active_loop_target_names()

            # ALG-001: x.insert(0, ...)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "insert"
                and len(node.args) == 2
                and _is_strict_zero(node.args[0])
            ):
                recv_type = _type_from_expr(node.func.value, self._lookup_type, self.fn_return_types)
                if recv_type not in ("dict", "deque", "set"):
                    conf = "high" if recv_type == "list" else "medium"
                    self._emit("ALG-001", node, confidence=conf, detail=".insert(0, ...) inside loop")

            # ALG-002: single-arg .pop(0) (excluding dict.pop(0, default) and known dict/deque)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "pop"
                and len(node.args) == 1
                and not node.keywords
                and _is_strict_zero(node.args[0])
            ):
                recv_type = _type_from_expr(node.func.value, self._lookup_type, self.fn_return_types)
                if recv_type not in ("dict", "deque", "set"):
                    conf = "high" if recv_type == "list" else "medium"
                    self._emit("ALG-002", node, confidence=conf, detail=".pop(0) inside loop")

            # ALG-003: loop-invariant sorted(...) / .sort() / re.compile(...)
            is_sorted = isinstance(node.func, ast.Name) and node.func.id == "sorted"
            is_dot_sort = isinstance(node.func, ast.Attribute) and node.func.attr == "sort"
            is_re_compile = (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "compile"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "re"
            )
            if is_sorted or is_re_compile:
                used_names: set[str] = set()
                for arg in node.args:
                    used_names.update(_collect_referenced_names(arg))
                for kw in node.keywords:
                    used_names.update(_collect_referenced_names(kw.value))
                if not (used_names & active_targets):
                    kind = "sorted()" if is_sorted else "re.compile()"
                    self._emit("ALG-003", node, confidence="high", detail=f"loop-invariant {kind} inside loop")
            elif is_dot_sort and isinstance(node.func, ast.Attribute):
                used_names = _collect_referenced_names(node.func.value)
                for kw in node.keywords:
                    used_names.update(_collect_referenced_names(kw.value))
                if not (used_names & active_targets):
                    self._emit("ALG-003", node, confidence="high", detail="loop-invariant .sort() inside loop")

            # ALG-004: .index() / .remove() on sequence inside loop
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in ("index", "remove")
            ):
                recv_type = _type_from_expr(node.func.value, self._lookup_type, self.fn_return_types)
                if recv_type not in ("str", "bytes", "set", "dict"):
                    conf = "high" if recv_type in ("list", "tuple") else "medium"
                    self._emit("ALG-004", node, confidence=conf, detail=f".{node.func.attr}() linear scan inside loop")

        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        if self.loop_depth >= 1:
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, (ast.In, ast.NotIn)):
                    if _is_small_constant_literal(comp):
                        continue
                    comp_type = _type_from_expr(comp, self._lookup_type, self.fn_return_types)
                    if comp_type in ("set", "dict", "str", "bytes", "range"):
                        continue
                    conf = "high" if comp_type in ("list", "tuple") else "medium"
                    op_lbl = "in" if isinstance(op, ast.In) else "not in"
                    self._emit("ALG-004", node, confidence=conf, detail=f"linear '{op_lbl}' lookup inside loop")
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if _is_topk_sorted_slice(node):
            conf = "high" if self.loop_depth >= 1 else "medium"
            self._emit("ALG-007", node, confidence=conf, detail="full sort sliced to top-k; consider heapq")
        self.generic_visit(node)


def scan_source_report(
    source: str,
    *,
    filename: str = "<string>",
    min_confidence: str = "medium",
    disabled_rules: Sequence[str] = (),
    locale: str = "en",
    max_source_bytes: int = DEFAULT_MAX_SOURCE_BYTES,
) -> dict[str, Any]:
    """Scan Python source text and return a structured report without crashing on parse errors."""
    if not isinstance(source, str):
        raise ValueError("'source' must be a string.")
    eff_locale = normalize_locale(locale)
    eff_conf = _validate_confidence(min_confidence)
    disabled = _validate_disabled_rules(disabled_rules)

    byte_len = len(source.encode("utf-8"))
    if byte_len > max_source_bytes:
        raise ValueError(
            f"Source size ({byte_len} bytes) exceeds max_source_bytes ({max_source_bytes})."
        )

    try:
        tree = ast.parse(source, filename=filename)
    except (SyntaxError, RecursionError) as exc:
        return {
            "ok": False,
            "file": filename,
            "parse_error": f"{type(exc).__name__}: {exc}",
            "findings": [],
        }

    suppressions = _collect_suppressions(source)
    visitor = _ComplexityVisitor(
        filename=filename,
        suppressions=suppressions,
        locale=eff_locale,
    )
    visitor.visit(tree)

    min_rank = _CONFIDENCE_RANK[eff_conf]
    filtered = [
        f
        for f in visitor.findings
        if f.rule_id not in disabled and _CONFIDENCE_RANK[f.confidence] >= min_rank
    ]
    return {
        "ok": True,
        "file": filename,
        "parse_error": None,
        "findings": filtered,
    }


def scan_source(
    source: str,
    *,
    filename: str = "<string>",
    min_confidence: str = "medium",
    disabled_rules: Sequence[str] = (),
    locale: str = "en",
    max_source_bytes: int = DEFAULT_MAX_SOURCE_BYTES,
) -> list[Finding]:
    """Scan Python source text and return filtered Finding objects (raises SyntaxError on invalid code)."""
    report = scan_source_report(
        source,
        filename=filename,
        min_confidence=min_confidence,
        disabled_rules=disabled_rules,
        locale=locale,
        max_source_bytes=max_source_bytes,
    )
    if not report["ok"]:
        raise SyntaxError(report["parse_error"])
    return list(report["findings"])


def scan_path(
    path: Path,
    *,
    min_confidence: str = "medium",
    disabled_rules: Sequence[str] = (),
    locale: str = "en",
    allowed_root: Path | None = None,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> dict[str, Any]:
    """Scan a Python file or directory tree safely with root sandbox and symlink guards."""
    eff_locale = normalize_locale(locale)
    eff_conf = _validate_confidence(min_confidence)
    disabled = _validate_disabled_rules(disabled_rules)

    raw_path = Path(path)
    if not raw_path.exists():
        raise FileNotFoundError(f"Scan target does not exist: {raw_path}")
    if raw_path.is_symlink() and allowed_root is not None:
        raise ValueError("Refusing symlink scan target inside sandboxed mode.")

    resolved_target = raw_path.resolve()
    if allowed_root is not None:
        root_resolved = Path(allowed_root).resolve()
        if not resolved_target.is_relative_to(root_resolved):
            raise ValueError(
                f"Access denied: target '{raw_path}' escapes allowed root '{root_resolved}'."
            )

    py_files: list[Path] = []
    if resolved_target.is_file():
        if resolved_target.suffix == ".py":
            py_files.append(resolved_target)
    else:
        for dirpath, dirnames, filenames in os.walk(resolved_target, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames if d not in _SKIP_DIRS and not (Path(dirpath) / d).is_symlink()
            )
            for fn in sorted(filenames):
                if not fn.endswith(".py"):
                    continue
                cand = Path(dirpath) / fn
                if cand.is_symlink():
                    continue
                py_files.append(cand)
                if len(py_files) >= max_files:
                    break
            if len(py_files) >= max_files:
                break

    findings: list[dict[str, Any]] = []
    parse_errors: list[dict[str, str]] = []
    skipped_files: list[str] = []

    base_for_display = resolved_target.parent if resolved_target.is_file() else resolved_target
    for fpath in py_files:
        try:
            rel_display = str(fpath.relative_to(base_for_display)).replace("\\", "/")
        except ValueError:
            rel_display = fpath.name
        try:
            size = fpath.stat().st_size
            if size > max_file_bytes:
                skipped_files.append(f"{rel_display} (>{max_file_bytes} bytes)")
                continue
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            parse_errors.append({"file": rel_display, "error": str(exc)})
            continue

        rep = scan_source_report(
            text,
            filename=rel_display,
            min_confidence=eff_conf,
            disabled_rules=tuple(disabled),
            locale=eff_locale,
            max_source_bytes=max_file_bytes,
        )
        if not rep["ok"]:
            parse_errors.append({"file": rel_display, "error": str(rep["parse_error"])})
        else:
            findings.extend(f.to_dict() for f in rep["findings"])

    return {
        "ok": len(findings) == 0 and len(parse_errors) == 0,
        "files_scanned": len(py_files) - len(skipped_files),
        "finding_count": len(findings),
        "findings": findings,
        "parse_errors": parse_errors,
        "skipped_files": skipped_files,
        "min_confidence": eff_conf,
        "locale": eff_locale,
    }
