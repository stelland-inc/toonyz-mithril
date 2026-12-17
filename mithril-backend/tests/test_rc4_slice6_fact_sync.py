"""Fact authority Slice 6: fact synchronisation, the pure core (``app.core.rc4_fact_sync``).

Invented data only (P6). Every reason, status, offer, propagation rule and refusal is pinned by a positive and a
negative case.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_fact_sync as fs

PIN1, PIN2 = {"version": 1, "digest": "a"}, {"version": 2, "digest": "b"}


def _person(**facts):
    return {"recordKey": "rec-mina", "kind": "person", "version": 1, "facts": dict(facts), "states": {}}


def _versions(base="B1", records=None, pictures=None, places=None, direction="D1"):
    return {"base": base, "direction": direction, "records": records or {}, "pictures": pictures or {},
            "places": places or {}}


def _kinds(causes):
    return [(c["kind"], c["subject"]) for c in causes]


# --- fact_classes ---------------------------------------------------------------------------------------------------------


def test_the_same_entry_changes_nothing_and_a_missing_side_is_the_record_s_kind():
    a = _person(**{"shared.gender": "female"})
    assert fs.fact_classes(a, copy.deepcopy(a)) == []
    assert fs.fact_classes(None, a) == [fs.CHARACTER]
    assert fs.fact_classes({"kind": "prop"}, None) == [fs.OBJECT]


@pytest.mark.parametrize("where, before, after, kind", [
    ("shared.gender", "female", "male", fs.GENDER),
    ("shared.height", "158 cm", "160 cm", fs.SCALE),
    ("shared.build", "slim", "broad", fs.SCALE),
    ("shared.outfit", "coat", "suit", fs.OUTFIT),
    ("shared.hairColour", "black", "brown", fs.LOOK),
    ("shared.marks[0]", "scar", "mole", fs.LOOK),
    ("behaviour.speech", "soft", "loud", fs.CHARACTER),
    ("visibility.r1", "hidden", "shown", fs.CHARACTER),
])
def test_each_changed_fact_of_a_person_is_named(where, before, after, kind):
    assert fs.fact_classes(_person(**{where: before}), _person(**{where: after})) == [kind]


def test_a_state_s_kind_names_its_change_and_a_new_state_counts():
    before = _person(**{"states.s1.hairStyle": "bun"})
    before["states"] = {"s1": {"kind": "outfit"}, "s2": {"kind": "age"}}
    after = copy.deepcopy(before)
    after["facts"]["states.s1.hairStyle"] = "loose"
    assert fs.fact_classes(before, after) == [fs.OUTFIT]
    after = copy.deepcopy(before)
    after["facts"]["states.s2.face"] = "older"
    assert fs.fact_classes(before, after) == [fs.AGE]
    after = copy.deepcopy(before)
    after["states"]["s3"] = {"kind": "condition"}
    assert fs.fact_classes(before, after) == [fs.LOOK]
    after = copy.deepcopy(before)
    after["states"]["s4"] = {"kind": "age"}
    assert fs.fact_classes(before, after) == [fs.AGE]


def test_a_prop_s_look_is_its_object_and_a_redrawn_sheet_a_picture():
    before = {"kind": "prop", "facts": {"look.material": "wood"}, "states": {}}
    after = {"kind": "prop", "facts": {"look.material": "steel"}, "states": {}}
    assert fs.fact_classes(before, after) == [fs.OBJECT]
    assert fs.fact_classes({**before, "sheet": "c1"}, {**before, "sheet": "c2"}) == [fs.PICTURE]
    assert fs.fact_classes({**before, "states": {"x": {"kind": "condition"}}}, before) == [fs.OBJECT]
    # differing entries with no fact named: the record's own kind
    assert fs.fact_classes({**before, "version": 1}, {**before, "version": 2}) == [fs.OBJECT]


def test_several_changes_are_named_in_the_page_s_order():
    before = _person(**{"shared.gender": "female", "shared.outfit": "coat", "shared.height": "158 cm"})
    after = _person(**{"shared.gender": "male", "shared.outfit": "suit", "shared.height": "190 cm"})
    assert fs.fact_classes(before, after) == [fs.GENDER, fs.OUTFIT, fs.SCALE]


# --- record and versions causes -----------------------------------------------------------------------------------------


def test_finer_reasons_only_when_the_earlier_entry_is_the_pinned_version():
    old = {**_person(**{"shared.gender": "female"}), "version": 1}
    new = {**_person(**{"shared.gender": "male"}), "version": 2}
    got = fs.record_causes({"rec-mina": PIN1}, {"rec-mina": PIN2}, entries={"rec-mina": new}, stored={"rec-mina": old})
    assert got == [{"kind": fs.GENDER, "subject": "rec-mina", "was": 1, "now": 2}]
    # the earlier package holds another version: no guess, the record's kind
    got = fs.record_causes({"rec-mina": {"version": 0}}, {"rec-mina": PIN2}, entries={"rec-mina": new},
                           stored={"rec-mina": old})
    assert _kinds(got) == [(fs.CHARACTER, "rec-mina")]
    # nor when the entry now is another version than pinned now
    got = fs.record_causes({"rec-mina": PIN1}, {"rec-mina": {"version": 3}}, entries={"rec-mina": new},
                           stored={"rec-mina": old})
    assert _kinds(got) == [(fs.CHARACTER, "rec-mina")]
    assert fs.record_causes({"rec-mina": PIN1}, {"rec-mina": PIN1}) == []
    assert _kinds(fs.record_causes({}, {"rec-bag": PIN1}, entries={"rec-bag": {"kind": "prop"}})) == [
        (fs.OBJECT, "rec-bag")]
    assert _kinds(fs.record_causes(None, None)) == []


def test_versions_name_each_part_that_moved_the_base():
    before = _versions("B1", {"rec-mina": PIN1}, {"CHAR:mina": "u1"}, {"room-a": "L1"}, "D1")
    assert fs.versions_causes(before, copy.deepcopy(before)) == []
    now = _versions("B2", {"rec-mina": PIN2}, {"CHAR:mina": "u2"}, {"room-a": "L2"}, "D2")
    assert _kinds(fs.versions_causes(before, now)) == [
        (fs.DIRECTION, "direction"), (fs.CHARACTER, "rec-mina"), (fs.PICTURE, "CHAR:mina"), (fs.PLACE, "room-a")]
    assert _kinds(fs.versions_causes(before, {**before, "base": "B9"})) == [(fs.PICTURE, "base")]
    assert _kinds(fs.versions_causes(None, before)) == [(fs.UNCHECKED, "versions")]
    assert _kinds(fs.versions_causes({"base": None}, before)) == [(fs.UNCHECKED, "versions")]
    assert _kinds(fs.versions_causes(before, None)) != []


# --- contract causes ------------------------------------------------------------------------------------------------------


def _facts(**over):
    snapshot = {
        "place": {"placeKey": "flat", "layouts": {"room-a": "L1"}},
        "camera": {"x": 1, "yaw": 90, "room": "room-a"},
        "objects": [{"objectId": "bed", "label": "bed", "designId": "d1", "designDigest": "dd1", "size": [2, 1, 0.5],
                     "rotation": 0, "corners": [[0, 0]], "material": "wood", "colour": "white"}],
        "openings": [{"openingId": "door1", "label": "front door", "hinge": "left", "swingInto": "room-a",
                      "span": 0.9, "height": 2.0, "kind": "door", "rooms": ["room-a"]}],
        "people": [{"entityId": "mina", "height": 1.58}],
    }
    snapshot.update(over)
    return snapshot


def _obj(**over):
    return [{**_facts()["objects"][0], **over}]


def _door(**over):
    return [{**_facts()["openings"][0], **over}]


@pytest.mark.parametrize("over, expected", [
    ({"objects": _obj(designDigest="dd2")}, [(fs.OBJECT, "bed")]),
    ({"objects": _obj(material="steel")}, [(fs.OBJECT, "bed")]),
    ({"objects": _obj(size=[2, 1.5, 0.5])}, [(fs.SCALE, "bed")]),
    ({"objects": _obj(rotation=90)}, [(fs.FACING, "bed")]),
    ({"objects": _obj(corners=[[1, 1]])}, [(fs.PLACE, "bed")]),
    ({"objects": []}, [(fs.PLACE, "bed")]),
    ({"openings": _door(hinge="right")}, [(fs.DOOR, "front door")]),
    ({"openings": _door(swingInto="corridor")}, [(fs.DOOR, "front door")]),
    ({"openings": []}, [(fs.DOOR, "front door")]),
    ({"people": [{"entityId": "mina", "height": 1.60}]}, [(fs.SCALE, "mina")]),
    ({"camera": {"x": 2, "yaw": 90, "room": "room-a"}}, [(fs.CAMERA, "camera")]),
    ({"place": {"placeKey": "flat", "layouts": {"room-a": "L2"}}}, [(fs.PLACE, "flat")]),
    ({"worldDigest": "w2"}, [(fs.PLACE, "world")]),
])
def test_each_change_of_the_snapshot_is_named(over, expected):
    assert _kinds(fs.contract_causes(_facts(), _facts(**over))) == expected


def test_a_snapshot_compares_whole_and_unreadable_is_unchecked():
    assert fs.contract_causes(_facts(), _facts()) == []
    assert _kinds(fs.contract_causes(None, _facts())) == [(fs.UNCHECKED, "facts")]
    assert _kinds(fs.contract_causes(_facts(), "x")) == [(fs.UNCHECKED, "facts")]
    # one object turned and resized: both named, each once
    assert _kinds(fs.contract_causes(_facts(), _facts(objects=_obj(rotation=90, size=[1, 1, 1])))) == [
        (fs.SCALE, "bed"), (fs.FACING, "bed")]
    # a new object in view, by its id when it has no label
    added = _facts(objects=[*_facts()["objects"], {"objectId": "lamp"}])
    assert _kinds(fs.contract_causes(_facts(), added)) == [(fs.PLACE, "lamp")]


# --- voices ----------------------------------------------------------------------------------------------------------------


def _take_with_voice(version=2, doc="v-mina", key="mina"):
    return {"lipsyncVoice": {"speaker": "Mina", "voiceId": "x", "profile": {"key": key, "docId": doc,
                                                                            "version": version}}}


def test_a_voice_spoken_at_another_version_than_now_is_a_voice_reason():
    now = {"v-mina": {"characterKey": "mina", "version": 3}}
    assert _kinds(fs.voice_causes(_take_with_voice(2), now)) == [(fs.VOICE, "mina")]
    assert fs.voice_causes(_take_with_voice(3), now) == []
    # found by key when the doc id is not known
    assert fs.voice_causes(_take_with_voice(3, doc=None), now) == []
    assert _kinds(fs.voice_causes(_take_with_voice(2, doc=None), now)) == [(fs.VOICE, "mina")]
    # a profile gone from the Bible
    assert _kinds(fs.voice_causes(_take_with_voice(3, doc="v-gone", key="gone"), now)) == [(fs.VOICE, "gone")]
    # the Bible not read: a take that spoke one is unchecked; a silent take needs no Bible
    assert _kinds(fs.voice_causes(_take_with_voice(3), None)) == [(fs.UNCHECKED, "voices")]
    assert fs.voice_causes({"lipsyncVoice": {"speaker": "Mina", "profile": None}}, None) == []
    assert fs.voice_causes(None, now) == []


def test_native_voice_references_count_too_and_each_voice_is_named_once():
    """Review R-3: the shapes the clip worker writes. A native clip: ``lipsyncVoice`` and ``referenceAudio`` lists, each
    entry with the CC-7 profile; a muxed clip: a ``lipsyncVoice`` list without one."""
    now = {"v-mina": {"characterKey": "mina", "version": 3}, "v-jun": {"characterKey": "jun", "version": 1}}
    mina = {"speaker": "Mina", "voiceId": "x", "profile": {"key": "mina", "docId": "v-mina", "version": 2}}
    jun = {"speaker": "Jun", "voiceId": "y", "profile": {"key": "jun", "docId": "v-jun", "version": 1}}
    native = {"lipsyncVoice": [mina, jun, "junk", {"profile": "x"}], "referenceAudio": [{**mina, "url": "u"}]}
    assert _kinds(fs.voice_causes(native, now)) == [(fs.VOICE, "mina")]
    # the references alone (a native clip with no line to sync keeps only them)
    assert _kinds(fs.voice_causes({"referenceAudio": [mina]}, now)) == [(fs.VOICE, "mina")]
    assert fs.voice_causes({"lipsyncVoice": [jun], "referenceAudio": [jun]}, now) == []
    # a muxed clip records no profile: nothing to compare
    assert fs.voice_causes({"lipsyncVoice": [{"speaker": "Mina", "voiceId": "x"}]}, now) == []
    # a native render whose references were dropped spoke no approved voice
    dropped = {"lipsyncVoice": [{"speaker": "Mina", "voiceId": "x", "referencesDropped": True}]}
    assert _kinds(fs.voice_causes(dropped, now)) == [(fs.UNCHECKED, "voices")]
    assert _kinds(fs.voice_causes(dropped, None)) == [(fs.UNCHECKED, "voices")]
    assert _kinds(fs.voice_causes(native, None)) == [(fs.UNCHECKED, "voices")]
    assert fs.clip_item("S1", _clip(**native), **_take_args(voices_now=now))["status"] == fs.STALE
    # re-review N-2: the lines the dialogue director laid
    laid = {"dialogueLayers": {"placed": [{"lineId": "l1", "speaker": "Mina", "voiceId": "x", "profile": mina["profile"]},
                                          {"lineId": "l2", "profile": jun["profile"]}, "junk"], "overflow": []}}
    assert _kinds(fs.voice_causes(laid, now)) == [(fs.VOICE, "mina")]
    assert fs.voice_causes(laid, now)[0]["laid"] is True
    # spot-check S-2: a laid line's voice is made again with the clip, never re-voiced (that lays the main line only)
    item = fs.clip_item("S1", _clip(**laid), **_take_args(voices_now=now))
    assert item["offers"] == [{"action": fs.REDRAW_CLIP, "paid": True}]
    # a native clip's reference voice is kept through a re-voice as well: the clip is made again
    ref = fs.clip_item("S1", _clip(referenceAudio=[{"speaker": "Mina", "profile": mina["profile"]}]),
                       **_take_args(voices_now=now))
    assert ref["offers"] == [{"action": fs.REDRAW_CLIP, "paid": True}]
    main = fs.clip_item("S1", _clip(lipsyncVoice=mina), **_take_args(voices_now=now))
    assert main["offers"] == [{"action": fs.REVOICE_CLIP, "paid": True}] and "laid" not in main["causes"][0]
    assert fs.voice_causes({"dialogueLayers": {"placed": "x"}}, now) == []
    assert fs.voice_causes({"dialogueLayers": "x"}, now) == []


# --- items -----------------------------------------------------------------------------------------------------------------


def test_an_item_s_status_comes_from_its_reasons_and_offers_only_when_not_current():
    assert fs.item("clip", "s", [], [fs.REDRAW_CLIP]) == {"layer": "clip", "id": "s", "status": fs.CURRENT,
                                                          "causes": [], "offers": []}
    unknown = fs.item("clip", "s", [fs.cause(fs.UNCHECKED, "take")], [fs.REDRAW_CLIP])
    assert unknown["status"] == fs.UNKNOWN and unknown["offers"] == [{"action": fs.REDRAW_CLIP, "paid": True}]
    stale = fs.item("cut", "c", [fs.cause(fs.UNCHECKED, "a"), fs.cause(fs.UPSTREAM, "b")], [fs.RECUT])
    assert stale["status"] == fs.STALE and stale["offers"] == [{"action": fs.RECUT, "paid": False}]
    # duplicates collapse
    assert len(fs.item("x", "y", [fs.cause(fs.VOICE, "m")] * 2, [])["causes"]) == 1


def test_free_and_paid_offers_are_exactly_as_designed():
    assert {a for a in fs.ACTIONS if a not in fs.PAID} == {fs.RECOMPILE_FRAME, fs.RECUT}


def test_the_direction_is_cc3_s_verdict():
    assert fs.direction_item({"status": "current"})["status"] == fs.CURRENT
    unknown = fs.direction_item({"status": "unknown", "reason": "not_built"})
    assert unknown["status"] == fs.UNKNOWN and _kinds(unknown["causes"]) == [(fs.UNCHECKED, "not_built")]
    assert _kinds(fs.direction_item(None)["causes"]) == [(fs.UNCHECKED, "not_checked")]
    assert _kinds(fs.direction_item({"status": "unknown"})["causes"]) == [(fs.UNCHECKED, "not_checked")]
    old = _person(**{"shared.outfit": "coat"})
    new = _person(**{"shared.outfit": "suit"})
    stale = fs.direction_item({"status": "changed", "changed": ["rec-mina", "rec-x"]},
                              entries={"rec-mina": new}, stored={"rec-mina": old})
    assert stale["status"] == fs.STALE and _kinds(stale["causes"]) == [(fs.OUTFIT, "rec-mina"), (fs.CHARACTER, "rec-x")]
    assert stale["offers"] == [{"action": fs.REMAKE_DIRECTION, "paid": True}]
    assert _kinds(fs.direction_item({"status": "changed", "changed": []})["causes"]) == [(fs.CHARACTER, "records")]


def test_a_05_frame_is_stale_by_its_own_records_or_its_direction_shot_and_upstream_only_by_the_direction():
    earlier = {"versions": _versions(records={"rec-mina": PIN1})}
    current = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN1}),
                            direction_changed=False, direction={"status": fs.CURRENT})
    assert current["status"] == fs.CURRENT
    stale = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN2}), direction_changed=False,
                          direction=None)
    assert _kinds(stale["causes"]) == [(fs.CHARACTER, "rec-mina")]
    # review R-1: a change no text check covers is offered the rewrite only
    assert [o["action"] for o in stale["offers"]] == [fs.REWRITE_STORYBOARD]
    entries = {"rec-mina": {"kind": "person", "version": 2, "facts": {"states.s1.outfit": "raincoat"},
                            "states": {"s1": {"kind": "outfit"}}}}
    stored = {"rec-mina": {"kind": "person", "version": 1, "facts": {"states.s1.outfit": "apron"},
                           "states": {"s1": {"kind": "outfit"}}}}
    outfit = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN2}), direction_changed=False,
                           direction=None, entries=entries, stored=stored)
    assert _kinds(outfit["causes"]) == [(fs.OUTFIT, "rec-mina")]
    # re-review: the outfit check reads garment families only, so an outfit change needs the rewrite too
    assert [o["action"] for o in outfit["offers"]] == [fs.REWRITE_STORYBOARD]
    sheet = {"rec-mina": {**stored["rec-mina"], "version": 2, "sheet": "s2"}}
    redrawn = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN2}), direction_changed=False,
                            direction=None, entries=sheet, stored={"rec-mina": {**stored["rec-mina"], "sheet": "s1"}})
    assert _kinds(redrawn["causes"]) == [(fs.PICTURE, "rec-mina")]
    assert [o["action"] for o in redrawn["offers"]] == [fs.RECOMPILE_FRAME, fs.REWRITE_STORYBOARD]
    gender = {"rec-mina": {**entries["rec-mina"], "facts": {"shared.gender": "male"}}}
    was = {"rec-mina": {**stored["rec-mina"], "facts": {"shared.gender": "female"}}}
    assert [o["action"] for o in fs.frame_item(
        "S1", earlier=earlier, now=_versions(records={"rec-mina": PIN2}), direction_changed=False, direction=None,
        entries=gender, stored=was)["offers"]] == [fs.REWRITE_STORYBOARD]
    # review R-4: the facts now could not be read
    unread = fs.frame_item("S1", earlier=earlier, now=None, direction_changed=False, direction=None)
    assert unread["status"] == fs.UNKNOWN and _kinds(unread["causes"]) == [(fs.UNCHECKED, "reads")]
    # a redrawn picture is no reason for 05 (the keyframe uses the new one)
    moved = fs.frame_item("S1", earlier={"versions": _versions(pictures={"CHAR:m": "u1"})},
                          now=_versions(pictures={"CHAR:m": "u2"}), direction_changed=False, direction=None)
    assert moved["status"] == fs.CURRENT
    marked = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN1}), direction_changed=True,
                           direction=None)
    assert _kinds(marked["causes"]) == [(fs.INSTRUCTIONS, "S1")]
    # review R-2: without the contract nothing rewrites the words from the Direction, so only the rewrite is offered
    assert [o["action"] for o in marked["offers"]] == [fs.REWRITE_STORYBOARD]
    assert [o["action"] for o in fs.frame_item(
        "S1", earlier=earlier, now=_versions(records={"rec-mina": PIN1}), direction_changed=True, direction=None,
        contract_on=True)["offers"]] == [fs.RECOMPILE_FRAME, fs.REWRITE_STORYBOARD]
    # re-review N-3: with no earlier stamp the free update cannot succeed, so it is not offered
    assert [o["action"] for o in fs.frame_item("S1", earlier=None, now={}, direction_changed=True, direction=None,
                                               contract_on=True)["offers"]] == [fs.REWRITE_STORYBOARD]
    upstream = fs.frame_item("S1", earlier=earlier, now=_versions(records={"rec-mina": PIN1}),
                             direction_changed=False, direction={"status": fs.STALE})
    assert upstream["status"] == fs.STALE and upstream["offers"] == []  # fix the Direction first
    unchecked = fs.frame_item("S1", earlier=None, now={}, direction_changed=False, direction=None)
    assert unchecked["status"] == fs.UNKNOWN and unchecked["offers"] == []
    assert fs.frame_item("S1", earlier={"versions": "x"}, now={}, direction_changed=False,
                         direction=None)["status"] == fs.UNKNOWN


def _keyframe(base="B1", image="img1", contract=True, facts_digest="F1", sources="S1", facts=None):
    doc = {"imageKey": image, "factGate": {"status": "pass", "imageKey": image, "snapshot": {},
                                           "versions": _versions(base, {"rec-mina": PIN1})}}
    if contract:
        doc["renderContract"] = {"imageKey": image, "factsDigest": facts_digest, "sourcesDigest": sources,
                                 "facts": facts if facts is not None else _facts(), "contractId": "c1"}
    return doc


NOW = {"factsDigest": "F1", "sources": "S1", "facts": _facts()}


def _kf(doc, *, now=None, gate_stale=False, contract_now=NOW, contract_on=True, frame05=None):
    return fs.keyframe_item("S1", doc, now=now or _versions("B1", {"rec-mina": PIN1}), gate_stale=gate_stale,
                            contract_now=contract_now, contract_on=contract_on, frame05=frame05)


def test_a_keyframe_is_current_only_when_its_gate_and_contract_records_match_now():
    current = _kf(_keyframe())
    assert current["status"] == fs.CURRENT and current["imageKey"] == "img1"
    assert _kinds(_kf(_keyframe(), now=_versions("B2", {"rec-mina": PIN2}))["causes"]) == [(fs.CHARACTER, "rec-mina")]
    assert _kinds(_kf(_keyframe(), gate_stale=True)["causes"]) == [(fs.PICTURE, "S1")]
    turned = {"factsDigest": "F2", "sources": "S1", "facts": _facts(objects=_obj(rotation=90))}
    assert _kinds(_kf(_keyframe(), contract_now=turned)["causes"]) == [(fs.FACING, "bed")]
    assert _kinds(_kf(_keyframe(), contract_now={**NOW, "sources": "S2"})["causes"]) == [(fs.INSTRUCTIONS, "S1")]
    stale = _kf(_keyframe(), frame05={"status": fs.STALE})
    assert _kinds(stale["causes"]) == [(fs.UPSTREAM, "frame:S1")]
    assert stale["offers"] == [{"action": fs.REDRAW_KEYFRAME, "paid": True}]


def test_a_keyframe_with_no_record_of_what_it_was_made_from_is_unknown():
    for doc in (
        {**_keyframe(), "factGate": None},
        {**_keyframe(), "factGate": {**_keyframe()["factGate"], "status": "hold"}},
        {**_keyframe(), "factGate": {**_keyframe()["factGate"], "imageKey": "older"}},
        {**_keyframe(), "factGate": {**_keyframe()["factGate"], "snapshot": None}},
        _keyframe(contract=False),
        {**_keyframe(), "renderContract": {**_keyframe()["renderContract"], "imageKey": "older"}},
        {**_keyframe(), "renderContract": {**_keyframe()["renderContract"], "factsDigest": None}},
    ):
        assert _kf(doc)["status"] == fs.UNKNOWN, doc
    assert _kf(_keyframe(), contract_now=None)["status"] == fs.UNKNOWN
    # the contract off: its record is not asked for
    assert _kf(_keyframe(contract=False), contract_on=False)["status"] == fs.CURRENT


def _clip(**over):
    take = {"videoKey": "v1", "factGate": {"status": "pass", "videoKey": "v1",
                                           "versions": _versions("B1", {"rec-mina": PIN1})},
            "renderContract": {"factsDigest": "F1", "sourcesDigest": "S1", "keyframeImageKey": "img1"}}
    take.update(over)
    return take


def _take_args(**over):
    args = {"frame": _keyframe(), "now": _versions("B1", {"rec-mina": PIN1}), "contract_now": NOW,
            "contract_on": True, "keyframe": {"status": fs.CURRENT}, "voices_now": {}}
    args.update(over)
    return args


def test_a_clip_is_judged_by_its_own_take_its_keyframe_and_its_voice():
    assert fs.clip_item("S1", _clip(), **_take_args())["status"] == fs.CURRENT
    assert _kinds(fs.clip_item("S1", _clip(), **_take_args(now=_versions("B2", {"rec-mina": PIN2})))["causes"]) == [
        (fs.CHARACTER, "rec-mina")]
    redrawn = fs.clip_item("S1", _clip(), **_take_args(frame=_keyframe(image="img2")))
    assert _kinds(redrawn["causes"]) == [(fs.REDRAWN, "keyframe")]
    upstream = fs.clip_item("S1", _clip(), **_take_args(keyframe={"status": fs.STALE}))
    assert _kinds(upstream["causes"]) == [(fs.UPSTREAM, "keyframe")]
    assert fs.clip_item("S1", _clip(), **_take_args(keyframe=None))["status"] == fs.UNKNOWN
    assert fs.clip_item("S1", _clip(), **_take_args(keyframe={"status": fs.UNKNOWN}))["status"] == fs.UNKNOWN
    # the facts digest moved: named from the keyframe's own snapshot when it was drawn from the same facts
    turned = {"factsDigest": "F2", "sources": "S1", "facts": _facts(objects=_obj(rotation=90))}
    assert _kinds(fs.clip_item("S1", _clip(), **_take_args(contract_now=turned))["causes"]) == [(fs.FACING, "bed")]
    other = _clip(renderContract={"factsDigest": "F0", "sourcesDigest": "S1", "keyframeImageKey": "img1"})
    assert _kinds(fs.clip_item("S1", other, **_take_args())["causes"]) == [(fs.PLACE, "world")]
    assert _kinds(fs.clip_item("S1", _clip(), **_take_args(contract_now={**NOW, "sources": "S9"}))["causes"]) == [
        (fs.INSTRUCTIONS, "shot")]
    assert fs.clip_item("S1", _clip(), **_take_args(contract_now=None))["status"] == fs.UNKNOWN


def test_a_clip_with_no_gate_record_for_its_video_is_unknown():
    for take in (_clip(factGate=None), _clip(factGate={"status": "pass", "videoKey": "older", "versions": {}}),
                 _clip(factGate={"status": "hold", "videoKey": "v1", "versions": {}}), _clip(renderContract=None),
                 _clip(renderContract={"keyframeImageKey": "img1"})):
        assert fs.clip_item("S1", take, **_take_args())["status"] == fs.UNKNOWN
    assert fs.clip_item("S1", _clip(renderContract=None), **_take_args(contract_on=False))["status"] == fs.CURRENT


def test_a_voice_alone_is_voiced_again_anything_else_made_again():
    voiced = _clip(**_take_with_voice(2))
    now = {"v-mina": {"characterKey": "mina", "version": 3}}
    item = fs.clip_item("S1", voiced, **_take_args(voices_now=now))
    assert _kinds(item["causes"]) == [(fs.VOICE, "mina")] and item["offers"] == [
        {"action": fs.REVOICE_CLIP, "paid": True}]
    both = fs.clip_item("S1", voiced, **_take_args(voices_now=now, keyframe={"status": fs.STALE}))
    assert [o["action"] for o in both["offers"]] == [fs.REDRAW_CLIP]
    assert fs.take_offers([fs.cause(fs.UNCHECKED, "x"), fs.cause(fs.VOICE, "m")]) == [fs.REVOICE_CLIP]


def test_a_cut_s_take_is_its_current_draw_or_the_history_entry_with_that_video():
    clip = _clip(history=[_clip(videoKey="v0", factGate={"status": "pass", "videoKey": "v0",
                                                         "versions": _versions("B0")}), "junk"])
    current = fs.take_status({"shot_id": "S1", "video_key": "v1"}, clip, **_take_args())
    assert current == {"shotId": "S1", "status": fs.CURRENT, "causes": [], "current": True}
    older = fs.take_status({"shot_id": "S1", "video_key": "v0"}, clip, **_take_args())
    assert older["status"] == fs.STALE and older["current"] is False
    # a history entry drawn before Slice 6 kept no record
    bare = _clip(history=[{"videoKey": "v0"}])
    assert fs.take_status({"shot_id": "S1", "video_key": "v0"}, bare, **_take_args())["status"] == fs.UNKNOWN
    assert fs.take_status({"shot_id": "S1", "video_key": "vX"}, clip, **_take_args())["status"] == fs.UNKNOWN
    assert fs.take_status({"shot_id": "S1", "video_key": "v1"}, None, **_take_args())["status"] == fs.UNKNOWN


def test_a_cut_is_stale_through_any_take_and_says_whether_it_is_the_final_video():
    takes = [{"shotId": "S1", "status": fs.CURRENT}, {"shotId": "S2", "status": fs.STALE}]
    cut = fs.cut_item("c1", {"videoUrl": "u"}, takes, final_url="u")
    assert cut["status"] == fs.STALE and _kinds(cut["causes"]) == [(fs.UPSTREAM, "S2")]
    assert cut["finalVideo"] is True and cut["shots"] == ["S1", "S2"]
    assert cut["offers"] == [{"action": fs.RECUT, "paid": False}]
    assert fs.cut_item("c1", {"videoUrl": "u"}, takes, final_url=None)["finalVideo"] is False
    assert fs.cut_item("c1", {"videoUrl": "u"}, takes, final_url="other")["finalVideo"] is False
    unknown = fs.cut_item("c1", {}, [{"shotId": "S1", "status": fs.UNKNOWN}], final_url=None)
    assert unknown["status"] == fs.UNKNOWN
    assert _kinds(fs.cut_item("c1", {}, None, final_url=None)["causes"]) == [(fs.UNCHECKED, "c1")]
    assert fs.cut_item("c1", {}, [{"shotId": "S1", "status": fs.CURRENT}], final_url=None)["status"] == fs.CURRENT


# --- refusals and the report ----------------------------------------------------------------------------------------------


def test_the_cut_refuses_stale_and_unchecked_takes_and_names_them():
    assert fs.cut_refusal([{"shotId": "S1", "status": fs.CURRENT}]) is None
    assert fs.cut_refusal([]) is None
    text = fs.cut_refusal([{"shotId": "S1", "status": fs.STALE}, {"shotId": "S2", "status": fs.UNKNOWN},
                           {"shotId": "S3", "status": fs.CURRENT}])
    assert text.startswith(fs.CUT_REFUSED + ": ") and "S1" in text and "S2" in text and "S3" not in text
    assert text.endswith("the cut was not made")
    many = fs.cut_refusal([{"shotId": f"S{i}", "status": fs.STALE} for i in range(15)])
    assert "S11" in many and "S12" not in many and "and 3 more" in many
    assert "and" not in fs._named(["a", "b"]).replace("a, b", "")


def test_a_resync_clears_only_what_a_text_check_or_the_contract_covers():
    c = fs.cause
    assert fs.resync_blockers([c(fs.PICTURE, "a"), c(fs.UPSTREAM, "d"), c(fs.UNCHECKED, "x")],
                              contract_on=False) == []
    # re-review: no text check fully covers an outfit or a prop
    assert fs.resync_blockers([c(fs.OUTFIT, "a"), c(fs.OBJECT, "b")], contract_on=True) == [fs.OUTFIT, fs.OBJECT]
    assert fs.resync_blockers([c(fs.GENDER, "a"), c(fs.AGE, "a"), c(fs.GENDER, "b"), c(fs.LOOK, "a"),
                               c(fs.SCALE, "a"), c(fs.CHARACTER, "z")], contract_on=True) == [
        fs.GENDER, fs.AGE, fs.LOOK, fs.SCALE, fs.CHARACTER]
    assert fs.resync_blockers([c(fs.INSTRUCTIONS, "S1")], contract_on=False) == [fs.INSTRUCTIONS]
    assert fs.resync_blockers([c(fs.INSTRUCTIONS, "S1")], contract_on=True) == []


def test_facts_that_cannot_be_read_leave_keyframes_and_takes_unknown():
    kf = fs.keyframe_item("S1", _keyframe(), now=None, gate_stale=True, contract_now=None, contract_on=False,
                          frame05=None)
    assert kf["status"] == fs.UNKNOWN and _kinds(kf["causes"]) == [(fs.UNCHECKED, "reads")]
    clip = fs.clip_item("S1", _clip(), **_take_args(now=None))
    assert clip["status"] == fs.UNKNOWN and (fs.UNCHECKED, "reads") in _kinds(clip["causes"])


def test_a_stale_or_unknown_cut_cannot_be_accepted():
    assert fs.accept_refusal({"status": fs.CURRENT}) is None
    # review R-5: unknown is never current
    assert "Nothing shows what" in fs.accept_refusal(None)
    unknown = fs.cut_item("c", {}, [{"shotId": "S3", "status": fs.UNKNOWN}], final_url=None)
    assert "(S3)" in fs.accept_refusal(unknown) and "final video" in fs.accept_refusal(unknown)
    assert "(" not in fs.accept_refusal({"status": fs.UNKNOWN, "causes": []})
    text = fs.accept_refusal(fs.cut_item("c", {}, [{"shotId": "S2", "status": fs.STALE}], final_url=None))
    assert "(S2)" in text and "final video" in text
    assert "(" not in fs.accept_refusal({"status": fs.STALE, "causes": []})


def test_only_text_holds_refuse_the_05_update_and_each_once():
    result = {"findings": [{"level": "hold", "code": "FACT_OUTFIT_CONFLICT"},
                           {"level": "hold", "code": "FACT_OUTFIT_CONFLICT"},
                           {"level": "note", "code": "FACT_DOOR_CONFLICT"},
                           {"level": "hold", "code": "FACT_PLACE_NOT_APPROVED"},
                           {"level": "hold", "code": "FACT_FIRST_MOMENT"}]}
    assert fs.text_holds(result) == ["FACT_OUTFIT_CONFLICT", "FACT_FIRST_MOMENT"]
    assert fs.text_holds(None) == []


def test_the_05_update_writes_a_fresh_stamp_of_records_and_pictures_only():
    """Review R-9: nothing of the earlier entry is kept (no older hold, finding, base or fingerprint beside versions it
    does not describe)."""
    now = {"records": {"r": PIN2}, "pictures": {"a": "2"}, "base": "B2", "fingerprint": "F2", "direction": "D2",
           "places": {"room": "L2"}}
    stamped = fs.restamped(now)
    assert stamped == {"versions": {"records": {"r": PIN2}, "pictures": {"a": "2"}}, "by": "resync"}
    from app.core import rc4_fact_gate as gate

    assert gate.stale(stamped, now, "S1") == []  # the gate reads the fresh stamp as before
    stamped["versions"]["records"]["r"] = "changed"
    assert now["records"] == {"r": PIN2}  # copied, never shared
    assert fs.restamped({}) == {"versions": {"records": {}, "pictures": {}}, "by": "resync"}
    assert fs.restamped({"records": None, "pictures": None}) == {"versions": {"records": {}, "pictures": {}},
                                                                  "by": "resync"}
    assert fs.frame_item("S1", earlier=fs.restamped(now), now=now, direction_changed=False,
                         direction=None)["status"] == fs.CURRENT


@pytest.mark.parametrize("reason", [fs.READS, fs.HELD_DIRECTION, fs.HELD_SCENE, fs.HELD_RECORDS])
def test_a_shot_that_cannot_be_judged_names_why_on_every_layer(reason):
    """Re-review N-4: the reason a shot's facts cannot be judged now is named (a failed read, or a hold a retry cannot
    fix), on the 05 frame, the keyframe and the take; the item stays unknown."""
    earlier = {"versions": _versions(records={"rec-mina": PIN1})}
    frame = fs.frame_item("S1", earlier=earlier, now=None, direction_changed=False, direction=None, unread=reason)
    kf = fs.keyframe_item("S1", _keyframe(), now=None, gate_stale=False, contract_now=None, contract_on=False,
                          frame05=None, unread=reason)
    clip = fs.clip_item("S1", _clip(), **_take_args(now=None, unread=reason))
    for line in (frame, kf, clip):
        assert line["status"] == fs.UNKNOWN and (fs.UNCHECKED, reason) in _kinds(line["causes"])
    assert _kinds(frame["causes"]) == [(fs.UNCHECKED, reason)] and _kinds(kf["causes"]) == [(fs.UNCHECKED, reason)]


def test_the_report_counts_and_takes_the_worst_status():
    direction = fs.direction_item({"status": "current"})
    stale = fs.item("clip", "S1", [fs.cause(fs.VOICE, "m"), fs.cause(fs.VOICE, "n")], [fs.REVOICE_CLIP])
    unknown = fs.item("keyframe", "S2", [fs.cause(fs.UNCHECKED, "x")], [])
    report = fs.report(direction=direction, frames=[], keyframes=[unknown], clips=[stale], cuts=[], notes=["n"])
    assert report["schema"] == fs.SCHEMA and report["status"] == fs.STALE and report["notes"] == ["n"]
    assert report["summary"] == {"stale": 1, "unknown": 1, "byKind": {fs.VOICE: 1},
                                 "byLayer": {"direction": 0, "frame": 0, "keyframe": 0, "clip": 1, "cut": 0}}
    assert fs.report(direction=direction, frames=[], keyframes=[unknown], clips=[], cuts=[])["status"] == fs.UNKNOWN
    assert fs.report(direction=direction, frames=[], keyframes=[], clips=[], cuts=[])["status"] == fs.CURRENT


@pytest.mark.parametrize("field, before, after", [
    ("display", {"ko": "미나"}, {"ko": "민아"}),
    ("visibility", {"scar": {"shown": "hidden"}}, {"scar": {"shown": "shown"}}),
    ("kind", "person", "creature"),
    ("parts", ["base"], ["base", "face"]),
    ("omitted", [], ["visibility.scar"]),
    ("identities", ["unverified"], ["verified"]),
])
def test_a_redrawn_sheet_never_hides_another_change(field, before, after):
    """Spot-check S-1: with the sheet redrawn, a change in any other field of the entry is the record's own kind (never
    a picture alone, which the free update clears); the approval's own bookkeeping is no change."""
    a = {"recordKey": "rec-mina", "kind": "person", "version": 1, "digest": "a", "facts": {}, "states": {},
         "sheet": "s1", field: before}
    b = {**a, "version": 2, "digest": "b", "sheet": "s2", field: after}
    kinds = fs.fact_classes(a, b)
    assert fs.PICTURE in kinds and len(kinds) == 2
    assert fs.resync_blockers([fs.cause(k, "rec-mina") for k in kinds], contract_on=True)
    assert fs.fact_classes({**a, field: before}, {**a, "version": 2, "digest": "b", "sheet": "s2", field: before}) == [
        fs.PICTURE]
