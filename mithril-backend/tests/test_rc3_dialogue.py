"""#1009 step 6: RC3 dialogue line for a plan job (R16, R17)."""

import pytest

from app.core.rc3_dialogue import (
    LINE_TOO_LONG,
    MODE_LIPSYNC,
    MODE_MUX,
    MULTI_SPEAKER,
    NO_LINE,
    UNKNOWN_SPEAKER_REASON,
    calm_pauses,
    fits_duration,
    job_line,
    max_line_sec,
    shot_lines,
    spoken_line,
)
from app.core.rc3_script import UNKNOWN_SPEAKER


def _beat(beat_id, kind="dialogue", refs=("C_A",), text="안녕"):
    return {"beat_id": beat_id, "kind": kind, "actor_refs": list(refs), "text": text}


def _script(*beats):
    return {"scenes": [{"scene_id": "S1", "beats": list(beats)}]}


def _direction(**shots):
    return {"shots": [{"shot_id": k, "primary_beat_ids": v} for k, v in shots.items()]}


def _job(*shot_ids):
    return {"job_id": "VJ", "shot_ids": list(shot_ids)}


def test_single_shot_single_speaker():
    script = _script(_beat("B1", "action", (), "문이 열린다"), _beat("B2", text="도와줘!"))
    out = job_line(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out == {
        "text": "도와줘!",
        "speaker": "C_A",
        "beats": [{"id": "B2", "text": "도와줘!"}],
    }


def test_multi_shot_job_collects_beats_in_order():
    script = _script(_beat("B1", text="하나"), _beat("B2", text="둘"), _beat("B3", text="셋"))
    direction = _direction(SH1=["B1"], SH2=["B2", "B3"])
    out = job_line(_job("SH1", "SH2"), direction, script)
    assert out["text"] == "하나 둘 셋"
    assert [b["id"] for b in out["beats"]] == ["B1", "B2", "B3"]


def test_only_the_jobs_own_shots_count():
    script = _script(_beat("B1", text="하나"), _beat("B2", text="둘"))
    out = job_line(_job("SH2"), _direction(SH1=["B1"], SH2=["B2"]), script)
    assert out["beats"] == [{"id": "B2", "text": "둘"}]


def test_two_speakers_skip():
    script = _script(_beat("B1", refs=("C_A",)), _beat("B2", refs=("C_B",)))
    out = job_line(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out == {"skip": MULTI_SPEAKER}


def test_unknown_speaker_skip():
    script = _script(_beat("B1", refs=(UNKNOWN_SPEAKER,)))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": UNKNOWN_SPEAKER_REASON}


def test_empty_actor_refs_is_unknown():
    script = _script(_beat("B1", refs=()))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": UNKNOWN_SPEAKER_REASON}


def test_known_plus_unknown_speaker_skips():
    script = _script(_beat("B1", refs=("C_A",)), _beat("B2", refs=(UNKNOWN_SPEAKER,)))
    out = job_line(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out == {"skip": UNKNOWN_SPEAKER_REASON}


def test_beat_with_two_actor_refs_is_unknown():
    script = _script(_beat("B1", refs=("C_A", "C_B")))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": UNKNOWN_SPEAKER_REASON}


def test_no_dialogue_skip():
    script = _script(_beat("B1", "action", (), "달린다"))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": NO_LINE}


def test_blank_dialogue_text_is_no_line():
    script = _script(_beat("B1", text="   "))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": NO_LINE}


def test_missing_shot_or_beat_is_no_line():
    script = _script(_beat("B1"))
    assert job_line(_job("SH9"), _direction(SH1=["B1"]), script) == {"skip": NO_LINE}
    assert job_line(_job("SH1"), _direction(SH1=["B404"]), script) == {"skip": NO_LINE}


def test_fits_duration_boundaries():
    # 4.0s * 1.35 + 0.5 = 5.9
    assert fits_duration(4.0, 6, 1.35)
    assert fits_duration(4.0, 5.9, 1.35)
    assert not fits_duration(4.0, 5.8, 1.35)
    assert not fits_duration(10.0, 5, 1.35)


def test_five_second_clip_carries_four_seconds():
    # Measured: 2.6s, 3.7s and 4.04s lines were said in full (6 of 6 renders, 2026-11-09).
    assert max_line_sec(5) == 4.0
    assert fits_duration(3.4, 5) and fits_duration(4.0, 5)
    assert not fits_duration(4.05, 5)
    assert not fits_duration(5.5, 5)


def test_other_lengths_keep_the_stretch_bound():
    # No data off 5s: (duration - 0.5) / 1.35 stays.
    assert round(max_line_sec(8), 2) == round(7.5 / 1.35, 2)
    assert fits_duration(5.5, 8) and not fits_duration(5.7, 8)
    assert max_line_sec(10) == 9.5 / 1.35


def test_reason_constant():
    assert LINE_TOO_LONG == "line_too_long"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("죄송해요... 어마마마를 부끄럽게 만들어서요.", "죄송해요. 어마마마를 부끄럽게 만들어서요."),
        ("죄송해요…어마마마", "죄송해요.어마마마"),
        ("그래서......  심장을", "그래서. 심장을"),
        ("싫어...!", "싫어!"),
        ("정말...?", "정말?"),
        ("...아니야", "아니야"),
        ("가지 마...", "가지 마."),
        ("당장 나가라! 내 아이 앞에서 사라져!", "당장 나가라! 내 아이 앞에서 사라져!"),
        ("3.5 점", "3.5 점"),
        ("...", ""),
    ],
)
def test_calm_pauses(raw, expected):
    assert calm_pauses(raw) == expected


def test_job_line_uses_calmed_text_in_line_and_beats():
    script = _script(_beat("B1", text="죄송해요... 어마마마"))
    out = job_line(_job("SH1"), _direction(SH1=["B1"]), script)
    assert out["text"] == "죄송해요. 어마마마"
    assert out["beats"] == [{"id": "B1", "text": "죄송해요. 어마마마"}]


def test_ellipsis_only_dialogue_is_no_line():
    script = _script(_beat("B1", text="..."))
    assert job_line(_job("SH1"), _direction(SH1=["B1"]), script) == {"skip": NO_LINE}


# ---------------------------------------------------------------------------
# #1030 D1: shot_lines
# ---------------------------------------------------------------------------


def test_shot_lines_no_dialogue():
    script = _script(_beat("B1", "action", (), "달린다"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1"]), script)
    assert out == {"mode": None, "reason": None, "speaker": None, "lines": []}


def test_shot_lines_one_speaker_is_lipsync():
    script = _script(_beat("B1", text="하나"), _beat("B2", text="둘"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out["mode"] == MODE_LIPSYNC
    assert out["speaker"] == "C_A"
    assert out["reason"] is None
    assert out["lines"] == [
        {"beat_id": "B1", "text": "하나", "speaker": "C_A"},
        {"beat_id": "B2", "text": "둘", "speaker": "C_A"},
    ]


def test_shot_lines_two_speakers_is_mux_in_script_order():
    script = _script(_beat("B1", refs=("C_B",), text="누구야"), _beat("B2", refs=("C_A",), text="나야"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out["mode"] == MODE_MUX
    assert out["reason"] == MULTI_SPEAKER
    assert out["speaker"] is None
    assert [(ln["beat_id"], ln["speaker"]) for ln in out["lines"]] == [("B1", "C_B"), ("B2", "C_A")]


def test_shot_lines_unknown_alone_is_mux_with_no_speaker():
    script = _script(_beat("B1", refs=(UNKNOWN_SPEAKER,), text="거기 누구"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1"]), script)
    assert out["mode"] == MODE_MUX
    assert out["reason"] == UNKNOWN_SPEAKER_REASON
    assert out["lines"] == [{"beat_id": "B1", "text": "거기 누구", "speaker": None}]


def test_shot_lines_known_plus_unknown_keeps_both_lines():
    script = _script(_beat("B1", refs=("C_A",), text="하나"), _beat("B2", refs=(), text="둘"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out["mode"] == MODE_MUX
    assert out["reason"] == UNKNOWN_SPEAKER_REASON
    assert [ln["speaker"] for ln in out["lines"]] == ["C_A", None]


def test_shot_lines_two_known_and_unknown_is_multi_speaker():
    script = _script(
        _beat("B1", refs=("C_A",)), _beat("B2", refs=("C_B",)), _beat("B3", refs=(UNKNOWN_SPEAKER,))
    )
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2", "B3"]), script)
    assert out["mode"] == MODE_MUX
    assert out["reason"] == MULTI_SPEAKER
    assert len(out["lines"]) == 3


def test_shot_lines_calms_ellipsis_and_drops_empty():
    script = _script(_beat("B1", text="가지 마..."), _beat("B2", text="..."))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out["lines"] == [{"beat_id": "B1", "text": "가지 마.", "speaker": "C_A"}]


_PARITY_CASES = [
    (_script(_beat("B1", "action", (), "문이 열린다"), _beat("B2", text="도와줘!")), ["SH1"], {"SH1": ["B1", "B2"]}),
    (_script(_beat("B1", text="하나"), _beat("B2", text="둘"), _beat("B3", text="셋")), ["SH1", "SH2"], {"SH1": ["B1"], "SH2": ["B2", "B3"]}),
    (_script(_beat("B1", text="하나"), _beat("B2", text="둘")), ["SH2"], {"SH1": ["B1"], "SH2": ["B2"]}),
    (_script(_beat("B1", refs=("C_A",)), _beat("B2", refs=("C_B",))), ["SH1"], {"SH1": ["B1", "B2"]}),
    (_script(_beat("B1", refs=(UNKNOWN_SPEAKER,))), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1", refs=())), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1", refs=("C_A",)), _beat("B2", refs=(UNKNOWN_SPEAKER,))), ["SH1"], {"SH1": ["B1", "B2"]}),
    (_script(_beat("B1", refs=("C_A", "C_B"))), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1", "action", (), "달린다")), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1", text="   ")), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1")), ["SH9"], {"SH1": ["B1"]}),
    (_script(_beat("B1", text="죄송해요... 어마마마")), ["SH1"], {"SH1": ["B1"]}),
    (_script(_beat("B1", text="...")), ["SH1"], {"SH1": ["B1"]}),
]


@pytest.mark.parametrize(("script", "shot_ids", "shots"), _PARITY_CASES)
def test_r10_job_line_matches_shot_lines(script, shot_ids, shots):
    """R10: job_line text equals shot_lines text for every lipsync job; skips match the mode."""
    job, direction = _job(*shot_ids), _direction(**shots)
    found, line = shot_lines(job, direction, script), job_line(job, direction, script)
    if found["mode"] == MODE_LIPSYNC:
        assert line["text"] == " ".join(ln["text"] for ln in found["lines"])
        assert line["speaker"] == found["speaker"]
    elif found["mode"] == MODE_MUX:
        assert line == {"skip": found["reason"]}
    else:
        assert line == {"skip": NO_LINE}


# ---------------------------------------------------------------------------
# #1030 D3, D4, D6: fit math
# ---------------------------------------------------------------------------

from app.core.rc3_dialogue import (  # noqa: E402
    LINE_GAP_S,
    MUX_SPEEDUP_MAX,
    MUX_TAIL_S,
    dialogue_need,
    fits_length,
    min_length,
    mux_factor,
    too_long_detail,
)


def test_constants():
    assert (LINE_GAP_S, MUX_SPEEDUP_MAX, MUX_TAIL_S) == (0.3, 1.15, 0.3)


def test_dialogue_need_lipsync_takes_the_longer_line():
    assert dialogue_need(MODE_LIPSYNC, 3.0, [3.5]) == 3.5
    assert dialogue_need(MODE_LIPSYNC, 4.0, [3.5]) == 4.0


def test_dialogue_need_mux_adds_gaps():
    assert dialogue_need(MODE_MUX, None, [1.0, 2.0, 1.5]) == pytest.approx(4.5 + 0.6)
    assert dialogue_need(MODE_MUX, None, [2.0]) == 2.0


@pytest.mark.parametrize(
    ("v3", "v2", "expected"),
    [
        (4.0, 3.0, 5),  # 5 s carries 4.0 (measured rule)
        (4.05, 3.0, 8),  # just over: 8 s
        (5.55, 3.0, 8),  # (8 - 0.5) / 1.35 = 5.556
        (5.6, 3.0, 10),
        (7.03, 3.0, 10),  # (10 - 0.5) / 1.35 = 7.037
        (7.1, 3.0, None),
    ],
)
def test_min_length_lipsync_v3_boundaries(v3, v2, expected):
    assert min_length(MODE_LIPSYNC, v3, [v2]) == expected


def test_min_length_lipsync_v2_longer_than_v3_decides():
    # 5.0 / 1.15 = 4.35 <= 4.7: the v2 fallback still fits 5 s.
    assert min_length(MODE_LIPSYNC, 3.0, [5.0]) == 5
    # 5.6 / 1.15 = 4.87 > 4.7: the v2 line pushes the shot to 8 s although v3 fits 5 s.
    assert min_length(MODE_LIPSYNC, 3.0, [5.6]) == 8


@pytest.mark.parametrize(
    ("need", "expected"),
    [
        ((5 - 0.3) * 1.15, 5),
        ((5 - 0.3) * 1.15 + 0.01, 8),
        ((8 - 0.3) * 1.15, 8),
        ((10 - 0.3) * 1.15, 10),
        ((10 - 0.3) * 1.15 + 0.01, None),
    ],
)
def test_min_length_mux_boundaries(need, expected):
    assert min_length(MODE_MUX, None, [need]) == expected


def test_fits_length_mux_counts_gaps():
    # Two 2.5 s lines + 0.3 s gap = 5.3 s; 5.3 / 1.15 = 4.61 <= 4.7.
    assert fits_length(MODE_MUX, None, [2.5, 2.5], 5)
    assert not fits_length(MODE_MUX, None, [2.6, 2.6], 5)


def test_too_long_detail():
    assert too_long_detail(MODE_LIPSYNC, 7.5, [4.0]) == (7.5, pytest.approx(9.5 / 1.35))
    line, limit = too_long_detail(MODE_LIPSYNC, 6.0, [12.0])
    assert (line, limit) == (12.0, pytest.approx(9.7 * 1.15))
    line, limit = too_long_detail(MODE_MUX, None, [6.0, 6.0])
    assert (line, limit) == (pytest.approx(12.3), pytest.approx(9.7 * 1.15))


@pytest.mark.parametrize(
    ("need", "duration", "expected"),
    [
        (4.0, 5, 1.0),
        (4.7, 5, 1.0),
        (4.7 * 1.1, 5, pytest.approx(1.1)),
        (4.7 * 1.15, 5, pytest.approx(1.15)),
        (4.7 * 1.16, 5, None),
        (1.0, 0.2, None),
    ],
)
def test_mux_factor(need, duration, expected):
    assert mux_factor(need, duration) == expected

import json  # noqa: E402

from app.core import rc3_dialogue as core  # noqa: E402


# --- #1027 S12: the line a clip records -------------------------------------------------------


def _line_fixture():
    script = {
        "scenes": [
            {
                "beats": [
                    {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_A"], "text": " hi... "},
                    {"beat_id": "B2", "kind": "dialogue", "actor_refs": ["C_A", "C_B"], "text": "both"},
                    {"beat_id": "B3", "kind": "dialogue", "actor_refs": [UNKNOWN_SPEAKER], "text": "who"},
                    {"beat_id": "B4", "kind": "action", "actor_refs": [], "text": "rain"},
                    {"beat_id": "B5", "kind": "dialogue", "actor_refs": ["C_A"], "text": "  "},
                ]
            }
        ]
    }
    direction = {
        "shots": [
            {"shot_id": "S1", "primary_beat_ids": ["B1", "B2", "B3", "B4", "B5"]},
            {"shot_id": "S2", "primary_beat_ids": ["B4"]},
        ]
    }
    return script, direction


def test_spoken_line_is_every_dialogue_line_with_its_single_known_speaker():
    script, direction = _line_fixture()
    job = {"shot_ids": ["S1"]}
    assert core.spoken_line(job, direction, script) == "C_A\thi...\n\tboth\n\twho"


def test_spoken_line_is_none_for_a_silent_job_and_covers_every_shot_of_the_job():
    script, direction = _line_fixture()
    assert core.spoken_line({"shot_ids": ["S2"]}, direction, script) is None
    assert core.spoken_line({"shot_ids": ["S2", "S1"]}, direction, script) == "C_A\thi...\n\tboth\n\twho"
    assert core.spoken_line({"shot_ids": ["NOPE"]}, direction, script) is None


def test_spoken_line_changes_on_a_text_or_speaker_edit_and_not_on_an_action_beat_edit():
    script, direction = _line_fixture()
    job = {"shot_ids": ["S1"]}
    before = core.spoken_line(job, direction, script)
    for mutate, changes in (
        (lambda s: s["scenes"][0]["beats"][0].update(text="bye"), True),
        (lambda s: s["scenes"][0]["beats"][0].update(actor_refs=["C_B"]), True),
        (lambda s: s["scenes"][0]["beats"][3].update(text="snow"), False),
    ):
        edited = json.loads(json.dumps(script))
        mutate(edited)
        assert (core.spoken_line(job, direction, edited) != before) is changes


def test_item_speaker_line_is_not_heard_1039():
    script = _script(_beat("B1", refs=("I_NOTE",), text="읽어봐"))
    direction = _direction(SH1=["B1"])
    out = shot_lines(_job("SH1"), direction, script)
    assert out["mode"] is None and out["lines"] == []
    assert spoken_line(_job("SH1"), direction, script) == "I_NOTE	읽어봐"


def test_item_line_beside_character_line_keeps_lipsync_1039():
    script = _script(_beat("B1", refs=("I_NOTE",), text="읽어봐"), _beat("B2", text="응"))
    out = shot_lines(_job("SH1"), _direction(SH1=["B1", "B2"]), script)
    assert out["mode"] == MODE_LIPSYNC and out["speaker"] == "C_A"
    assert [l["beat_id"] for l in out["lines"]] == ["B2"]
