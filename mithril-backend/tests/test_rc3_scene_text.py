"""#1037 step 0 — RC3 scene text core: finder, item, shots, card, compare."""

import io

import pytest
from PIL import Image, ImageFont

from app.core import rc3_scene_text as st

LINE_A = "오늘 밤 열두 시, 정원에서 기다릴게"
LINE_B = "더는 늦지 마"


def _script():
    return {
        "scenes": [
            {
                "scene_id": "S02",
                "location_ref": "L1",
                "beats": [
                    {"beat_id": "S02_B01", "kind": "dialogue", "actor_refs": ["C_A"], "text": "'안 갈 거야'라고 그녀가 말했다."},
                    {"beat_id": "S02_B03", "kind": "action", "actor_refs": ["C_A"], "source_refs": ["P1"],
                     "text": f"책상 위 쪽지에는 '{LINE_A}'라고 적혀 있다."},
                ],
            },
            {
                "scene_id": "S05",
                "location_ref": "L2",
                "beats": [
                    {"beat_id": "S05_B02", "kind": "action", "actor_refs": ["C_A", "I_PAPER_NOTE"],
                     "text": f"종이에 \"{LINE_B}\"라고 적혀 있다."},
                    {"beat_id": "S05_B03", "kind": "dialogue", "actor_refs": ["C_B"], "text": "\"가자\"라고 그가 속삭였다."},
                ],
            },
        ]
    }


DIRECTION = {
    "shots": [
        {"shot_id": "S02_SH01", "primary_beat_ids": ["S02_B01"], "asset_ids": ["CHAR:C_A"]},
        {"shot_id": "S02_SH03", "primary_beat_ids": ["S02_B03"], "asset_ids": ["CHAR:C_A", "ITEM:I_PAPER_NOTE"]},
        {"shot_id": "S05_SH01", "primary_beat_ids": ["S05_B02"], "asset_ids": ["ITEM:I_PAPER_NOTE"]},
        {"shot_id": "S05_SH02", "primary_beat_ids": ["S05_B03"], "asset_ids": []},
    ]
}


def test_find_both_lines_and_no_speech():
    found = st.find(_script(), {"P1": ["I_PAPER_NOTE"]})
    assert [(e["beatId"], e["text"]) for e in found] == [("S02_B03", LINE_A), ("S05_B02", LINE_B)]
    assert [e["itemId"] for e in found] == ["I_PAPER_NOTE", "I_PAPER_NOTE"]
    assert {e["source"] for e in found} == {"auto"}


def test_item_none_without_clue():
    found = st.find(_script())
    assert found[0]["itemId"] == ""
    assert found[1]["itemId"] == "I_PAPER_NOTE"


def test_item_from_shot_single_asset():
    beat = _script()["scenes"][0]["beats"][1]
    assert st.item_for(beat, shot_asset_ids=["CHAR:C_A", "ITEM:I_PAPER_NOTE"]) == "I_PAPER_NOTE"
    assert st.item_for(beat, shot_asset_ids=["ITEM:I_A", "ITEM:I_B"]) == ""


def test_shots_for_only_the_two():
    entries = st.find(_script())
    assert st.shots_for(entries[0], DIRECTION) == ["S02_SH03"]
    assert st.shots_for(entries[1], DIRECTION) == ["S05_SH01"]


def test_shot_texts():
    entries = st.find(_script())
    by_shot = {s["shot_id"]: st.shot_texts(s, entries, _script()) for s in DIRECTION["shots"]}
    assert by_shot["S02_SH03"] == {"I_PAPER_NOTE": LINE_A}
    assert by_shot["S05_SH01"] == {"I_PAPER_NOTE": LINE_B}
    assert by_shot["S02_SH01"] == by_shot["S05_SH02"] == {}


def test_shot_texts_skips_empty_text():
    entries = [{"beatId": "S05_B02", "itemId": "I_PAPER_NOTE", "text": "  "}]
    assert st.shot_texts(DIRECTION["shots"][2], entries) == {}


def test_matches_normalization():
    assert st.matches("더는 늦지 마!", "더는  늦지 마")
    assert not st.matches("더는 늦지 마", "더는 늦지")
    assert not st.matches("", "")


def test_card_key_stable():
    assert st.card_key("a") == st.card_key("a") != st.card_key("b")
    assert len(st.card_key("a")) == 16


@pytest.mark.parametrize("text", [LINE_A, LINE_B, LINE_A * 6])
def test_card_renders_png(text):
    img = Image.open(io.BytesIO(st.render_card(text)))
    assert img.size == st.CARD_SIZE
    assert len(img.getcolors(maxcolors=1 << 20)) > 2  # ink drawn, not blank paper


def test_font_has_every_glyph():
    font = ImageFont.truetype(str(st.FONT_PATH), 64)
    notdef = bytes(font.getmask(""))
    for ch in (LINE_A + LINE_B).replace(" ", ""):
        mask = font.getmask(ch)
        assert mask.getbbox() is not None, ch
        assert bytes(mask) != notdef, ch


# --- D9 currency: the shared fixture (also read by vitest) ---------------------------------

import json  # noqa: E402
from pathlib import Path  # noqa: E402

_CURRENCY = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_scene_text_currency.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", _CURRENCY["rule"], ids=lambda c: c["name"])
def test_currency_rule_follows_shared_fixture(case):
    assert st.current(case["recorded"], case["now"]) is case["current"]


def test_texts_by_shot_lists_every_shot():
    out = st.texts_by_shot(DIRECTION, st.find(_script()), _script())
    assert out == {
        "S02_SH01": {},
        "S02_SH03": {"I_PAPER_NOTE": LINE_A},
        "S05_SH01": {"I_PAPER_NOTE": LINE_B},
        "S05_SH02": {},
    }
