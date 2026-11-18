"""RC4 E4c (owner decisions U-E4c-1 to U-E4c-7, 2026-11-18): the read-only continuity rules route for the admin tab.
Admins only, v4-gated, never writes; the record is shown as stored or reported missing / invalid (never repaired); the
demotable rules with their stage and stored aggregate, the always-gating rules by ID, and the history without labels,
operator names, digests or project IDs. Offline and $0: the run service is a fake."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.core import rc3_continuity_calibration as cal
from app.services import firestore as fs

ADMIN = SimpleNamespace(uid="admin-1", role="admin")
AT = "2026-11-18T05:00:00+00:00"
RECORD = {
    "version": 1, "revision": 2, "updatedAt": AT,
    "rules": {
        "CT25": {"stage": "S1", "since": AT, "by": {"uid": "owner-1", "via": "script"}, "reason": cal.DEMOTION_REASON,
                 "evidence": {"labelled": 20, "accepted": 5, "rate": 0.25}},
        "CT07": {"stage": "S2", "since": AT, "by": {"uid": "owner-1", "via": "script"},
                 "reason": "returned by the owner after review", "evidence": None, "countFrom": AT},
    },
}
AGGREGATES = {
    "CT25": {"ruleId": "CT25", "labelled": 20, "falseAlarms": 5, "rate": 0.25, "readyFor": "S1",
             "sources": {"production": 0, "sandbox": 20, "synthetic": 1}, "countFrom": None, "labelsDigest": "secret-ish"},
}
HISTORY = [
    {"revision": 2, "at": AT, "by": {"uid": "owner-1", "via": "script"}, "operator": "someone-local",
     "command": "return-to-s2", "changes": [{"rule": "CT07", "from": "S1", "to": "S2", "evidence": {"x": 1}}],
     "labelsDigest": "d", "previousRecordDigest": "p"},
    {"revision": 1, "at": "2026-11-17T05:00:00+00:00", "by": {"uid": "owner-1", "via": "script"}, "operator": "x",
     "command": "rebuild", "changes": [{"rule": "CT25", "from": "S2", "to": "S1"}, {"rule": "CT07", "from": "S2", "to": "S1"}],
     "labelsDigest": "d", "previousRecordDigest": None},
]


class FakeService:
    """The run service's three reads; every write raises, and every call is recorded."""

    def __init__(self, record=None, aggregates=None, history=None):
        self.record, self.aggregates, self.history = record, aggregates or {}, history or []
        self.calls: list[str] = []

    async def get_continuity_enforcement(self):
        self.calls.append("record")
        return copy.deepcopy(self.record)

    async def list_continuity_aggregates(self):
        self.calls.append("aggregates")
        return copy.deepcopy(self.aggregates)

    async def list_continuity_history(self, limit=20):
        self.calls.append(f"history:{limit}")
        return copy.deepcopy(self.history[:limit])

    def __getattr__(self, name):  # any other method, a write included, is refused
        raise AssertionError(f"the continuity rules route called {name}")


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_constrained_staging_v4_enabled", True)
    holder = SimpleNamespace(service=FakeService())
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: holder.service)
    return holder


async def call(env, user=ADMIN, **stored):
    env.service = FakeService(**stored)
    return await route.rc3_continuity_rules(user)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["user", None, "", "Admin"])
async def test_only_an_admin_may_read_it(env, role):
    with pytest.raises(HTTPException) as refused:
        await call(env, SimpleNamespace(uid="u", role=role))
    assert refused.value.status_code == 403 and refused.value.detail["code"] == "forbidden"
    assert env.service.calls == []


