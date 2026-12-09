"""SA-P4 P4-F.d-3: the voice states and W7's abilities of a stamped graph (owner decision QFD-7).

Both read events one by one; a stamped scene now reads them through a registered reader:
- ``rc3_vocal_state.vocal_states`` (``vocal_events``): a fall or a push winds a speaker only when the verified walk
  applied it (QF-2), so a rejected one never reaches the voice (lipsync's TTS delivery); shouts and cries are read
  from the performances as staged (QFD-8), as before;
- ``story_abilities.uses`` and ``checks`` (``ability_events``): a use counts only when the verified walk applied it (QF-2,
  owner-accepted ones included), which is what becomes ``abilityUses``, its effect references and its QA items; a loss
  or a gain only by the ledger's rule (Option A: an accepted change the walk does not apply never counts).
Unstamped graphs are byte-identical (``test_rc3_downstream_golden``). Registered only explicitly. Offline and $0.

W7's checks are about abilities only. The carried-item rules (CT25's adopted reading, D9 H1–H6, ``held_items="all"``,
gains, swaps, renames and unexplained holder changes) live in ``rc3_scene_state`` (the S0 monitor) and the engine's
entry comparison; F.d-3 changes neither (``test_the_carried_item_rules_are_not_w7_s_and_are_untouched``)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from app.core import rc3_vocal_state, rc3_voice_performance, story_abilities
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_ledger_v2 import SCENE, ZONES, P, _stamp
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

GONE = "C_GONE_PRESENT"
ABILITY = "AB_FLIGHT"
PROFILES = [{"abilityId": ABILITY, "ownerKey": "host", "name": "flight", "look": "a soft blue glow", "status": "approved",
             "initiallyAvailable": True, "effectRef": "ref/flight.png", "effectLook": "a soft blue glow"}]
OWNERS = {HOST: story_abilities.approved(PROFILES)}
BOTH = [{"entity_id": HOST}, {"entity_id": VISITOR}]
MS = {"size": "MS", "angle": "eye", "toward": HOST}


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _perf(entity: str, role: str, nuance: str, intensity: int = 2, **extra) -> dict:
    return {"entity_id": entity, "role": role, "nuance": nuance, "intensity": intensity, **extra}


# --- voice states (rc3_vocal_state) -------------------------------------------------------------------------------------


def _voices() -> dict:
    """SH1: the host falls (applied) and shouts. SH2: someone absent pushes the visitor and falls (both rejected:
    ACTOR_ABSENT), and the visitor cries. SH3: the host pushes the visitor (applied). SH4: lines are spoken."""
    g = graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed"), char(GONE, None, present=False)], [
        shot("SH1", [ev("fall", HOST, refs=P)], kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", [ev("push", GONE, target=VISITOR, refs=P), ev("fall", GONE, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH3", [ev("push", HOST, target=VISITOR, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH4", camera=MS, in_frame=BOTH),
    ], zones=ZONES)
    g["scene"]["shots"][0]["performances"] = [_perf(HOST, "speaker", "anger.cold", 4, line={"loudness": "shout"})]
    g["scene"]["shots"][1]["performances"] = [_perf(VISITOR, "reactor", "cry.grief", 3)]
    return g


def _kinds(states: list[dict]) -> dict[str, str]:
    return {s["kind"]: s["source"] for s in states}


def test_only_an_applied_fall_or_push_winds_the_speaker(registered):
    g = _voices()
    stamped, res = _stamp(g)
    assert {(i["shot"], tuple(i["rules"])) for i in res["reviewItems"] if i.get("kind") == "event"} == {
        ("SH2", ("ACTOR_ABSENT",))}
    doc, plain = _doc((SCENE, stamped)), _doc((SCENE, g))
    # The host: the applied fall in SH1 and the shout, from SH2 on.
    assert _kinds(rc3_vocal_state.vocal_states(doc, "SH2", HOST)) == {
        rc3_vocal_state.BREATHLESS: "event:SH1:fall", rc3_vocal_state.HOARSE: "performance:SH1:shout"}
    # The visitor at SH3: only the cry; v1 also winds them from the rejected push.
    assert _kinds(rc3_vocal_state.vocal_states(doc, "SH3", VISITOR)) == {
        rc3_vocal_state.SNIFFLING: "performance:SH2:cry"}
    assert _kinds(rc3_vocal_state.vocal_states(plain, "SH3", VISITOR)) == {
        rc3_vocal_state.BREATHLESS: "event:SH2:push", rc3_vocal_state.SNIFFLING: "performance:SH2:cry"}
    # At SH4 the applied push of SH3 winds the visitor.
    assert _kinds(rc3_vocal_state.vocal_states(doc, "SH4", VISITOR)) == {
        rc3_vocal_state.BREATHLESS: "event:SH3:push", rc3_vocal_state.SNIFFLING: "performance:SH2:cry"}


def test_shouts_and_cries_are_read_as_before(registered):
    g = _voices()
    stamped, _ = _stamp(g)
    doc, plain = _doc((SCENE, stamped)), _doc((SCENE, g))
    for sid, who in (("SH2", HOST), ("SH4", HOST), ("SH3", VISITOR), ("SH4", VISITOR)):
        performance = {k: v for k, v in _kinds(rc3_vocal_state.vocal_states(doc, sid, who)).items()
                       if v.startswith("performance:")}
        assert performance == {k: v for k, v in _kinds(rc3_vocal_state.vocal_states(plain, sid, who)).items()
                               if v.startswith("performance:")}, (sid, who)
    assert rc3_vocal_state.vocal_states(doc, "SH1", HOST) == []  # nothing before the first shot
    assert rc3_vocal_state.vocal_states(doc, "SH2", "") == []


def test_the_voice_states_reach_lipsync_s_delivery_unchanged_in_shape(registered):
    stamped, _ = _stamp(_voices())
    vocal = rc3_vocal_state.vocal_states(_doc((SCENE, stamped)), "SH3", VISITOR)
    assert all(set(v) == {"kind", "source"} for v in vocal)
    delivery = rc3_voice_performance.compile_line(
        "Leave me alone.", _perf(VISITOR, "speaker", "fear.dread", 3), voice_id="v", model="m", perf2=True, vocal=vocal)
    assert rc3_vocal_state.BREATHLESS not in str(delivery)  # the rejected push never reaches the voice
    assert rc3_vocal_state.SNIFFLING in str(delivery)


# --- W7 (story_abilities) -----------------------------------------------------------------------------------------------


def _abilities() -> dict:
    """The host's flight: used (applied), used with no source and with no id (both rejected), lost, used while lost,
    regained with no source (rejected), used again, regained, used again; the visitor uses an unknown power."""
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed")], [
        shot("SH1", [ev("use_ability", HOST, detail=ABILITY, refs=P)], kind="scene_change", camera=MS, in_frame=BOTH),
        shot("SH2", [ev("use_ability", HOST, detail=ABILITY)], camera=MS, in_frame=BOTH),
        shot("SH3", [ev("use_ability", HOST, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH4", [ev("lose_ability", HOST, detail=ABILITY, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH5", [ev("use_ability", HOST, detail=ABILITY, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH6", [ev("gain_ability", HOST, detail=ABILITY)], camera=MS, in_frame=BOTH),
        shot("SH7", [ev("use_ability", HOST, detail=ABILITY, refs=P)], camera=MS, in_frame=BOTH),
        shot("SH8", [ev("gain_ability", HOST, detail=ABILITY, refs=P),
                     ev("use_ability", VISITOR, detail="an unknown power", refs=P)], camera=MS, in_frame=BOTH),
        shot("SH9", [ev("use_ability", HOST, detail=ABILITY, refs=P)], camera=MS, in_frame=BOTH),
    ], zones=ZONES)


def _uses(g: dict) -> dict:
    direction = {"shots": [{"scene_id": SCENE, "shot_id": x["shot_id"]} for x in g["scene"]["shots"]]}
    return story_abilities.uses(direction, {SCENE: {"graph": g}}, PROFILES)


def _checks(g: dict) -> list[tuple[str, str]]:
    direction = {"shots": [{"scene_id": SCENE, "shot_id": x["shot_id"]} for x in g["scene"]["shots"]]}
    return [(c["shotId"], c["code"]) for c in story_abilities.checks(direction, {SCENE: {"graph": g}}, OWNERS, None)]


def _item(res: dict, shot_id: str) -> dict:
    return next(i for i in res["reviewItems"] if i.get("kind") == "event" and i.get("shot") == shot_id)


def _accept(res: dict, *shot_ids: str) -> dict:
    out = {}
    for sid in shot_ids:
        r = v2.build_answer_record(_item(res, sid), "accept_staged", reason="the owner checked the source",
                                   by={"uid": "owner-1"}, at="2026-11-16T10:00:00Z", direction_digest="d")
        out[r["itemId"]] = r
    return out


def test_only_an_applied_use_is_an_ability_use(registered):
    g = _abilities()
    stamped, res = _stamp(g)
    assert {i["shot"]: i["rules"] for i in res["reviewItems"] if i.get("kind") == "event"} == {
        "SH2": ["WORLD_CHANGE_WITHOUT_SOURCE"], "SH3": ["ABILITY_WITHOUT_ID"], "SH6": ["WORLD_CHANGE_WITHOUT_SOURCE"]}
    assert set(_uses(stamped)) == {"SH1", "SH5", "SH7", "SH8", "SH9"}  # no unsourced use, no use without an id
    assert {"SH2", "SH3"} <= set(_uses(g))  # v1 reads staging's claims
    assert [(u["actor"], u["known"]) for u in _uses(stamped)["SH8"]] == [(VISITOR, False)]
    assert _uses(stamped)["SH1"] == _uses(g)["SH1"]  # an applied use is described exactly as before


def test_a_use_the_owner_accepts_counts_as_qf_2_prints_it(registered):
    g = _abilities()
    _, res = _stamp(g)
    accepted, _ = _stamp(g, _accept(res, "SH2"))
    assert "SH2" in _uses(accepted)
    assert "SH2" in {i["shot"] for i in res["reviewItems"] if i.get("kind") == "event"}


def test_losses_and_gains_follow_option_a(registered):
    g = _abilities()
    stamped, res = _stamp(g)
    # Lost in SH4; the unsourced gain of SH6 is rejected, so SH5 and SH7 use it while unavailable; SH8 regains it.
    assert _checks(stamped) == [("SH5", "ABILITY_UNAVAILABLE"), ("SH7", "ABILITY_UNAVAILABLE"),
                                ("SH8", "ABILITY_UNKNOWN")]
    assert ("SH7", "ABILITY_UNAVAILABLE") not in _checks(g)  # v1 counts the rejected gain
    # Option A: even accepted, the gain of SH6 is a change the walk does not apply, so it never counts.
    accepted, _ = _stamp(g, _accept(res, "SH6"))
    assert _checks(accepted) == _checks(stamped)
    verified = v2.ability_events_v2(accepted)
    assert verified["changes"][5] == [] and verified["changes"][3] == [0] and verified["changes"][7] == [0]


def test_rejected_uses_never_reach_ability_uses_effect_references_or_qa(registered):
    g = _abilities()
    stamped, _ = _stamp(g)
    uses = _uses(stamped)
    doc = {**_doc((SCENE, stamped)), "abilityUses": uses}
    name = lambda entity: entity  # noqa: E731
    for sid in ("SH2", "SH3"):
        assert vq._ability_items(doc, sid, [HOST, VISITOR], name, clip=False) == []
        assert story_abilities.effect_references(uses.get(sid), PROFILES) == []
        assert story_abilities.block(uses.get(sid), PROFILES) is None
    assert vq._ability_items(doc, "SH1", [HOST, VISITOR], name, clip=True)  # the applied use is still asked about
    assert story_abilities.block(uses.get("SH1"), PROFILES)


def test_the_carried_item_rules_are_not_w7_s_and_are_untouched():
    """The approval lists CT25, D9 H1–H6, expanded mode (``held_items="all"``), gains, swaps, renames and unexplained
    holder changes with W7's checks. They are not W7's: W7 checks abilities only, and those rules live in the S0 monitor
    and the engine's entry comparison, which F.d-3 does not change (their own suites pin them)."""
    source = Path(story_abilities.__file__).read_text()
    for word in ("CT25", "held_items", "holder", "swap", "rename"):
        assert word not in source, word
    from app.core import rc3_scene_state
    # The expanded mode stayed in the S0 monitor until HQ-1 (D9 H6, 2026-11-18) retired it there; CT25 stays.
    assert "CT25" in Path(rc3_scene_state.__file__).read_text()
    assert not hasattr(rc3_scene_state, "held_item_events")


