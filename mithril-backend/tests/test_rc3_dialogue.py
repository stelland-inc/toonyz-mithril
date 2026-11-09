"""#1009 step 6: RC3 dialogue line for a plan job (R16, R17)."""

import pytest

from app.core.rc3_dialogue import (
    LINE_TOO_LONG,
    MULTI_SPEAKER,
    NO_LINE,
    UNKNOWN_SPEAKER_REASON,
    calm_pauses,
    fits_duration,
    job_line,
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


def test_fits_duration_uses_default_stretch_max():
    assert fits_duration(3.0, 5)        # 3*1.35+0.5 = 4.55
    assert not fits_duration(3.4, 5)    # 3.4*1.35+0.5 = 5.09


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
