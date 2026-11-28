"""Diff scope: which scopes (functions, or the module level) of a module changed since a base commit.

A scope's hash is the SHA-256 of its syntax tree without positions (``ast.dump(..., include_attributes=False)``), so a
change of layout or comments alone is not a change, while any change to the code, a docstring included, is:

- a function or method (qualified name, ``Class.method``, ``outer.inner``): its whole ``def``, decorators and body;
- ``<module>``: the module with every function body replaced by ``pass``, so module-level code, class bodies,
  decorators, defaults and the set of functions are all in it.

A scope is changed when its hash differs from the base's or the base has no such scope; a module the base does not have
is changed everywhere. A diff-scoped campaign mutates only the sites whose scope changed.
"""

from __future__ import annotations

import ast
import copy
import hashlib

from .operators import MODULE_SCOPE


def _hash(node: ast.AST) -> str:
    return hashlib.sha256(ast.dump(node, include_attributes=False).encode("utf-8")).hexdigest()


def scope_hashes(tree: ast.AST) -> dict[str, str]:
    out: dict[str, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                # Two defs of one name in one scope: the later one wins at run time; both are hashed together.
                out[name] = _hash(child) if name not in out else hashlib.sha256(
                    (out[name] + _hash(child)).encode()).hexdigest()
                visit(child, name + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    stripped = copy.deepcopy(tree)
    for node in ast.walk(stripped):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body = [ast.Pass()]
    out[MODULE_SCOPE] = _hash(stripped)
    return out


def changed_scopes(base_source: str | None, head_tree: ast.AST) -> dict:
    head = scope_hashes(head_tree)
    if base_source is None:
        return {"base_has_module": False, "changed": sorted(head), "unchanged": [], "removed": []}
    base = scope_hashes(ast.parse(base_source))
    changed = sorted(s for s in head if base.get(s) != head[s])
    return {"base_has_module": True, "changed": changed, "unchanged": sorted(s for s in head if s not in changed),
            "removed": sorted(set(base) - set(head))}
