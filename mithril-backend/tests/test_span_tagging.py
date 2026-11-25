"""Audit RC3-01: span tagging — the model points at references, the backend checks them and tags the original."""

import json

from app.core import rc3_script
from app.core import span_tagging as st
from app.core.rc3_state_v2 import _paragraphs_naming
from tests.rc3_tagging_fixtures import ALARM, DIALOGUE, FACELESS, GLOSSARY, MAY, NAMED, PURE_SWAP

NAMED_TAGGED = NAMED.replace("나린은", "C_NARIN_PRESENT은")


def ref(line, text, vid, kind="name", occurrence=1):
    return {"line": line, "text": text, "occurrence": occurrence, "id": vid, "kind": kind, "evidence": "test"}


def apply(chunk, *refs, unresolved=(), preceding=""):
    return st.apply_references(chunk, {"references": list(refs), "unresolved": list(unresolved)}, GLOSSARY, preceding)


def reasons(result):
    return [r["reason"] for r in result.rejected]


def assert_restores(result, chunk):
    assert st.restore(result.text, result.spans) == chunk


# --- names, aliases, titles ---------------------------------------------------------------------------------------


def test_an_explicit_name_becomes_its_id_and_nothing_else_changes():
    chunk = NAMED + PURE_SWAP[0]
    result = apply(chunk, ref(2, "나린은", "C_NARIN_PRESENT"))
    assert result.status == "tagged"
    assert result.text == NAMED + PURE_SWAP[1]
    assert_restores(result, chunk)


def test_a_given_name_counts_as_a_name_and_a_title_outside_the_name_does_not():
    chunk = "내 이름은 은호다, 백은호.\n은호가 웃었다. 미남이 웃었다."
    result = apply(chunk, ref(2, "은호가", "C_EUNHO_PRESENT", "alias"), ref(2, "미남이", "C_EUNHO_PRESENT", "title"))
    assert result.text == "내 이름은 은호다, 백은호.\nC_EUNHO_PRESENT가 웃었다. 미남이 웃었다."
    assert reasons(result) == ["not_a_name"]


def test_words_before_a_name_stay_as_written():
    chunk = "시녀장 마리를 불렀다."
    glossary = [{"name": "마리", "type": "CHARACTER", "variants": [{"id": "C_MARIE", "description": "시녀장"}]}]
    result = st.apply_references(chunk, {"references": [ref(1, "시녀장 마리를", "C_MARIE")]}, glossary)
    assert result.text == "시녀장 C_MARIE를 불렀다."


# --- the audit's examples ---------------------------------------------------------------------------------------


def test_the_alarm_survives_and_only_the_phone_becomes_an_id():
    chunk = NAMED + ALARM[0]
    whole = ref(2, "알람이 맹렬하게 울리고 있는 핸드폰뿐이었다.", "I_NARIN_CELLPHONE")
    result = apply(chunk, whole, ref(2, "그녀의", "C_NARIN_PRESENT", "pronoun"), ref(2, "자취방이었다.", "L_NARIN_STUDIO_APARTMENT"))
    assert "알람이 맹렬하게 울리고 있는 I_NARIN_CELLPHONE뿐이었다." in result.text
    assert "C_NARIN_PRESENT의 손에" in result.text
    assert "5평짜리 그녀의 L_NARIN_STUDIO_APARTMENT이었다." in result.text
    assert_restores(result, chunk)


def test_the_faceless_boy_is_never_replaced_and_his_identity_never_revealed():
    chunk = NAMED + FACELESS[0]
    result = apply(
        chunk,
        ref(2, "남자아이는", "C_EUNHO_CHILD", "alias"),
        ref(2, "얼굴이 보이지 않는 그 남자아이는", "C_EUNHO_CHILD", "name"),
        ref(2, "나린을", "C_NARIN_CHILD"),
    )
    assert result.text == NAMED + "얼굴이 보이지 않는 그 남자아이는 어린 C_NARIN_CHILD을 꼬옥 안고선 이렇게 말했다."
    assert reasons(result) == ["not_a_name", "not_a_name"]


def test_a_time_or_the_sky_never_becomes_a_place():
    result = apply(MAY[0], ref(1, "5월의", "L_DREAM_OUTDOORS"), ref(1, "하늘에서", "L_DREAM_OUTDOORS"))
    assert result.text == MAY[0]
    assert reasons(result) == ["not_a_name", "not_a_name"]


