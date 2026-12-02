"""#981 step 4 — RC3 direction route, submit guards and direction service guards."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_direction_jobs as route
from app.models.job import JobStatus, JobType, Rc3DirectionJobSubmitRequest
from app.services import firestore as fs
from app.services.firestore import (
    JobQueueService,
    Rc3DirectionRefused,
    Rc3RunService,
)
from tests import rc3_sheet_pin_support as pin_support

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3DirectionJobSubmitRequest(project_id="p", run_id="r")


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def create_rc3_direction_job(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((request, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(route, "process_rc3_direction_job", t)
    return t


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_direction_job(REQUEST, USER)

    assert response.job_id == "job-1"
    assert queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason, code", [("script_not_approved", 409), ("run_not_found", 404)])
async def test_submit_refusal_maps_to_http_and_queues_nothing(monkeypatch, task, reason, code):
    queue = _RouteQueue(refuse=Rc3DirectionRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_direction_job(REQUEST, USER)

    assert exc.value.status_code == code
    assert task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_DIRECTION, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_direction_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_direction_job_status("j", USER)
    assert exc.value.status_code == 400


# --- JobQueueService.create_rc3_direction_job -------------------------------------------

SCRIPT = {
    "scenes": [
        {
            "scene_id": "SC1",
            "location_ref": "L1",
            "beats": [{"beat_id": "B1", "actor_refs": ["P1"]}],
        }
    ]
}


def _approved_run(**overrides):
    run = {
        "script": SCRIPT,
        "views": {"scriptDigest": "sd"},
        "approval": {"scriptDigest": "sd", "approvedBy": "x"},
        "model": {"provider": "gemini", "model": "m"},
    }
    return {**run, **overrides}


# The script's one place has a linked, drawn background (used by the auto-start tests, #1025).
L1_BACKGROUND = {"id": "bg1", "matchedLocationId": "L1", "angles": [{"imageRef": "https://cdn/l1.png"}]}


class _FakeRuns:
    def __init__(self, run, directions=None, backgrounds=None):
        self.run = run
        self.backgrounds = backgrounds or []
        self.created = []
        self.directions = directions or []
        self.locks = {}

    async def get_run(self, project_id, run_id):
        return self.run

    async def list_character_props(self, project_id):
        return [
            {
                "id": "d1",
                "name": "P1",
                "category": "character",
                "designSheetImageRef": "https://cdn/p1.png",
            }
        ]

    async def list_object_props(self, project_id):
        self.object_reads = getattr(self, "object_reads", 0) + 1
        return [
            {
                "id": "o1",
                "name": "I_ORB",
                "category": "object",
                "designSheetImageRef": "https://cdn/orb.png",
            },
            {
                "id": "o2",
                "name": "Demon Sword",
                "category": "object",
                "designSheetImageRef": "https://cdn/sword.png",
            },
        ]

    async def list_backgrounds(self, project_id):
        return self.backgrounds

    async def create_direction(self, project_id, run_id, direction_id, data):
        self.created.append((project_id, run_id, direction_id, data))

    async def list_directions(self, project_id, run_id):
        return self.directions

    # Same contract as Rc3RunService: create-only claim, False when the lock exists.
    async def claim_auto_start(self, project_id, run_id, key, data):
        if key in self.locks:
            return False
        self.locks[key] = dict(data)
        return True

    async def get_auto_start(self, project_id, run_id, key):
        return self.locks.get(key)

    async def finish_auto_start(self, project_id, run_id, key, job_id, status="started"):
        self.locks[key].update({"jobId": job_id, "status": status})


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


class _FakeIdConverter:
    def __init__(self, glossary=None, fail=False, story=None):
        self.glossary = glossary
        self.fail = fail
        self.story = story or {}  # audit RC3-03: sourceRevision / sourceAppliedAt of the applied story

    async def get_data(self, project_id):
        if self.fail:
            raise RuntimeError("firestore down")
        if self.glossary is None and not self.story:
            return None
        return {**({"glossary": self.glossary} if self.glossary is not None else {}), **self.story}


class _FakeSplits:
    def __init__(self, splits=None):
        self.splits = splits

    async def get_story_splits(self, project_id):
        return self.splits


def _glossary(*item_ids):
    return [{"name": "items", "type": "ITEM", "variants": [{"id": i} for i in item_ids]}]


def _service(
    monkeypatch, run, glossary=None, glossary_fails=False, directions=None, backgrounds=None, story=None, splits=None
):
    runs = _FakeRuns(run, directions, backgrounds)
    monkeypatch.setattr(
        fs, "get_id_converter_service", lambda: _FakeIdConverter(glossary, glossary_fails, story)
    )
    monkeypatch.setattr(fs, "get_story_splits_service", lambda: _FakeSplits(splits))
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)  # no Firestore client needed
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, runs, ref


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "run, reason",
    [
        (None, "run_not_found"),
        (_approved_run(approval=None), "script_not_approved"),
        (_approved_run(approval={"scriptDigest": "old"}), "script_not_approved"),
        (_approved_run(script=None), "script_not_approved"),
        (_approved_run(views={}), "script_not_approved"),
        (_approved_run(checkErrors=["DIALOGUE_SPEAKER_COUNT"]), "script_checks_failed"),
    ],
)
async def test_create_refuses_unapproved_or_stale_script(monkeypatch, run, reason):
    service, runs, ref = _service(monkeypatch, run)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == []


_PART = "나린은 문을 열었다."
_PART_DIGEST = fs.hashlib.sha256(_PART.encode("utf-8")).hexdigest()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source, created, story, splits",
    [
        # Audit RC3-03: the run's story is not the applied one, even with no split loaded.
        ({"sourceRevision": "old", "textDigest": _PART_DIGEST}, None, {"sourceRevision": "new"}, None),
        # Its part text is no longer a current part.
        ({"textDigest": "gone"}, None, {}, {"parts": [{"text": _PART}]}),
        # A run from before revisions were stamped, made before the current story was applied.
        ({"textDigest": "gone"}, datetime(2026, 11, 1, tzinfo=UTC), {"sourceAppliedAt": datetime(2026, 11, 20, tzinfo=UTC)}, None),
    ],
)
async def test_create_refuses_a_script_of_an_earlier_story(monkeypatch, source, created, story, splits):
    run = _approved_run(source=source, createdAt=created)
    service, runs, ref = _service(monkeypatch, run, story=story, splits=splits)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")

    assert exc.value.reason == "script_source_outdated"
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_refusal_names_a_glossary_change(monkeypatch):
    # UX follow-up (21 Nov): when only the glossary changed, the refusal says so instead of "an earlier story".
    from app.core import rc3_source_version as sv

    glossary = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_NARIN"}]}]
    run = _approved_run(source={"sourceRevision": "same", "textDigest": _PART_DIGEST, "glossaryDigest": "earlier"})
    service, runs, ref = _service(
        monkeypatch, run, story={"sourceRevision": "same", "glossary": glossary}, splits={"parts": [{"text": _PART}]}
    )
    assert sv.glossary_digest(glossary) != "earlier"

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")

    assert exc.value.reason == "script_source_outdated"
    assert "glossary" in str(exc.value) and "earlier story" not in str(exc.value)
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_refusal_for_a_story_change_keeps_its_wording(monkeypatch):
    run = _approved_run(source={"sourceRevision": "old", "textDigest": _PART_DIGEST})
    service, _runs, _ref = _service(monkeypatch, run, story={"sourceRevision": "new"}, splits=None)
    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")
    assert "earlier story (story_changed)" in str(exc.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source, story, splits",
    [
        ({"sourceRevision": "same", "textDigest": _PART_DIGEST}, {"sourceRevision": "same"}, {"parts": [{"text": _PART}]}),
        ({"sourceRevision": "same", "textDigest": "x"}, {"sourceRevision": "same"}, None),  # no split loaded
        ({"textDigest": "x"}, {}, None),  # nothing can tell: allowed, as before
    ],
)
async def test_create_allows_a_current_or_uncheckable_script(monkeypatch, source, story, splits):
    service, runs, ref = _service(monkeypatch, _approved_run(source=source), story=story, splits=splits)

    await service.create_rc3_direction_job(REQUEST, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
async def test_create_refusal_names_the_failing_beat(monkeypatch):
    run = _approved_run(
        checkErrors=["DIALOGUE_SPEAKER_COUNT"],
        checkErrorRefs={"DIALOGUE_SPEAKER_COUNT": ["S04_B06"]},
    )
    service, _runs, _ref = _service(monkeypatch, run)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(REQUEST, "u1")

    assert exc.value.reason == "script_checks_failed"
    assert "DIALOGUE_SPEAKER_COUNT (S04_B06)" in str(exc.value)


@pytest.mark.asyncio
async def test_create_snapshots_assets_and_missing_on_a_running_direction(monkeypatch):
    service, runs, ref = _service(monkeypatch, _approved_run())

    job = await service.create_rc3_direction_job(REQUEST, "u1")

    assert job.type == JobType.RC3_DIRECTION and job.rc3_run_id == "r"
    project_id, run_id, direction_id, data = runs.created[0]
    assert (project_id, run_id, direction_id) == ("p", "r", job.id)
    assert data["status"] == "running" and data["approval"] is None
    assert data["scriptDigest"] == "sd"
    assert data["model"] == {"provider": "gemini", "model": "m"}
    assert [a["asset_id"] for a in data["assets"]] == ["CHAR:P1"]
    assert data["missing"] == {"characters": [], "locations": ["L1"]}
    assert ref.docs[0]["rc3_run_id"] == "r"
    # #999: a glossary with no items never reads object props
    assert getattr(runs, "object_reads", 0) == 0


@pytest.mark.asyncio
async def test_create_snapshots_item_assets_and_missing_items(monkeypatch):
    script = {
        "scenes": [
            {
                "scene_id": "SC1",
                "location_ref": "L1",
                "beats": [
                    {"beat_id": "B1", "actor_refs": ["P1"], "source_refs": ["P0001"]},
                    {"beat_id": "B2", "actor_refs": [], "source_refs": ["P0002"]},
                ],
            }
        ]
    }
    run = _approved_run(
        script=script,
        sourceItemRefs={"P0001": ["I_ORB"], "P0002": ["I_SWORD"], "P0099": ["I_CROWN"]},
    )
    service, runs, ref = _service(monkeypatch, run, _glossary("I_ORB", "I_SWORD", "I_CROWN"))

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    assert [a["asset_id"] for a in data["assets"]] == ["CHAR:P1", "ITEM:I_ORB"]
    assert data["assetSources"]["ITEM:I_ORB"]["docId"] == "o1"
    assert data["missing"] == {"characters": [], "locations": ["L1"], "items": ["I_SWORD"]}


@pytest.mark.asyncio
async def test_create_lists_an_item_named_as_an_actor_under_items_not_characters(monkeypatch):
    # IA F-1/F-2 (2026-11-19): the glossary types I_PHONE an ITEM and the script names it as a beat
    # actor; no paragraph tags it, so only the glossary ids the route passes tell it apart.
    script = {"scenes": [{"scene_id": "SC1", "location_ref": "L1", "beats": [
        {"beat_id": "B1", "actor_refs": ["P1", "I_PHONE"], "source_refs": ["P0001"]},
    ]}]}
    run = _approved_run(script=script, sourceItemRefs={"P0001": ["I_ORB"]})
    service, runs, ref = _service(monkeypatch, run, _glossary("I_ORB", "I_PHONE"))

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    assert data["missing"] == {"characters": [], "locations": ["L1"], "items": ["I_PHONE"]}


@pytest.mark.asyncio
async def test_create_offers_a_drawn_glossary_item_no_beat_reaches(monkeypatch):
    # I_ORB is drawn and in the glossary but no paragraph tags it (no sourceItemRefs at all);
    # "Demon Sword" is a drawn object prop whose name is not a glossary ID.
    service, runs, ref = _service(monkeypatch, _approved_run(), _glossary("I_ORB"))

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    assert [a["asset_id"] for a in data["assets"]] == ["CHAR:P1", "ITEM:I_ORB"]
    assert "ITEM:Demon Sword" not in data["assetSources"]
    assert data["missing"] == {"characters": [], "locations": ["L1"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("glossary, fails", [(None, False), (_glossary(), False), (None, True)])
async def test_create_without_glossary_items_reads_no_object_props(monkeypatch, glossary, fails):
    service, runs, ref = _service(monkeypatch, _approved_run(), glossary, fails)

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    assert [a["asset_id"] for a in data["assets"]] == ["CHAR:P1"]
    assert getattr(runs, "object_reads", 0) == 0
    assert len(runs.created) == 1  # a failed glossary read is fail-open, not a refusal


# --- auto-start (#1023) ------------------------------------------------------------------

from app.models.job import Rc3AutoStart  # noqa: E402

NO_BACKGROUNDS: list = []


def _auto_service(monkeypatch, run, directions=None, backgrounds=None):
    """``_service`` whose project has the script's place drawn, unless told otherwise."""
    return _service(
        monkeypatch,
        run,
        directions=directions,
        backgrounds=[L1_BACKGROUND] if backgrounds is None else backgrounds,
    )

