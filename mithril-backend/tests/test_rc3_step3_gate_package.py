"""E-04b (CD-66, E04B-Q1 option a): the A-19 amendment the readiness gate needs, and its pins.

The package (schema ``rc3.step3.package.v2``) carries ``roles`` and ``kinds``: every linked record, approved or not, from
its **current** version, so a role corrected in Step 3 counts at once. A package of schema v1 (no maps) reads as role and
kind unknown. The planning readers (Direction, staging, the storyboard: ``rc3_step3_planning``, core and prompts) never
read either map (Q7: no role reaches a model). The gate is a pinned caller of ``build_for_episode`` (no settings, never
the store's own read).

Records are made, changed and approved through the Step 3 store itself (``tests.test_rc3_step3_package.Episode``, QA-S1
only). Offline and $0.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import json
from pathlib import Path

import pytest

from app.core import rc3_step3_gate as G
from app.core import rc3_step3_package as K
from app.core import rc3_step3_planning as planning
from tests import rc4_e04_support as w
from tests.test_rc3_step3_package import (
    PARAGRAPHS,
    PROJECT,
    S,
    Episode,
    broken_history,
    design,
    gone,
    newer_rules,
    raw,
    run,
    scene,
    series,
)

APP = Path(__file__).resolve().parents[1] / "app"
SCRIPT_WRITER = "script:glossary"  # roles are the glossary's (a person's correction is Q7's, by the same op)


@pytest.fixture
def ep():
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"))
    e.approve("C_HAYUN")
    return e


def set_role(e: Episode, script_id: str, value: str | None) -> None:
    """A role change as the glossary writes it: a new pending version, not approved."""
    key = e.key(script_id)
    head = e.history(key)["head"]
    e.n += 1
    result = run(e.store.submit(raw({"requestId": f"pkg_role_{e.n:04d}", "kind": "change", "recordKey": key,
                                     "reason": "the glossary's", "decisions": head["decisions"],
                                     "ops": [{"op": "role", "value": value}]}), root=PROJECT, by=SCRIPT_WRITER))
    assert result.outcome == S.WRITTEN, (result.code, result.detail)


# --- the maps ----------------------------------------------------------------------------------------------------------


def test_every_linked_record_has_its_role_and_kind_approved_or_not(ep):
    package = ep.package()
    keys = {i: ep.key(i) for i in ("C_HAYUN", "C_MIRA", "C_DOGYEOM", "I_NECKLACE")}
    assert package["schema"] == "rc3.step3.package.v2" == K.SCHEMA
    assert package["roles"] == {keys["C_HAYUN"]: "main", keys["C_MIRA"]: "supporting", keys["C_DOGYEOM"]: "supporting",
                                keys["I_NECKLACE"]: None}
    assert package["kinds"] == {keys["C_HAYUN"]: "person", keys["C_MIRA"]: "person", keys["C_DOGYEOM"]: "person",
                                keys["I_NECKLACE"]: "prop"}
    assert list(package["entries"]) == [keys["C_HAYUN"]]  # only 하윤 is approved: the maps cover the others too
    assert (K.role_of(package, keys["C_MIRA"]), K.kind_of(package, keys["I_NECKLACE"])) == ("supporting", "prop")
    # Structure only: no role is a fact, so it is never in an entry, and the maps hold no text.
    assert "role" not in json.dumps(package["entries"]) and all(
        v is None or isinstance(v, str) and v.isascii() for v in [*package["roles"].values(), *package["kinds"].values()])
    assert package["digest"] == K.digest(package)


def test_a_role_corrected_counts_at_once_without_an_approval(ep):
    hayun, mira = ep.key("C_HAYUN"), ep.key("C_MIRA")
    before = ep.package()
    set_role(ep, "C_MIRA", "extra")  # pending only: 미라 has no approved version
    set_role(ep, "C_HAYUN", "supporting")  # pending on top of an approved version
    after = ep.package()
    assert (after["roles"][mira], after["roles"][hayun]) == ("extra", "supporting")
    assert after["entries"][hayun] == before["entries"][hayun]  # what was approved is unchanged
    assert ep.history(hayun)["head"]["pendingVersion"] is not None
    set_role(ep, "C_MIRA", None)
    assert ep.package()["roles"][mira] is None


def test_a_role_change_changes_the_digest_but_not_what_planning_reads(ep):
    earlier = ep.package()
    set_role(ep, "C_DOGYEOM", "extra")
    newer = ep.package()
    assert newer["digest"] != earlier["digest"]
    assert K.changed_records(earlier, newer) == []  # no planning step reads a role: the direction stays current


@pytest.mark.parametrize("damage", [newer_rules, gone, broken_history])
def test_a_record_that_cannot_be_read_has_no_role_and_no_kind(ep, damage):
    hayun = ep.key("C_HAYUN")
    damage(ep, hayun)
    package = ep.package()
    assert (package["roles"][hayun], package["kinds"][hayun]) == (None, None)
    assert (K.role_of(package, hayun), K.kind_of(package, hayun)) == (None, None)


def test_a_series_link_keeps_the_role_of_the_record_it_holds(ep):
    hayun = ep.key("C_HAYUN")
    series(ep, hayun)
    package = ep.package()
    assert hayun not in package["entries"] and package["roles"][hayun] == "main"


def test_a_role_or_kind_of_no_known_value_reads_as_unknown(ep):
    package = ep.package()
    hayun = ep.key("C_HAYUN")
    package["roles"][hayun], package["kinds"][hayun] = "hero", "dragon"
    assert (K.role_of(package, hayun), K.kind_of(package, hayun)) == (None, None)
    for broken in ({**package, "roles": ["main"]}, {**package, "roles": None}, "not a package", None):
        assert K.role_of(broken, hayun) is None and K.kind_of(broken, hayun) is None
    assert K.role_of(package, None) is None and K.role_of(package, 7) is None


def test_a_stored_package_of_schema_v1_reads_as_role_and_kind_unknown(ep):
    v1 = {k: v for k, v in ep.package().items() if k not in ("roles", "kinds")}
    v1["schema"] = K.SCHEMA_V1
    for key in (ep.key("C_HAYUN"), ep.key("C_MIRA")):
        assert (K.role_of(v1, key), K.kind_of(v1, key)) == (None, None)
    # The gate then treats every not-approved character as required (CD-66: unknown is required, fail closed).
    verdict = G.evaluate({**v1, "scenes": ep.package({"scenes": [scene("S1", "C_HAYUN", "C_MIRA", "I_NECKLACE")]})[
        "scenes"]})
    assert verdict["status"] == G.STOP and [i["ids"] for i in verdict["required"]] == [["C_MIRA"], ["I_NECKLACE"]]
    assert all(i["role"] is None for i in verdict["required"])


def test_the_same_read_still_gives_the_same_package_byte_for_byte(ep):
    read = ep.read()
    first = K.build(read, episode="p1", script={"scenes": [scene("S1", "C_HAYUN")]}, paragraphs=PARAGRAPHS)
    again = K.build(copy.deepcopy(read), episode="p1", script={"scenes": [scene("S1", "C_HAYUN")]}, paragraphs=PARAGRAPHS)
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)
    unreadable = dataclasses.replace(read, unreadable=frozenset({ep.key("C_MIRA")}))
    assert K.build(unreadable, episode="p1", script={"scenes": []}, paragraphs=[])["roles"][ep.key("C_MIRA")] is None


# --- Q7: the planning readers never read the maps ------------------------------------------------------------------------


# E04B-R-L4 (fix pass): every module that turns the package into a model request, not only the planning module: the
# planning reads, Direction's and the storyboard's handlers (the direction handler stores ``packageJson`` and sends none
# of it), the render pins (keyframes and clips) and staging.
PLANNING_MODULES = (APP / "core" / "rc3_step3_planning.py", APP / "prompts" / "rc3_step3_planning.py",
                    APP / "services" / "rc4_render_pins.py", APP / "workers" / "handlers" / "rc3_storyboard_generation.py",
                    APP / "workers" / "handlers" / "rc3_direction_generation.py", APP / "core" / "rc3_staging.py")


def test_the_planning_readers_never_read_roles_or_kinds():
    for path in PLANNING_MODULES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
            n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert not strings & {"roles", "kinds", "role", "undecidedRules"}, path.name
        assert not names & {"role_of", "kind_of", "undecided_rules_of", "roles", "kinds", "ROLES", "ROLE_CLASS"}, \
            path.name


def test_every_importer_of_the_package_is_a_planning_reader_pinned_above_or_a_known_non_planning_one():
    """E04B-R-L4: a new importer of the package must be added to the pin above (or named here) by its author."""
    import re

    named = re.compile(r"rc3_step3_package(?![A-Za-z0-9_])")
    users = {p.relative_to(APP).as_posix() for p in APP.rglob("*.py") if p.name != "rc3_step3_package.py"
             and named.search(p.read_text(encoding="utf-8"))}
    pinned = {p.relative_to(APP).as_posix() for p in PLANNING_MODULES}
    # CD-103 fix pass: the Voice Bible's script drafts read only the package's ``lookup`` (which IDs one record holds),
    # never its roles, kinds or texts, and send nothing to a model.
    known = {"core/rc3_step3_gate.py", "services/rc3_step3_gate.py", "api/routes/rc3_step3_records.py",
             "workers/handlers/rc3_voices.py",
             # G1a (2026-12-19): the people-only check reads the role to leave extras out; it sends nothing to a model.
             "core/rc4_cast_gate.py"}
    assert users <= pinned | known, users - pinned - known


def _blocks(package):
    script = {"scenes": [w.E4_S1, w.E4_S2]}
    return (planning.direction_block(package, script), planning.outfits_block(package, script),
            planning.storyboard_block(package, script, set()))


def test_what_planning_sends_does_not_change_with_the_roles_or_kinds():
    from tests.test_rc4_e04_planning import package as e04_package

    built = e04_package()
    assert built["roles"] and built["kinds"]  # the E-04 world: 하윤 main, 미라 and 도겸 supporting
    expected = _blocks(built)
    for roles, kinds in (({k: "extra" for k in built["roles"]}, built["kinds"]), ({}, {}),
                         ({k: None for k in built["roles"]}, {k: "group" for k in built["kinds"]})):
        assert _blocks({**built, "roles": roles, "kinds": kinds}) == expected
    v1 = {k: v for k, v in built.items() if k not in ("roles", "kinds")}
    assert _blocks(v1) == expected
    assert "supporting" not in json.dumps(expected) and '"main"' not in json.dumps(expected)


# --- the gate is a pinned caller ------------------------------------------------------------------------------------------


def test_the_gate_service_reads_the_package_only_through_its_entry_point_and_passes_no_settings():
    source = (APP / "services" / "rc3_step3_gate.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "read_for_package" not in names  # A19-D7 / RR1-I1: never the store's read
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr in ("build_for_episode", "records_changed_since", "build")]
    assert [c.func.attr for c in calls] == ["build_for_episode"]
    assert sorted(k.arg for k in calls[0].keywords) == ["paragraphs", "script"]  # RR1-I2
    paragraphs = next(k.value for k in calls[0].keywords if k.arg == "paragraphs")
    assert isinstance(paragraphs, ast.List) and paragraphs.elts == []  # no source text is fetched
    assert "access.enabled(settings)" in source and "access.opted_in(project_id, settings)" in source
    assert "FROZEN" not in source and "rc3_step3_records_projects" not in source


def test_the_gate_module_builds_nothing_and_reads_the_maps_only_through_the_package_readers():
    source = (APP / "core" / "rc3_step3_gate.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"build_for_episode", "build", "records_changed_since", "read_for_package"}
    assert called & {"role_of", "kind_of"} == {"role_of", "kind_of"}
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not strings & {"roles", "kinds"}  # never the raw maps: a package without them reads as unknown
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names} | {
        n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {m for m in imported if m and ("services" in m or "firestore" in m or "config" in m)}


def test_the_submit_route_reaches_the_package_only_through_the_gate_service():
    source = (APP / "api" / "routes" / "rc3_direction_jobs.py").read_text(encoding="utf-8")
    assert "rc3_step3_package" not in source and "rc3_step3_store" not in source and "read_for_package" not in source
    assert "gate_service.verdict_for(" in source
