"""Diff scope: which parts of a module changed since a base commit.

A part's hash is the SHA-256 of its syntax tree without positions (``ast.dump(..., include_attributes=False)``), so a
change of layout or comments alone is not a change, while any change to the code, a docstring included, is.

Two granularities. A target chooses with ``diff_granularity`` (``target.py``); ``member`` is the default.

**``member``** (tool 1.3.0): every site is placed in a *block*.

- A site inside a function body: the function's scope, as before (qualified name, ``Class.method``, ``outer.inner``;
  its hash is the whole ``def``, decorators and body). A change inside a function selects that whole function.
- A site outside every function body falls in the member that holds it:

  - a ``def``'s decorators, defaults and other header parts: the function's own block (the function's qualified name,
    the same hash), so ``@field_validator("x")`` goes with its method;
  - a class's decorators, bases and keywords: ``class <Qualified>``, hashed without the class body;
  - every other statement of a class body or of the module: its own block. ``x = ...``, ``x: T = ...`` and ``x += ...``
    with a plain name are named ``<prefix>x`` (``Job.status``, ``MAX_RETRIES``); any other statement is named by its
    kind and its ordinal among the unnamed statements of that kind in that body (``Job.<If 0>``, ``<Try 1>``). A
    ``def`` or ``class`` nested in such a statement (``if TYPE_CHECKING: ...``) is its own block, and the statement's
    hash leaves it out.

  So one changed line in a class body (a field's annotation, say) selects that field, not the whole class and every
  other module-level line. Two blocks with one name are hashed together. A statement inserted before an unnamed one
  shifts the ordinals after it: those blocks count as changed (wider, never narrower).

**``module``** (tool 1.2.0 and before, kept for a target that asks for it): the scopes of ``scope_hashes``: each
function, plus one ``<module>`` scope, the module with every function body replaced by ``pass``, so module-level code,
class bodies, decorators, defaults and the set of functions are all in it; one changed line there selects every site
outside a function body.

A block or scope is changed when its hash differs from the base's or the base has none of that name; a module the base
does not have is changed everywhere. A diff-scoped campaign mutates only the sites whose block (or scope) changed.

``scope_hashes`` also keys the cache and the equivalence register (by each site's ``scope``), in both granularities.
"""

from __future__ import annotations

import ast
import copy
import hashlib

from .operators import MODULE_SCOPE

GRANULARITIES = ("member", "module")
DEFAULT_GRANULARITY = "member"
_DEF = (ast.FunctionDef, ast.AsyncFunctionDef)


def _hash(node: ast.AST) -> str:
    return hashlib.sha256(ast.dump(node, include_attributes=False).encode("utf-8")).hexdigest()


def _combine(out: dict[str, str], name: str, h: str) -> None:
    # Two parts of one name in one scope: both are hashed together, in order.
    out[name] = h if name not in out else hashlib.sha256((out[name] + h).encode()).hexdigest()


def scope_hashes(tree: ast.AST) -> dict[str, str]:
    out: dict[str, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _DEF):
                name = f"{prefix}{child.name}"
                _combine(out, name, _hash(child))
                visit(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    stripped = copy.deepcopy(tree)
    for node in ast.walk(stripped):
        if isinstance(node, _DEF):
            node.body = [ast.Pass()]
    out[MODULE_SCOPE] = _hash(stripped)
    return out


def changed_scopes(base_source: str | None, head_tree: ast.AST) -> dict:
    """The ``module`` granularity (legacy)."""
    head = scope_hashes(head_tree)
    if base_source is None:
        return {"base_has_module": False, "changed": sorted(head), "unchanged": [], "removed": []}
    base = scope_hashes(ast.parse(base_source))
    changed = sorted(s for s in head if base.get(s) != head[s])
    return {"base_has_module": True, "changed": changed, "unchanged": sorted(s for s in head if s not in changed),
            "removed": sorted(set(base) - set(head))}


# --- the member granularity ---------------------------------------------------------------------------------------

class _LeaveOutNested(ast.NodeTransformer):
    """A statement's hash without the defs and classes nested in it (they are blocks of their own)."""

    def visit_FunctionDef(self, node):  # noqa: N802
        return ast.Expr(ast.Name(id=f"def {node.name}", ctx=ast.Load()))

    visit_AsyncFunctionDef = visit_FunctionDef  # noqa: N815 - the name NodeTransformer dispatches on

    def visit_ClassDef(self, node):  # noqa: N802
        return ast.Expr(ast.Name(id=f"class {node.name}", ctx=ast.Load()))


def _member_name(stmt: ast.stmt, prefix: str, counters: dict[str, int]) -> str:
    target = None
    if isinstance(stmt, ast.Assign) and stmt.targets and all(isinstance(t, ast.Name) for t in stmt.targets):
        target = ",".join(t.id for t in stmt.targets)
    elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) and isinstance(stmt.target, ast.Name):
        target = stmt.target.id
    if target is not None:
        return f"{prefix}{target}"
    kind = type(stmt).__name__
    k = counters.get(kind, 0)
    counters[kind] = k + 1
    return f"{prefix}<{kind} {k}>"


