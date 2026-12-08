"""CD-106 (owner, 2026-12-08: "make sure no information gets lost between steps", the second half): the walked scene
graph's facts reach the storyboard (05) and the video instructions (06), a held Step 3 item reaches the keyframe as its
sheet, and a close-up keeps its over-the-shoulder partner at the frame edge. Behind ``rc3_handoff_carry_enabled`` (off
is pinned by ``test_cd106_shot_facts_off_baseline.py``). Audit: ``cd106-2026-12-08/00-audit.md`` (F-6, the 06 half,
F-7, F-4b); design: ``cd106-2026-12-08/01-design.md``.

The scene is CD-105's (``fixtures/cd105_handoff_scene.json``: the 2026-12-07 demo's scenes 2 and 3, names and free
text replaced): Mina in the entryway, Jun in the corridor outside her front door, which is open, then ajar and held by
Jun, then closed; Mina picks up her phone in S03_SH06 and holds it in S03_SH08. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_carry import (
    AJAR,
    CAMERA_IN,
    CAMERA_OUT,
    DOOR,
    ENTRY,
    IN_ENTRY,
    IN_HALL,
)
from tests.test_cd105_handoff_off_baseline import DEMO_ON, FIX, keyframe_env
from tests.test_cd106_shot_facts_off_baseline import (
    ITEM,
    ITEM_SOURCE,
    SOURCES,
    VIDEO_SHOT,
    scene_doc,
    storyboard_job,
    video_job,
)

BUILT = pytest.mark.xfail(strict=True, reason="CD-106 is not built yet")
SWITCH = "rc3_handoff_carry_enabled"
EDGE = "only a blurred shoulder or silhouette, no face"
EDGE_LINE = f"At the frame edge: Mina at screen left, in the foreground, {IN_ENTRY}: {EDGE}."
OPEN = {"door": DOOR, "position": "open", "held_by": None}
CLOSED = {"door": DOOR, "position": "closed", "held_by": None}
AJAR_HELD = {"door": DOOR, "position": AJAR, "held_by": "Jun"}
PHONE = "phone with its screen lit"


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def _person(ref, name, screen, depth, where, holding=()):
    return {"ref": ref, "name": name, "screen": screen, "depth": depth, "where": where, "posture": "standing",
            "facing": DOOR, "holding": list(holding)}


def _shot(doc: dict, shot_id: str) -> dict:
    graph = sg._current_graph_with(doc, shot_id)
    return next(s for s in graph["scene"]["shots"] if s["shot_id"] == shot_id)


# --- F-6: one shot's facts ---------------------------------------------------------------------------------------------


FACTS = {
    "S03_SH02": {
        "shot_id": "S03_SH02",
        "start_frame": {
            "in_frame": [_person("C_JUN", "Jun", "right", "mid", IN_HALL)],
            "at_frame_edge": [{"ref": "C_MINA", "name": "Mina", "screen": "left", "depth": "fore", "where": IN_ENTRY,
                               "shown_as": EDGE}],
            "not_in_frame": [],
            "doors": [OPEN],
            "camera": CAMERA_IN,
        },
        "during_shot_after_start_frame": [],
        "doors_at_end_of_shot": [OPEN],
    },
    "S03_SH04": {
        "shot_id": "S03_SH04",
        "start_frame": {
            "in_frame": [_person("C_MINA", "Mina", "left", "mid", IN_ENTRY),
                         _person("C_JUN", "Jun", "right", "mid", IN_HALL)],
            "at_frame_edge": [],
            "not_in_frame": [],
            "doors": [OPEN],
            "camera": None,
        },
        "during_shot_after_start_frame": ["Mina pushes Jun."],
        "doors_at_end_of_shot": [OPEN],
    },
    "S03_SH06": {
        "shot_id": "S03_SH06",
        "start_frame": {
            "in_frame": [_person("C_MINA", "Mina", "left", "mid", IN_ENTRY),
                         _person("C_JUN", "Jun", "right", "fore", IN_HALL)],
            "at_frame_edge": [],
            "not_in_frame": [],
            "doors": [OPEN],
            "camera": CAMERA_OUT,
        },
        "during_shot_after_start_frame": [f"Mina closes {DOOR}.", f"Jun holds {DOOR} open.", f"Mina picks up {PHONE}."],
        "doors_at_end_of_shot": [AJAR_HELD],
    },
    "S03_SH07": {
        "shot_id": "S03_SH07",
        "start_frame": {
            "in_frame": [_person("C_JUN", "Jun", "center", "mid", IN_HALL)],
            "at_frame_edge": [],
            "not_in_frame": [{"ref": "C_MINA", "name": "Mina", "where": IN_ENTRY}],
            "doors": [AJAR_HELD],
            "camera": None,
        },
        "during_shot_after_start_frame": [f"Jun lets go of {DOOR}.", f"Jun closes {DOOR}."],
        "doors_at_end_of_shot": [CLOSED],
    },
    "S03_SH08": {
        "shot_id": "S03_SH08",
        "start_frame": {
            "in_frame": [_person("C_MINA", "Mina", "center", "fore", IN_ENTRY, holding=[PHONE])],
            "at_frame_edge": [],
            "not_in_frame": [{"ref": "C_JUN", "name": "Jun", "where": IN_HALL}],
            "doors": [CLOSED],
            "camera": None,
        },
        "during_shot_after_start_frame": [],
        "doors_at_end_of_shot": [CLOSED],
    },
}


@BUILT
@pytest.mark.parametrize("shot_id", sorted(FACTS))
def test_each_shot_s_facts_say_who_is_where_the_doors_what_is_held_and_what_happens_after_the_start(
        registered, shot_id):
    from app.core import rc3_handoff_carry as carry

    assert carry.shot_facts(scene_doc(), [shot_id]) == [FACTS[shot_id]]


@BUILT
def test_the_facts_follow_the_direction_s_order_and_skip_a_shot_no_stamped_graph_holds(registered):
    from app.core import rc3_handoff_carry as carry

    doc = scene_doc()
    shots = [s["shot_id"] for s in doc["direction"]["shots"]]
    facts = carry.shot_facts(doc, [*shots, "NO_SUCH_SHOT"])
    assert [f["shot_id"] for f in facts] == shots
    stale = {**doc, "sceneGraphDigest": "older"}
    assert carry.shot_facts(stale, shots) == []
    assert carry.shot_facts(None, shots) == []


@BUILT
def test_the_facts_never_print_an_id_in_a_sentence(registered):
    import re

    from app.core import rc3_handoff_carry as carry

    doc = scene_doc()
    for facts in carry.shot_facts(doc, [s["shot_id"] for s in doc["direction"]["shots"]]):
        sentences = [*facts["during_shot_after_start_frame"], facts["start_frame"]["camera"] or ""]
        for group in ("in_frame", "at_frame_edge", "not_in_frame"):
            sentences += [p["where"] or "" for p in facts["start_frame"][group]]
        sentences += [d["door"] for d in [*facts["start_frame"]["doors"], *facts["doors_at_end_of_shot"]]]
        assert not any(re.search(r"\b[A-Za-z]+_[A-Za-z0-9_]+\b", s) for s in sentences), facts["shot_id"]


@BUILT
def test_the_facts_fail_closed_with_the_readers_off(monkeypatch):
    from app.core import rc3_handoff_carry as carry

    monkeypatch.setattr(sg, "_V2_READERS", {})
    with pytest.raises(sg.StampedGraphError):
        carry.shot_facts(scene_doc(), ["S03_SH04"])


@BUILT
def test_the_cast_follows_the_keyframe_s_first_frame_rule(registered):
    from app.core import rc3_handoff_carry as carry

    doc = scene_doc()
    wide = carry.shot_facts(doc, ["S03_SH02"], first_frame=False)[0]["start_frame"]
    assert [p["ref"] for p in wide["in_frame"]] == ["C_MINA", "C_JUN"]  # no close-up rule: both in frame
    assert wide["at_frame_edge"] == [] and wide["not_in_frame"] == []


# --- F-6: the 05 request -----------------------------------------------------------------------------------------------


STORYBOARD_TEMPLATES = {(): "rc3_storyboard_facts", ("room",): "rc3_storyboard_room_facts",
                        ("step3",): "rc3_storyboard_step3_facts", ("room", "step3"): "rc3_storyboard_room_step3_facts"}


@BUILT
@pytest.mark.asyncio
@pytest.mark.parametrize("parts", sorted(STORYBOARD_TEMPLATES))
async def test_05_gets_the_shot_facts_and_its_facts_template_with_the_switch_on(monkeypatch, registered, parts):
    from app.prompts import rc3_shot_facts
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = storyboard_job(monkeypatch, parts)
    monkeypatch.setattr(handler.settings, SWITCH, True)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    (sent,) = state.sent
    payload = sent["payload"]
    assert list(payload)[-1] == "shot_facts"
    assert [f["shot_id"] for f in payload["shot_facts"]] == [s["shot_id"] for s in scene_doc()["direction"]["shots"]]
    assert sent["template"]["id"] == STORYBOARD_TEMPLATES[parts]
    template = rc3_shot_facts.STORYBOARD_FACTS_PROMPTS[STORYBOARD_TEMPLATES[parts].removesuffix("_facts")]
    assert template.id == STORYBOARD_TEMPLATES[parts]
    assert template.render().endswith("\n\n" + rc3_shot_facts.RC3_STORYBOARD_FACTS_RULES)


@pytest.mark.asyncio
async def test_05_with_the_switch_on_but_no_current_graph_is_sent_as_before(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    on = storyboard_job(monkeypatch, ())
    on.runs.direction["sceneGraphDigest"] = "older"
    monkeypatch.setattr(handler.settings, SWITCH, True)
    await handler.process_rc3_storyboard("sb-1")
    off = storyboard_job(monkeypatch, ())
    off.runs.direction["sceneGraphDigest"] = "older"
    await handler.process_rc3_storyboard("sb-1")
    assert on.sent == off.sent and "shot_facts" not in on.sent[0]["payload"]
    assert on.sent[0]["template"]["id"] == "rc3_storyboard"
    graph_off = storyboard_job(monkeypatch, ())
    monkeypatch.setattr(handler.settings, SWITCH, True)
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
    await handler.process_rc3_storyboard("sb-1")
    assert graph_off.sent[0]["template"]["id"] == "rc3_storyboard" and "shot_facts" not in graph_off.sent[0]["payload"]


@BUILT
def test_the_payload_builders_add_the_facts_only_when_given(registered):
    from app.core import rc3_storyboard, rc3_video
    from tests import test_rc3_video_request_handler as vt

    doc = scene_doc()
    run = {"script": {"scenes": []}, "brief": {}}
    profile = rc3_storyboard.image_provider_profile("16:9")
    base = rc3_storyboard.storyboard_payload(run, doc, profile)
    direction = copy.deepcopy(vt.DIRECTION)
    direction["shots"][0]["shot_id"] = VIDEO_SHOT
    plan = {"jobs": [{"job_id": "VJ-1", "shot_ids": [VIDEO_SHOT]}]}
    args = ({"script": vt.SCRIPT}, {**doc, "direction": direction}, {"frames": []}, vt.BRIEF, plan)
    video = rc3_video.video_payload(*args)
    assert rc3_video.video_payload(*args, shot_facts=[]) == video
    assert rc3_video.video_payload(*args, shot_facts=None) == video
    assert rc3_video.video_payload(*args, shot_facts=[{"shot_id": VIDEO_SHOT}]) == {
        **video, "shot_facts": [{"shot_id": VIDEO_SHOT}]}
    assert list(base) == ["script", "direction", "assets", "brief", "provider_profile"]


# --- the 06 request ------------------------------------------------------------------------------------------------------


VIDEO_TEMPLATES = {(False, False): "rc3_video_request_facts", (True, False): "rc3_video_request_neighbours_facts",
                   (False, True): "rc3_video_request_room_facts",
                   (True, True): "rc3_video_request_neighbours_room_facts"}


@BUILT
@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(VIDEO_TEMPLATES))
async def test_06_gets_the_plan_s_shot_facts_and_its_facts_template_with_the_switch_on(monkeypatch, registered, case):
    from app.prompts import rc3_shot_facts
    from app.workers.handlers import rc3_video_request_generation as handler

    state = video_job(monkeypatch, *case)
    monkeypatch.setattr(handler.settings, SWITCH, True)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    (sent,) = state.sent
    assert list(sent["payload"])[-1] == "shot_facts"
    assert sent["payload"]["shot_facts"] == [FACTS[VIDEO_SHOT]]
    assert sent["template"]["id"] == VIDEO_TEMPLATES[case]
    template = rc3_shot_facts.VIDEO_FACTS_PROMPTS[VIDEO_TEMPLATES[case].removesuffix("_facts")]
    assert template.render().endswith("\n\n" + rc3_shot_facts.RC3_VIDEO_FACTS_RULES)
    if case[0]:  # the neighbours' own input is unchanged
        assert sent["payload"]["neighbour_states"][0]["shot_ids"] == [VIDEO_SHOT]


@pytest.mark.asyncio
async def test_06_with_the_switch_on_and_no_facts_is_sent_as_before(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler

    off = video_job(monkeypatch, False, False)
    await handler.process_rc3_video_request("plan-1")
    on = video_job(monkeypatch, False, False)
    on.runs.direction["sceneGraphDigest"] = "older"
    monkeypatch.setattr(handler.settings, SWITCH, True)
    await handler.process_rc3_video_request("plan-1")
    assert on.sent[0]["template"] == off.sent[0]["template"]
    assert "shot_facts" not in on.sent[0]["payload"]


# --- the templates and the lock ------------------------------------------------------------------------------------------


@BUILT
def test_eight_facts_variants_each_with_its_own_id_version_and_lock_entry():
    import json
    from pathlib import Path

    from app.prompts import rc3_shot_facts
    from app.prompts.rc3_step3_planning import STORYBOARD_PLANNING_PROMPTS
    from app.prompts.rc3_templates import (
        ACTIVE_RC3_STORYBOARD_PROMPT,
        ACTIVE_RC3_STORYBOARD_ROOM_PROMPT,
        ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT,
        ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT,
        ACTIVE_RC3_VIDEO_REQUEST_PROMPT,
        ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT,
    )
    from app.prompts.registry import ALL_PROMPT_TEMPLATES

    bases = [ACTIVE_RC3_STORYBOARD_PROMPT, ACTIVE_RC3_STORYBOARD_ROOM_PROMPT, *STORYBOARD_PLANNING_PROMPTS.values()]
    videos = [ACTIVE_RC3_VIDEO_REQUEST_PROMPT, ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT,
              ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT, ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT]
    lock = json.loads((Path(__file__).resolve().parent.parent / "prompts.lock.json").read_text())
    registered_ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    for table, block, group in ((rc3_shot_facts.STORYBOARD_FACTS_PROMPTS, rc3_shot_facts.RC3_STORYBOARD_FACTS_RULES,
                                 bases),
                                (rc3_shot_facts.VIDEO_FACTS_PROMPTS, rc3_shot_facts.RC3_VIDEO_FACTS_RULES, videos)):
        assert sorted(table) == sorted(b.id for b in group)
        for base in group:
            variant = table[base.id]
            assert variant.id == f"{base.id}_facts"
            assert variant.version == f"{base.version}.facts-v1"
            assert variant.render() == base.render() + "\n\n" + block
            assert variant.id in registered_ids
            assert lock[variant.id] == {"hash": variant.content_hash, "version": variant.version}
            assert lock[base.id] == {"hash": base.content_hash, "version": base.version}  # the base is unchanged
    assert rc3_shot_facts.storyboard(ACTIVE_RC3_STORYBOARD_PROMPT).id == "rc3_storyboard_facts"
    assert rc3_shot_facts.video_request(ACTIVE_RC3_VIDEO_REQUEST_PROMPT).id == "rc3_video_request_facts"


@BUILT
def test_the_blocks_name_every_part_of_the_facts_and_the_rule():
    from app.prompts import rc3_shot_facts

    for block in (rc3_shot_facts.RC3_STORYBOARD_FACTS_RULES, rc3_shot_facts.RC3_VIDEO_FACTS_RULES):
        for key in ("shot_facts", "start_frame", "in_frame", "at_frame_edge", "not_in_frame", "doors", "camera",
                    "during_shot_after_start_frame", "doors_at_end_of_shot", "where", "holding"):
            assert key in block, key
    assert "start_state" in rc3_shot_facts.RC3_STORYBOARD_FACTS_RULES
    assert "provider_prompt" in rc3_shot_facts.RC3_VIDEO_FACTS_RULES


# --- F-7: a held Step 3 item gets its sheet ------------------------------------------------------------------------------


def _spec(holder="C_MINA", description=PHONE, prop_id="prop_phone", carry="hand"):
    known = ["C_JUN", "C_MINA"]
    held = [{"entityId": prop_id, "heldBy": holder, "description": description}] if carry in ("hand", "worn") else []
    return {"visibleCast": [{"entityId": holder}], "props": held, "knownCharacters": known, "knownProps": [prop_id]}


@BUILT
@pytest.mark.parametrize("description,prop_id,holder,linked", [
    (PHONE, "prop_phone", "C_MINA", True),
    ("modern smartphone with screen lit up displaying an alarm", "prop_phone", "C_MINA", True),  # the demo's words
    ("a cellphone", "prop_phone", "C_MINA", True),
    ("two old phones", "prop_phone", "C_MINA", True),
    ("anything at all", "I_MINA_PHONE", "C_MINA", True),  # staging reused the item's ID
    ("earphone", "prop_x", "C_MINA", False),  # a head under four letters: another object
    ("headphones", "prop_x", "C_MINA", False),  # a plural ending a longer word
    ("a telephone pole", "prop_x", "C_MINA", True),  # a residual: "tele" + "phone" (recorded in the report)
    ("a phonebook", "prop_x", "C_MINA", False),  # the key word must end the word
    ("a lit screen", "prop_x", "C_MINA", False),
    (PHONE, "prop_phone", "C_JUN", False),  # Mina's phone in Jun's hand
])
def test_a_held_prop_is_linked_to_the_item_whose_words_it_carries(description, prop_id, holder, linked):
    from app.core import rc3_handoff_carry as carry

    links = carry.item_links(_spec(holder, description, prop_id), SOURCES)
    assert links == ({prop_id: ITEM} if linked else {})


@BUILT
def test_a_link_needs_a_drawn_sheet_one_item_per_prop_one_prop_per_item_and_a_key_word():
    from app.core import rc3_handoff_carry as carry

    assert carry.item_links(_spec(), {**SOURCES, ITEM: {**ITEM_SOURCE, "imageRef": ""}}) == {}
    two_items = {**SOURCES, "ITEM:I_PHONE": {**ITEM_SOURCE, "name": "I_PHONE"}}
    assert carry.item_links(_spec(), two_items) == {}
    spec = _spec()
    spec["props"].append({"entityId": "prop_phone_2", "heldBy": "C_MINA", "description": "a second phone"})
    assert carry.item_links(spec, SOURCES) == {}
    owner_only = {"CHAR:C_MINA": SOURCES["CHAR:C_MINA"], "ITEM:I_MINA": {**ITEM_SOURCE, "name": "I_MINA"}}
    assert carry.item_links(_spec(), owner_only) == {}  # no key word
    assert carry.item_links(_spec(carry="pocket"), SOURCES) == {}  # out of sight: no held prop in the spec
    loose = _spec()
    loose["props"][0]["heldBy"] = None
    assert carry.item_links(loose, SOURCES) == {}  # lying around: not held
    assert carry.item_links(None, SOURCES) == {}


@BUILT
def test_validate_adds_a_linked_item_s_sheet_after_the_storyboard_s_references():
    from app.core import rc3_shot_spec

    spec = {"visibleCast": [{"entityId": "C_MINA"}], "props": [{"entityId": "prop_phone", "heldBy": "C_MINA"}],
            "knownCharacters": ["C_MINA"], "knownProps": ["prop_phone"]}
    ids = ["CHAR:C_MINA", "BG:L1"]
    assert rc3_shot_spec.validate(spec, list(ids), SOURCES)["assetIds"] == ids  # no map: as before
    out = rc3_shot_spec.validate(spec, list(ids), SOURCES, items={"prop_phone": ITEM})
    assert out == {"assetIds": [*ids, ITEM], "missing": [], "added": [ITEM], "dropped": []}
    named = rc3_shot_spec.validate(spec, [*ids, ITEM], SOURCES, items={"prop_phone": ITEM})
    assert named["assetIds"] == [*ids, ITEM] and named["added"] == []
    undrawn = rc3_shot_spec.validate(spec, list(ids), {**SOURCES, ITEM: {}}, items={"prop_phone": ITEM})
    assert undrawn["assetIds"] == ids and undrawn["added"] == []
    elsewhere = rc3_shot_spec.validate({**spec, "props": []}, list(ids), SOURCES, items={"prop_phone": ITEM})
    assert elsewhere["added"] == []


@BUILT
def test_the_budget_counts_a_linked_item_as_an_item_in_frame():
    from app.core import rc3_reference_budget as budget

    spec = {"visibleCast": [{"entityId": "C_MINA"}], "props": [{"entityId": "prop_phone"}]}
    refs = [{"assetId": ITEM, "role": "sheet", "imageRef": "https://cdn/phone.png"}]
    assert budget.classify(refs, spec)[0]["kind"] == budget.SHEET_NOT_IN_FRAME
    entry = budget.classify(refs, spec, linked={"I_MINA_PHONE"})[0]
    assert (entry["kind"], entry["tier"]) == (budget.ITEM, budget.MANDATORY)


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id,sent", [pytest.param("S03_SH08", True, marks=BUILT), ("S03_SH06", False),
                                          ("S03_SH07", False)])
async def test_the_keyframe_of_a_shot_where_mina_holds_her_phone_gets_its_sheet(monkeypatch, registered, shot_id, sent):
    from app.workers.handlers import rc3_frame_generation as handler

    state, _asked = keyframe_env(monkeypatch, shot_id)
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, SWITCH, True)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    assert (ITEM in [r["assetId"] for r in frame["references"]]) is sent
    assert (ITEM in frame["specCheck"]["added"]) is sent


# --- F-4b: the close-up partner -----------------------------------------------------------------------------------------


def _keyframe(doc: dict, shot_id: str, **kw) -> str:
    return sg.staging_for_shot(doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=True, split_place=True,
                               handoff=True, **kw)


@BUILT
def test_a_close_up_keeps_its_over_the_shoulder_partner_at_the_frame_edge(registered):
    doc = scene_doc()
    before = _keyframe(doc, "S03_SH02").split("\n")
    after = _keyframe(doc, "S03_SH02", partners=True).split("\n")
    gone = f"Not in frame: Mina ({ENTRY})."
    assert gone in before and gone not in after
    assert after == [EDGE_LINE if line == gone else line for line in before]
    sh05 = _keyframe(doc, "S03_SH05", partners=True)
    assert (f"At the frame edge: Jun at screen right, in the background, {IN_HALL}: {EDGE}.") in sh05
    assert "Not in frame: Jun" not in sh05


@BUILT
@pytest.mark.parametrize("shot_id", ["S03_SH01", "S03_SH03", "S03_SH04", "S03_SH06", "S03_SH07", "S03_SH08",
                                     "S02_SH01", "S02_SH02"])
def test_a_shot_that_is_no_close_up_on_someone_with_a_partner_is_unchanged(registered, shot_id):
    doc = scene_doc()
    assert _keyframe(doc, shot_id, partners=True) == _keyframe(doc, shot_id)
    assert sg.staging_for_shot(doc, shot_id, {}, partners=True) == sg.staging_for_shot(doc, shot_id, {})


@BUILT
def test_no_partner_across_a_door_that_is_not_open_or_moves_in_the_shot_or_without_a_zone(registered):
    doc = scene_doc()
    _shot(doc, "S03_SH02")["events"] = [{"verb": "close", "actor": "C_MINA", "target": "door_front", "to": "ajar",
                                         "source_refs": ["P0001"], "salience": "mid"}]
    assert "At the frame edge" not in _keyframe(doc, "S03_SH02", partners=True)


@BUILT
@pytest.mark.parametrize("with_room", [False, True])
def test_qa_q2_sh011_the_close_up_through_the_door_crack_stays_one_person(registered, with_room):
    """The stored QA Q2 staging (``rc4_e1/stored_stagings.json``, ``stored_a``), stamped with and without the Bible
    room: the host in the foreground, the visitor's close-up, the host closing the door during the shot."""
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_state_v2 as v2
    from tests import rc4_e1_support as s

    graph = copy.deepcopy(s.load("stored_stagings.json")["stored_a"]["S03_WARNING"]["graph"])
    stamped = v2.scene_record(graph, v2.evaluate_scene(
        s.scene_input(graph, "S03_WARNING", release="all", with_room=with_room), None))["graph"]
    doc = {"directionDigest": "dd", "sceneGraphDigest": "dd",
           "sceneGraphs": {"S03_WARNING": {"graph": stamped, "violations": [], "error": None}}}
    plain = sg.staging_for_shot(doc, "SH011", {}, first_frame=True, handoff=True)
    assert sg.staging_for_shot(doc, "SH011", {}, first_frame=True, handoff=True, partners=True) == plain
    assert "At the frame edge" not in plain
    facts = carry.facts_for_shot(doc, "SH011", shot_facts=True)
    assert facts["partners"] == []
    assert facts["shotFacts"]["start_frame"]["at_frame_edge"] == []