AUTO = Rc3DirectionJobSubmitRequest(
    project_id="p", run_id="r", auto=Rc3AutoStart(trigger="script_approval")
)
APPROVAL = {"scriptDigest": "sd", "approvedBy": {"id": "u1", "name": "Kim"}, "approvedAt": "t"}


@pytest.mark.asyncio
async def test_manual_create_writes_no_lock_and_no_auto_start(monkeypatch):
    service, runs, _ref = _auto_service(monkeypatch, _approved_run())

    await service.create_rc3_direction_job(REQUEST, "u1")

    assert runs.locks == {}
    assert "autoStart" not in runs.created[0][3]


@pytest.mark.asyncio
async def test_auto_create_writes_the_lock_and_copies_the_approval(monkeypatch):
    service, runs, _ref = _auto_service(monkeypatch, _approved_run(approval=APPROVAL))

    job = await service.create_rc3_direction_job(AUTO, "u1")

    data = runs.created[0][3]
    assert data["autoStart"] == {
        "trigger": "script_approval",
        "approvedBy": {"id": "u1", "name": "Kim"},
        "approvedAt": "t",
    }
    (lock,) = runs.locks.values()
    assert lock["jobId"] == job.id and lock["status"] == "started"
    assert (lock["stage"], lock["upstreamId"], lock["upstreamDigest"]) == ("direction", "r", "sd")


