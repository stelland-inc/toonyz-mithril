"""Operators (py-ast-v1), scopes and diff scope."""

from __future__ import annotations

import ast
import textwrap

import pytest

from scripts.mutation.operators import MODULE_SCOPE, MessageCall, mutate, sites
from scripts.mutation.scope import changed_scopes, scope_hashes


def _sites(src: str, calls=()):
    tree = ast.parse(textwrap.dedent(src))
    return tree, sites(tree, calls)


def _mutants(src: str, calls=()) -> dict[str, list[str]]:
    tree, found = _sites(src, calls)
    out: dict[str, list[str]] = {}
    for s in found:
        out.setdefault(s.kind, []).append(mutate(tree, s))
    return out


def test_every_operator_kind_makes_the_expected_change():
    m = _mutants("""
        def f(a, b, xs):
            if a == b and not a:
                return a + b
            for x in xs:
                continue
            xs.append(1)
            y = [x for x in xs if x is None]
            while a < b:
                a = a | b
            return 'q' if a else True
    """)
    assert any("if a != b and (not a):" in s for s in m["cmp"])
    assert any("while a >= b:" in s for s in m["cmp"])
    assert any("is not None" in s for s in m["cmp"])
    assert any("if a == b or not a:" in s for s in m["bool"])
    assert any("if a == b and a:" in s for s in m["not"])
    assert any("return a - b" in s for s in m["bin"])
    assert any("a = a & b" in s for s in m["bin"])
    assert any("xs.append(2)" in s for s in m["const"])
    assert any("is ''" in s for s in m["const"])  # None -> ""
    assert any("return 'x' if a else True" in s for s in m["const"])
    assert any("return 'q' if a else False" in s for s in m["const"])
    assert any("if True:" in s for s in m["test_true"])
    assert any("while False:" in s for s in m["test_false"])
    assert any("if True]" in s for s in m["ifs_true"])
    assert any("xs.append(1)" not in s for s in m["drop_call"])
    assert any("return None" in s for s in m["return_none"])
    assert "continue" not in m["no_continue"][0]


def test_x_becomes_y_so_a_string_mutant_always_changes():
    (src,) = _mutants("def f():\n    return 'x'\n")["const"]
    assert "'y'" in src


def test_docstrings_annotations_and_named_message_arguments_are_skipped():
    src = '''
        """Module docstring."""
        from __future__ import annotations

        class Refused(Exception):
            """Class docstring."""

        def f(a: "int" = 1) -> "str":
            """Function docstring."""
            b: "int" = 2
            raise Refused("CODE", "a message")
    '''
    _, with_calls = _sites(src, [MessageCall("Refused", 2, 1)])
    details = [s.detail for s in with_calls]
    assert not any("docstring" in d for d in details)
    assert not any("'int'" in d or "'str'" in d for d in details)
    assert any("'CODE'" in d for d in details)
    assert not any("'a message'" in d for d in details)
    _, without = _sites(src)
    assert any("'a message'" in s.detail for s in without)


def test_sites_are_in_walk_order_and_their_index_addresses_the_node():
    tree, found = _sites("def f(a):\n    if a == 1:\n        return 2\n    return a\n")
    nodes = list(ast.walk(tree))
    assert [s.index for s in found] == sorted(s.index for s in found)
    for s in found:
        node = nodes[s.index]
        assert getattr(node, "lineno", s.line) >= 1


def test_scope_and_local_ordinal():
    _, found = _sites("""
        X = 1 + 2

        def deco(f):
            return f

        @deco
        def outer(a=3):
            def inner():
                return a + 1
            return inner

        class C:
            Y = 4
            def m(self):
                return self.Y - 1
    """)
    by_scope: dict[str, list] = {}
    for s in found:
        by_scope.setdefault(s.scope, []).append(s)
    assert {s.detail for s in by_scope[MODULE_SCOPE]} >= {"L2 Add->Sub", "L8 constant 3", "L14 constant 4"}
    assert any(s.detail == "L10 Add->Sub" for s in by_scope["outer.inner"])
    assert any(s.kind == "return_none" for s in by_scope["outer"])
    assert any(s.detail == "L16 Sub->Add" for s in by_scope["C.m"])
    for scope, items in by_scope.items():
        assert [s.local for s in items] == list(range(len(items))), scope


def test_a_comprehension_site_keeps_the_historical_detail_and_gets_its_parents_line():
    _, found = _sites("def f(xs):\n    return [x for x in xs if x]\n")
    (comp,) = [s for s in found if s.kind == "ifs_true"]
    assert comp.detail == "L0 comprehension filter #0 -> True"
    assert comp.line == 2


def test_an_unknown_kind_is_an_error_not_a_skipped_mutant():
    tree, found = _sites("def f():\n    return 1\n")
    bad = found[0].__class__("nonsense", found[0].index, found[0].detail, 1, MODULE_SCOPE, 0)
    with pytest.raises(ValueError):
        mutate(tree, bad)


BASE = """
X = 1

def a():
    return 1

def b():
    return 2
"""


def test_diff_scope_finds_only_the_changed_function():
    head = BASE.replace("return 2", "return 3")
    d = changed_scopes(BASE, ast.parse(head))
    assert d["changed"] == ["b"]


def test_layout_and_comments_are_not_a_change_but_a_docstring_is():
    relaid = BASE.replace("def a():", "def a():  # a comment\n").replace("X = 1", "X  =  1")
    assert changed_scopes(BASE, ast.parse(relaid))["changed"] == []
    documented = BASE.replace("def a():\n", 'def a():\n    """Doc."""\n')
    assert changed_scopes(BASE, ast.parse(documented))["changed"] == ["a"]


def test_module_level_new_and_missing_module():
    assert changed_scopes(BASE, ast.parse(BASE.replace("X = 1", "X = 2")))["changed"] == [MODULE_SCOPE]
    added = changed_scopes(BASE, ast.parse(BASE + "\ndef c():\n    return 4\n"))
    assert set(added["changed"]) == {"c", MODULE_SCOPE}
    fresh = changed_scopes(None, ast.parse(BASE))
    assert set(fresh["changed"]) == set(scope_hashes(ast.parse(BASE)))
