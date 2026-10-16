"""#940 — runaway free-text detection and trimming for structured LLM output."""

import copy
import random

import pytest

from app.core.output_degeneration import (
    MAX_ARRAY_ITEMS,
    MAX_STRING_CHARS,
    REASON_META_LEAK,
    REASON_REPEATED,
    REASON_TOO_LONG,
    REASON_TOO_MANY_ITEMS,
    find_degeneration,
    sanitize,
)

GOOD_NOTE = (
    "Her father's pocket watch, cracked at 3:15, hangs on a chain from her belt; "
    "keep the crack facing the camera in every close-up."
)
# Shape of the real prop_notes sample: a sound note, then a self-congratulating loop.
DONE_LOOP = " Okay. The prop note is complete. I'm satisfied. Done. Final. Yes." * 2500


def _varied(n_words: int, seed: int) -> str:
    """Text with no recurring 32-char span: pseudo-random tokens, nothing templated."""
    rng = random.Random(seed)
    alphabet = "abcdefghijklmnopqrstuvwxyz(){};=.'"
    return " ".join("".join(rng.choice(alphabet) for _ in range(rng.randint(2, 9))) for _ in range(n_words))


# Shape of the real emotion sample: a clean start, then made-up code-like junk with no
# long exact repeats, so only the length ceiling catches it.
JS_DUMP = '냉정함 → "' + _varied(4000, seed=1)

KOREAN_NORMAL = (
    "그는 오래된 회중시계를 손에 쥐고 창밖을 바라본다. 비가 그치지 않는다. "
    "시계 바늘이 3시 15분에서 멈춰 있다. 그녀는 아무 말도 하지 못한다."
)
KOREAN_STUTTER = "안돼! 안돼! 안돼! 제발 안돼! 안돼! 안돼! 아니야, 안돼! 안돼! 안돼!"


def test_flags_done_loop_and_names_the_field():
    data = {"scenes": [{"clips": [{"prop_notes": GOOD_NOTE + DONE_LOOP}]}]}
    findings = find_degeneration(data)
    assert [f.path for f in findings] == ["scenes[0].clips[0].prop_notes"]
    assert findings[0].reason == REASON_TOO_LONG  # over the ceiling is reported first
    assert findings[0].length > 100_000


def test_flags_loop_under_the_ceiling_as_repeated():
    looped = GOOD_NOTE + " Okay. Done. Final. Yes. I am satisfied with this note." * 12
    assert len(looped) < MAX_STRING_CHARS
    findings = find_degeneration({"note": looped})
    assert [(f.path, f.reason) for f in findings] == [("note", REASON_REPEATED)]


def test_flags_js_dump_by_length():
    findings = find_degeneration({"scenes": [{"emotion": JS_DUMP}]})
    assert [(f.path, f.reason) for f in findings] == [("scenes[0].emotion", REASON_TOO_LONG)]


def test_does_not_flag_normal_text():
    data = {
        "scenes": [{
            "scene_title": "Rooftop",
            "emotion": "냉정함 → 불안",
            "clips": [
                {"prop_notes": GOOD_NOTE, "dialogue": KOREAN_NORMAL},
                {"prop_notes": "", "dialogue": KOREAN_STUTTER, "speaker": None, "n": 3, "ok": True},
            ],
            "characters_featured": ["A", "B"],
        }],
        "genre": "romance",
    }
    assert find_degeneration(data) == []


@pytest.mark.parametrize(
    "dialogue",
    [
        "ㅋ" * 40,
        "아" * 39,
        "으" + "아" * 300 + "악!",
        "두근 " * 20,
        "안돼! " * 15,
        "그는 말없이 서 있었다" + "." * 45,
        "그는 말없이 서 있었다" + "…" * 120,
        "하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하하! 정말 웃기네.",
    ],
)
def test_does_not_flag_short_cycle_verbatim_dialogue(dialogue):
    # #937/#938 keep dialogue to the original spoken text, so these come straight from
    # the source; flagging them would regenerate a whole call and then trim real dialogue.
    assert find_degeneration({"clips": [{"dialogue": dialogue}]}) == []


def test_source_excerpt_gets_a_higher_ceiling():
    long_but_real = " ".join(f"문장 {i}번은 서로 다른 내용을 담고 있다." for i in range(150))
    assert MAX_STRING_CHARS < len(long_but_real) < 6000
    assert find_degeneration({"scenes": [{"source_excerpt": long_but_real}]}) == []
    assert [f.path for f in find_degeneration({"scenes": [{"note": long_but_real}]})] == ["scenes[0].note"]