@pytest.mark.asyncio
async def test_second_auto_create_is_already_started_with_the_first_job(monkeypatch):
    service, runs, ref = _auto_service(monkeypatch, _approved_run(approval=APPROVAL))
    first = await service.create_rc3_direction_job(AUTO, "u1")

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "already_started" and exc.value.job_id == first.id
    assert len(runs.created) == 1 and len(ref.docs) == 1


@pytest.mark.asyncio
async def test_a_direction_with_beat_pins_covers_a_reapproval_after_a_script_edit(monkeypatch):
    # #1027 S17: a #995 beat edit changed the script digest, but the direction still fits.
    existing = [{"id": "old", "jobId": "old", "status": "ready", "scriptDigest": "older", "shotBeats": {}}]
    service, runs, _ref = _auto_service(
        monkeypatch, _approved_run(approval=APPROVAL), directions=existing
    )

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "old"
    assert runs.created == []


@pytest.mark.asyncio
async def test_an_old_direction_with_another_digest_does_not_cover(monkeypatch):
    existing = [{"id": "old", "jobId": "old", "status": "ready", "scriptDigest": "older"}]
    service, runs, _ref = _auto_service(
        monkeypatch, _approved_run(approval=APPROVAL), directions=existing
    )

    await service.create_rc3_direction_job(AUTO, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["running", "ready"])
async def test_a_running_or_ready_direction_blocks_and_the_lock_is_skipped(monkeypatch, state):
    existing = [{"id": "old", "jobId": "old", "status": state, "scriptDigest": "sd"}]
    service, runs, ref = _auto_service(
        monkeypatch, _approved_run(approval=APPROVAL), directions=existing
    )

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "already_exists" and exc.value.job_id == "old"
    (lock,) = runs.locks.values()
    assert lock["status"] == "skipped" and lock["jobId"] == "old"
    assert runs.created == [] and ref.docs == []


@pytest.mark.asyncio
async def test_a_failed_or_older_direction_does_not_block(monkeypatch):
    existing = [
        {"id": "f", "jobId": "f", "status": "failed", "scriptDigest": "sd"},
        {"id": "o", "jobId": "o", "status": "ready", "scriptDigest": "older"},
    ]
    service, runs, _ref = _auto_service(
        monkeypatch, _approved_run(approval=APPROVAL), directions=existing
    )

    await service.create_rc3_direction_job(AUTO, "u1")

    assert len(runs.created) == 1