@BUILT
def test_framing_names_the_partner_at_the_frame_edge(registered):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_shot_spec

    doc = scene_doc()
    spec = rc3_shot_spec.build(doc, "S03_SH02", set())
    base = FIX["stored"]["S03_SH02"]["framing"]
    partners = carry.facts_for_shot(doc, "S03_SH02", shot_facts=True)["partners"]
    assert partners == [{"entityId": "C_MINA", "name": "Mina", "side": "left", "depth": "fore", "where": IN_ENTRY}]
    line = rc3_shot_spec.framing_line(spec, named=True, partners=partners)
    assert line == base.replace(
        " Nobody else.", " At the frame edge, only a blurred shoulder or silhouette: Mina (left, foreground). Nobody else.")
    assert rc3_shot_spec.framing_line(spec, named=True, partners=[]) == base
    assert rc3_shot_spec.framing_line(spec, named=True, camera=CAMERA_IN, partners=partners) == f"{line} {CAMERA_IN}"


@BUILT
@pytest.mark.parametrize("structured", [False, True])
def test_the_check_counts_the_partner_and_asks_for_a_shoulder_not_for_nobody(registered, structured):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_visual_qa

    doc = scene_doc()
    items = rc3_visual_qa.keyframe_checklist(doc, "S03_SH02", conditions=True, sheet_look=True, keyframe_fixes=True,
                                             structured=structured)
    facts = carry.facts_for_shot(doc, "S03_SH02", shot_facts=True)
    out = carry.checklist(items, facts)
    crowd = out[0]
    assert crowd["kind"] == "crowd" and crowd["question"].endswith("Are there exactly 2 people?")
    assert crowd["count"] == 2
    if structured:
        assert crowd["names"] == ["Jun", "Mina"]
    assert not any(i["question"] == "Is Mina visible?" for i in out)
    edge = [i for i in out if i["kind"] == "edge"]
    assert edge == [{"id": edge[0]["id"], "kind": "edge", "severity": "soft",
                     "question": "Is Mina shown only as a blurred shoulder or silhouette at the frame edge, with no "
                                 "face?",
                     "expect": "yes",
                     "correction": "redraw with Mina only as a blurred shoulder or silhouette at the left frame edge, "
                                   "no face"}]
    assert [i["id"] for i in out] == [f"q{n + 1}" for n in range(len(out))]
    # CD-105's facts (no partners) leave the count as it was
    assert carry.checklist(items, carry.facts_for_shot(doc, "S03_SH02"))[0]["count"] == 1


@BUILT
@pytest.mark.asyncio
async def test_the_keyframe_of_a_close_up_draws_and_checks_its_partner_with_the_switch_on(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, "S03_SH02")
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, SWITCH, True)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    assert EDGE_LINE in frame["stagingBlock"]
    assert "At the frame edge, only a blurred shoulder or silhouette: Mina (left, foreground)." in frame["sentPrompt"]
    assert any(i["kind"] == "edge" for i in asked[0])
    assert "CHAR:C_MINA" not in [r["assetId"] for r in frame["references"]]  # a shoulder gets no sheet


# --- with the switch off nothing reaches a reader (pinned whole by the off-baseline) ----------------------------------


@pytest.mark.asyncio
async def test_with_the_switch_off_the_05_request_has_no_facts(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = storyboard_job(monkeypatch, ())
    await handler.process_rc3_storyboard("sb-1")
    assert "shot_facts" not in state.sent[0]["payload"] and state.sent[0]["template"]["id"] == "rc3_storyboard"
