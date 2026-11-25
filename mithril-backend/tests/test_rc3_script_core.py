"""#980 step 2 — RC3 script core: paragraphs, contract, schema strip, checks, views."""

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_script as core
from app.prompts.rc3 import contracts

FIXTURE = (
    Path(__file__).resolve().parent.parent
    / "app" / "prompts" / "rc3" / "tests" / "script_fixture.json"
)

PARAGRAPHS = [{"id": "P0001", "text": "그녀는 소리쳤다."}]
STORY_PACK = {
    "entities": [
        {"entity_id": "P1", "source_refs": ["P0001"], "facts": "f", "display_name": "나린"}
    ],
    "locations": [{"location_id": "L1", "source_refs": ["P0001"], "facts": "f"}],
    "events": [
        {
            "event_id": e,
            "source_refs": ["P0001"],
            "cause": "c",
            "result": "r",
            "knowledge_state": "k",
        }
        for e in ("E1", "E2", "E3")
    ],
    "unknowns": [],
}


@pytest.fixture
def script():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for scene in data["scenes"]:
        for beat in scene["beats"]:
            beat["source_refs"] = ["P0001"]
    return data


def test_split_paragraphs_ids_and_blank_line_boundaries():
    text = "첫 문단\n두번째 줄\n\n\n둘째 문단\r\n \r\n셋째"
    assert core.split_paragraphs(text) == [
        {"id": "P0001", "text": "첫 문단\n두번째 줄"},
        {"id": "P0002", "text": "둘째 문단"},
        {"id": "P0003", "text": "셋째"},
    ]


def test_split_paragraphs_empty():
    assert core.split_paragraphs("  \n\n ") == []
    assert core.split_paragraphs("") == []


def test_line_mode_makes_every_line_a_paragraph():
    # Web-novel layout: one newline between paragraphs, blank lines only around a scene break.
    text = "첫 문단\n두번째 문단\n\n*\n\n셋째 문단\r\n  \r\n넷째"
    assert core.split_paragraphs(text, core.PARAGRAPH_SPLIT_LINE) == [
        {"id": "P0001", "text": "첫 문단"},
        {"id": "P0002", "text": "두번째 문단"},
        {"id": "P0003", "text": "*"},
        {"id": "P0004", "text": "셋째 문단"},
        {"id": "P0005", "text": "넷째"},
    ]
    assert core.split_paragraphs("  \n\n ", core.PARAGRAPH_SPLIT_LINE) == []


def test_paragraph_split_mode_defaults_older_runs_to_blank():
    assert core.paragraph_split_mode(None) == core.PARAGRAPH_SPLIT_BLANK
    assert core.paragraph_split_mode({"source": {"s3Key": "k"}}) == core.PARAGRAPH_SPLIT_BLANK
    assert core.paragraph_split_mode({"source": {"paragraphSplit": "line"}}) == core.PARAGRAPH_SPLIT_LINE
    assert core.paragraph_split_mode({"source": {"paragraphSplit": "odd"}}) == core.PARAGRAPH_SPLIT_BLANK


def test_glossary_flattened_per_variant():
    glossary = [
        {
            "name": "엘리사",
            "type": "CHARACTER",
            "variants": [
                {"id": "ELISA_BEFORE_30", "description": "젊은 시절"},
                {"id": "ELISA_AFTER_30"},
            ],
        },
        {"name": "성", "type": "LOCATION", "variants": [{"id": "CASTLE", "description": "d"}]},
        {"name": "빈", "type": "ITEM", "variants": []},
        "junk",
    ]
    bundle = core.build_source_bundle(PARAGRAPHS, glossary)
    assert bundle["paragraphs"] == PARAGRAPHS
    assert [g["id"] for g in bundle["glossary"]] == [
        "ELISA_BEFORE_30", "ELISA_AFTER_30", "CASTLE",
    ]
    assert bundle["glossary"][0] == {
        "id": "ELISA_BEFORE_30", "type": "CHARACTER", "name": "엘리사", "description": "젊은 시절",
    }
    assert bundle["glossary"][1]["description"] == ""


