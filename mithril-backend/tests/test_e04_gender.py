"""GD-2 (coordinator decision CD-76 b): E-04's storyboard look states the approved gender (C4) in C-06's words.

With ``rc3_step3_planning_enabled`` on, the storyboard (05) is sent each approved ID's look in the words of C-06's LOOK
line (``rc4_approved_look.body``), so an approved gender comes first, as its one English word, next to the age; it is
layered as every field (CD-71); a hidden face keeps it; a look of nothing but a gender is no look (C-06's
``gender_only`` rule, on what the storyboard is sent). Direction and staging state behaviour and the outfit, never a
look, so never the gender. With the switch off, or for a record without a gender, everything is the base's
(``tests/test_e04_gender_off_baseline.py``).

The product check (CD-71's principle): for one record with an approved gender, the storyboard line, the keyframe LOOK
line (C-06) and the sheet look (C-12) say the same gender word, in the same place.

The packages are real: built through the entry point from the Step 3 store (QA-S1 episode 1; ``tests/rc4_e04_support``
and C4's ``tests/test_identity_gender`` episodes). Offline and $0.
"""

from __future__ import annotations

import json

import pytest

from app.core import rc3_step3_planning as P
from app.core import rc4_approved_look as L
from app.core import rc4_sheet_from_record as S
from tests import rc4_e04_support as w
from tests import test_identity_gender as c4
from tests import test_rc4_e04_planning_off_baseline as base
from tests.test_e04_gender_off_baseline import SCRIPT, world_package
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc4_render_c06_approved_look import script as c06_script

ON = ("rc3_step3_planning_enabled",)


def _look(built, script_id="C_HAYUN", scene="SC1", hidden=False):
    return P.look_of(built, script_id, scene, hidden)


def _with_age(built, age="early 20s"):
    key = built["lookup"]["C_HAYUN"]["recordKey"]
    built["entries"][key]["facts"]["shared.apparentAge"] = {"ko": "20대 초반", "en": age}
    return built


# --- the product check: one record, three places, one word -----------------------------------------------------------


def test_the_storyboard_the_keyframe_and_the_sheet_say_the_same_gender_word():
    built = _with_age(c4.package("female", "P0001"))
    block, part = P.storyboard_block(built, c06_script("P0001"))
    storyboard = next(p["look"] for s in block["scenes"] for p in s["people"] if p["ids"] == ["C_HAYUN"])
    c06, _ = L.look_of(built, "C_HAYUN", "SC1")
    keyframe = L.line("C_HAYUN", c06)
    sheet = S.look_of(built, "C_HAYUN")[0]["text"]
    assert storyboard.startswith("female; age early 20s; hair black")
    assert keyframe == f"C_HAYUN: {storyboard}."  # the keyframe's LOOK line: the storyboard's words exactly
    assert sheet.startswith("female; age early 20s; hair black")
    for words in (storyboard, keyframe.split(": ", 1)[1], sheet):
        assert words.split("; ")[0] == "female" and "male" not in words.replace("female", "")
    assert part["sent"] == [{"scene": "SC1", "id": "C_HAYUN"}] and "female" not in json.dumps(part)


# --- what the storyboard is sent ---------------------------------------------------------------------------------------


def test_the_gender_comes_first_next_to_the_age():
    look, why, notes = _look(_with_age(c4.package("female", "P0001")))
    assert why is None and notes == []
    assert look["look"].startswith("female; age early 20s; hair ")


@pytest.mark.parametrize("name", ["female", "veiled", "blind", "state_only"])
def test_the_storyboard_look_is_c06_s_body_for_every_gendered_episode(name):
    built = c4.package(name, "P0001")
    for script_id in ("C_HAYUN", *(("C_HAYUN_BLIND",) if name == "blind" else ())):
        look, why, _ = _look(built, script_id)
        assert why is None
        assert look["look"] == L.body(L.look_of(built, script_id, "SC1")[0], costume=True)


def test_a_hidden_face_keeps_the_gender():
    for built, hidden in ((c4.package("female", "P0001"), True), (c4.package("veiled", "P0001"), False)):
        look, why, _ = _look(built, hidden=hidden)
        assert why is None and look["look"].startswith("female; hair black")
        assert "eyes" not in look["look"] and "scar" not in look["look"]


def test_the_gender_is_layered_as_every_field():
    assert _look(c4.package("blind", "P0001"), "C_HAYUN_BLIND")[0]["look"].startswith("male; hair black")
    assert _look(c4.package("blind", "P0001"))[0]["look"].startswith("female; hair black")
    # A suggestion on the by-ID state leaves the gender unstated there: never the shared one in its place.
    assert _look(c4.package("blind_open", "P0001"), "C_HAYUN_BLIND")[0]["look"].startswith("hair black")
    assert _look(c4.package("state_only", "P0001"))[0]["look"].startswith("male; hair black")