def _members(tree: ast.AST) -> tuple[dict[int, str], dict[str, str]]:
    """(id(node) -> block, block -> hash) for every node outside a function body, and the hashes of the member
    blocks that are not functions (function blocks take their hash from ``scope_hashes``)."""
    block_of: dict[int, str] = {}
    hashes: dict[str, str] = {}

    def mark_def(node: ast.AST, prefix: str) -> None:
        name = f"{prefix}{node.name}"
        block_of[id(node)] = name
        for field, value in ast.iter_fields(node):
            if field == "body":
                continue  # the body is the function's scope (operators._annotate)
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    for n in ast.walk(child):
                        block_of[id(n)] = name

    def mark_class(node: ast.ClassDef, prefix: str) -> None:
        qual = f"{prefix}{node.name}"
        header = f"class {qual}"
        bare = copy.deepcopy(node)
        bare.body = []
        _combine(hashes, header, _hash(bare))
        block_of[id(node)] = header
        for field, value in ast.iter_fields(node):
            if field == "body":
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    for n in ast.walk(child):
                        block_of[id(n)] = header
        container(node.body, qual + ".")

    def nested(node: ast.AST, prefix: str) -> None:
        if isinstance(node, _DEF):
            mark_def(node, prefix)
        else:
            mark_class(node, prefix)

    def statement(stmt: ast.stmt, prefix: str, counters: dict[str, int]) -> None:
        if isinstance(stmt, (*_DEF, ast.ClassDef)):
            nested(stmt, prefix)
            return
        name = _member_name(stmt, prefix, counters)
        _combine(hashes, name, _hash(_LeaveOutNested().visit(copy.deepcopy(stmt))))
        todo = [stmt]
        while todo:
            node = todo.pop()
            if node is not stmt and isinstance(node, (*_DEF, ast.ClassDef)):
                nested(node, prefix)  # a def or class inside an if/try/with: its own block, same prefix
                continue
            block_of[id(node)] = name
            todo.extend(ast.iter_child_nodes(node))

    def container(body: list[ast.stmt], prefix: str) -> None:
        counters: dict[str, int] = {}
        for stmt in body:
            statement(stmt, prefix, counters)

    container(getattr(tree, "body", []), "")
    return block_of, hashes


def block_hashes(tree: ast.AST) -> dict[str, str]:
    """Every block of the ``member`` granularity and its hash: the functions (from ``scope_hashes``) and the members."""
    out = {k: v for k, v in scope_hashes(tree).items() if k != MODULE_SCOPE}
    for name, h in _members(tree)[1].items():
        _combine(out, name, h)
    return out


def site_blocks(tree: ast.AST, all_sites) -> list[str]:
    """The block of each site, in order. A site inside a function body keeps its scope; any other site gets the member
    that holds it (``MODULE_SCOPE`` only for a node no member reaches, which then counts as changed)."""
    block_of = _members(tree)[0]
    nodes = list(ast.walk(tree))
    return [s.scope if s.scope != MODULE_SCOPE else block_of.get(id(nodes[s.index]), MODULE_SCOPE) for s in all_sites]


def changed_blocks(base_source: str | None, head_tree: ast.AST) -> dict:
    """The ``member`` granularity: the same record as ``changed_scopes``, over blocks."""
    head = block_hashes(head_tree)
    if base_source is None:
        return {"base_has_module": False, "changed": sorted(head), "unchanged": [], "removed": []}
    base = block_hashes(ast.parse(base_source))
    changed = sorted(s for s in head if base.get(s) != head[s])
    return {"base_has_module": True, "changed": changed, "unchanged": sorted(s for s in head if s not in changed),
            "removed": sorted(set(base) - set(head))}


def diff_selection(granularity: str, base_source: str | None, head_tree: ast.AST, all_sites) -> tuple[dict, list[str]]:
    """(the diff record, the block or scope of each site) in the given granularity. A site is in scope when its block
    is in ``record["changed"]``; a site no member reaches (block ``<module>`` in the member granularity) is always in
    scope."""
    if granularity not in GRANULARITIES:
        raise ValueError(f"unknown diff granularity {granularity!r}")
    if granularity == "module":
        record = changed_scopes(base_source, head_tree)
        keys = [s.scope for s in all_sites]
    else:
        record = changed_blocks(base_source, head_tree)
        keys = site_blocks(head_tree, all_sites)
        if MODULE_SCOPE in keys:
            record["changed"] = sorted({*record["changed"], MODULE_SCOPE})
    record["granularity"] = granularity
    return record, keys