# --- Audit F6b (owner-approved Option A): R1's glossary rows carry a character's known gender ---------------------------

GENDER_GLOSSARY = [
    {
        "name": "나린",
        "type": "CHARACTER",
        "variants": [
            {"id": "C_NARIN_PRESENT", "description": "현재", "gender": "female", "genderEvidence": "그녀", "ageCategory": "adult"},
            {"id": "C_NARIN_PRETEEN", "description": "어린", "gender": "unknown"},
        ],
    },
    {"name": "은호", "type": "CHARACTER", "gender": "male", "variants": [{"id": "C_EUNHO", "description": "d"}]},
    {"name": "하나", "type": "character", "variants": [{"id": "C_HANA", "gender": "male"}]},
    {"name": "누구", "type": "CHARACTER", "variants": [{"id": "C_WHO", "gender": "nonbinary"}, {"id": "C_NONE"}]},
    {"name": "성", "type": "LOCATION", "variants": [{"id": "L_CASTLE", "description": "d", "gender": "female"}]},
]


def test_r1_rows_add_a_known_gender_to_character_rows_only():
    rows = core.build_source_bundle(PARAGRAPHS, GENDER_GLOSSARY)["glossary"]
    by_id = {r["id"]: r for r in rows}
    assert by_id["C_NARIN_PRESENT"] == {
        "id": "C_NARIN_PRESENT", "type": "CHARACTER", "name": "나린", "description": "현재", "gender": "female",
    }
    assert by_id["C_EUNHO"]["gender"] == "male"  # the variant has none: the entity's
    assert by_id["C_HANA"]["gender"] == "male"  # type matched case-insensitively, like the other readers
    for unknown in ("C_NARIN_PRETEEN", "C_WHO", "C_NONE", "L_CASTLE"):
        assert "gender" not in by_id[unknown], unknown
    # Nothing else from the glossary is added (evidence and age stay out).
    assert all(set(r) <= {"id", "type", "name", "description", "gender"} for r in rows)


