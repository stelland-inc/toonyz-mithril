"""RC4 SA-P4 N2-1a-1: condition facet keys and their write policy (Q7-f D1-D3; N2-1a D-B, D-C, D-D, D-F; T-1 to T-5).

``story_state.condition_key`` is ``cond:`` and the condition's normalized text (NFKC, ``strip()``, trailing periods,
``lower()``, collapsed whitespace, in that order; over 64 code points: 55 of them, "~" and 8 hex digits of the text's
SHA-256). ``condition_text`` picks the text a condition's identity comes from, ``is_canonical_condition_key`` checks a
key's format, ``new_condition_key_problem`` is the policy for new writes and ``is_healing`` reads a clearing fact as
the resolver does. Pure and offline; nothing that existed in ``story_state`` changes."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import story_state as ss

BACKEND = Path(__file__).resolve().parents[1]
KOREAN_LONG = "왼팔에 깊게 베인 상처가 있고 붕대를 감았으며 며칠 동안 움직이기 힘들다고 원작에 쓰여 있다 그리고 더 긴 설명이 이어진다"
SAMPLES = ["Left arm cut.", "a cut on the left arm", "부러진 오른쪽 다리.", "x" * 65, "a" * 100, KOREAN_LONG, "heal:unresolved",
           "ＬＥＦＴ　ＡＲＭ", "İstanbul burn", "ﬁnger lost"]


# --- normalization (D-C, T-1 to T-3) -------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "normalized"), [
    ("Left arm cut.", "left arm cut"),
    ("  left   arm  cut  ", "left arm cut"),
    ("LEFT ARM CUT", "left arm cut"),
    ("ＬＥＦＴ　ＡＲＭ　ＣＵＴ", "left arm cut"),  # full width and an ideographic space, by NFKC
    ("left arm cut..", "left arm cut"),  # every trailing period
    ("left arm cut . ", "left arm cut"),
    ("cut. .", "cut."),  # T-1: the literal order strips the periods before whitespace is collapsed
    ("cut。", "cut。"),  # T-2: an ideographic full stop is not a period
    ("cut．", "cut"),  # a full-width period is one after NFKC
    ("dizzy…", "dizzy"),  # NFKC makes the ellipsis three periods
    ("  Cut  arm  ", "cut arm"),  # non-breaking spaces
    ("cut\tarm\n", "cut arm"),
    ("İ", "i̇"),  # lower(), not casefold(): a combining dot stays
    ("Straße", "straße"),  # lower(), not casefold(): "ß" is not "ss"
    ("ǅ", "dž"),
    ("Ⅻ scar", "xii scar"),
    ("①", "1"),
    ("ﬁnger lost", "finger lost"),
    ("부러진 오른쪽 다리.", "부러진 오른쪽 다리"),
    ("왼팔 베임", "왼팔 베임"),
    (None, ""),
    ("", ""),
    ("   ", ""),
    ("...", ""),
])
def test_normalization_follows_the_approved_order(text, normalized):
    assert ss.normalize_condition_text(text) == normalized


@pytest.mark.parametrize("text", [3, 1.5, True, b"cut", ["cut"], {"text": "cut"}])
def test_text_that_is_not_a_string_or_none_raises_type_error(text):
    with pytest.raises(TypeError):
        ss.normalize_condition_text(text)
    with pytest.raises(TypeError):
        ss.condition_key(text)


# --- the key (D1, D-C) -----------------------------------------------------------------------------------------------


def test_the_key_is_cond_and_the_normalized_text():
    assert ss.condition_key("Left arm cut.") == "cond:left arm cut"
    assert ss.condition_key("  LEFT  arm cut ") == ss.condition_key("left arm cut") == "cond:left arm cut"
    assert ss.condition_key("a cut on the left arm") == "cond:a cut on the left arm"  # other words: another facet
    assert ss.condition_key("부러진 다리") == "cond:부러진 다리"


@pytest.mark.parametrize("text", ["", "   ", ".", "...", "　.", None])
def test_text_that_normalizes_to_nothing_has_no_key(text):
    with pytest.raises(ValueError):
        ss.condition_key(text)


def test_the_64_code_point_boundary_counts_code_points_not_bytes():
    assert ss.condition_key("x" * 64) == "cond:" + "x" * 64
    assert ss.condition_key("가" * 64) == "cond:" + "가" * 64  # 192 bytes, 64 code points: unchanged
    for long in ("x" * 65, "가" * 65):
        body = ss.condition_key(long)[len("cond:"):]
        assert len(body) == ss.CONDITION_KEY_LIMIT == 64 and body[55] == "~"
        assert body == long[:55] + "~" + hashlib.sha256(long.encode("utf-8")).hexdigest()[:8]


@pytest.mark.parametrize(("text", "suffix"), [("x" * 65, "9537c5fd"), ("a" * 100, "28165978"), (KOREAN_LONG, "f3f74833")])
def test_the_approved_sha256_vectors(text, suffix):
    body = ss.normalize_condition_text(text)
    assert hashlib.sha256(body.encode("utf-8")).hexdigest()[:8] == suffix
    assert ss.condition_key(text) == f"cond:{body[:55]}~{suffix}"


def test_long_texts_that_share_their_first_55_code_points_get_different_keys():
    a = "a deep laceration across the left forearm that needs stitches and a sling for weeks"
    b = "a deep laceration across the left forearm that needs stitches and a cast for weeks"
    assert a[:55] == b[:55] and ss.condition_key(a) != ss.condition_key(b)
    assert ss.condition_key(a)[:-8] == ss.condition_key(b)[:-8]  # only the digest tells them apart


def _keys() -> list[str]:
    return [ss.condition_key(text) for text in SAMPLES]


def test_keys_do_not_depend_on_the_hash_seed():
    here = json.dumps(_keys(), ensure_ascii=False)
    code = ("import json; from tests.test_story_state_condition_key import _keys; "
            "print(json.dumps(_keys(), ensure_ascii=False))")
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed


def test_a_generated_key_is_canonical_and_never_reserved():
    for text in SAMPLES:
        key = ss.condition_key(text)
        assert key.startswith("cond:") and not key.startswith("heal:") and key != ss.UNRESOLVED_HEAL_KEY
        assert ss.is_canonical_condition_key(key) and ss.new_condition_key_problem(key, clearing=False) is None
    assert ss.condition_key("heal:unresolved") == "cond:heal:unresolved"  # the text never escapes its prefix


# --- the format and the write policy (T-4, T-5, D3, D-F) -------------------------------------------------------------


@pytest.mark.parametrize(("key", "canonical"), [
    ("cond:left arm cut", True), ("cond:" + "x" * 64, True), ("cond:부러진 다리", True), ("cond:a:b", True),
    ("injury", True), ("vision", True), ("whole", True),
    ("", False), (None, False), (3, False), ("cond:", False), ("cond:Left", False), ("cond: left", False),
    ("cond:left.", False), ("cond:" + "x" * 65, False), ("heal:unresolved", False), ("heal:x", False),
    ("foo:bar", False), ("Vision", False), (" vision", False), ("vision.", False), ("two  spaces", False),
    ("x" * 65, False),
])
def test_the_canonical_key_format(key, canonical):
    assert ss.is_canonical_condition_key(key) is canonical


def test_a_hashed_key_is_canonical():
    assert ss.is_canonical_condition_key(ss.condition_key("x" * 65))


@pytest.mark.parametrize(("key", "clearing", "problem"), [
    ("heal:unresolved", False, "reserved_key"), ("heal:unresolved", True, "reserved_key"),
    ("heal:anything", True, "reserved_key"),
    ("foo:bar", False, "noncanonical_key"), ("Vision", True, "noncanonical_key"), ("", False, "noncanonical_key"),
    (None, True, "noncanonical_key"), ("cond:Left", False, "noncanonical_key"), ("x" * 65, True, "noncanonical_key"),
    ("injury", False, "legacy_key_refused"),
    ("injury", True, None),  # D-F: healing may still target the legacy facet
    ("vision", True, None),  # an explicit plain key stays healable
    ("vision", False, None),
    ("cond:left arm cut", False, None), ("cond:left arm cut", True, None),
])
def test_the_write_policy(key, clearing, problem):
    assert ss.new_condition_key_problem(key, clearing=clearing) == problem


def test_a_permanent_blindness_on_vision_stays_healable_by_its_exact_key():
    blind = {"entryId": "e1", "projectId": "ep1", "entityId": "C_A", "attribute": "condition", "value": "blind",
             "key": "vision", "permanence": "permanent", "status": "approved", "validFrom": {"sceneId": "S05"}}
    healed = {**blind, "entryId": "e2", "value": "healed", "permanence": None, "origin": "pd",
              "validFrom": {"sceneId": "S09"}}
    assert ss.new_condition_key_problem("vision", clearing=True) is None
    assert ss.is_healing(healed) and ss.resolve([blind, healed], {"ep1": 1}, "ep2") == []


# --- the condition's text (D-B) and the healing predicate ---------------------------------------------------------------


def _condition(value, detail=None, **extra):
    return {"attribute": "condition", "value": value, "detail": detail, **extra}


@pytest.mark.parametrize(("fact", "text"), [
    (_condition("injured", "left arm cut"), "left arm cut"),
    (_condition("Injured.", "left arm cut"), "left arm cut"),
    (_condition("injured", ""), "injured"),
    (_condition("injured", "   "), "injured"),
    (_condition("injured", "."), "injured"),
    (_condition("injured", None), "injured"),
    (_condition("blind", "eyes clouded"), "blind"),  # not the generic injury: its value names it
    (_condition("a scar"), "a scar"),
    ({"attribute": "condition", "value": "injured", "detail": "left eye burned", "entryId": "legacy"}, "left eye burned"),
    ({"attribute": "outfit", "value": None}, ""),  # a missing value gives ""
])
def test_the_condition_text(fact, text):
    assert ss.condition_text(fact) == text


@pytest.mark.parametrize("value", [*sorted(ss.CLEARING), None, "Healed.", " none ", "REPAIRED"])
def test_a_healing_fact_has_no_condition_text_and_no_identity(value):
    fact = _condition(value, "left arm")
    assert ss.is_healing(fact)
    with pytest.raises(ValueError):
        ss.condition_text(fact)


@pytest.mark.parametrize("value", [*sorted(ss.CLEARING), None, "Healed.", " none "])
def test_is_healing_reads_a_clearing_fact_exactly_as_the_resolver_does(value):
    injury = {"entryId": "a", "projectId": "ep1", "entityId": "C_A", "attribute": "condition", "value": "injured",
              "key": "k", "status": "approved", "validFrom": {"sceneId": "S01"}}
    ending = {**injury, "entryId": "b", "value": value, "validFrom": {"sceneId": "S02"}}
    assert ss.is_healing(ending)
    assert ss.resolve([injury, ending], {"ep1": 1}, "ep2") == []  # the resolver clears the facet with it


@pytest.mark.parametrize("fact", [_condition("injured"), _condition("blind"), {"attribute": "outfit", "value": "healed"},
                                  {"attribute": "item_condition", "value": "repaired"}, {"value": "healed"}])
def test_is_healing_is_false_for_anything_else(fact):
    assert not ss.is_healing(fact)


def test_the_constants():
    assert (ss.CONDITION_PREFIX, ss.LEGACY_CONDITION_KEY, ss.UNRESOLVED_HEAL_KEY, ss.CONDITION_KEY_LIMIT) == (
        "cond:", "injury", "heal:unresolved", 64)
    assert ss.normalize({"attribute": "condition", "value": "injured"})["key"] == ss.LEGACY_CONDITION_KEY  # unchanged