@pytest.mark.asyncio
async def test_auto_create_waits_for_the_sheets_but_a_manual_run_goes_ahead(monkeypatch):
    service, runs, ref = _service(monkeypatch, _approved_run(approval=APPROVAL))

    async def none(project_id):
        return []

    runs.list_character_props = none
    runs.list_backgrounds = none

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "sheets_missing"
    assert runs.locks == {} and runs.created == [] and ref.docs == []

    await service.create_rc3_direction_job(REQUEST, "u1")
    data = runs.created[0][3]
    assert data["assets"] == [] and data["missing"] == {"characters": ["P1"], "locations": ["L1"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "run",
    [
        _approved_run(approval=None),
        _approved_run(checkErrors=["DIALOGUE_SPEAKER_COUNT"]),
    ],
)
async def test_a_refused_auto_create_leaves_no_lock(monkeypatch, run):
    service, runs, _ref = _auto_service(monkeypatch, run)

    with pytest.raises(Rc3DirectionRefused):
        await service.create_rc3_direction_job(AUTO, "u1")

    assert runs.locks == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["already_started", "already_exists"])
async def test_route_maps_auto_start_refusals_to_409_with_the_job_id(monkeypatch, task, reason):
    queue = _RouteQueue(refuse=Rc3DirectionRefused(reason, "nope", job_id="j9"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_direction_job(AUTO, USER)

    assert exc.value.status_code == 409
    assert exc.value.detail == {"code": reason, "message": "nope", "jobId": "j9"}
    assert task.queued == []


# --- #1025: an automatic start waits for the script's sheets ------------------------------


@pytest.mark.asyncio
async def test_auto_create_with_a_missing_place_is_refused_and_writes_nothing(monkeypatch):
    service, runs, ref = _auto_service(monkeypatch, _approved_run(approval=APPROVAL), backgrounds=NO_BACKGROUNDS)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "sheets_missing"
    assert exc.value.missing == {"characters": [], "locations": ["L1"]}
    assert runs.created == [] and ref.docs == [] and runs.locks == {}


@pytest.mark.asyncio
async def test_auto_create_with_a_missing_character_lists_it(monkeypatch):
    script = {
        "scenes": [
            {
                "scene_id": "SC1",
                "location_ref": "L1",
                "beats": [{"beat_id": "B1", "actor_refs": ["P1", "P2"]}],
            }
        ]
    }
    service, runs, ref = _auto_service(monkeypatch, _approved_run(script=script, approval=APPROVAL))

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.missing == {"characters": ["P2"], "locations": []}
    assert runs.created == [] and ref.docs == [] and runs.locks == {}


@pytest.mark.asyncio
async def test_auto_create_with_only_an_item_missing_still_starts(monkeypatch):
    item_refs = {"para1": ["I_MISSING"]}
    script = {
        "scenes": [
            {
                "scene_id": "SC1",
                "location_ref": "L1",
                "beats": [{"beat_id": "B1", "actor_refs": ["P1"], "source_refs": ["para1"]}],
            }
        ]
    }
    service, runs, _ref = _auto_service(
        monkeypatch,
        _approved_run(script=script, approval=APPROVAL, sourceItemRefs=item_refs),
    )

    await service.create_rc3_direction_job(AUTO, "u1")

    assert runs.created[0][3]["missing"]["items"] == ["I_MISSING"]
    assert len(runs.created) == 1


@pytest.mark.asyncio
async def test_manual_create_with_missing_sheets_starts(monkeypatch):
    service, runs, _ref = _auto_service(monkeypatch, _approved_run(), backgrounds=NO_BACKGROUNDS)

    await service.create_rc3_direction_job(REQUEST, "u1")

    assert runs.created[0][3]["missing"]["locations"] == ["L1"]


@pytest.mark.asyncio
async def test_manual_start_after_a_refused_auto_start_works(monkeypatch):
    service, runs, _ref = _auto_service(monkeypatch, _approved_run(approval=APPROVAL), backgrounds=NO_BACKGROUNDS)
    with pytest.raises(Rc3DirectionRefused):
        await service.create_rc3_direction_job(AUTO, "u1")

    await service.create_rc3_direction_job(REQUEST, "u1")

    assert len(runs.created) == 1 and runs.locks == {}


@pytest.mark.asyncio
async def test_a_not_approved_script_is_still_refused_before_sheets(monkeypatch):
    service, _runs, _ref = _auto_service(monkeypatch, _approved_run(approval=None), backgrounds=NO_BACKGROUNDS)

    with pytest.raises(Rc3DirectionRefused) as exc:
        await service.create_rc3_direction_job(AUTO, "u1")

    assert exc.value.reason == "script_not_approved"


@pytest.mark.asyncio
async def test_route_maps_sheets_missing_to_409_with_the_lists(monkeypatch, task):
    missing = {"characters": ["P2"], "locations": ["L1"]}
    queue = _RouteQueue(refuse=Rc3DirectionRefused("sheets_missing", "nope", missing=missing))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_direction_job(AUTO, USER)

    assert exc.value.status_code == 409
    assert exc.value.detail == {
        "code": "sheets_missing",
        "message": "nope",
        "jobId": None,
        "missing": missing,
    }
    assert task.queued == []


class _LockRef:
    def __init__(self, exists):
        self.exists = exists
        self.written = None

    async def create(self, data):
        from google.api_core.exceptions import AlreadyExists

        if self.exists:
            raise AlreadyExists("exists")
        self.written = data


@pytest.mark.asyncio
@pytest.mark.parametrize("exists, claimed", [(False, True), (True, False)])
async def test_claim_auto_start_is_a_create_that_reports_an_existing_lock(exists, claimed):
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    ref = _LockRef(exists)
    service._auto_start_ref = lambda project_id, run_id, key: ref

    assert await service.claim_auto_start("p", "r", "k", {"a": 1}) is claimed
    assert (ref.written is not None) is claimed


# --- Rc3RunService -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backend_never_writes_a_direction_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_direction("p", "r", "d", {"approval": {"approvedBy": "x"}})


# --------------------------------------------------------------------------- #996 edit

import copy  # noqa: E402
import json  # noqa: E402

from app.core import rc3_direction as direction_core  # noqa: E402
from app.models.job import Rc3DirectionEditRequest  # noqa: E402
from app.prompts.rc3 import contracts  # noqa: E402
from app.services.firestore import Rc3DirectionEditRefused  # noqa: E402

_TESTS = contracts.ROOT / "tests"
E_SCRIPT = json.loads((_TESTS / "script_fixture.json").read_text(encoding="utf-8"))
E_DIRECTION = json.loads((_TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
E_ASSETS = [{"asset_id": a} for a in ("A1", "A2", "A3")]
EDITOR = {"id": "u1", "name": "PD"}


class _EditService:
    def __init__(self):
        self.run = {"script": E_SCRIPT, "views": {"scriptDigest": "s0"}}
        self.doc = {
            "status": "ready",
            "direction": copy.deepcopy(E_DIRECTION),
            "directionDigest": direction_core.direction_digest(E_DIRECTION),
            "scriptDigest": "s0",
            "checkErrors": [],
            "assets": E_ASSETS,
        }
        self.storyboards = []
        self.calls = []
        self.refuse = None

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, *ids):
        return self.doc

    async def list_storyboards(self, *ids):
        return self.storyboards

    async def apply_direction_edit(self, *args, **kwargs):
        if self.refuse:
            raise Rc3DirectionEditRefused(self.refuse, self.refuse)
        self.calls.append(args)
        self.kwargs = kwargs  # R0: check_errors, staging_stale, binding_details
        return len(args[6])


@pytest.fixture
def edit_env(monkeypatch):
    service = _EditService()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    return service


def _edit_request(service, **overrides):
    fields = dict(
        project_id="p", run_id="r", direction_id="d", editor=EDITOR,
        base_digest=(service.doc or {}).get("directionDigest", "x"), shot_id="SH1",
        fields={"purpose": "new purpose"},
    )
    fields.update(overrides)
    return Rc3DirectionEditRequest(**fields)


async def _refusal(service, **overrides):
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_direction(_edit_request(service, **overrides), USER)
    return exc.value


@pytest.mark.asyncio
async def test_edit_accepted_returns_new_digest(edit_env):
    old = edit_env.doc["directionDigest"]
    response = await route.edit_rc3_direction(_edit_request(edit_env), USER)

    assert response.edits_appended == 1 and response.direction_digest != old
    (args,) = edit_env.calls
    assert args[3] == old  # base digest
    assert args[4]["shots"][0]["purpose"] == "new purpose"
    assert args[5] == response.direction_digest
    assert args[7] == EDITOR


@pytest.mark.asyncio
async def test_edit_asset_override_accepted_and_empty_text_is_422(edit_env):
    response = await route.edit_rc3_direction(
        _edit_request(edit_env, fields={"asset_ids": ["A3", "A2"]}), USER
    )
    assert edit_env.calls[0][4]["shots"][0]["asset_ids"] == ["A3", "A2"]
    assert response.edits_appended == 1

    exc = await _refusal(edit_env, fields={"purpose": "  "})
    assert exc.status_code == 422 and exc.detail["code"] == "empty_text"


@pytest.mark.asyncio
async def test_edit_failing_the_package_check_is_422_and_writes_nothing(edit_env, monkeypatch):
    monkeypatch.setattr(
        route.rc3_direction, "run_check_direction", lambda d, s, a: ["UNKNOWN_ASSET"]
    )
    exc = await _refusal(edit_env)
    assert exc.status_code == 422
    assert exc.detail["code"] == "check_failed" and exc.detail["errors"] == ["UNKNOWN_ASSET"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_unknown_asset_is_422_asset_unknown(edit_env):
    exc = await _refusal(edit_env, fields={"asset_ids": ["NOPE"]})
    assert exc.status_code == 422 and exc.detail["code"] == "asset_unknown"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_unknown_field_and_missing_shot(edit_env):
    for name in ("shot_id", "scene_id", "primary_beat_ids"):
        exc = await _refusal(edit_env, fields={name: "x"})
        assert exc.status_code == 422 and exc.detail["code"] == "unknown_field"
    exc = await _refusal(edit_env, shot_id="SH9")
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_stale_digest_is_409(edit_env):
    exc = await _refusal(edit_env, base_digest="other")
    assert exc.status_code == 409 and exc.detail["code"] == "direction_changed"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"status": "review"}, {"status": "failed"}])
async def test_edit_non_ready_direction_is_not_editable(edit_env, change):
    """A ready direction with check errors is editable: the workflow contract (always on) refuses only what an edit
    adds."""
    edit_env.doc.update(change)
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "direction_not_editable"


@pytest.mark.asyncio
async def test_edit_direction_from_older_script_is_script_changed(edit_env):
    edit_env.run["views"] = {"scriptDigest": "s1"}
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "script_changed"


@pytest.mark.asyncio
async def test_edit_blocked_while_a_storyboard_runs(edit_env):
    edit_env.storyboards = [{"id": "sb1", "status": "running"}]
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "direction_busy"
    edit_env.storyboards = [{"id": "sb1", "status": "ready"}]
    await route.edit_rc3_direction(_edit_request(edit_env), USER)


@pytest.mark.asyncio
async def test_edit_lost_race_in_transaction_is_409(edit_env):
    edit_env.refuse = "direction_changed"
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "direction_changed"


@pytest.mark.asyncio
async def test_edit_missing_direction_is_404(edit_env):
    edit_env.doc = None
    exc = await _refusal(edit_env)
    assert exc.status_code == 404 and exc.detail["code"] == "direction_not_found"


@pytest.mark.asyncio
async def test_reset_before_any_edit_is_422_no_model_direction(edit_env):
    exc = await _refusal(edit_env, reset="all", shot_id=None, fields=None)
    assert exc.status_code == 422 and exc.detail["code"] == "no_model_direction"
    exc = await _refusal(edit_env, reset="shot")
    assert exc.status_code == 422 and exc.detail["code"] == "no_model_direction"


@pytest.mark.asyncio
async def test_reset_all_restores_model_direction(edit_env):
    edited = copy.deepcopy(E_DIRECTION)
    edited["shots"][0]["purpose"] = "changed"
    edit_env.doc["direction"] = edited
    edit_env.doc["directionDigest"] = direction_core.direction_digest(edited)
    edit_env.doc["modelDirection"] = copy.deepcopy(E_DIRECTION)

    await route.edit_rc3_direction(
        _edit_request(edit_env, reset="all", shot_id=None, fields=None), USER
    )

    assert edit_env.calls[0][4] == E_DIRECTION


# --------------------------------------------------------------------------- #996 service


class _Snap:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return self._data


class _Ref:
    def __init__(self, data):
        self.data = data

    async def get(self, transaction=None):
        assert transaction is not None, "must read inside the transaction"
        return _Snap(self.data)


class _Txn:
    def __init__(self, ref):
        self.ref = ref

    def update(self, ref, fields):
        for key, value in fields.items():
            if isinstance(value, fs.firestore.ArrayUnion):
                self.ref.data[key] = list(self.ref.data.get(key) or []) + list(value.values)
            else:
                self.ref.data[key] = value


@pytest.fixture
def dir_service(monkeypatch):
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda fn: fn)
    svc = Rc3RunService.__new__(Rc3RunService)
    ref = _Ref(
        {
            "status": "ready",
            "direction": {"v": "old"},
            "directionDigest": "d0",
            "scriptDigest": "s0",
            "checkErrors": [],
            "approval": {"directionDigest": "d0", "approvedBy": "x"},
        }
    )
    run_ref = _Ref({"views": {"scriptDigest": "s0"}})
    svc.db = type("Db", (), {"transaction": lambda self: _Txn(ref)})()
    monkeypatch.setattr(svc, "_direction_ref", lambda p, r, d: ref)
    monkeypatch.setattr(svc, "_doc_ref", lambda p, r: run_ref)
    svc.ref = ref
    svc.run_ref = run_ref
    return svc