def test_a_common_noun_never_becomes_an_id():
    result = apply("웬 남자의 가슴팍이 보였다.", ref(1, "남자의", "C_EUNHO_PRESENT", "alias"))
    assert result.text == "웬 남자의 가슴팍이 보였다."


# --- pronouns ----------------------------------------------------------------------------------------------------


def test_a_pronoun_waits_until_the_story_names_the_character():
    line = "그의 보기 좋은 붉은 입술이 열렸다."
    before = apply(NAMED + line, ref(2, "그의", "C_EUNHO_PRESENT", "pronoun"))
    assert before.text == NAMED + line and reasons(before) == ["premature_identity"]
    after = apply(line, ref(1, "그의", "C_EUNHO_PRESENT", "pronoun"), preceding="내 이름은 은호다, 백은호.\n")
    assert after.text == "C_EUNHO_PRESENT의 보기 좋은 붉은 입술이 열렸다."


def test_the_name_may_come_from_an_earlier_chunk():
    result = apply("그녀는 웃었다.", ref(1, "그녀는", "C_NARIN_PRESENT", "pronoun"), preceding=NAMED)
    assert result.text == "C_NARIN_PRESENT는 웃었다."


def test_an_ambiguous_pronoun_stays_and_is_reported():
    chunk = NAMED + "그는 웃었다."
    result = apply(chunk, unresolved=[{"line": 2, "text": "그는", "occurrence": 1, "reason": "two men"}])
    assert result.text == chunk and result.unresolved[0]["reason"] == "two men"


def test_a_pronoun_against_the_glossary_gender_is_rejected():
    result = apply(NAMED + "그는 웃었다.", ref(2, "그는", "C_NARIN_PRESENT", "pronoun"))
    assert reasons(result) == ["gender_conflict"]


def test_a_word_that_merely_starts_like_a_pronoun_is_not_one():
    result = apply(NAMED + "그날 그녀석은 웃었다.", ref(2, "그날", "C_NARIN_PRESENT", "pronoun"),
                   ref(2, "그녀석은", "C_NARIN_PRESENT", "pronoun"))
    assert reasons(result) == ["not_a_pronoun", "not_a_pronoun"]


def test_a_bare_demonstrative_is_not_a_pronoun_but_a_bare_je_is():
    result = apply(NAMED + "그 순간, 나린은 웃었다.", ref(2, "그", "C_NARIN_PRESENT", "pronoun"))
    assert reasons(result) == ["not_a_pronoun"]
    result = apply(NAMED + "제 새끼손가락을 걸었다.", ref(2, "제", "C_NARIN_PRESENT", "pronoun"))
    assert result.text == NAMED + "C_NARIN_PRESENT 새끼손가락을 걸었다."


def test_a_place_or_item_cannot_be_a_pronoun():
    result = apply(NAMED + "그는 웃었다.", ref(2, "그는", "I_NARIN_CELLPHONE", "pronoun"))
    assert reasons(result) == ["type_mismatch"]


# --- dialogue, repeats, conflicts, bad references ---------------------------------------------------------------------


def test_dialogue_is_never_tagged():
    result = apply(DIALOGUE, ref(1, "백은호.”", "C_EUNHO_PRESENT"))
    assert result.text == DIALOGUE and reasons(result) == ["in_dialogue"]


def test_a_line_opening_with_a_dash_is_speech():
    result = apply(NAMED + "-나린, 넌 왜 전화를 안 받아?", ref(2, "나린,", "C_NARIN_PRESENT"))
    assert reasons(result) == ["in_dialogue"]


def test_occurrence_picks_the_repeated_word():
    chunk = "나린은 웃었다. 나린은 울었다."
    result = apply(chunk, ref(1, "나린은", "C_NARIN_PRESENT", occurrence=2))
    assert result.text == "나린은 웃었다. C_NARIN_PRESENT은 울었다."


def test_several_entities_in_one_line():
    chunk = "나린은 핸드폰을 들고 자취방에 들어갔다."
    result = apply(chunk, ref(1, "나린은", "C_NARIN_PRESENT"), ref(1, "핸드폰을", "I_NARIN_CELLPHONE"),
                   ref(1, "자취방에", "L_NARIN_STUDIO_APARTMENT"))
    assert result.text == "C_NARIN_PRESENT은 I_NARIN_CELLPHONE을 들고 L_NARIN_STUDIO_APARTMENT에 들어갔다."
    assert_restores(result, chunk)