# --- fail closed ----------------------------------------------------------------------------------------------------

CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "unknown release": lambda g: g["stamp"]["reader"].__setitem__("release", "sideways"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "forged pass-through": lambda g: g["stamp"]["reader"].__setitem__("passthrough", "ENGINE_ERROR"),
    "missing reader keys": lambda g: g["stamp"]["reader"].pop("answers"),
    "malformed events": lambda g: g["scene"]["shots"][0].__setitem__("events", "fall"),
}


def _reads(stamped: dict):
    doc = _doc((SCENE, stamped))
    return [lambda: rc3_vocal_state.vocal_states(doc, "SH4", VISITOR), lambda: _uses(stamped), lambda: _checks(stamped)]


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamped_graph_fails_closed(corruption, registered):
    for scene in (_voices(), _abilities()):
        stamped, _ = _stamp(scene)
        CORRUPTIONS[corruption](stamped)
        for read in _reads(stamped):
            with pytest.raises(sg.StampedGraphError):
                read()


def test_a_malformed_performance_list_fails_closed_for_the_voice(registered):
    stamped, _ = _stamp(_voices())
    stamped["scene"]["shots"][1]["performances"] = [{"entity_id": VISITOR}, "cry"]
    with pytest.raises(sg.StampedGraphError):
        rc3_vocal_state.vocal_states(_doc((SCENE, stamped)), "SH4", VISITOR)


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_a_scene_the_engine_did_not_walk_fails_closed(kind, registered, monkeypatch):
    _, _, episode = _ref()
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, episode["scenes"][0]["effectiveExit"], monkeypatch))["graph"]
    doc = _doc(("S03_WARNING", unwalked))
    direction = {"shots": [{"scene_id": "S03_WARNING", "shot_id": x["shot_id"]} for x in unwalked["scene"]["shots"]]}
    for read in (lambda: rc3_vocal_state.vocal_states(doc, "SH012", HOST),
                 lambda: story_abilities.uses(direction, {"S03_WARNING": {"graph": unwalked}}, PROFILES),
                 lambda: story_abilities.checks(direction, {"S03_WARNING": {"graph": unwalked}}, OWNERS, None)):
        with pytest.raises(sg.StampedGraphError):
            read()


