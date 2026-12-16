"""RC3 voice list and selection (#1033)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import rc3_voices as rv

PARITY = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_voice_parity.json").read_text(encoding="utf-8")
)


GENDER_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "voice_gender_cases.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", GENDER_CASES, ids=lambda c: c["text"] or "empty")
def test_description_gender_reads_both_languages(case):
    """#1122 R9: the same table as src/lib/rc3/voices.test.ts."""
    assert rv.description_gender(case["text"]) == case["gender"]


def test_list_is_six_female_six_male_and_one_narrator():
    voices = rv.load_voices()
    assert len(voices) == 13
    assert len({v["id"] for v in voices}) == 13
    chars = rv.character_voices()
    assert [sum(v["gender"] == g for v in chars) for g in ("female", "male")] == [6, 6]
    assert [v["id"] for v in voices if v["narrator"]] == [rv.NARRATOR_VOICE_ID]
    assert {v["group"] for v in voices} == {"young", "middle", "older"}


@pytest.mark.parametrize("case", PARITY["automatic"], ids=lambda c: f"{c['id']}|{c['gender']}")
def test_automatic_voice_matches_the_shared_fixture(case):
    assert rv.automatic_voice(case["id"], case["gender"]) == case["voiceId"]


def test_automatic_voice_never_returns_the_narrator_and_respects_gender():
    by_id = {v["id"]: v for v in rv.load_voices()}
    for i in range(300):
        for gender in (None, "female", "male"):
            voice = by_id[rv.automatic_voice(f"C_X{i}_PRESENT", gender)]
            assert not voice["narrator"]
            if gender:
                assert voice["gender"] == gender


@pytest.mark.parametrize("case", PARITY["descriptionGender"], ids=lambda c: c["text"][:12] or "<empty>")
def test_description_gender_matches_the_shared_fixture(case):
    assert rv.description_gender(case["text"]) == case["gender"]


def test_description_gender_cases():
    assert rv.description_gender("20대 여성") == "female"
    assert rv.description_gender("소년") == "male"
    assert rv.description_gender("여성과 남자") is None  # both sides
    assert rv.description_gender("매니저") is None
    assert rv.description_gender(None) is None


def test_resolve_voice_order_pick_then_gender_then_description():
    pick = rv.character_voices("male")[0]["id"]
    assert rv.resolve_voice("C_A_PRESENT", {"C_A_PRESENT": pick}, gender="female") == pick
    # glossary gender wins over the description
    got = rv.resolve_voice("C_A_PRESENT", None, gender="male", description="여성")
    assert got == rv.automatic_voice("C_A_PRESENT", "male")
    # unknown glossary gender: the description decides
    got = rv.resolve_voice("C_A_PRESENT", None, gender=None, description="여성")
    assert got == rv.automatic_voice("C_A_PRESENT", "female")
    assert rv.resolve_voice("C_A_PRESENT") == rv.automatic_voice("C_A_PRESENT")


def test_resolve_voice_ignores_stale_and_narrator_picks():
    auto = rv.automatic_voice("C_A_PRESENT")
    assert rv.resolve_voice("C_A_PRESENT", {"C_A_PRESENT": "gone"}) == auto
    assert rv.resolve_voice("C_A_PRESENT", {"C_A_PRESENT": rv.NARRATOR_VOICE_ID}) == auto
    assert rv.resolve_voice("C_A_PRESENT", {"C_B_PRESENT": rv.character_voices()[0]["id"]}) == auto


# --- health check (R8) ---


def _checked(handler):
    import asyncio

    import httpx

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await rv.check_rc3_voices("key", client)

    return asyncio.run(run())


def _voice_id(request) -> str:
    return request.url.path.rsplit("/", 1)[-1]


def test_check_reports_nothing_when_all_voices_are_healthy():
    import httpx

    def handler(request):
        assert request.headers["xi-api-key"] == "key"
        return httpx.Response(200, json={"voice_id": _voice_id(request)})

    assert _checked(handler) == []


def test_check_flags_missing_redirected_and_disabled_voices():
    import httpx

    voices = rv.load_voices()
    missing, redirected, disabled, errored = (v["id"] for v in voices[:4])

    def handler(request):
        vid = _voice_id(request)
        if vid == missing:
            return httpx.Response(404, json={})
        if vid == redirected:
            return httpx.Response(200, json={"voice_id": "other"})
        if vid == disabled:
            return httpx.Response(200, json={"voice_id": vid, "disable_at_unix": 1798675200})
        if vid == errored:
            return httpx.Response(500, json={})
        return httpx.Response(200, json={"voice_id": vid})

    problems = _checked(handler)
    assert len(problems) == 4
    assert "missing" in problems[0] and "redirects to other" in problems[1]
    assert "1798675200" in problems[2] and "HTTP 500" in problems[3]


def test_check_does_not_raise_on_a_network_error():
    import httpx

    def handler(request):
        raise httpx.ConnectError("down")

    problems = _checked(handler)
    assert len(problems) == 13 and all("check failed" in p for p in problems)
