"""#1105 step 3: the final-approval writes of ``Rc3RunService`` (D12) on the in-process Firestore of the Bible tests.

Proved: records are append-only and ``supersedes`` names the newest record; the head's ``current`` is the newest
approval (None after a withdrawal); both times are ``datetime`` (stored as Timestamps); ``finalVideoUrl`` is written
only when every part ``0 … n-1`` has a current approval whose source matches, to part 0's cut; a withdrawal deletes it;
heads past the part count are ignored; a failed write leaves nothing partial.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from google.cloud import firestore

from app.core.rc3_workflow import ApprovalRefusedError
from app.services.firestore import Rc3RunService
from tests.rc3_bible_fake_firestore import FakeFirestore, FakeTransaction

P = "projects/p1"
WHO = {"id": "u1", "name": "Rafi"}


class UpdatingTransaction(FakeTransaction):
    """The Bible fake stages ``create`` and ``set`` only; the final approval also ``update``s the project doc."""

    def update(self, ref, data):
        self._stage("update", ref, data)

    async def _commit(self):
        written = [w for w in self.writes if w[0] == "update"]
        self.writes = [w for w in self.writes if w[0] != "update"]
        for _op, path, data in written:
            merged = dict(self.db.docs.get(path, {}))
            for key, value in data.items():
                if value is firestore.DELETE_FIELD:
                    merged.pop(key, None)
                else:
                    merged[key] = value
            self.writes.append(("set", path, merged))
        return await super()._commit()


class Db(FakeFirestore):
    def transaction(self, max_attempts: int = 5):
        return UpdatingTransaction(self, max_attempts)


def service(docs=None) -> tuple[Rc3RunService, Db]:
    db = Db({P: {"ownerId": "u1", "finalVideoUrl": "legacy.mp4"}, **(docs or {})})
    svc = Rc3RunService.__new__(Rc3RunService)
    svc.db = db
    return svc, db


def record(part: int = 0, url: str | None = None) -> dict:
    return {
        "cut": {"runId": "r", "cutId": f"c{part}", "videoKey": f"k{part}", "videoUrl": url or f"https://x/{part}.mp4"},
        "cutMadeAt": datetime(2026, 12, 11, 1, 0),
        "pins": [{"kind": "script", "id": "r", "pin": "d"}],
        "pinsHash": "h",
        "approvedBy": WHO,
        "codes": [],
        "reason": None,
        "reasonFrom": None,
    }


def run(coro):
    return asyncio.run(coro)


def approve(svc, part, n, current=None, rec=None):
    return run(svc.write_final_approval("p1", part, rec or record(part), n, current or {i: True for i in range(n)}))


def test_first_approval_writes_record_head_and_times_as_datetime():
    svc, db = service()
    out = approve(svc, 0, 2)
    head = db.docs[f"{P}/rc3FinalApprovals/part_0"]
    stored = db.docs[f"{P}/rc3FinalApprovals/part_0/records/{out['recordId']}"]
    assert head["currentRecordId"] == out["recordId"] and head["partIndex"] == 0
    assert head["current"] == stored and stored["kind"] == "approve" and stored["supersedes"] is None
    assert isinstance(stored["approvedAt"], datetime) and isinstance(head["updatedAt"], datetime)


def test_records_are_append_only_and_supersede_the_newest():
    svc, db = service()
    first = approve(svc, 0, 1)
    second = approve(svc, 0, 1, rec=record(0, "https://x/new.mp4"))
    assert second["supersedes"] == first["recordId"]
    records = [p for p in db.docs if "/records/" in p]
    assert len(records) == 2
    assert db.docs[f"{P}/rc3FinalApprovals/part_0"]["current"]["cut"]["videoUrl"] == "https://x/new.mp4"
    assert db.docs[f"{P}/rc3FinalApprovals/part_0/records/{first['recordId']}"]["kind"] == "approve"


def test_a_two_part_project_gets_its_video_only_when_both_parts_are_approved():
    svc, db = service()
    approve(svc, 1, 2)
    assert db.docs[P]["finalVideoUrl"] == "legacy.mp4"  # R1: an old value survives an approval that doesn't complete
    approve(svc, 0, 2, rec=record(0, "https://x/part0.mp4"))
    assert db.docs[P]["finalVideoUrl"] == "https://x/part0.mp4"  # part 1's cut names the project video


def test_a_part_whose_source_is_outdated_does_not_complete_the_set():
    svc, db = service()
    approve(svc, 1, 2)
    approve(svc, 0, 2, current={0: True, 1: False})
    assert db.docs[P]["finalVideoUrl"] == "legacy.mp4"


def test_heads_past_the_part_count_are_ignored():
    svc, db = service({f"{P}/rc3FinalApprovals/part_5": {"partIndex": 5, "current": None}})
    approve(svc, 0, 1)
    assert db.docs[P]["finalVideoUrl"] == "https://x/0.mp4"


def test_withdraw_clears_current_deletes_the_video_and_keeps_history():
    svc, db = service()
    first = approve(svc, 0, 1)
    out = run(svc.withdraw_final_approval("p1", 0, WHO))
    head = db.docs[f"{P}/rc3FinalApprovals/part_0"]
    assert head["current"] is None and head["currentRecordId"] == out["recordId"]
    assert out["kind"] == "withdraw" and out["supersedes"] == first["recordId"]
    assert isinstance(out["withdrawnAt"], datetime)
    assert "finalVideoUrl" not in db.docs[P]
    assert f"{P}/rc3FinalApprovals/part_0/records/{first['recordId']}" in db.docs
    again = approve(svc, 0, 1)
    assert again["supersedes"] == out["recordId"]


def test_withdraw_without_an_approval_is_refused():
    svc, db = service()
    with pytest.raises(ApprovalRefusedError) as raised:
        run(svc.withdraw_final_approval("p1", 0, WHO))
    assert raised.value.code == "no_approval"
    assert db.docs[P]["finalVideoUrl"] == "legacy.mp4"


def test_a_failed_write_leaves_nothing_partial():
    svc, db = service()
    db.fail_on_write = 2
    with pytest.raises(RuntimeError):
        approve(svc, 0, 1)
    assert not [p for p in db.docs if "rc3FinalApprovals" in p]
    assert db.docs[P]["finalVideoUrl"] == "legacy.mp4"