def test_overlapping_references_with_different_ids_are_both_rejected():
    chunk = "나린은 웃었다."
    clash = apply(chunk, ref(1, "나린은", "C_NARIN_PRESENT"), ref(1, "나린은", "C_NARIN_CHILD"))
    assert clash.text == chunk and reasons(clash) == ["conflict", "conflict"]
    twice = apply(chunk, ref(1, "나린은", "C_NARIN_PRESENT"), ref(1, "나린은", "C_NARIN_PRESENT"))
    assert twice.text == "C_NARIN_PRESENT은 웃었다." and twice.rejected == []


def test_bad_references_are_rejected_one_by_one():
    chunk = "나린은 웃었다. 나린은 울었다."
    result = apply(
        chunk,
        ref(1, "나린은", "C_NOBODY"),
        ref(9, "나린은", "C_NARIN_PRESENT"),
        ref(1, "은호는", "C_EUNHO_PRESENT"),
        ref(1, "나린은", "C_NARIN_PRESENT", occurrence=3),
        {"line": "1", "text": "나린은"},
        ref(1, "나린은", "C_NARIN_PRESENT"),
    )
    assert reasons(result) == ["unknown_id", "line_missing", "text_not_found", "occurrence_missing", "malformed"]
    assert result.text == "C_NARIN_PRESENT은 웃었다. 나린은 울었다."


# --- what real model replies get wrong (the paid span check, 2026-11-20) -----------------------------------------------