@pytest.mark.asyncio
async def test_it_exists_only_where_v4_is_on(env, monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_constrained_staging_v4_enabled", False)
    with pytest.raises(HTTPException) as refused:
        await call(env)
    assert refused.value.status_code == 404 and refused.value.detail["code"] == "not_found"
    assert env.service.calls == []


@pytest.mark.asyncio
async def test_with_no_record_every_demotable_rule_needs_an_answer(env):
    out = await call(env)
    assert out["record"] == {"status": "missing", "revision": None, "updatedAt": None}
    # 18 demotable rules (the scope review said 19: a counting slip, corrected in the implementation report).
    assert [r["ruleId"] for r in out["rules"]] == sorted(cal.DEMOTABLE) and len(out["rules"]) == 18
    assert all(r["stage"] == "S2" and r["aggregate"] is None and r["since"] is None for r in out["rules"])
    assert out["alwaysGating"] == sorted(cal.NEVER_DEMOTED) and not set(out["alwaysGating"]) & cal.DEMOTABLE
    assert out["threshold"] == {"rate": 0.2, "strictlyAbove": True, "minLabels": 20}
    assert out["history"] == [] and out["lastChange"] is None
    assert env.service.calls == ["record", "aggregates", "history:20"]


@pytest.mark.asyncio
async def test_a_valid_record_is_shown_as_stored_with_its_aggregates(env):
    out = await call(env, record=RECORD, aggregates=AGGREGATES, history=HISTORY)
    rules = {r["ruleId"]: r for r in out["rules"]}
    assert out["record"] == {"status": "ok", "revision": 2, "updatedAt": AT}
    assert rules["CT25"]["stage"] == "S1" and rules["CT25"]["reason"] == cal.DEMOTION_REASON and rules["CT25"]["since"] == AT
    assert rules["CT07"]["stage"] == "S2" and rules["CT07"]["countFrom"] == AT
    assert {k for k, r in rules.items() if r["stage"] == "S1"} == {"CT25"}
    assert rules["CT25"]["aggregate"] == {"labelled": 20, "falseAlarms": 5, "rate": 0.25, "readyFor": "S1",
                                          "sources": {"production": 0, "sandbox": 20, "synthetic": 1}, "countFrom": None}
    assert rules["CT07"]["aggregate"] is None
    assert out["lastChange"] == AT


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", [
    {**RECORD, "version": 2},
    {**RECORD, "rules": {"ZONE_UNMAPPED": {**RECORD["rules"]["CT25"]}}},  # a rule that can never be demoted, at S1
    {**RECORD, "revision": 0},
    {**RECORD, "extra": True},
    "not a record",
])
async def test_an_invalid_record_is_reported_never_passed_through(env, broken):
    out = await call(env, record=broken, aggregates=AGGREGATES)
    assert out["record"]["status"] == "invalid" and out["record"]["updatedAt"] is None
    assert all(r["stage"] == "S2" and r["since"] is None and r["reason"] is None for r in out["rules"])
    stored = broken.get("revision") if isinstance(broken, dict) else None
    assert out["record"]["revision"] == (stored if isinstance(stored, int) else None)


@pytest.mark.asyncio
async def test_the_history_is_newest_first_capped_and_carries_only_the_listed_fields(env):
    many = [{**HISTORY[1], "revision": n, "at": f"2026-11-{n:02d}T00:00:00+00:00"} for n in range(30, 5, -1)]
    out = await call(env, record=RECORD, history=many)
    assert [h["revision"] for h in out["history"]] == list(range(30, 10, -1))  # 20, newest first, as read
    out = await call(env, record=RECORD, history=HISTORY)
    assert out["history"][0] == {"revision": 2, "at": AT, "command": "return-to-s2", "by": {"uid": "owner-1"},
                                 "changes": [{"rule": "CT07", "from": "S1", "to": "S2"}]}
    text = repr(out)
    for hidden in ("someone-local", "labelsDigest", "previousRecordDigest", "secret-ish", "evidence", "projectId"):
        assert hidden not in text, hidden


@pytest.mark.asyncio
async def test_the_firestore_reader_reads_the_calibration_collection_only():
    class Snap:
        def __init__(self, id_, data):
            self.id, self._data = id_, data

        def to_dict(self):
            return self._data

    seen = []

    class Collection:
        def __init__(self, name):
            seen.append(name)

        async def stream(self):
            for snap in (Snap("CT25", AGGREGATES["CT25"]), Snap("CT07", None)):
                yield snap

    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = SimpleNamespace(collection=Collection)
    assert await service.list_continuity_aggregates() == {"CT25": AGGREGATES["CT25"], "CT07": {}}
    assert seen == [fs.CONTINUITY_CALIBRATION] == ["continuityCalibration"]
