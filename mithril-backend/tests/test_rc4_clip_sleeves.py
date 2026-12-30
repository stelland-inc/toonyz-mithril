"""Research of the clip text 2026-12-30 (``rc4_clip_sleeve_words_enabled``): a short sleeve worn under a garment that has
sleeves is not named in a clip's clothes. In 3-7 the video model drew it over the cardigan as the arm went up. Offline, $0."""

from __future__ import annotations

import copy

import pytest

from app.config import Settings
from app.core import rc4_clip_sleeves as cs
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc4_approved_clip as ends
from tests.test_rc4_clip_story import _clip_env

WORN = "an ivory cotton cardigan over a white short-sleeved t-shirt, light-wash jeans, and white sneakers"
SAID = "an ivory cotton cardigan over a white t-shirt, light-wash jeans, and white sneakers"
LOOK = f"LOOK (keep exactly):\nMina: female; hair brown\nwearing {WORN}\nJoon: male\nwearing a grey vest over a short-sleeved shirt"


@pytest.mark.parametrize("worn,said", [
    (WORN, SAID),
    ("a black suit jacket over a sleeveless ivory blouse and a skirt", "a black suit jacket over an ivory blouse and a skirt"),
    ("a robe over a short-sleeved uniform", "a robe over a uniform"),
    ("a sleeveless red dress under a long wool coat", "a red dress under a long wool coat"),
    ("a short-sleeve tee worn underneath a denim jacket", "a tee worn underneath a denim jacket"),
    ("a grey hoodie over a t-shirt with short sleeves, shorts", "a grey hoodie over a t-shirt, shorts"),
    ("a trench coat over a cardigan over a short sleeved tee", "a trench coat over a cardigan over a tee"),
    ("Blazers over half-sleeved shirts", "Blazers over shirts"),
    ("흰 반팔 티셔츠 위에 아이보리 가디건, 청바지", "흰 티셔츠 위에 아이보리 가디건, 청바지"),
    ("흰 반팔티 위에 아이보리 가디건", "흰 티 위에 아이보리 가디건"),
    ("검은 코트 안에 민소매 원피스", "검은 코트 안에 원피스"),
    ("가디건 속에 반소매 셔츠", "가디건 속에 셔츠"),
])
def test_a_short_sleeve_under_a_whole_sleeve_is_not_named(worn, said):
    assert cs.outfit(worn) == said and cs.outfit(said) == said


@pytest.mark.parametrize("worn", [
    "a short-sleeved shirt, jeans", "반팔 티와 반바지", "a cream cardigan over a long-sleeved shirt", SAID,
    # the outer garment has no whole sleeve
    "a light grey knit vest over a white short-sleeved shirt", "a white short-sleeved shirt under a knit vest",
    "a brown apron over a short-sleeved shirt", "a black hooded cloak over a sleeveless tunic",
    "a puffer vest over a short-sleeved shirt", "a short-sleeved cardigan over a sleeveless top",
    "a cardigan with short sleeves over a sleeveless top", "흰 반팔 셔츠 위에 회색 니트 조끼", "반팔 가디건 안에 민소매 상의",
    # it is not worn on the arms, or its sleeve is up
    "a denim jacket draped over her shoulders over a short-sleeved shirt", "a coat over her shoulders and a short-sleeved shirt",
    "a jacket over one arm and a short-sleeved shirt", "a cardigan tied around her waist over a short-sleeved tee",
    "a cardigan with rolled sleeves over a short-sleeved tee", "반팔 셔츠 위에 걸친 코트", "소매를 걷은 가디건 안에 반팔 셔츠",
    # not a garment this rule knows, or none that lies over the other
    "a navy uniform over a short-sleeved shirt", "a cardigan, a short-sleeved shirt", "반팔 위에 마스코트 배지",
    "a coat over a dress, a short-sleeved shirt on the chair",
])
def test_every_other_outfit_is_said_as_approved(worn):
    assert cs.outfit(worn) == worn


@pytest.mark.parametrize("words", [
    "She takes off her cardigan.", "He pulls his coat off.", "She takes it off and drops it.", "The jacket slips off her shoulder.",
    "She rolls up her sleeves.", "She rolls her sleeves to the elbow.", "With her sleeves pushed up, she waits.",
    "He removes his heavy coat.", "Mina is now wearing pyjamas.", "Mina undresses.",
    "나린이 가디건을 벗는다", "코트를 벗어 던진다", "소매를 걷고 설거지한다", "가디건이 어깨에서 흘러내린다", "옷을 갈아입는다"])
def test_a_clip_that_bares_the_arm_keeps_the_word(words):
    assert cs.undresses(words) and cs.clothes(LOOK, words) == LOOK