def test_r1_rows_are_today_s_rows_when_no_gender_is_known():
    glossary = [{"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "E1", "description": "d"}]}]
    assert core.build_source_bundle(PARAGRAPHS, glossary)["glossary"] == core.glossary_entries(glossary)


def test_the_other_glossary_readers_never_see_gender():
    rows = core.glossary_entries(GENDER_GLOSSARY)
    assert [r["id"] for r in rows] == [r["id"] for r in core.build_source_bundle(PARAGRAPHS, GENDER_GLOSSARY)["glossary"]]
    assert all("gender" not in r for r in rows)


ITEM_GLOSSARY = [
    {"name": "수아", "type": "CHARACTER", "variants": [{"id": "C_SUA_PRESENT"}]},
    {"name": "검", "type": "ITEM", "variants": [{"id": "I_SWORD"}, {"id": "I_SWORD_BROKEN"}]},
    {"name": "보주", "type": "item", "variants": [{"id": "I_ORB"}]},
]


def test_glossary_item_ids_order_dedupe_and_types():
    glossary = ITEM_GLOSSARY + [
        {"name": "검2", "type": "ITEM", "variants": [{"id": "I_SWORD"}, {"id": "I_CAKE"}]},
    ]
    assert core.glossary_item_ids(glossary) == ["I_SWORD", "I_SWORD_BROKEN", "I_ORB", "I_CAKE"]
    assert core.glossary_item_ids(None) == []
    assert core.glossary_item_ids([g for g in ITEM_GLOSSARY if g["type"] == "CHARACTER"]) == []


def test_item_refs_match_tags_followed_by_particles():
    paragraphs = [
        {"id": "P0001", "text": "C_SUA_PRESENT는 I_ORB를 들고 I_SWORD로 베었다. I_ORB가 빛났다."},
        {"id": "P0002", "text": "C_SUA_PRESENT가 걸었다."},
        {"id": "P0003", "text": "I_SWORD_BROKEN이 바닥에 떨어졌다."},
    ]
    assert core.item_refs_by_paragraph(paragraphs, ITEM_GLOSSARY) == {
        "P0001": ["I_ORB", "I_SWORD"],
        "P0003": ["I_SWORD_BROKEN"],
    }


def test_item_refs_ignore_ids_inside_longer_tokens():
    paragraphs = [
        {"id": "P0001", "text": "XI_SWORD 와 I_SWORD_X 그리고 I_SWORD2 는 다른 토큰이다."},
        {"id": "P0002", "text": "(I_SWORD) I_SWORD."},
    ]
    assert core.item_refs_by_paragraph(paragraphs, ITEM_GLOSSARY) == {"P0002": ["I_SWORD"]}


def test_item_refs_empty_without_items():
    no_items = [g for g in ITEM_GLOSSARY if g["type"] == "CHARACTER"]
    paragraphs = [{"id": "P0001", "text": "C_SUA_PRESENT는 I_SWORD를 쥐었다."}]
    assert core.item_refs_by_paragraph(paragraphs, no_items) == {}
    assert core.item_refs_by_paragraph(paragraphs, None) == {}
    assert core.item_refs_by_paragraph([], ITEM_GLOSSARY) == {}


def test_editorial_contract_ids_and_empty_policies():
    contract = core.build_editorial_contract(PARAGRAPHS, STORY_PACK)
    assert contract["source_ids"] == ["P0001"]
    assert contract["entity_ids"] == ["P1"]
    assert contract["location_ids"] == ["L1"]
    assert contract["event_ids"] == ["E1", "E2", "E3"]
    for key in ("required_events", "locked_dialogue", "allowed_disclosures"):
        assert contract[key] == []
    assert contract["reorder_policy"] is None and contract["design_policy"] is None


def test_gemini_schema_strips_conditionals_without_touching_the_file():
    before = json.dumps(
        json.loads(
            (contracts.ROOT / "schemas" / "adaptation.schema.json").read_text(encoding="utf-8")
        ),
        sort_keys=True,
    )
    stripped = core.gemini_schema("adaptation")
    assert "allOf" not in stripped and "$schema" not in stripped
    assert "$defs" in stripped and "properties" in stripped
    again = json.dumps(
        json.loads(
            (contracts.ROOT / "schemas" / "adaptation.schema.json").read_text(encoding="utf-8")
        ),
        sort_keys=True,
    )
    assert before == again
    assert "allOf" not in core.gemini_schema("story")


def test_validate_accepts_ready_and_rejects_conditional_violations(script):
    ready = {"status": "ready", "payload": script, "issues": []}
    assert core.validate("adaptation", ready) == []
    # Rules that only the full schema's allOf enforces (the stripped copy cannot).
    blocked_with_payload = {"status": "blocked", "payload": script, "issues": []}
    assert core.validate("adaptation", blocked_with_payload)
    ready_with_issue = dict(
        ready,
        issues=[{"code": "c", "path": "p", "message": "m", "repair_owner": "o"}],
    )
    assert core.validate("adaptation", ready_with_issue)
    assert core.validate("adaptation", {"status": "ready", "payload": None, "issues": []})


def test_validate_story_stage():
    reply = {"status": "ready", "payload": STORY_PACK, "issues": []}
    assert core.validate("story", reply) == []
    bad = copy.deepcopy(reply)
    del bad["payload"]["unknowns"]
    assert core.validate("story", bad)


def test_check_script_clean(script):
    assert core.run_check_script(script, PARAGRAPHS, STORY_PACK) == []


def test_check_script_reports_unknown_actor_and_source(script):
    script["scenes"][0]["beats"][0]["actor_refs"] = ["GHOST"]
    script["scenes"][0]["beats"][1]["source_refs"] = ["P0099"]
    errors = core.run_check_script(script, PARAGRAPHS, STORY_PACK)
    assert "UNKNOWN_ACTOR" in errors
    assert "UNKNOWN_SOURCE" in errors


def test_check_script_reports_unknown_location_and_event(script):
    script["scenes"][0]["location_ref"] = "L9"
    script["scenes"][0]["beats"][2]["event_refs"] = ["E9"]
    errors = core.run_check_script(script, PARAGRAPHS, STORY_PACK)
    assert "UNKNOWN_LOCATION" in errors
    assert "UNKNOWN_EVENT" in errors


def test_voiceover_not_allowed(script):
    script["scenes"][0]["beats"][1]["delivery"] = "voiceover"
    assert "VOICEOVER_DISABLED" in core.run_check_script(script, PARAGRAPHS, STORY_PACK)


# --------------------------------------------------------------------------- unnamed speaker repair


@pytest.mark.parametrize("delivery", ["spoken", "voiceover"])
def test_repair_turns_empty_speaker_dialogue_into_quoted_action(script, delivery):
    original = _beat(script, "B2")["text"]
    _beat(script, "B2").update(actor_refs=[], delivery=delivery)
    fixed, repairs = core.repair_unnamed_speakers(script)
    beat = _beat(fixed, "B2")
    assert (beat["kind"], beat["delivery"], beat["actor_refs"]) == ("action", "visual", [])
    assert beat["text"] == f"“{original}”"
    assert repairs == [
        {"beatId": "B2", "kind": "dialogue", "delivery": delivery, "text": original}
    ]
    assert core.run_check_script(fixed, PARAGRAPHS, STORY_PACK) == []
    assert _beat(script, "B2")["kind"] == "dialogue"  # input untouched


def test_repair_covers_missing_and_blank_actor_refs(script):
    del _beat(script, "B2")["actor_refs"]
    _beat(script, "B3").update(kind="dialogue", actor_refs=[" "], delivery="spoken")
    _, repairs = core.repair_unnamed_speakers(script)
    assert [r["beatId"] for r in repairs] == ["B2", "B3"]


def test_repair_leaves_unknown_and_two_actor_dialogue_to_the_check(script):
    _beat(script, "B1").update(kind="dialogue", delivery="spoken", actor_refs=["GHOST"])
    _beat(script, "B2").update(actor_refs=["P1", "P1"])
    fixed, repairs = core.repair_unnamed_speakers(script)
    assert repairs == [] and fixed == script
    errors = core.run_check_script(fixed, PARAGRAPHS, STORY_PACK)
    assert "UNKNOWN_ACTOR" in errors and "DIALOGUE_SPEAKER_COUNT" in errors


def test_repair_changes_only_the_repaired_beat(script):
    _beat(script, "B2").update(actor_refs=[])
    fixed, _ = core.repair_unnamed_speakers(script)
    for sc, fsc in zip(script["scenes"], fixed["scenes"]):
        for b, fb in zip(sc["beats"], fsc["beats"]):
            if b["beat_id"] != "B2":
                assert b == fb


@pytest.mark.parametrize("opener", ["“", '"', "「"])
def test_repair_does_not_quote_twice(script, opener):
    _beat(script, "B2").update(actor_refs=[], text=f"{opener}부고입니다.")
    fixed, _ = core.repair_unnamed_speakers(script)
    assert _beat(fixed, "B2")["text"] == f"{opener}부고입니다."


def test_repair_of_a_clean_script_is_an_equal_copy(script):
    fixed, repairs = core.repair_unnamed_speakers(script)
    assert repairs == [] and fixed == script and fixed is not script


# --------------------------------------------------------------------------- error locations

# Codes the locator names a beat or scene for; the rest have no single location.
LOCATED_CODES = {
    "UNKNOWN_SOURCE", "UNKNOWN_ACTOR", "DUPLICATE_ACTOR", "UNKNOWN_EVENT", "UNKNOWN_LOCATION",
    "DIALOGUE_SPEAKER_COUNT", "DIALOGUE_DELIVERY", "VOICEOVER_DISABLED", "VISUAL_DELIVERY",
}


def _beat(script, beat_id):
    return next(b for sc in script["scenes"] for b in sc["beats"] if b["beat_id"] == beat_id)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: _beat(s, "B2").update(actor_refs=[], delivery="voiceover"),  # the S04_B06 case
        lambda s: _beat(s, "B2").update(actor_refs=[]),
        lambda s: _beat(s, "B2").update(delivery="visual"),
        lambda s: _beat(s, "B1").update(delivery="spoken"),
        lambda s: _beat(s, "B1").update(actor_refs=["GHOST"], source_refs=["P9999"]),
        lambda s: _beat(s, "B3").update(actor_refs=["P1", "P1"], event_refs=["E404"]),
        lambda s: s["scenes"][0].update(location_ref="L404"),
        lambda s: None,
    ],
)
def test_located_codes_match_the_package_check(script, mutate):
    # Parity with contracts.check_script: the locator finds exactly the scene/beat-level codes
    # the package reports, never more, never fewer.
    mutate(script)
    package = set(core.run_check_script(script, PARAGRAPHS, STORY_PACK))
    located = core.run_check_error_refs(script, STORY_PACK, PARAGRAPHS)
    assert set(located) == package & LOCATED_CODES


