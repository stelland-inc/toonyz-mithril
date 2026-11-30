"""F1-02 test material: QA-S1 episode 1 (synthetic, written for Mithril QA; no client material), with a glossary, an
R1-style StoryPack and a faithful R2-style script written by hand for these tests.

Only the source text is QA-S1's own (``tests/fixtures/qa_s1/e1.txt``, approved as interim test material under P6). The
glossary IDs, the StoryPack and the script are this file's; they are not model output and not an answer key. Tests
copy them and break one thing at a time.
"""
from __future__ import annotations

import copy
from pathlib import Path

from app.core import rc3_script

E1 = Path(__file__).resolve().parents[1] / "qa_s1" / "e1.txt"

GLOSSARY = [
    {"name": "하윤", "type": "CHARACTER", "variants": [{"id": "C_HAYUN", "gender": "female"}]},
    {"name": "미라", "type": "CHARACTER", "variants": [{"id": "C_MIRA", "gender": "female"}]},
    {"name": "도겸", "type": "CHARACTER", "variants": [{"id": "C_DOGYEOM", "gender": "male"}]},
    {"name": "태오", "type": "CHARACTER", "variants": [{"id": "C_TAEO", "gender": "male"}]},
    {"name": "하윤의 집 부엌", "type": "LOCATION", "variants": [{"id": "L_KITCHEN"}]},
    {"name": "은빛 숲", "type": "LOCATION", "variants": [{"id": "L_FOREST"}]},
    {"name": "은검", "type": "ITEM", "variants": [{"id": "I_SWORD"}]},
    {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_NECKLACE"}]},
]


def _p(a: int, b: int | None = None) -> list[str]:
    return [f"P{i:04d}" for i in range(a, (b or a) + 1)]


STORY_PACK = {
    "entities": [
        {"entity_id": "C_HAYUN", "source_refs": _p(2), "facts": "주인공.", "display_name": "하윤"},
        {"entity_id": "C_MIRA", "source_refs": _p(2), "facts": "하윤의 엄마.", "display_name": "미라"},
        {"entity_id": "C_DOGYEOM", "source_refs": _p(19), "facts": "하윤의 친구.", "display_name": "도겸"},
        {"entity_id": "C_TAEO", "source_refs": _p(24, 27), "facts": "검은 망토의 사내.", "display_name": "태오"},
    ],
    "locations": [
        {"location_id": "L_KITCHEN", "source_refs": _p(1), "facts": "하윤의 집 부엌."},
        {"location_id": "L_FOREST", "source_refs": _p(17), "facts": "은빛 숲의 빈터."},
    ],
    "events": [
        {"event_id": "E01", "source_refs": _p(8, 10), "cause": "아침", "result": "미라가 목걸이를 준다",
         "knowledge_state": "-"},
        {"event_id": "E02", "source_refs": _p(12, 15), "cause": "목걸이", "result": "아버지가 살아 있다고 밝힌다",
         "knowledge_state": "하윤이 알게 된다"},
        {"event_id": "E03", "source_refs": _p(18), "cause": "연습", "result": "하윤이 불꽃을 피운다",
         "knowledge_state": "-"},
        {"event_id": "E04", "source_refs": _p(24, 27), "cause": "해 질 녘", "result": "태오가 나타나 이름을 밝힌다",
         "knowledge_state": "하윤이 이름을 알게 된다"},
        {"event_id": "E05", "source_refs": _p(28, 30), "cause": "공격", "result": "도겸이 은검을 줍는다",
         "knowledge_state": "-"},
        {"event_id": "E06", "source_refs": _p(31, 34), "cause": "불꽃", "result": "미라가 실명한다",
         "knowledge_state": "-"},
        {"event_id": "E07", "source_refs": _p(35, 37), "cause": "태오", "result": "불꽃이 봉인되고 숲이 탄다",
         "knowledge_state": "-"},
        {"event_id": "E08", "source_refs": _p(38, 43), "cause": "그날 밤", "result": "하윤이 운다",
         "knowledge_state": "-"},
    ],
    "unknowns": [],
}


def _beat(bid: str, kind: str, refs: list[str], text: str, actors: list[str], events: list[str] | None = None,
          delivery: str | None = None) -> dict:
    return {
        "beat_id": bid, "kind": kind, "actor_refs": actors, "text": text,
        "delivery": delivery or ("spoken" if kind == "dialogue" else "visual"),
        "source_refs": refs, "event_refs": events or [],
    }


SCRIPT = {
    "scenes": [
        {"scene_id": "S01", "location_ref": "L_KITCHEN", "time_context": "아침", "purpose": "목걸이",
         "estimated_duration_sec": 20, "beats": [
             _beat("B01", "action", _p(1, 2), "부엌 창문으로 아침 햇살. 미라가 식탁에 국을 내려놓는다.", ["C_MIRA"]),
             _beat("B02", "dialogue", _p(3), "윤아, 오늘도 숲에 갈 거니?", ["C_MIRA"]),
             _beat("B03", "dialogue", _p(4), "응. 도겸이랑 연습하기로 했어.", ["C_HAYUN"]),
             _beat("B04", "action", _p(8), "미라가 목걸이를 풀어 하윤의 손에 쥐여 준다.", ["C_MIRA", "C_HAYUN"], ["E01"]),
             _beat("B05", "dialogue", _p(9), "이건 이제 네 거야. 어디를 가든 꼭 하고 다녀.", ["C_MIRA"], ["E01"]),
             _beat("B06", "dialogue", _p(12), "윤아, 네 아버지는 살아 있어.", ["C_MIRA"], ["E02"]),
             _beat("B07", "dialogue", _p(14), "그게… 무슨 말이야. 아빠는 죽었다고 했잖아.", ["C_HAYUN"], ["E02"]),
         ]},
        {"scene_id": "S02", "location_ref": "L_FOREST", "time_context": "오후", "purpose": "불꽃",
         "estimated_duration_sec": 20, "beats": [
             _beat("B08", "action", _p(17, 18), "은빛 숲의 빈터. 하윤의 손바닥 위로 불꽃이 피어오른다.", ["C_HAYUN"], ["E03"]),
             _beat("B09", "dialogue", _p(20), "와, 오늘은 더 크게 나오네. Nice!", ["C_DOGYEOM"]),
             _beat("B10", "action", _p(24), "검은 망토를 두른 사내가 나무 사이에서 걸어 나온다.", ["C_TAEO"], ["E04"]),
             _beat("B11", "dialogue", _p(26), "누구세요?", ["C_HAYUN"], ["E04"]),
             _beat("B12", "dialogue", _p(27), "내 이름은 태오다. 기억해 둬라.", ["C_TAEO"], ["E04"]),
             _beat("B13", "action", _p(28, 30), "불길이 태오의 손등을 덮치고, 도겸이 은검을 집어 든다.",
                   ["C_TAEO", "C_DOGYEOM"], ["E05"]),
             _beat("B14", "action", _p(31, 34), "숲이 불길에 휩싸이고, 미라가 쓰러진다.", ["C_MIRA"], ["E06"]),
             _beat("B15", "dialogue", _p(35), "네 불은 오늘로 끝이다. 다시는 피어나지 못할 것이다.", ["C_TAEO"], ["E07"]),
         ]},
        {"scene_id": "S03", "location_ref": "L_KITCHEN", "time_context": "밤", "purpose": "슬픔",
         "estimated_duration_sec": 15, "beats": [
             _beat("B16", "action", _p(38), "붕대를 감은 미라가 부엌 의자에 앉아 있다.", ["C_MIRA"], ["E08"]),
             _beat("B17", "dialogue", _p(39), "울지 마, 윤아. 엄마는 괜찮아. 엄마가 다 해줄게.", ["C_MIRA"], ["E08"]),
             _beat("B18", "action", _p(43), "하윤의 눈에서 눈물이 흘러내린다.", ["C_HAYUN"], ["E08"]),
         ]},
    ],
    "adaptation_changes": [],
}

BRIEF = {"purpose": "series_regular", "target_duration_sec": 60}


def paragraphs() -> list[dict[str, str]]:
    return rc3_script.split_paragraphs(E1.read_text(encoding="utf-8"), rc3_script.PARAGRAPH_SPLIT_LINE)


def tagged_paragraphs() -> list[dict[str, str]]:
    """The paragraphs as span tagging would leave them: narration names as ID tokens, quotations untouched."""
    import re

    from app.core import span_tagging as st

    names = [("하윤", "C_HAYUN"), ("미라", "C_MIRA"), ("도겸", "C_DOGYEOM"), ("태오", "C_TAEO"), ("은검", "I_SWORD"),
             ("목걸이", "I_NECKLACE")]
    out = []
    for p in paragraphs():
        text = p["text"]
        quoted = st._quoted_ranges(text)
        pieces, last = [], 0
        spans = sorted(
            (m.start(), m.end(), vid)
            for name, vid in names
            for m in re.finditer(re.escape(name), text)
            if not any(a <= m.start() < b for a, b in quoted)
        )
        for start, end, vid in spans:
            pieces += [text[last:start], vid]
            last = end
        out.append({"id": p["id"], "text": "".join(pieces) + text[last:]})
    return out


def fresh() -> tuple[dict, dict, list[dict], list[dict], dict]:
    """Deep copies: ``(story_pack, script, paragraphs, glossary, brief)``."""
    return (copy.deepcopy(STORY_PACK), copy.deepcopy(SCRIPT), paragraphs(), copy.deepcopy(GLOSSARY),
            copy.deepcopy(BRIEF))


# --- named breaks, shared by the tests and the switch-off snapshot -------------------------------------------------


def beat(script: dict, bid: str) -> dict:
    return next(b for scene in script["scenes"] for b in scene["beats"] if b["beat_id"] == bid)


def _name_early(story_pack: dict, script: dict, brief: dict) -> None:
    b = beat(script, "B11")
    b["text"], b["source_refs"] = "태오, 당신이 왜 여기 있어?", _p(24)


def _mention_early(story_pack: dict, script: dict, brief: dict) -> None:
    beat(script, "B09")["text"] = "와, 은검도 가져왔어? Nice!"


def _line_early(story_pack: dict, script: dict, brief: dict) -> None:
    beat(script, "B02")["text"] = "윤아, 네 아버지는 살아 있어."


def _event_dropped(story_pack: dict, script: dict, brief: dict) -> None:
    script["scenes"][1]["beats"] = [b for b in script["scenes"][1]["beats"] if b["beat_id"] != "B08"]


def _event_declared(story_pack: dict, script: dict, brief: dict) -> None:
    _event_dropped(story_pack, script, brief)
    script["adaptation_changes"] = [{"source_refs": _p(18), "operation": "omit", "reason": "길이"}]


def _trailer(story_pack: dict, script: dict, brief: dict) -> None:
    _event_dropped(story_pack, script, brief)
    brief["purpose"] = "trailer"


def _no_target(story_pack: dict, script: dict, brief: dict) -> None:
    _event_dropped(story_pack, script, brief)
    del brief["target_duration_sec"]


CASES = {
    "faithful": lambda story_pack, script, brief: None,
    "name_early": _name_early,
    "mention_early": _mention_early,
    "line_early": _line_early,
    "event_dropped": _event_dropped,
    "event_declared": _event_declared,
    "trailer": _trailer,
    "no_target": _no_target,
    "blocked": lambda story_pack, script, brief: script.clear(),
}


def case(name: str, *, tagged: bool = False) -> tuple[dict, dict | None, list[dict], list[dict], dict]:
    """``(story_pack, script, paragraphs, glossary, brief)`` with the named break applied (``blocked``: no script)."""
    story_pack, script, paras, glossary, brief = fresh()
    CASES[name](story_pack, script, brief)
    return story_pack, script or None, tagged_paragraphs() if tagged else paras, glossary, brief
