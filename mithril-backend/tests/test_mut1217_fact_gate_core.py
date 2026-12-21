"""Mutation triage G (2026-12-17): the gaps the run-3 survivors of ``app/core/rc4_fact_gate.py`` showed (the outfit
reader: which garment the shot's words put on which visible person, and which garments an approved outfit holds).

People and outfits are invented (``PEOPLE`` and the outfit gate of ``tests/test_rc4_fact_gate.py``). Offline and $0:
no provider, no network, no emulator.
"""

from __future__ import annotations

import pytest

from app.core import rc4_fact_gate as g
from tests.test_rc4_fact_gate import PEOPLE, _outfit_result


def _said(text: str) -> set[tuple[str, str]]:
    return {(entity, family) for entity, family, _ in g.said_garments(text, PEOPLE)}


# --- the garment words ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("word, family", [
    ("양복", "suit"), ("수트", "suit"), ("슈트", "suit"), ("턱시도", "suit"),
    ("후드", "hoodie"), ("후디", "hoodie"), ("맨투맨", "hoodie"), ("스웨트셔츠", "hoodie"),
    ("외투", "coat"),
    ("자켓", "jacket"), ("블레이저", "jacket"), ("점퍼", "jacket"), ("잠바", "jacket"), ("야상", "jacket"),
    ("가디건", "cardigan"), ("카디건", "cardigan"), ("풀오버", "sweater"),
    ("블라우스", "shirt"), ("와이셔츠", "shirt"), ("티셔츠", "tshirt"),
    ("바지", "trousers"), ("슬랙스", "trousers"), ("팬츠", "trousers"),
    ("치마", "skirt"), ("스커트", "skirt"),
    ("교복", "uniform"), ("제복", "uniform"), ("유니폼", "uniform"),
    ("한복", "hanbok"), ("로브", "robe"), ("앞치마", "apron"),
])
def test_every_korean_garment_word_is_read_as_its_garment(word, family):
    """"미나의 <garment>": each word names its own garment, and a longer word is never read as the shorter one
    inside it (와이셔츠 and 티셔츠 are no plain 셔츠 at another place, 앞치마 no 치마, 스웨트셔츠 is a sweatshirt)."""
    assert _said(f"미나의 {word}가 젖었다.") == {("C_MINA", family)}


@pytest.mark.parametrize("text, family", [
    ("Mina wears a parka.", "padded"),
    ("Mina wears a black puffer.", "padded"),
    ("Mina wears a cardigan.", "cardigan"),
    ("Mina wears grey slacks.", "trousers"),
    ("Mina wears black pants.", "trousers"),
    ("Mina wears black trousers.", "trousers"),
    ("Jun wears a necktie.", "tie"),
    ("Mina wears an apron.", "apron"),
])
def test_every_english_garment_word_is_read_as_its_garment(text, family):
    who = "C_JUN" if text.startswith("Jun") else "C_MINA"
    assert _said(text) == {(who, family)}


# --- an approved outfit stands for what it holds, and only that --------------------------------------------------------


@pytest.mark.parametrize("approved, text", [
    ("a black jacket", "Mina wears a black puffer."),  # a padded coat is called a jacket
    ("a cream cardigan", "Mina wears a sweater."),  # a cardigan is called a sweater
    ("blue jeans", "Mina wears trousers."),  # jeans are trousers
])
def test_an_approved_garment_allows_the_names_it_is_also_called(monkeypatch, approved, text):
    assert _outfit_result(monkeypatch, approved, text) == []


@pytest.mark.parametrize("approved, text, family", [
    ("흰 앞치마", "Mina wears a skirt.", "skirt"),  # 앞치마 holds the letters of 치마 but is no skirt
    ("회색 후드 티셔츠", "Mina wears a T-shirt.", "tshirt"),  # a hooded sweatshirt is no T-shirt
    ("흰 셔츠, 재킷과 넥타이 없이", "Mina wears a black jacket.", "jacket"),  # both garments before 없이 are not worn
])
def test_an_approved_outfit_does_not_hold_a_garment_only_part_of_its_words_name(monkeypatch, approved, text, family):
    assert _outfit_result(monkeypatch, approved, text) == [family]