def test_locator_names_the_empty_speaker_beat(script):
    _beat(script, "B2").update(actor_refs=[], delivery="voiceover")
    refs = core.run_check_error_refs(script, STORY_PACK, PARAGRAPHS)
    assert refs == {"DIALOGUE_SPEAKER_COUNT": ["B2"], "VOICEOVER_DISABLED": ["B2"]}


def test_locator_lists_each_beat_once_and_names_scene_for_location(script):
    for beat in script["scenes"][0]["beats"]:
        beat["actor_refs"] = ["GHOST"]
    script["scenes"][0]["location_ref"] = "L404"
    refs = core.run_check_error_refs(script, STORY_PACK, PARAGRAPHS)
    assert refs["UNKNOWN_ACTOR"] == ["B1", "B2", "B3"]
    assert refs["UNKNOWN_LOCATION"] == ["SC1"]


def test_locator_without_paragraphs_skips_the_source_rule(script):
    _beat(script, "B1")["source_refs"] = ["P9999"]
    assert "UNKNOWN_SOURCE" not in core.run_check_error_refs(script, STORY_PACK)
    assert core.run_check_error_refs(script, STORY_PACK, PARAGRAPHS) == {"UNKNOWN_SOURCE": ["B1"]}


@pytest.mark.parametrize("bad", [None, {}, {"scenes": None}, {"scenes": ["x", {"beats": [1]}]}])
def test_locator_tolerates_a_malformed_script(bad):
    assert core.locate_check_errors(bad, entity_ids=["P1"]) == {}