def test_a_name_given_without_its_particle_is_found():
    result = apply("한 차례 받아 봤던 엘리사의 살기가 진짜였다.", ref(1, "엘리사", "C_ELISA"))
    assert reasons(result) == ["unknown_id"]  # not in this glossary; with it:
    glossary = [{"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "C_ELISA", "description": "황비"}]}]
    result = st.apply_references("한 차례 받아 봤던 엘리사의 살기가 진짜였다.",
                                 {"references": [ref(1, "엘리사", "C_ELISA")]}, glossary)
    assert result.text == "한 차례 받아 봤던 C_ELISA의 살기가 진짜였다."


def test_a_miscounted_occurrence_is_taken_only_when_nothing_else_could_be_meant():
    assert apply("나린은 웃었다.", ref(1, "나린은", "C_NARIN_PRESENT", occurrence=2)).text == "C_NARIN_PRESENT은 웃었다."


def test_a_name_one_or_two_lines_off_is_found_but_a_pronoun_is_not():
    chunk = "문이 열렸다.\n아무도 없었다.\n나린은 웃었다."
    assert apply(chunk, ref(1, "나린은", "C_NARIN_PRESENT")).text.endswith("C_NARIN_PRESENT은 웃었다.")
    moved = apply(NAMED + "문이 열렸다.\n그녀는 웃었다.", ref(2, "그녀는", "C_NARIN_PRESENT", "pronoun"))
    assert reasons(moved) == ["text_not_found"]
    twice = apply("나린은 왔다.\n문이 열렸다.\n나린은 웃었다.", ref(2, "나린은", "C_NARIN_PRESENT"))
    assert reasons(twice) == ["text_not_found"]  # two candidates nearby: not guessed


def test_a_name_inside_a_longer_text_is_tagged_alone():
    result = apply("“우리 어릴 때, 나린 언니가 웃었어.” 나린 언니가 말했다.", ref(1, "나린 언니가", "C_NARIN_PRESENT", occurrence=2))
    assert result.text == "“우리 어릴 때, 나린 언니가 웃었어.” C_NARIN_PRESENT 언니가 말했다."


def test_an_english_possessive_is_a_particle():
    glossary = [{"name": "Narin", "type": "CHARACTER", "variants": [{"id": "C_NARIN", "description": ""}]}]
    result = st.apply_references("Narin’s phone rang.", {"references": [ref(1, "Narin’s", "C_NARIN")]}, glossary)
    assert result.text == "C_NARIN’s phone rang."


# --- the reply, the invariant, the layout ---------------------------------------------------------------------------


def test_an_unreadable_reply_leaves_the_original_chunk():
    for reply in ("I cannot do that.", "", None, '{"references": "nope"}'):
        result = st.apply_references(NAMED, reply, GLOSSARY)
        assert result.status == "fallback_original" and result.text == NAMED


def test_a_fenced_json_reply_is_read():
    reply = "```json\n" + json.dumps({"references": [ref(1, "나린은", "C_NARIN_PRESENT")], "unresolved": []}) + "\n```"
    assert "C_NARIN_PRESENT은" in st.apply_references(NAMED, reply, GLOSSARY).text


def test_line_endings_blank_lines_and_invisible_characters_survive():
    chunk = "​나린은 웃었다.\r\n\r\n\r\n그녀는 울었다.\r\n"
    result = apply(chunk, ref(1, "​나린은", "C_NARIN_PRESENT"), ref(2, "그녀는", "C_NARIN_PRESENT", "pronoun"))
    assert result.text == "​C_NARIN_PRESENT은 웃었다.\r\n\r\n\r\nC_NARIN_PRESENT는 울었다.\r\n"
    assert_restores(result, chunk)


def test_numbered_lines_skip_blank_lines():
    lines = st.numbered_lines("가\n\n나\n")
    assert [(line.number, line.text) for line in lines] == [(1, "가"), (2, "나")]
    assert st.render_lines(lines) == "1| 가\n2| 나"


# --- repairing a legacy rewrite ------------------------------------------------------------------------------------


def test_repair_keeps_verifiable_tags_and_restores_everything_else():
    chunk = NAMED + ALARM[0] + "\n" + FACELESS[0] + "\n" + MAY[0]
    rewritten = NAMED_TAGGED + ALARM[1] + "\n" + FACELESS[1] + "\n" + MAY[1]
    result = st.repair(chunk, rewritten, GLOSSARY)
    assert_restores(result, chunk)
    assert "알람이 맹렬하게 울리고 있는 I_NARIN_CELLPHONE뿐이었다." in result.text
    assert "얼굴이 보이지 않는 그 남자아이는 어린 C_NARIN_CHILD을" in result.text
    assert "싱그러운 5월의 어느 날. 푸르른 하늘에서" in result.text
    assert "당연하게도 그를 잡을 순 없었다" in result.text  # the dream boy was never named: stays a pronoun
    assert "C_NARIN_PRESENT의 손에" in result.text


def test_repair_of_a_clean_rewrite_is_the_rewrite():
    chunk = NAMED + PURE_SWAP[0]
    assert st.repair(chunk, NAMED_TAGGED + PURE_SWAP[1], GLOSSARY).text == NAMED_TAGGED + PURE_SWAP[1]


# --- consumers: item references and the staging repair check ------------------------------------------------------------


def test_items_named_outside_dialogue_are_found():
    assert st.name_mentions("그녀는 핸드폰을 꺼냈다.", GLOSSARY) == ["I_NARIN_CELLPHONE"]
    assert st.name_mentions("“핸드폰 줘.”", GLOSSARY) == []
    assert st.name_mentions("핸드폰케이스를 샀다.", GLOSSARY) == []


def test_item_refs_count_names_only_when_asked():
    paragraphs = [{"id": "P0001", "text": "그녀는 핸드폰을 꺼냈다."}, {"id": "P0002", "text": "I_NARIN_CELLPHONE이 울렸다."}]
    assert rc3_script.item_refs_by_paragraph(paragraphs, GLOSSARY) == {"P0002": ["I_NARIN_CELLPHONE"]}
    assert rc3_script.item_refs_by_paragraph(paragraphs, GLOSSARY, include_names=True) == {
        "P0001": ["I_NARIN_CELLPHONE"], "P0002": ["I_NARIN_CELLPHONE"],
    }


def test_staging_accepts_a_paragraph_that_names_the_entity_when_given_names():
    paragraphs = [{"id": "P1", "text": "나린은 문을 열었다."}, {"id": "P2", "text": "C_NARIN_PRESENT은 웃었다."}]
    assert _paragraphs_naming("C_NARIN_PRESENT", paragraphs) == ["P2"]
    assert _paragraphs_naming("C_NARIN_PRESENT", paragraphs, {"C_NARIN_PRESENT": ("나린",)}) == ["P1", "P2"]
