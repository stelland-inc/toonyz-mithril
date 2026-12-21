"""#1105 step 1: the final approval's pure rules (pins, out-of-date rule, reason, project video)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.rc3_final_approval import (
    approval_codes,
    final_approval_changes,
    pins_hash,
    pins_of,
    resolve_reason,
    set_complete,
    to_ms,
)
from app.core.rc3_workflow import ApprovalRefusedError

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_final_approval_cases.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_case(case):
    assert final_approval_changes(case["record"], case["now"]) == case["expect"]


def test_fixture_covers_every_change_kind():
    kinds = {c["kind"] for case in CASES for c in case["expect"]}
    assert kinds == {"cut", "source", "script", "direction", "storyboard", "frame", "shot"}


def test_datetime_and_timestamp_like_times():
    record = dict(CASES[0]["record"], cutMadeAt=datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC))
    now = json.loads(json.dumps(CASES[0]["now"]))
    now["clips"]["A"] = {"drawKeys": ["va1"], "drawnAt": datetime(2026, 12, 10, 10, 0, 1, tzinfo=UTC)}
    assert final_approval_changes(record, now) == [{"kind": "shot", "id": "A"}]


def test_to_ms_naive_is_utc_and_junk_is_none():
    assert to_ms(datetime(1970, 1, 1, 0, 0, 1)) == 1000
    assert to_ms("2026-12-10T10:00:00Z") == to_ms("2026-12-10T19:00:00+09:00")
    assert to_ms("nope") is None and to_ms(None) is None and to_ms("") is None


def test_pins_hash_ignores_order_and_detects_changes():
    pins = pins_of(script="S", direction="D", storyboard="B", frames={"A": "f1", "B": "f2"}, draws={"A": "v1"})
    assert pins_hash(pins) == pins_hash(list(reversed(pins)))
    other = pins_of(script="S", direction="D", storyboard="B", frames={"A": "f1", "B": "f2"}, draws={"A": "v2"})
    assert pins_hash(pins) != pins_hash(other)
    assert [p["kind"] for p in pins] == ["script", "direction", "storyboard", "frame", "frame", "draw"]


def test_approval_codes():
    assert approval_codes(left_out=[], stale_shots=[]) == []
    assert approval_codes(left_out=["A"], stale_shots=[]) == ["shots_left_out"]
    assert approval_codes(left_out=["A"], stale_shots=["B"]) == ["shots_left_out", "clips_stale"]


def test_resolve_reason_no_codes():
    assert resolve_reason([], None, None) == (None, None)
    assert resolve_reason([], None, "  fine by me, shipping it ") == ("fine by me, shipping it", "approval")


def test_resolve_reason_request_wins_over_accept():
    override = {"codes": ["DIALOGUE_LEFT_OUT"], "reason": "accepted earlier on purpose"}
    assert resolve_reason(["shots_left_out"], override, "a fresh reason here") == ("a fresh reason here", "approval")


def test_resolve_reason_accept_covers_left_out_only():
    override = {"codes": ["DIALOGUE_LEFT_OUT"], "reason": "accepted earlier on purpose"}
    assert resolve_reason(["shots_left_out"], override, None) == ("accepted earlier on purpose", "accept")
    with pytest.raises(ApprovalRefusedError) as stale:
        resolve_reason(["shots_left_out", "clips_stale"], override, None)
    assert stale.value.code == "reason_required" and stale.value.errors == ["shots_left_out", "clips_stale"]
    with pytest.raises(ApprovalRefusedError):
        resolve_reason(["clips_stale"], override, None)


def test_resolve_reason_refuses_without_cover_or_with_short_reason():
    with pytest.raises(ApprovalRefusedError):
        resolve_reason(["shots_left_out"], None, None)
    with pytest.raises(ApprovalRefusedError):
        resolve_reason(["shots_left_out"], {"codes": ["LENGTH_OUT_OF_TOLERANCE"], "reason": "long enough reason"}, None)
    with pytest.raises(ApprovalRefusedError):
        resolve_reason(["shots_left_out"], None, "short")
    short_accept = {"codes": ["DIALOGUE_LEFT_OUT"], "reason": "short"}
    with pytest.raises(ApprovalRefusedError):
        resolve_reason(["shots_left_out"], short_accept, None)


def _head(i):
    return {"partIndex": i, "current": {"recordId": f"r{i}"}}


def test_set_complete():
    ok = {0: True, 1: True}
    assert set_complete(2, {0: _head(0), 1: _head(1)}, ok)
    assert not set_complete(0, {}, {})
    assert not set_complete(2, {0: _head(0)}, ok)
    assert not set_complete(2, {0: _head(0), 1: {"partIndex": 1, "current": None}}, ok)  # withdrawn
    assert not set_complete(2, {0: _head(0), 1: _head(1)}, {0: True, 1: False})  # source outdated
    assert not set_complete(2, {0: _head(0), 1: _head(1)}, {0: True})  # unknown source = not current


def test_set_complete_ignores_extra_heads():
    heads = {0: _head(0), 1: _head(1), 2: {"partIndex": 2, "current": None}}
    assert set_complete(2, heads, {0: True, 1: True, 2: False})