def test_without_their_readers_stamped_reads_fail_closed_even_with_every_other_reader(monkeypatch):
    voices, _ = _stamp(_voices())
    abilities, _ = _stamp(_abilities())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers([n for n in sorted(v2._READERS) if n not in ("vocal_events", "ability_events")])
    with pytest.raises(sg.StampedGraphError, match="vocal_events"):
        rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR)
    for read in (lambda: _uses(abilities), lambda: _checks(abilities)):
        with pytest.raises(sg.StampedGraphError, match="ability_events"):
            read()


def test_unstamped_graphs_never_reach_v2(monkeypatch):
    voices, abilities = _voices(), _abilities()
    before = (rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR), _uses(abilities), _checks(abilities))

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setattr(sg, "_v2", boom)
    assert (rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR), _uses(abilities),
            _checks(abilities)) == before


def test_no_v1_state_body_runs_for_a_stamped_graph(registered, monkeypatch):
    voices, _ = _stamp(_voices())
    abilities, _ = _stamp(_abilities())
    expected = (rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR), _uses(abilities), _checks(abilities))

    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_event_sentence", "_entry_violations"):
        monkeypatch.setattr(sg, internal, forbidden)
    for name in ("walk", "initial_state", "end_state"):
        monkeypatch.setitem(sg._V2_READERS, name, forbidden)
    assert (rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR), _uses(abilities),
            _checks(abilities)) == expected