def _records(*fields):
    return [
        {"kind": "edit", "shotId": "SH1", "field": f, "actingKey": None, "before": "a", "after": "b"}
        for f in fields
    ]


async def _apply(svc, base="d0", new="d1", records=None, reason=None):
    return await svc.apply_direction_edit(
        "p", "r", "d", base, {"v": new}, new, records or _records("purpose"), EDITOR, reason
    )


@pytest.mark.asyncio
async def test_service_writes_direction_digest_records_and_keeps_approval(dir_service):
    approval = dict(dir_service.ref.data["approval"])
    assert await _apply(dir_service, reason="typo") == 1

    data = dir_service.ref.data
    assert data["direction"] == {"v": "d1"} and data["directionDigest"] == "d1"
    assert data["checkErrors"] == [] and data["edited"] is True
    assert data["approval"] == approval
    (record,) = data["edits"]
    assert record["baseDigest"] == "d0" and record["newDigest"] == "d1"
    assert record["reason"] == "typo" and record["by"] == EDITOR and record["at"]


@pytest.mark.asyncio
async def test_service_model_direction_set_once(dir_service):
    await _apply(dir_service, "d0", "d1", _records("purpose", "focus"))
    assert dir_service.ref.data["modelDirection"] == {"v": "old"}
    assert len(dir_service.ref.data["edits"]) == 2
    await _apply(dir_service, "d1", "d2")
    assert dir_service.ref.data["modelDirection"] == {"v": "old"}