def test_describe_check_errors_names_beats_where_known():
    refs = {"DIALOGUE_SPEAKER_COUNT": ["S04_B06"], "UNKNOWN_ACTOR": ["B1", "B2"]}
    assert core.describe_check_errors(
        ["DIALOGUE_SPEAKER_COUNT", "SCHEMA:x", "UNKNOWN_ACTOR"], refs
    ) == "DIALOGUE_SPEAKER_COUNT (S04_B06), SCHEMA:x, UNKNOWN_ACTOR (B1, B2)"
    assert core.describe_check_errors(["X"], None) == "X"


def test_check_error_message_uses_stored_refs(script):
    run = {"checkErrors": ["DIALOGUE_SPEAKER_COUNT"], "checkErrorRefs": {"DIALOGUE_SPEAKER_COUNT": ["S9"]}}
    assert core.check_error_message(run) == "DIALOGUE_SPEAKER_COUNT (S9)"


def test_check_error_message_works_out_refs_for_an_old_run(script):
    # A run saved before checkErrorRefs existed still gets its beat named.
    _beat(script, "B2").update(actor_refs=[], delivery="voiceover")
    run = {
        "checkErrors": ["DIALOGUE_SPEAKER_COUNT", "VOICEOVER_DISABLED"],
        "script": script,
        "storyPack": STORY_PACK,
    }
    assert core.check_error_message(run) == "DIALOGUE_SPEAKER_COUNT (B2), VOICEOVER_DISABLED (B2)"
    assert core.check_error_message({"checkErrors": ["DIALOGUE_SPEAKER_COUNT"]}) == "DIALOGUE_SPEAKER_COUNT"