# --- who wears it -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, family", [
    ("미나는 등이 파인 드레스를 입었다.", "dress"),
    ("미나는 목이 늘어난 셔츠를 입었다.", "shirt"),
    ("미나는 허리가 잘록한 코트를 입었다.", "coat"),
    ("미나는 길이가 긴 치마를 입었다.", "skirt"),
    ("미나는 기장이 짧은 재킷을 입었다.", "jacket"),
    ("미나는 단추가 큰 코트를 입었다.", "coat"),
    ("미나는 주머니가 많은 재킷을 입었다.", "jacket"),
    ("미나는 모자가 달린 코트를 입었다.", "coat"),
    ("미나는 후드가 달린 코트를 입었다.", "coat"),
    ("미나는 무늬가 화려한 원피스를 입었다.", "dress"),
    ("미나는 색이 바랜 셔츠를 입었다.", "shirt"),
    ("미나는 색깔이 고운 한복을 입었다.", "hanbok"),
    ("미나는 색상이 어두운 정장을 입었다.", "suit"),
    ("미나는 품이 넉넉한 스웨터를 입었다.", "sweater"),
    ("미나는 깃이 높은 코트를 입었다.", "coat"),
    ("미나는 자수가 놓인 블라우스를 입었다.", "shirt"),
    ("미나는 레이스가 달린 드레스를 입었다.", "dress"),
    ("미나는 장식이 많은 드레스를 입었다.", "dress"),
    ("미나는 비가 와서 코트를 입었다.", "coat"),
    ("미나는 눈이 내려 코트를 입었다.", "coat"),
    ("미나는 바람이 불어 재킷을 입었다.", "jacket"),
    ("미나는 몸이 떨려 코트를 입었다.", "coat"),
    ("미나는 공기가 차가워 코트를 입었다.", "coat"),
    ("미나는 추위가 심해 패딩을 입었다.", "padded"),
    ("미나는 밤이 깊어 잠옷을 입었다.", "pajamas"),
])
def test_a_part_of_the_garment_or_the_weather_marked_as_subject_is_no_other_wearer(text, family):
    """"미나는 소매가 긴 코트를 입었다" is still 미나's coat: a garment part, a body part or the weather is no person."""
    assert _said(text) == {("C_MINA", family)}


@pytest.mark.parametrize("text, said", [
    # a garment named after the name without a genitive is not the person's
    ("미나는 코트가 싫다.", set()),
    # a genitive written without a space is still a genitive
    ("미나의코트가 젖었다.", {("C_MINA", "coat")}),
    # a typographic apostrophe is a possessive too
    ("Mina’s grey hoodie is soaked.", {("C_MINA", "hoodie")}),
    # a name after the garment does not wear it; the one before it does
    ("A red dress catches her eye.", set()),
    ("Mina wears a red dress for Jun.", {("C_MINA", "dress")}),
    # a person word between the name and the garment: whose it is cannot be read
    ("미나는 손님의 코트를 입었다.", set()),
    # the person named right after "정장을 입고" wears it, and the clause's subject does not
    ("미나가 보는 앞에서 정장을 입고 준이 들어온다.", {("C_JUN", "suit")}),
    # the coat taken off is not the one "입은" belongs to
    ("코트는 벗고 흰 셔츠만 입은 준이 들어온다.", {("C_JUN", "shirt")}),
    # someone else wears the coat; the name further on stands next to them
    ("코트를 입은 사람 옆의 준이 웃는다.", set()),
])
def test_who_wears_the_garment(text, said):
    assert _said(text) == said


# --- what the hold quotes ---------------------------------------------------------------------------------------------


def test_the_quoted_phrase_of_a_korean_predicate_starts_at_the_wearer_s_name():
    assert g.said_garments("미나가 빨간 드레스를 입고 서 있다.", PEOPLE) == [("C_MINA", "dress", "미나가 빨간 드레스를 입고")]


@pytest.mark.parametrize("text, phrase", [
    ("미나의 낡은 코트가 exit 표지판 아래에서 젖는다.", "미나의 낡은 코트가 exit 표지판 아래에"),
    ("미나의 코트.", "미나의 코트"),
])
def test_the_quoted_phrase_of_a_korean_genitive_is_the_name_and_twenty_characters_after_its_mark(text, phrase):
    assert g.said_garments(text, PEOPLE) == [("C_MINA", "coat", phrase)]