def test_flags_oversized_array():
    findings = find_degeneration({"actionScript": ["beat"] * (MAX_ARRAY_ITEMS + 1)})
    assert [(f.path, f.reason, f.length) for f in findings] == [
        ("actionScript", REASON_TOO_MANY_ITEMS, MAX_ARRAY_ITEMS + 1)
    ]


def test_sanitize_cuts_loop_back_to_clean_prefix():
    data = {"scenes": [{"clips": [{"prop_notes": GOOD_NOTE + DONE_LOOP, "action": "She turns."}]}]}
    cleaned, findings = sanitize(data)
    clip = cleaned["scenes"][0]["clips"][0]
    assert len(findings) == 1
    assert clip["action"] == "She turns."
    assert clip["prop_notes"].startswith(GOOD_NOTE[:-1])
    assert len(clip["prop_notes"]) <= len(GOOD_NOTE)
    assert find_degeneration(cleaned) == []


def test_sanitize_clears_unrepeated_junk_over_the_ceiling():
    # No loop to cut back to, so no prefix is trustworthy: keeping the first
    # MAX_STRING_CHARS would still pass invented JavaScript downstream.
    cleaned, findings = sanitize({"emotion": JS_DUMP, "action": "She turns."})
    assert cleaned == {"emotion": "", "action": "She turns."}
    assert [(f.path, f.reason) for f in findings] == [("emotion", REASON_TOO_LONG)]


def test_sanitize_clears_when_the_loop_starts_past_the_ceiling():
    # Shape of both real samples: thousands of chars of drift before the loop begins.
    rambling = _varied(600, seed=2)
    assert len(rambling) > MAX_STRING_CHARS
    cleaned, _ = sanitize({"prop_notes": rambling + DONE_LOOP})
    assert cleaned["prop_notes"] == ""


def test_sanitize_cuts_arrays_and_does_not_mutate_input():
    data = {"items": ["x"] * (MAX_ARRAY_ITEMS + 50), "note": GOOD_NOTE + DONE_LOOP}
    before = copy.deepcopy(data)
    cleaned, findings = sanitize(data)
    assert data == before
    assert len(cleaned["items"]) == MAX_ARRAY_ITEMS
    assert {f.reason for f in findings} == {REASON_TOO_MANY_ITEMS, REASON_TOO_LONG}


def test_handles_top_level_list_and_scalars():
    assert find_degeneration([{"a": 1}, "short", None, 2.5]) == []
    cleaned, findings = sanitize([GOOD_NOTE + DONE_LOOP])
    assert [f.path for f in findings] == ["[0]"]
    assert cleaned[0].startswith(GOOD_NOTE[:-1])


# Verbatim from a real part doc (story_adaptation_part2): short, unrepeated, so neither the
# length ceiling nor the loop check sees it — only the instruction-echo check does.
LEAKED_EMOTION = 'resolve → " and → is the only thing outputted. No further text or explanation. ```'


def test_flags_leaked_instruction_text_as_meta_leak():
    findings = find_degeneration({"scenes": [{"emotion": LEAKED_EMOTION, "action": "She turns."}]})
    assert [(f.path, f.reason) for f in findings] == [("scenes[0].emotion", REASON_META_LEAK)]


@pytest.mark.parametrize(
    "text",
    [
        "Here is the JSON: ```json {} ```",
        "Output the scene list. No further commentary.",
        "That is the only thing returned by the call.",
    ],
)
def test_flags_other_instruction_echo_shapes(text):
    assert [f.reason for f in find_degeneration({"note": text})] == [REASON_META_LEAK]


@pytest.mark.parametrize(
    "text",
    [
        "그녀는 더 이상 설명하지 않았다. 그게 전부였다.",
        "He had no further questions for her.",
        "The letter was the only thing she kept from him.",
        "Foreboding → Gravity → Calm Acceptance",
    ],
)
def test_meta_leak_does_not_flag_story_text(text):
    assert find_degeneration({"note": text}) == []


def test_sanitize_clears_leaked_instruction_text():
    cleaned, findings = sanitize({"emotion": LEAKED_EMOTION, "action": "She turns."})
    assert cleaned == {"emotion": "", "action": "She turns."}
    assert [f.reason for f in findings] == [REASON_META_LEAK]