def test_render_views_use_display_names_and_digest(script):
    views = core.render_views(script, STORY_PACK)
    assert set(views) == {"story", "screenplay", "scriptDigest"}
    assert "나린: “도와줘!”" in views["story"]
    assert "나린" in views["screenplay"]
    assert views["scriptDigest"] == contracts.digest(script)


def test_render_views_survive_dialogue_without_speaker(script):
    # A model reply with an empty dialogue speaker crashed render_story (IndexError) and
    # failed the whole run; the check reports it, the views render it with a placeholder.
    script["scenes"][0]["beats"][1]["actor_refs"] = []
    assert "DIALOGUE_SPEAKER_COUNT" in core.run_check_script(script, PARAGRAPHS, STORY_PACK)
    views = core.render_views(script, STORY_PACK)
    assert f"{core.UNKNOWN_SPEAKER}: “도와줘!”" in views["story"]
    assert script["scenes"][0]["beats"][1]["actor_refs"] == []
    assert views["scriptDigest"] == contracts.digest(script)


def test_dialogue_edit_changes_both_views_and_digest(script):
    before = core.render_views(script, STORY_PACK)
    edited = copy.deepcopy(script)
    edited["scenes"][0]["beats"][1]["text"] = "살려줘!"
    after = core.render_views(edited, STORY_PACK)
    assert "살려줘!" in after["story"] and "살려줘!" in after["screenplay"]
    assert "도와줘!" not in after["story"] and "도와줘!" not in after["screenplay"]
    assert after["scriptDigest"] != before["scriptDigest"]


# --------------------------------------------------------------------------- #995 PD edits

ENTITY_IDS = ["P1", "P2"]


def _beat(script, beat_id):
    return next(b for s in script["scenes"] for b in s["beats"] if b["beat_id"] == beat_id)


def test_text_edit_changes_only_that_beat(script):
    original = copy.deepcopy(script)
    new, records = core.apply_beat_edit(script, "B2", "살려줘!", None, ENTITY_IDS)
    assert script == original  # input untouched
    assert _beat(new, "B2")["text"] == "살려줘!"
    for other in ("B1", "B3"):
        assert _beat(new, other) == _beat(original, other)
    assert records == [
        {"kind": "edit", "beatId": "B2", "field": "text", "before": "도와줘!", "after": "살려줘!"}
    ]


def test_dialogue_speaker_sets_exactly_one_actor(script):
    new, records = core.apply_beat_edit(script, "B2", None, "P2", ENTITY_IDS)
    assert _beat(new, "B2")["actor_refs"] == ["P2"]
    assert _beat(new, "B2")["delivery"] == "spoken"
    assert [r["field"] for r in records] == ["speaker"]
    assert records[0]["before"] == "P1" and records[0]["after"] == "P2"


def test_text_and_speaker_give_two_records(script):
    _, records = core.apply_beat_edit(script, "B2", "살려줘!", "P2", ENTITY_IDS)
    assert [r["field"] for r in records] == ["text", "speaker"]


def test_speaker_on_action_or_reaction_refused(script):
    for beat_id in ("B1", "B3"):
        with pytest.raises(core.Rc3ScriptEditError) as err:
            core.apply_beat_edit(script, beat_id, None, "P2", ENTITY_IDS)
        assert err.value.code == "speaker_not_editable"


