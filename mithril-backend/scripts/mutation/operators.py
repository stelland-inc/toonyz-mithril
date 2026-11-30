"""Mutation operators, set ``py-ast-v1``.

A port of the operators of M1-5's ``full_undo_m15.py`` (2026-11-26), kept mutant for mutant: the same sites in the same
order (``ast.walk`` order), the same skips and the same changes, so the tool reproduces M1-5's recorded campaign. Every
mutant is made mechanically from the module's syntax tree, so nothing is left out by choice:

- comparisons: ``==``/``!=``, ``<``/``>=``, ``>``/``<=``, ``in``/``not in``, ``is``/``is not`` swapped;
- ``and``/``or`` swapped; a ``not`` dropped;
- constants: ``True``/``False`` swapped; ``None`` -> ``""``; a number n -> n + 1; a string (not a docstring) -> ``"x"``
  (``"x"`` -> ``"y"``);
- the test of every ``if``, ``while`` and conditional expression -> ``True`` and -> ``False``; every comprehension
  filter -> ``True``;
- every statement that is a call (``x.append(...)``) -> ``pass``;
- every ``return <value>`` -> ``return None``; every ``continue`` -> ``pass``;
- ``+``/``-`` and ``|``/``&`` swapped.

Skipped, because a change there has no effect at run time and so proves nothing either way: docstrings, annotations, and
the message argument of the refusal calls a target names (``message_calls``; M1-5: ``ImportRefused(code, message)``).

The one change from ``full_undo_m15.py``: the message calls were hard-coded to ``ImportRefused``; here a target names
them. With ``ImportRefused`` named the sites are identical.

Each site also carries the line of its nearest ancestor that has one (a comprehension has none; its ``detail`` keeps
the historical ``L0``) and its scope: the qualified name of the enclosing function, or ``<module>``.
"""

from __future__ import annotations

import ast
import copy
import re
from dataclasses import dataclass

OPERATOR_SET = "py-ast-v1"

SWAP_CMP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.GtE, ast.GtE: ast.Lt, ast.Gt: ast.LtE, ast.LtE: ast.Gt,
            ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
SWAP_BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.BitOr: ast.BitAnd, ast.BitAnd: ast.BitOr}

MODULE_SCOPE = "<module>"


@dataclass(frozen=True)
class MessageCall:
    """A call whose argument ``arg`` (0-based) is a human message, skipped when the call has exactly ``nargs``
    positional arguments. M1-5: ``MessageCall("ImportRefused", 2, 1)``."""

    name: str
    nargs: int
    arg: int


@dataclass(frozen=True)
class Site:
    kind: str
    index: int  # position of the node in ast.walk order
    detail: str  # as full_undo_m15.py wrote it, e.g. "L113 If test -> True"
    line: int  # the node's line, or its nearest ancestor's
    scope: str  # enclosing function's qualified name, or "<module>"
    local: int  # ordinal of this site among the sites of its scope (stable while the scope's code is unchanged)

    @property
    def label(self) -> str:
        """``kind: detail``, the historical label (KILLED/SURVIVED lines, results.json)."""
        return f"{self.kind}: {self.detail}"

    @property
    def id(self) -> str:
        return f"{self.kind}@{self.index}"


def docstrings(tree: ast.AST) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def unevaluated(tree: ast.AST, message_calls: tuple[MessageCall, ...] | list[MessageCall] = ()) -> set[int]:
    """Nodes whose change can have no effect at run time: annotations (targets use ``from __future__ import
    annotations``) and the message argument of the named calls."""
    out: set[int] = set()

    def under(node: ast.AST | None) -> None:
        if node is not None:
            out.update(id(n) for n in ast.walk(node))

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            under(node.returns)
            for arg in [*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs, node.args.vararg, node.args.kwarg]:
                if arg is not None:
                    under(arg.annotation)
        elif isinstance(node, ast.AnnAssign):
            under(node.annotation)
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", "")
            for call in message_calls:
                if name == call.name and len(node.args) == call.nargs:
                    under(node.args[call.arg])
    return out


def _annotate(tree: ast.AST) -> tuple[dict[int, str], dict[int, int]]:
    """id(node) -> enclosing scope, and id(node) -> nearest line. A ``def`` statement itself, its decorators, defaults
    and annotations belong to the scope that runs the ``def``; its body belongs to the function."""
    scope_of: dict[int, str] = {}
    line_of: dict[int, int] = {}

    def visit(node: ast.AST, scope: str, prefix: str, line: int) -> None:
        line = getattr(node, "lineno", None) or line
        scope_of.setdefault(id(node), scope)
        line_of.setdefault(id(node), line)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner = f"{prefix}{node.name}"
            for field, value in ast.iter_fields(node):
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        if field == "body":
                            visit(child, inner, inner + ".", line)
                        else:
                            visit(child, scope, prefix, line)
            return
        if isinstance(node, ast.ClassDef):
            for field, value in ast.iter_fields(node):
                for child in value if isinstance(value, list) else [value]:
                    if isinstance(child, ast.AST):
                        visit(child, scope, f"{prefix}{node.name}." if field == "body" else prefix, line)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scope, prefix, line)

    visit(tree, MODULE_SCOPE, "", 0)
    return scope_of, line_of


