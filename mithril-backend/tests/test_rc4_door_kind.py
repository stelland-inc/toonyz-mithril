"""How a door is made, read from what is written of it (``rc4_door_kind``)."""

from __future__ import annotations

import pytest

from app.core import rc4_door_kind as kinds


@pytest.mark.parametrize("words", [
    "Wooden door of the garden shed", "Thick steel vault door with a heavy wheel handle, the only way in", "나린의 자취방 나무 현관문", "front door",
    "Low door in the north wall with a small window covered by a red curtain", "빨간 커튼이 달린 낮은 문", "창문이 달린 현관문", "Door with a small window",
    "The outward-opening studio entrance door, with an interior handle. The open door swings toward screen right behind the pair.",
    "Low, arched wooden door", "a garden gate", "유리창이 있는 교실 문", "wooden back-room door opening into the storeroom", "철문 (손잡이는 왼쪽)",
    "Hinged closet door", "여닫이 베란다 문", "천장까지 닿는 나무문"])
def test_one_plain_door_is_hinged_whatever_is_said_beside_it(words):
    assert kinds.kind(words) == "hinged"


@pytest.mark.parametrize("words", [
    "Old wooden sliding door with frosted glass panes on the right", "거실 미닫이문", "엘리베이터 문", "sliding glass door", "미서기문", "pocket doors",
    "슬라이딩 유리문", "elevator doors", "레일이 있는 미닫이문", "sliding glass door on a track", "Three-panel sliding door", "The sliding lattice door covered with paper between the hall and the side room"])
def test_a_door_that_is_a_sliding_one_slides(words):
    assert kinds.kind(words) == "slides"


@pytest.mark.parametrize("words", [
    "Steel door leading to the lift lobby", "엘리베이터 옆 비상구 철문", "Heavy iron cell door with a sliding viewing hatch", "Wooden door with a slide bolt",
    "automatic swing door", "Revolving glass door", "회전문", "roll-up garage door", "Sliding folding door", "슬라이딩 폴딩도어", "자동 유리문", "스크린도어",
    "Subway train doors", "옆으로 밀어 여는 나무문", "폴딩도어", "bifold door", "자바라 문", "pivot door", "Grand wooden doors of the throne room", "성문",
    "양개 유리문", "3연동 중문", "세 짝 중문", "레일 위로 움직이는 유리문", "벽 속으로 들어가는 문", "Glass door on rails", "Bookcase door on rollers",
    "위로 여는 문", "four-leaf glass door", "베란다 문", "Balcony door", "patio door", "Closet door", "수술실 문", "Supermarket entrance door", "boom gate",
    "railway crossing gate", "톨게이트", "수문", "Torii gate", "Trap door", "비닐 커튼 문", "천으로 된 문", "Canvas door", "double sliding doors", "double-glazed door", "두 짝 미닫이문", "double garage door", "double doors on rails", "saloon doors", "대문의 두 짝 문", "garage door", "door that slides open"])
def test_a_door_that_may_move_another_way_is_never_told_as_hinged_or_sliding(words):
    assert kinds.kind(words) == "unsure"


@pytest.mark.parametrize("words", [
    "double doors", "Double oak doors with brass handles", "A pair of oak doors", "French doors to the garden", "twin steel doors", "two-leaf wooden door", "Double-leaf fire door",
    "쌍여닫이 나무문", "양여닫이문", "쌍여닫이 유리문", "양문", "두 짝으로 된 나무문",
    # ... and one leaf whose words speak of two of something: how many leaves there are, only the picture says
    "office door, opposite the double doors", "twin bedroom door", "French oak door"])
def test_the_leaves_of_a_door_of_two_hang_as_any_other(words):
    assert kinds.kind(words) == "hinged"


@pytest.mark.parametrize("words", [
    "Curtain in place of a door", "문 대신 걸린 커튼", "Tent entrance", "turnstile", "a wide window above the dining space letting in morning sunlight",
    "Large sash window overlooking the street", "베란다 통창", "부엌 창문", "heavy curtain", "door curtain of beads", "tent flap", "cellar hatch", "trapdoor",
    "Open doorway to the hall", "open archway (no door)", "", None])
def test_what_is_no_door_has_no_kind(words):
    assert kinds.kind(words) is None


def test_every_text_of_a_door_counts():
    assert kinds.kind("Living room door", "sliding glass door") == "slides" and kinds.kind("Ward Door", "steel, painted green") == "hinged"
    assert kinds.kind("Shop entrance door", "heavy curtain") == "unsure" and kinds.kind("Glass panel", "wooden door") == "hinged"