@pytest.mark.asyncio
async def test_service_refusals_write_nothing(dir_service):
    before = copy.deepcopy(dir_service.ref.data)
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service, base="other")
    assert exc.value.reason == "direction_changed"

    for change in ({"status": "review"}, {"status": "failed"}, {"checkErrors": ["x"]}):
        dir_service.ref.data = {**before, **change}
        with pytest.raises(Rc3DirectionEditRefused) as exc:
            await _apply(dir_service)
        assert exc.value.reason == "direction_not_editable"

    dir_service.ref.data = copy.deepcopy(before)
    dir_service.run_ref.data = {"views": {"scriptDigest": "s9"}}
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service)
    assert exc.value.reason == "script_changed"
    assert "edits" not in dir_service.ref.data


@pytest.mark.asyncio
async def test_service_missing_direction_and_501st_record(dir_service):
    dir_service.ref.data["edits"] = [{}] * Rc3RunService.MAX_DIRECTION_EDITS
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service)
    assert exc.value.reason == "edit_limit"

    dir_service.ref.data = None
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service)
    assert exc.value.reason == "direction_not_found"


# --- #1000: a direction whose pinned sheets changed is refused (sheets_changed) ------------

SHEET_PIN = {
    "assetSources": {"CHAR:A": {"sheetType": "prop", "docId": "p1"}},
    "sheetPin": {"CHAR:A": {"description": "tall", "drawnAt": None}},
}