def test_a_stamp_reads_the_same_after_json(registered):
    voices, _ = _stamp(_voices())
    abilities, _ = _stamp(_abilities())
    assert rc3_vocal_state.vocal_states(_doc((SCENE, _roundtrip(voices))), "SH4", VISITOR) == \
        rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR)
    assert (_uses(_roundtrip(abilities)), _checks(_roundtrip(abilities))) == (_uses(abilities), _checks(abilities))


# --- registration: explicit only ----------------------------------------------------------------------------------------


def test_the_registry_has_both_readers_and_one_alone_opens_nothing_else(monkeypatch):
    assert v2._READERS["vocal_events"] is v2.vocal_events_v2 and v2._READERS["ability_events"] is v2.ability_events_v2
    assert len(v2._READERS) == 18  # 18 with CD-105's handoff_facts
    voices, _ = _stamp(_voices())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers(["vocal_events"]) == ["vocal_events"]
    assert rc3_vocal_state.vocal_states(_doc((SCENE, voices)), "SH4", VISITOR)
    for read in (lambda: sg.walk(voices), lambda: _uses(voices)):
        with pytest.raises(sg.StampedGraphError):
            read()


def test_a_fresh_process_registers_nothing_and_stamped_reads_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.core.rc3_vocal_state, app.core.story_abilities\n"
        "import app.workers.handlers.rc3_lipsync, app.workers.handlers.rc3_direction_generation\n"
        "from tests import test_rc3_raw_readers_v2 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "voices, _ = t._stamp(t._voices())\n"
        "abilities, _ = t._stamp(t._abilities())\n"
        "for read in t._reads(voices)[:1] + t._reads(abilities)[1:]:\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        pass\n"
        "    else:\n"
        "        raise SystemExit('a stamped read ran without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


