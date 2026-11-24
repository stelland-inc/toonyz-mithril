"""#1037 step 2: the probe's pure request builder (dry run only, no spend)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from probe_rc3_scene_text import build_arm, with_card  # noqa: E402

PROMPT = "Image 1 is the opening frame.\nImage 2: 민재 (character sheet).\nImage 3: 종이쪽지 (item sheet).\n\n본문"
ROSTER = [
    {"n": 1, "assetId": None, "name": None},
    {"n": 2, "assetId": "CHAR:C_A", "name": "민재"},
    {"n": 3, "assetId": "ITEM:I_NOTE", "name": "종이쪽지"},
]
CLIP = {
    "sentPrompt": PROMPT,
    "imageRoster": ROSTER,
    "startImage": {"imageUrl": "s"},
    "references": [{"imageRef": "r2"}, {"imageRef": "r3"}],
    "durationSec": 5,
}


def test_card_goes_last_in_roster_and_refs():
    arm = build_arm(CLIP, "가자", "card.png", "I_NOTE")
    assert arm["cardImageNumber"] == 4
    assert arm["reference_image_urls"] == ["r2", "r3", "card.png"]
    head, _, body = arm["prompt"].partition("\n\n")
    assert head.splitlines()[-1] == (
        "Image 4: the words written on 종이쪽지. Show exactly '가자' on it; add no other writing."
    )
    assert body == "본문"


def test_item_with_char_tag_still_named():
    clip = {**CLIP, "imageRoster": [*ROSTER[:2], {"n": 3, "assetId": "CHAR:I_NOTE", "name": "종이쪽지"}]}
    assert "written on 종이쪽지." in build_arm(clip, "가자", "c", "I_NOTE")["prompt"]


def test_no_room():
    with pytest.raises(ValueError, match="scene_text_no_room"):
        with_card(PROMPT, [{}] * 8, None, "x")