@pytest.mark.parametrize("name", ["pending", "suggested"])
def test_a_gender_that_does_not_count_is_never_said(name):
    look, why, _ = _look(c4.package(name, "P0001"))
    assert why is None and look["look"].startswith("hair black") and "male" not in look["look"]


@pytest.mark.parametrize("name,hidden", [("gender_only", False), ("gender_only", True), ("gender_face", False)])
def test_a_look_of_nothing_but_a_gender_is_no_look(name, hidden):
    assert _look(c4.package(name, "P0001"), hidden=hidden) == (None, P.NO_FACTS, [])


def test_a_gender_and_face_words_with_the_face_shown_is_a_look():
    look, why, _ = _look(c4.package("gender_face", "P0001"), hidden=False)  # the rule hides it: no look
    assert look is None and why == P.NO_FACTS
    built = c4.package("gender_face", "P0001")
    for scene in built["scenes"].values():
        for member in scene.get("cast") or []:
            member.pop("visibility", None)
    look, why, _ = _look(built)
    assert why is None and look["look"] == "female; eyes dark brown"


def test_a_gender_and_an_outfit_the_scene_changes_is_no_look_but_with_the_outfit_shown_it_is():
    built = world_package("gender_costume")
    assert P.look_of(built, "C_HAYUN", "E4_S2", False) == (None, P.NO_FACTS, [{"reason": P.CHANGES_IN_SCENE}])
    look, why, notes = P.look_of(built, "C_HAYUN", "E4_S1", False)
    assert why is None and notes == [] and look == {"look": "female; wearing a navy school uniform"}


def test_the_gender_counts_toward_the_look_s_bound():
    """The gender's words are part of the look, bounded with it (too long is left out whole, never cut)."""
    said = _look(c4.package("female", "P0001"))[0]["look"]
    longest = "x" * (P.MOST_LOOK_CHARS - len(said) - len("; skin "))

    def with_skin(name, text):
        built = c4.package(name, "P0001")
        built["entries"][built["lookup"]["C_HAYUN"]["recordKey"]]["facts"]["shared.skin"] = {"en": text}
        return _look(built)

    assert len(with_skin("female", longest)[0]["look"]) == P.MOST_LOOK_CHARS
    assert with_skin("female", longest + "x") == (None, P.TOO_LONG, [])
    assert with_skin("pending", longest + "x")[1] is None  # the same look without the gender's words fits


# --- Direction and staging never say it ---------------------------------------------------------------------------------


def test_direction_and_staging_blocks_never_carry_the_gender():
    built, plain = world_package("female"), world_package("main")
    assert P.direction_block(built, SCRIPT) == P.direction_block(plain, SCRIPT)
    assert P.outfits_block(built, SCRIPT) == P.outfits_block(plain, SCRIPT)
    assert "female" not in json.dumps([P.direction_block(built, SCRIPT), P.outfits_block(built, SCRIPT)])


# --- the jobs ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_the_storyboard_job_is_sent_the_gender_first_and_nothing_else_moves(monkeypatch):
    _, plain = await base.storyboard_requests(monkeypatch, "storyboard_records_on", on=ON)
    _, job = await base.storyboard_requests(monkeypatch, "storyboard_records_on", on=ON, world="female")
    user, before = json.loads(job.sent[0]["user"]), json.loads(plain.sent[0]["user"])
    assert [(s["scene_id"], p["ids"], p["look"]) for s in user[P.STORYBOARD_FIELD]["scenes"] for p in s["people"]] == [
        ("E4_S1", ["C_HAYUN"], "female; hair black; wearing a navy school uniform"),
        ("E4_S1", ["C_MIRA"], "female; wearing a green apron"),
        ("E4_S2", ["C_HAYUN"], "female; hair black")]  # CD-66: the scene changes her outfit; the gender stays
    assert {k: v for k, v in user.items() if k != P.STORYBOARD_FIELD} == {
        k: v for k, v in before.items() if k != P.STORYBOARD_FIELD}
    assert job.sent[0]["system"] == plain.sent[0]["system"]
    record = next(x["step3Planning"] for x in job.runs.writes if "step3Planning" in x)
    assert record["storyboard"]["sent"] == [{"scene": "E4_S1", "id": "C_HAYUN"}, {"scene": "E4_S1", "id": "C_MIRA"}, {"scene": "E4_S2", "id": "C_HAYUN"}]
    assert "female" not in json.dumps(record)


@pytest.mark.asyncio
async def test_on_direction_and_staging_requests_never_carry_the_gender(env, monkeypatch):  # noqa: F811
    _, job = await base.direction_requests(env, monkeypatch, "v4_records_on", on=ON, world="female")
    assert job.sent and not any("female" in x["user"] or "female" in x["system"] for x in job.sent)