def _sheet_docs(target, description="short"):
    """Give a fake run service the three sheet lists; ``short`` differs from the pinned ``tall``."""

    async def characters(project_id):
        return [{"id": "p1", "description": description}]

    async def empty(project_id):
        return []

    target.list_character_props = characters
    target.list_object_props = empty
    target.list_backgrounds = empty
    return target


@pytest.mark.asyncio
async def test_create_pins_the_raw_description_and_stamp_of_every_sheet_it_used(monkeypatch):
    service, runs, _ = _service(monkeypatch, _approved_run())

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    assert set(data["sheetPin"]) == set(data["assetSources"]) == {"CHAR:P1"}
    assert data["sheetPin"]["CHAR:P1"] == {"description": "", "drawnAt": None}


@pytest.mark.asyncio
async def test_edit_with_a_changed_sheet_is_409_sheets_changed(edit_env):
    edit_env.doc.update(SHEET_PIN)
    _sheet_docs(edit_env)
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
    assert "CHAR:A" in exc.detail["message"] and edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_with_unchanged_sheets_is_accepted(edit_env):
    edit_env.doc.update(SHEET_PIN)
    _sheet_docs(edit_env, description="tall")
    await route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert len(edit_env.calls) == 1


@pytest.mark.asyncio
async def test_service_edit_with_a_changed_sheet_writes_nothing(dir_service):
    dir_service.ref.data.update(SHEET_PIN)
    _sheet_docs(dir_service)
    before = copy.deepcopy(dir_service.ref.data)
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service)
    assert exc.value.reason == "sheets_changed" and dir_service.ref.data == before