def test_unknown_speaker_refused(script):
    with pytest.raises(core.Rc3ScriptEditError) as err:
        core.apply_beat_edit(script, "B2", None, "GHOST", ENTITY_IDS)
    assert err.value.code == "speaker_unknown"


@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_blank_text_refused(script, text):
    with pytest.raises(core.Rc3ScriptEditError) as err:
        core.apply_beat_edit(script, "B2", text, None, ENTITY_IDS)
    assert err.value.code == "empty_text"


def test_no_change_refused(script):
    for text, speaker in (("도와줘!", None), (None, "P1"), ("도와줘!", "P1")):
        with pytest.raises(core.Rc3ScriptEditError) as err:
            core.apply_beat_edit(script, "B2", text, speaker, ENTITY_IDS)
        assert err.value.code == "nothing_to_change"


def test_unknown_beat_refused(script):
    with pytest.raises(core.Rc3ScriptEditError) as err:
        core.apply_beat_edit(script, "B99", "x", None, ENTITY_IDS)
    assert err.value.code == "beat_not_found"


def test_reset_beat_restores_model_values(script):
    edited, _ = core.apply_beat_edit(script, "B2", "살려줘!", "P2", ENTITY_IDS)
    edited, _ = core.apply_beat_edit(edited, "B1", "다른 문장.", None, ENTITY_IDS)
    restored, records = core.reset_beat(edited, script, "B2")
    assert _beat(restored, "B2") == _beat(script, "B2")
    assert _beat(restored, "B1")["text"] == "다른 문장."  # other beat keeps its edit
    assert records[0]["kind"] == "reset_beat" and records[0]["beatId"] == "B2"


def test_reset_all_restores_model_script(script):
    edited, _ = core.apply_beat_edit(script, "B2", "살려줘!", None, ENTITY_IDS)
    restored, records = core.reset_all(edited, script)
    assert restored == script and restored is not script
    assert records[0]["kind"] == "reset_all" and records[0]["beatId"] is None


def test_reset_needs_model_script_and_a_difference(script):
    for call in (
        lambda: core.reset_beat(script, None, "B2"),
        lambda: core.reset_all(script, None),
    ):
        with pytest.raises(core.Rc3ScriptEditError) as err:
            call()
        assert err.value.code == "no_model_script"
    for call in (
        lambda: core.reset_beat(script, copy.deepcopy(script), "B2"),
        lambda: core.reset_all(script, copy.deepcopy(script)),
    ):
        with pytest.raises(core.Rc3ScriptEditError) as err:
            call()
        assert err.value.code == "nothing_to_change"


def test_edited_script_passes_checks_and_moves_digest(script):
    new, _ = core.apply_beat_edit(script, "B2", "살려줘!", None, ENTITY_IDS)
    assert core.validate("adaptation", {"status": "ready", "payload": new, "issues": []}) == []
    assert (
        core.render_views(new, STORY_PACK)["scriptDigest"]
        != core.render_views(script, STORY_PACK)["scriptDigest"]
    )


def test_direction_is_current_match_mismatch_missing():
    run = {"views": {"scriptDigest": "d1"}}
    assert core.direction_is_current(run, {"scriptDigest": "d1"}) is True
    assert core.direction_is_current(run, {"scriptDigest": "d0"}) is False
    assert core.direction_is_current(run, {}) is True  # legacy direction, no pin
    assert core.direction_is_current({}, {"scriptDigest": "d1"}) is True  # no views yet


@pytest.mark.parametrize(
    "case",
    [
        c
        for c in json.loads(
            (Path(__file__).parent / "fixtures" / "rc3_shot_currency_cases.json").read_text(
                encoding="utf-8"
            )
        )["currency"]
        if c["kind"] == "direction"
    ],
    ids=lambda c: c["name"],
)
def test_direction_is_current_follows_shared_fixture(case):
    assert core.direction_is_current(case["run"], case["doc"]) is case["expect"]
