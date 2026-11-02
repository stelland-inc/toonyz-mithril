"""#977: the pure matchers behind scripts/audit_common_rules.py."""

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "audit_common_rules", Path(__file__).parent.parent / "scripts" / "audit_common_rules.py"
)
audit = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(audit)


def test_bare_ids_skip_roster_placeholders():
    text = "C_SUWAN_PRESENT turns while {C_SUWAN_PAST} waits, then C_MINA walks"
    assert audit.bare_character_ids(text) == ["C_SUWAN_PRESENT", "C_MINA"]


def test_vague_terms_counts_each_occurrence():
    assert audit.vague_terms("Two people and a man; 그 남자") == ["two people", "a man", "그 남자"]
    assert audit.vague_terms("C_SUWAN_PRESENT stands left") == []


def test_dialogue_leaks_flag_ids_and_speaker_prefix_only():
    clip = {"dialogue": "수완: 안녕", "narration": "L_HOSPITAL에서", "dialogueEn": "hi"}
    assert audit.dialogue_leaks(clip) == ["dialogue", "narration"]
    assert audit.dialogue_leaks({"dialogue": "“안녕하세요”"}) == []


def test_verbatim_ignores_quotes_punctuation_and_spacing():
    original = audit.squash("“신경 쓰지 마. 집 근처에 다른 일당 없는지 확인 부탁했으니까.” 그가 말했다.")
    assert audit.is_verbatim("신경 쓰지 마, 집 근처에 다른 일당 없는지", original)
    assert not audit.is_verbatim("신경 쓰지 마세요", original)
    assert not audit.is_verbatim("", original)


def test_character_id_check():
    assert audit.is_character_id("C_SUWAN_PRESENT")
    assert not audit.is_character_id("수완")
    assert not audit.is_character_id("L_HOSPITAL")


def test_lint_terms_reuse_the_da_linter_lists():
    pairs = audit.lint_terms("a young girl in a beautiful room")
    assert ("age", "young") in pairs
