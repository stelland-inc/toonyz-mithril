"""RC4 SA-P4 P4-C-7c-3: the calibration script verifies a direction that opened on the previous episode (owner decisions
U-11 and Q-E). ``verify`` replays it with its stored opening (``rc3_state_review.opening_of``), and one whose opening
cannot be read in full is unverified as ``opening_invalid``. Offline: the in-memory Firestore only (``get_db`` refused),
and the directions are staged by C-7c-2's real ``stage_scenes``."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_review as rs
from scripts import rc4_continuity_calibrate as cli
from tests import test_rc3_state_review_enforcement as enf
from tests.test_rc3_staging_v4_opening import SECOND, _reply
from tests.test_rc3_state_review_opening import Opened, _answer, _running, _zone_item_direction
from tests.test_rc3_state_v2_episode_carry import SAME_PLACE_NOW
from tests.test_rc4_continuity_calibrate_script import db, env, offline, put, run_cli, store  # noqa: F401


@pytest.fixture(scope="module")
def answered():
    """An opened direction whose opening scene's zone item the owner kept: one label, the answer stored."""
    def build():
        direction, item = _zone_item_direction()
        record, fields = _answer(direction, direction.doc, item, "keep_inherited")
        return direction, {**direction.doc, **fields}, [record]

    return enf._with_readers(build)


def test_an_answered_opened_direction_verifies_and_gives_its_label(answered):
    direction, doc, answers = answered
    assert cli.candidate_labels(doc, "p", "r", "d", "sandbox")  # it has a label to verify
    assert cli.verify(doc, direction.run, answers) is None


@pytest.mark.parametrize("case", ["a tampered exit", "a malformed map", "a summary release that is not the record's",
                                  "a summary with an extra dropped ID", "an ok summary with no record"])
def test_an_opening_that_cannot_be_read_in_full_is_unverified_as_opening_invalid(answered, case):
    direction, doc, answers = answered
    tampered = copy.deepcopy(doc)
    record, part = tampered[rs.OPENING_KEY], tampered["stateValidationSummary"]["opening"]
    if case == "a tampered exit":
        record["exit"]["stateModel"] = "v1"
    elif case == "a malformed map":
        record["idMap"] = {"C_HOST_PRESENT": 3}
    elif case == "a summary release that is not the record's":
        part["release"] = "positions"
    elif case == "a summary with an extra dropped ID":
        part["dropped"] = [*part["dropped"], {"kind": "character", "id": "C_NOBODY", "reason": "unmapped"}]
    else:
        tampered.pop(rs.OPENING_KEY)
    assert cli.verify(tampered, direction.run, answers) == "opening_invalid"


def test_without_its_opening_an_opened_direction_never_verifies(answered):
    direction, doc, answers = answered
    stripped = copy.deepcopy(doc)
    stripped.pop(rs.OPENING_KEY)
    stripped["stateValidationSummary"].pop("opening")
    assert cli.verify(stripped, direction.run, answers) == (
        "replay_refused (S01_NEXT: only the first main-timeline scene opens on the episode opening)")


def test_a_direction_with_no_opening_verifies_as_before():
    direction = enf._with_readers(lambda: Opened([SAME_PLACE_NOW, SECOND], {
        "S01_NEXT": [_reply(), _reply()], "S02_NEXT": [_reply("S02_NEXT"), _reply("S02_NEXT")]}, None))
    assert cli.verify(direction.doc, direction.run, []) is None


def test_a_rebuild_dry_run_verifies_an_opened_direction_and_reports_an_invalid_one(answered, env, db, store,  # noqa: F811
                                                                                   capsys):
    direction, doc, answers = answered
    put(db, direction, (doc, answers), direction_id="d1")
    broken = copy.deepcopy(doc)
    broken[rs.OPENING_KEY] = {**doc[rs.OPENING_KEY], "idMap": {"C_HOST_PRESENT": 3}}
    put(db, direction, (broken, answers), direction_id="d2")
    assert run_cli(store, env, "rebuild") == cli.OK
    out = capsys.readouterr().out
    assert "directions: 2 v4, 1 verified, 0 without labels, 1 unverified" in out
    assert "  unverified: projects/p/rc3Runs/r/directions/d2: opening_invalid\n" in out
    assert db.writes == 0


def test_an_unanswered_opened_direction_gives_no_label_and_is_not_verified(env, db, store, capsys):  # noqa: F811
    """E3-11 unchanged: an opened direction no owner answered gives no label, so it is neither verified nor read."""
    direction = enf._with_readers(_running)
    put(db, direction, (direction.doc, []), direction_id="d1")
    assert run_cli(store, env, "rebuild") == cli.OK
    assert "directions: 1 v4, 0 verified, 1 without labels, 0 unverified" in capsys.readouterr().out