def sites(tree: ast.AST, message_calls: tuple[MessageCall, ...] | list[MessageCall] = ()) -> list[Site]:
    """Every mutant of the module, in ``ast.walk`` order, exactly as ``full_undo_m15.sites`` lists them."""
    skip = docstrings(tree) | unevaluated(tree, message_calls)
    scope_of, line_of = _annotate(tree)
    raw: list[tuple[str, int, str, ast.AST]] = []
    for n, node in enumerate(ast.walk(tree)):
        if id(node) in skip:
            continue
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                if type(op) in SWAP_CMP:
                    raw.append(("cmp", n, f"L{line} {type(op).__name__}->{SWAP_CMP[type(op)].__name__} #{i}", node))
        elif isinstance(node, ast.BoolOp):
            raw.append(("bool", n, f"L{line} {type(node.op).__name__} swapped", node))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            raw.append(("not", n, f"L{line} not dropped", node))
        elif isinstance(node, ast.BinOp) and type(node.op) in SWAP_BIN:
            raw.append(("bin", n, f"L{line} {type(node.op).__name__}->{SWAP_BIN[type(node.op)].__name__}", node))
        elif isinstance(node, ast.Constant):
            v = node.value
            if isinstance(v, bool) or v is None or (isinstance(v, int) and not isinstance(v, bool)) or isinstance(v, str):
                raw.append(("const", n, f"L{line} constant {v!r:.40}", node))
        elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
            raw.append(("test_true", n, f"L{line} {type(node).__name__} test -> True", node))
            raw.append(("test_false", n, f"L{line} {type(node).__name__} test -> False", node))
        elif isinstance(node, ast.comprehension):
            for i, _ in enumerate(node.ifs):
                raw.append(("ifs_true", n, f"L{line} comprehension filter #{i} -> True", node))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            raw.append(("drop_call", n, f"L{line} call dropped", node))
        elif isinstance(node, ast.Return) and node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None):
            raw.append(("return_none", n, f"L{line} return None", node))
        elif isinstance(node, ast.Continue):
            raw.append(("no_continue", n, f"L{line} continue -> pass", node))
    out: list[Site] = []
    seen: dict[str, int] = {}
    for kind, index, detail, node in raw:
        scope = scope_of.get(id(node), MODULE_SCOPE)
        local = seen.get(scope, 0)
        seen[scope] = local + 1
        out.append(Site(kind, index, detail, line_of.get(id(node), 0), scope, local))
    return out


def mutate(tree: ast.AST, site: Site) -> str | None:
    """The module's source with this one mutant applied, or None when the mutant cannot be written."""
    kind, index, detail = site.kind, site.index, site.detail
    tree = copy.deepcopy(tree)
    nodes = list(ast.walk(tree))
    node = nodes[index]
    try:
        if kind == "cmp":
            i = int(re.search(r"#([0-9]+)", detail).group(1))
            node.ops[i] = SWAP_CMP[type(node.ops[i])]()
        elif kind == "bool":
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        elif kind == "return_none":
            node.value = ast.Constant(None)
        elif kind in ("not", "drop_call", "no_continue"):
            parent = next(p for p in nodes for f in ast.iter_fields(p)
                          for v in ([f[1]] if not isinstance(f[1], list) else f[1]) if v is node)
            replacement: ast.AST = node.operand if kind == "not" else ast.Pass()
            for field, value in ast.iter_fields(parent):
                if value is node:
                    setattr(parent, field, replacement)
                elif isinstance(value, list) and node in value:
                    value[value.index(node)] = replacement
        elif kind == "bin":
            node.op = SWAP_BIN[type(node.op)]()
        elif kind == "const":
            v = node.value
            if isinstance(v, bool):
                node.value = not v
            elif v is None:
                node.value = ""
            elif isinstance(v, int):
                node.value = v + 1
            else:
                node.value = "x" if v != "x" else "y"
        elif kind in ("test_true", "test_false"):
            node.test = ast.Constant(kind == "test_true")
        elif kind == "ifs_true":
            i = int(re.search(r"#([0-9]+)", detail).group(1))
            node.ifs[i] = ast.Constant(True)
        else:
            raise ValueError(f"unknown mutant kind {kind!r}")
        return ast.unparse(ast.fix_missing_locations(tree))
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 - a mutant that cannot be written is not run (as in full_undo_m15.py)
        return None