# --- S3-007: the pinned image (owner decisions O-7..O-10) ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("foundation", "enforcement"), [(False, False), (False, True), (True, False), (True, True)]
)
async def test_create_marks_the_direction_only_with_both_switches_on(monkeypatch, foundation, enforcement):
    """S3-007 CP3.3 (O-8, forward only; O-10): the marker is written only when enforcement counts; otherwise the doc
    has exactly the fields it had before M0."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)
    service, runs, _ = _service(monkeypatch, _approved_run())

    await service.create_rc3_direction_job(REQUEST, "u1")

    data = runs.created[0][3]
    if foundation and enforcement:
        assert data["sheetPinImage"] is True
    else:
        assert "sheetPinImage" not in data
    assert data["assetSources"]["CHAR:P1"]["imageRef"] == "https://cdn/p1.png"  # build_assets' snapshot, as written


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_edit_route_with_the_image_pin_enforced(monkeypatch, edit_env, fields, address, refused):
    pin_support.enforce(monkeypatch)
    edit_env.doc.update(pin_support.pin(fields))
    pin_support.image_docs(edit_env, address)
    if refused:
        exc = await _refusal(edit_env)
        assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
        assert "CHAR:A" in exc.detail["message"] and edit_env.calls == []
    else:
        await route.edit_rc3_direction(_edit_request(edit_env), USER)
        assert len(edit_env.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_service_edit_with_the_image_pin_enforced(monkeypatch, dir_service, fields, address, refused):
    pin_support.enforce(monkeypatch)
    dir_service.ref.data.update(pin_support.pin(fields))
    pin_support.image_docs(dir_service, address)
    before = copy.deepcopy(dir_service.ref.data)
    if refused:
        with pytest.raises(Rc3DirectionEditRefused) as exc:
            await _apply(dir_service)
        assert exc.value.reason == "sheets_changed" and dir_service.ref.data == before
    else:
        assert await _apply(dir_service) == 1


# --- #1024: a sheet drawn for something the direction listed as missing --------------------

NEW_SHEET = {
    "assetSources": {},
    "sheetPin": {},
    "missing": {"characters": ["C_NEW"], "locations": [], "items": []},
}


def _new_sheet_docs(target, with_sheet=True):
    """Fake run service whose only sheet is a character drawn after the direction ran."""

    async def characters(project_id):
        if not with_sheet:
            return []
        return [
            {
                "id": "p9",
                "category": "character",
                "name": "C_NEW",
                "designSheetImageRef": "https://cdn/c.png",
            }
        ]

    async def empty(project_id):
        return []

    target.list_character_props = characters
    target.list_object_props = empty
    target.list_backgrounds = empty
    return target


@pytest.mark.asyncio
async def test_edit_with_a_new_sheet_for_a_missing_entity_is_409_naming_it(edit_env):
    edit_env.doc.update(NEW_SHEET)
    _new_sheet_docs(edit_env)
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
    assert "CHAR:C_NEW" in exc.detail["message"] and edit_env.calls == []


@pytest.mark.asyncio
async def test_service_edit_with_a_new_sheet_writes_nothing(dir_service):
    dir_service.ref.data.update(NEW_SHEET)
    _new_sheet_docs(dir_service)
    before = copy.deepcopy(dir_service.ref.data)
    with pytest.raises(Rc3DirectionEditRefused) as exc:
        await _apply(dir_service)
    assert exc.value.reason == "sheets_changed" and dir_service.ref.data == before


@pytest.mark.asyncio
async def test_edit_with_a_missing_entity_still_without_a_sheet_is_accepted(edit_env):
    edit_env.doc.update(NEW_SHEET)
    _new_sheet_docs(edit_env, with_sheet=False)
    await route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert len(edit_env.calls) == 1


class _CountingRuns:
    def __init__(self):
        self.reads = 0

    async def _read(self, project_id):
        self.reads += 1
        return []

    list_character_props = list_object_props = list_backgrounds = _read


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "direction",
    [
        {"assetSources": {}, "missing": {"characters": ["C_NEW"]}},  # no pin
        {"sheetPin": {}, "missing": {"characters": [], "locations": [], "items": []}},
        {"sheetPin": {}},  # missing absent
        {"sheetPin": {}, "missing": None},
    ],
)
async def test_changed_sheets_makes_no_reads_when_nothing_can_have_appeared(direction):
    runs = _CountingRuns()
    assert await fs.changed_sheets(runs, "p1", direction) == []
    assert runs.reads == 0


@pytest.mark.asyncio
async def test_changed_sheets_reads_the_three_lists_once_for_an_empty_pin_with_missing():
    runs = _CountingRuns()
    direction = {"sheetPin": {}, "missing": {"locations": ["L1"]}}
    assert await fs.changed_sheets(runs, "p1", direction) == []
    assert runs.reads == 3


# --- #1027 S3: edit / reset / keep clear the shot's beat note -------------------------------


def _noted(service):
    """A new direction whose every shot pinned beat text that has since changed."""
    service.doc["shotBeats"] = {s["shot_id"]: "OLD" for s in service.doc["direction"]["shots"]}


@pytest.mark.asyncio
async def test_keep_writes_one_keep_record_changes_nothing_and_refreshes_only_that_pin(edit_env):
    _noted(edit_env)
    old = edit_env.doc["directionDigest"]

    response = await route.edit_rc3_direction(_edit_request(edit_env, reset="keep", fields=None), USER)

    assert response.edits_appended == 1 and response.direction_digest == old
    (args,) = edit_env.calls
    assert args[4] == edit_env.doc["direction"]
    assert [(r["kind"], r["shotId"]) for r in args[6]] == [("keep", "SH1")]
    assert edit_env.kwargs["shot_beats"] == {
        "SH1": direction_core.beats_text(E_SCRIPT, edit_env.doc["direction"]["shots"][0])
    }


@pytest.mark.asyncio
async def test_keep_without_a_note_is_nothing_to_change(edit_env):
    edit_env.doc["shotBeats"] = direction_core.shot_beats(edit_env.doc["direction"], E_SCRIPT)
    exc = await _refusal(edit_env, reset="keep", fields=None)
    assert exc.detail["code"] == "nothing_to_change"


@pytest.mark.asyncio
async def test_keep_on_a_direction_without_pins_is_nothing_to_change(edit_env):
    exc = await _refusal(edit_env, reset="keep", fields=None)
    assert exc.detail["code"] == "nothing_to_change"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_keep_needs_a_shot_id(edit_env):
    _noted(edit_env)
    exc = await _refusal(edit_env, reset="keep", fields=None, shot_id=None)
    assert exc.detail["code"] == "shot_not_found"


@pytest.mark.asyncio
async def test_edit_refreshes_only_the_edited_shots_beat_pin(edit_env):
    _noted(edit_env)
    await route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert list(edit_env.kwargs["shot_beats"]) == ["SH1"]


@pytest.mark.asyncio
async def test_reset_all_refreshes_every_shots_beat_pin(edit_env):
    _noted(edit_env)
    model = copy.deepcopy(edit_env.doc["direction"])
    model["shots"][0]["purpose"] = "the model's purpose"
    edit_env.doc["modelDirection"] = model
    await route.edit_rc3_direction(_edit_request(edit_env, reset="all", fields=None), USER)
    assert list(edit_env.kwargs["shot_beats"]) == [
        s["shot_id"] for s in edit_env.doc["direction"]["shots"]
    ]


@pytest.mark.asyncio
async def test_edit_on_an_old_direction_passes_no_pin(edit_env):
    await route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert edit_env.kwargs["shot_beats"] is None


@pytest.mark.asyncio
async def test_service_merges_beat_pins_and_a_keep_changes_no_direction(dir_service):
    dir_service.ref.data["shotBeats"] = {"SH1": "old1", "SH2": "old2"}
    keep = [{"kind": "keep", "shotId": "SH1", "field": None, "actingKey": None,
             "before": None, "after": None}]

    await dir_service.apply_direction_edit(
        "p", "r", "d", "d0", {"v": "old"}, "d0", keep, EDITOR, None, shot_beats={"SH1": "new1"}
    )

    data = dir_service.ref.data
    assert data["shotBeats"] == {"SH1": "new1", "SH2": "old2"}
    assert data["direction"] == {"v": "old"} and data["directionDigest"] == "d0"
    assert "edited" not in data and "modelDirection" not in data
    assert [r["kind"] for r in data["edits"]] == ["keep"]


@pytest.mark.asyncio
async def test_service_edit_merges_pins_and_skips_a_direction_without_them(dir_service):
    dir_service.ref.data["shotBeats"] = {"SH1": "old1", "SH2": "old2"}
    await dir_service.apply_direction_edit(
        "p", "r", "d", "d0", {"v": "d1"}, "d1", _records("purpose"), EDITOR, None,
        shot_beats={"SH1": "new1"},
    )
    assert dir_service.ref.data["shotBeats"] == {"SH1": "new1", "SH2": "old2"}
    assert dir_service.ref.data["edited"] is True

    del dir_service.ref.data["shotBeats"]
    await dir_service.apply_direction_edit(
        "p", "r", "d", "d1", {"v": "d2"}, "d2", _records("focus"), EDITOR, None,
        shot_beats={"SH1": "new2"},
    )
    assert "shotBeats" not in dir_service.ref.data