@pytest.mark.parametrize("module", [rc3_vocal_state, story_abilities])
def test_each_reaches_v2_only_through_the_registry_and_only_for_a_stamped_graph(module):
    source = Path(module.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg" and n.func.attr == "_v2"]
    assert len(calls) == 1 and calls[0].args[0].value in ("vocal_events", "ability_events")
    guards = [n for n in ast.walk(tree) if isinstance(n, ast.IfExp) and calls[0] in list(ast.walk(n.body))]
    assert len(guards) == 1 and ast.unparse(guards[0].test) == "sg._stamped(graph)"


def test_the_stamped_reads_do_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "import app.core.rc3_state_v2 as v2\n"
        "from tests import test_rc3_raw_readers_v2 as t\n"
        "v2.register_readers()\n"
        "voices, _ = t._stamp(t._voices())\n"
        "abilities, _ = t._stamp(t._abilities())\n"
        "out = [t.rc3_vocal_state.vocal_states(t._doc((t.SCENE, voices)), sid, who) for sid in ('SH2', 'SH3', 'SH4')\n"
        "       for who in (t.HOST, t.VISITOR)] + [t._uses(abilities), t._checks(abilities),\n"
        "       v2.vocal_events_v2(voices), v2.ability_events_v2(abilities)]\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1
