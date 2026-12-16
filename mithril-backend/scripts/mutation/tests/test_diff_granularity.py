"""Diff scope by class member (tool 1.3.0, ``diff_granularity = "member"``) against tool 1.2.0's scopes (``"module"``),
on small fixture files. No process runs."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from scripts.mutation.operators import MODULE_SCOPE, sites
from scripts.mutation.scope import block_hashes, changed_scopes, diff_selection, site_blocks
from scripts.mutation.target import TargetError, load_target

FIXTURES = Path(__file__).parent / "fixtures" / "scope"
BASE = (FIXTURES / "models_base.py").read_text(encoding="utf-8")
BACKEND = Path(__file__).resolve().parents[3]


def edit(old: str, new: str, source: str = BASE) -> str:
    assert source.count(old) == 1, old
    return source.replace(old, new)


def selected(granularity: str, head: str, base: str | None = BASE) -> tuple[dict, list]:
    tree = ast.parse(head)
    all_sites = sites(tree)
    record, keys = diff_selection(granularity, base, tree, all_sites)
    changed = set(record["changed"])
    return record, [(s, k) for s, k in zip(all_sites, keys) if k in changed]


def lines(chosen) -> set[int]:
    return {s.line for s, _ in chosen}


def test_a_changed_field_annotation_selects_that_field_only():
    head = edit("    retries: int = 0\n", "    retries: float = 0\n")
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.retries"]
    assert [(s.detail, k) for s, k in chosen] == [("L21 constant 0", "Job.retries")]
    legacy, wide = selected("module", head)
    assert legacy["changed"] == [MODULE_SCOPE]
    assert len(wide) > 15  # the old scope: every site outside a function body, in every class and at module level
    assert {9, 10, 20, 22, 23, 25, 39, 40, 43, 44} <= lines(wide)


def test_a_change_inside_a_method_selects_the_whole_method_with_its_decorators_and_nothing_else():
    head = edit('raise ValueError("empty")', 'raise ValueError("blank")')
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.check"]
    assert {k for _, k in chosen} == {"Job.check"}
    details = {s.detail for s, _ in chosen}
    assert {"L28 constant 'status'", "L30 constant True", "L31 If test -> True", "L32 constant 'blank'"} <= details
    legacy, old = selected("module", head)
    assert legacy["changed"] == ["Job.check"]
    assert {s.scope for s, _ in old} == {"Job.check"}  # the old scope left the decorator out
    assert {s.index for s, _ in old} < {s.index for s, _ in chosen}


def test_a_renamed_validator_field_selects_its_method():
    head = edit('@field_validator("status")', '@field_validator("state")')
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.check"]
    legacy, wide = selected("module", head)
    assert set(legacy["changed"]) == {MODULE_SCOPE, "Job.check"}
    assert len(wide) > len(chosen)


def test_a_change_inside_a_function_keeps_whole_function_scope_and_nested_functions_apart():
    outer_only = edit("    return a + b + inner()", "    return a - b + inner()")
    for granularity in ("member", "module"):
        record, chosen = selected(granularity, outer_only)
        assert record["changed"] == ["helper"], granularity
        assert {s.scope for s, _ in chosen} <= {"helper", MODULE_SCOPE}
        assert "helper.inner" not in {s.scope for s, _ in chosen}
    inner = edit("        return a - 1", "        return a - 2")
    member, chosen = selected("member", inner)
    assert member["changed"] == ["helper", "helper.inner"]  # the outer def holds the inner one, as before
    assert {k for _, k in chosen} == {"helper", "helper.inner"}


def test_a_class_header_change_selects_only_the_header():
    head = edit('class Other(Job, extra="forbid"):', 'class Other(Job, extra="allow"):')
    member, chosen = selected("member", head)
    assert member["changed"] == ["class Other"]
    assert [s.detail for s, _ in chosen] == ["L43 constant 'allow'"]


def test_a_compound_statement_in_a_class_body_is_one_block():
    head = edit("        extra: int = 1", "        extra: int = 5")
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.<If 0>"]
    assert {s.line for s, _ in chosen} == {23, 24}


def test_a_nested_class_is_split_into_its_members():
    head = edit("        limit = LIMIT - 1", "        limit = LIMIT + 1")
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.Config.limit"]
    assert {s.line for s, _ in chosen} == {40} and len(chosen) == 2  # Sub->Add, constant 1


def test_a_def_inside_a_module_level_if_is_its_own_block():
    head = edit("        return x + 1", "        return x + 2")
    member, chosen = selected("member", head)
    assert member["changed"] == ["typed"]  # not "<If 0>": the if's hash leaves the def out
    assert {k for _, k in chosen} == {"typed"}


def test_a_module_constant_change_selects_that_constant_only():
    head = edit("LIMIT = 3", "LIMIT = 4")
    member, chosen = selected("member", head)
    assert member["changed"] == ["LIMIT"]
    assert [s.detail for s, _ in chosen] == ["L9 constant 4"]


def test_augmented_and_repeated_names_are_hashed_together():
    head = edit("    counter += 1", "    counter += 2")
    member, chosen = selected("member", head)
    assert member["changed"] == ["Job.counter"]
    assert {s.line for s, _ in chosen} == {25, 26}  # counter = 0 and counter += 1


def test_layout_comments_nothing_changed_and_a_new_module():
    relaid = edit("    retries: int = 0\n", "    retries:  int  =  0   # a comment\n")
    assert selected("member", relaid)[0]["changed"] == []
    assert selected("member", BASE)[1] == []
    fresh, chosen = selected("member", BASE, base=None)
    assert fresh["base_has_module"] is False
    assert len(chosen) == len(sites(ast.parse(BASE)))


def test_an_inserted_unnamed_statement_shifts_the_ordinals_after_it_wider_never_narrower():
    head = edit("    counter = 0\n", "    counter = 0\n    if LIMIT:\n        pass\n")
    member, _ = selected("member", head)
    assert "Job.<If 1>" in member["changed"]  # new; and nothing outside the class body is selected
    assert all(c.startswith("Job.") for c in member["changed"])


def test_removed_blocks_are_listed():
    head = edit("    retries: int = 0\n", "")
    member, _ = selected("member", head)
    assert member["removed"] == ["Job.retries"]


@pytest.mark.parametrize("path", [FIXTURES / "models_base.py", BACKEND / "app" / "models" / "job.py",
                                  BACKEND / "app" / "core" / "errors.py"])
def test_every_site_has_a_block_that_is_hashed(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    all_sites = sites(tree)
    keys = site_blocks(tree, all_sites)
    hashes = block_hashes(tree)
    assert MODULE_SCOPE not in keys
    assert set(keys) <= set(hashes)
    assert [k for s, k in zip(all_sites, keys) if s.scope != MODULE_SCOPE] == \
        [s.scope for s in all_sites if s.scope != MODULE_SCOPE]


def test_the_module_granularity_is_the_old_scope_exactly():
    head = edit("    retries: int = 0\n", "    retries: float = 0\n")
    record, keys = diff_selection("module", BASE, ast.parse(head), sites(ast.parse(head)))
    old = changed_scopes(BASE, ast.parse(head))
    assert {k: v for k, v in record.items() if k != "granularity"} == old
    assert record["granularity"] == "module"
    assert keys == [s.scope for s in sites(ast.parse(head))]
    with pytest.raises(ValueError):
        diff_selection("class", BASE, ast.parse(head), [])


def test_the_target_chooses_the_granularity(tmp_path):
    def spec(extra: str) -> Path:
        p = tmp_path / "t.toml"
        p.write_text(f'[target]\nmodule = "app/x.py"\ntests = ["tests/test_x.py"]\n{extra}', encoding="utf-8")
        return p

    t = load_target(spec(""))
    assert t.diff_granularity == "member" and t.as_record()["diff_granularity"] == "member"
    assert load_target(spec('diff_granularity = "module"\n')).diff_granularity == "module"
    with pytest.raises(TargetError, match="diff_granularity"):
        load_target(spec('diff_granularity = "class"\n'))