@pytest.mark.parametrize("words", [
    "She takes her hand off the door.", "He steps off the bus in his coat.", "She takes her phone out of the coat.",
    "She pushes the door open.", "She rolls her eyes.", "He pulls her sleeve.",
    "나린이 문에서 손을 떼고", "위험에서 벗어나 코트를 여민다", "복도를 걷는다", "머리카락이 흘러내린다", "코트를 입고 걷는다", "안경을 벗는다", ""])
def test_other_words_do_not(words):
    assert not cs.undresses(words) and cs.clothes(LOOK, words) == LOOK.replace(WORN, SAID)


def test_only_what_is_worn_is_changed():
    line = f"{WORN[0].upper()}{WORN[1:]} hangs on the chair.\nIn frame: Mina, standing, wearing {WORN}, holding a phone."
    assert cs.clothes(line, "") == line.replace(f"wearing {WORN}", f"wearing {SAID}")
    assert cs.clothes(None, "") is None and cs.clothes("", "") == ""
    undressing = f"{LOOK}\nThen she takes off the cardigan."
    assert cs.clothes(undressing, "") == undressing  # its own words count too


def _look(monkeypatch, on, look):
    async def looks(*a, **k):
        return {}, {}

    monkeypatch.setattr(handler.rc4_approved_look, "looks_for_shot", looks)
    monkeypatch.setattr(handler.rc4_approved_look, "block", lambda *a: (look, []))
    monkeypatch.setattr(handler.rc4_approved_look, "for_draw", lambda *a: {"sent": []})
    for name, value in (("rc4_clip_sleeve_words_enabled", on), ("rc3_sheet_look_enabled", bool(look)),
                        ("rc4_approved_look_text_enabled", bool(look))):
        monkeypatch.setattr(handler.settings, name, value)


async def _sent(monkeypatch, on, acts="천천히 돌아선다.", look=LOOK, outfit=WORN):
    """The text of one clip with an approved look and an outfit that staging tells."""
    state = _clip_env(monkeypatch, True)
    for s in state.runs.direction["direction"]["shots"]:
        s["acting"] = [{**a, "instruction": acts} for a in s["acting"]]
    for graph in state.runs.direction["sceneGraphs"].values():
        for person in graph["graph"]["scene"]["entry"]["characters"]:
            person["outfit"] = outfit

    _look(monkeypatch, on, look)
    await handler.process_rc3_clip("clip-SH2")
    return clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("look", [LOOK, None])  # the approved look, or (with none) what staging says is worn
async def test_the_clip_is_not_told_of_the_short_sleeve(monkeypatch, look):
    off, on = await _sent(monkeypatch, False, look=look), await _sent(monkeypatch, True, look=look)
    assert f"wearing {WORN}" in off
    assert "white short-sleeved t-shirt" not in on and on == off.replace(f"wearing {WORN}", f"wearing {SAID}")


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("case", [{"acts": "가디건을 벗는다."}, {"look": LOOK.replace("cardigan", "vest"), "outfit": "jeans"}])
async def test_every_other_clip_is_sent_the_same_text(monkeypatch, case):
    assert await _sent(monkeypatch, True, **case) == await _sent(monkeypatch, False, **case)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_last_picture_is_still_drawn_from_the_approved_words(monkeypatch):
    monkeypatch.setattr(ends.sg, "_V2_READERS", {})
    ends.rc3_state_v2.register_readers()
    state = ends._job(monkeypatch, ends._ending((ends.MINA, True), (ends.JUN, True)), True)
    _look(monkeypatch, True, LOOK)
    for name in ("rc3_first_frame_mode_enabled", "rc4_end_picture_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    asked = []

    async def make(job, **kw):
        asked.append(kw["text"]([]))
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    for f in state.runs.frames:
        f["references"] = [{"assetId": f"CHAR:{ends.MINA}"}]
    state.runs.plan = copy.deepcopy(state.runs.plan)  # shared by the test files
    for j in state.runs.plan["plan"]["jobs"]:
        j["reference_ids"] = [f"CHAR:{ends.MINA}", f"CHAR:{ends.JUN}"]
    state.runs.direction["assetSources"] = {f"CHAR:{w}": {"imageRef": f"https://cdn/{w}.png", "name": ends.NAMES[w]}
                                            for w in (ends.MINA, ends.JUN)}
    await handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert len(asked) == 1 and WORN in asked[0] and WORN not in sent and SAID in sent


def test_the_switch_is_off():
    assert Settings.model_fields["rc4_clip_sleeve_words_enabled"].default is False
