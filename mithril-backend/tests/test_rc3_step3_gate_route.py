"""E-04b (S3-110): the readiness gate on the Direction submit route (``POST /rc3-direction-jobs/submit``), which is also
the automatic start's path (#1023: the page posts the same route with ``auto``).

With ``rc3_step3_planning_enabled`` off nothing of the gate runs: no read, no write, and the answer is today's, byte for
byte (an override field is ignored, as any unknown field is today). With it on: a stop is a 409 ``step3_not_ready`` that
lists the records by script ID and role and starts nothing; a start with a written reason by a person the approver rule
lists goes on and is recorded beside the direction (who, when, the reason, the IDs); the automatic start follows the gate
and can never be overridden. The last tests run the real gate service on the real QA-S1 Step 3 package. Offline and $0.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import rc3_direction_jobs as route
from app.core import rc3_step3_approvers
from app.core import rc3_step3_gate as G
from app.models.job import JobStatus, JobSubmitResponse, Rc3AutoStart, Rc3DirectionJobSubmitRequest
from app.services import rc3_direction_step3
from app.services import rc3_step3_gate as gate_service
from app.services.firestore import Rc3DirectionRefused

pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
OTHER = SimpleNamespace(uid="u2")
APPROVED_RUN = {"script": {"scenes": []}, "views": {"scriptDigest": "sd1"}, "approval": {"scriptDigest": "sd1"}}
CREATED = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
REASON = "The owner checked these looks by hand."

READY = {"schema": G.SCHEMA, "status": G.READY, "required": [], "optional": [], "notChecked": list(G.NOT_CHECKED),
         "failed": None, "packageDigest": "pd"}
STOP = {**READY, "status": G.STOP, "required": [
    {"recordKey": "chr_mira", "kind": "person", "role": "supporting", "ids": ["C_MIRA"], "scenes": ["S1"],
     "why": ["NOT_APPROVED"]}]}
WARN = {**READY, "status": G.WARN, "optional": [
    {"recordKey": "chr_crowd", "kind": "group", "role": None, "ids": ["G_CROWD"], "scenes": ["S2"],
     "why": ["NOT_APPROVED"]}]}


class World:
    """The route's collaborators, recorded. ``run`` is the run every read returns, or ``runs`` the run each successive
    read returns (the gate reads first, the job creation second, as ``create_rc3_direction_job`` reads it again). The
    job creation, like the real one, refuses a run its own read sees unapproved and writes the direction with the
    script digest of its own read; ``refuse`` forces a refusal of its own."""

    def __init__(self, monkeypatch, *, on=True, verdict=READY, run=APPROVED_RUN, runs=None, directions=(),
                 approvers=("u1",), refuse=None, put_error=None, real_gate=False):
        self.created, self.queued, self.puts, self.verdicts, self.spends, self.reads = [], [], [], [], [], []
        self.updates, self.failed_jobs, self.made = [], [], {}
        self.verdict, self.refuse, self.put_error = verdict, refuse, put_error
        self.runs = list(runs) if runs is not None else [run]
        self.directions = [list(d) for d in directions] if directions and isinstance(directions[0], (list, tuple)) \
            else [list(directions)]
        world = self

        def next_of(seq):
            return seq.pop(0) if len(seq) > 1 else seq[0]

        class Runs:
            async def get_run(self, project_id, run_id):
                world.reads.append(("run", project_id, run_id))
                return next_of(world.runs)

            async def list_directions(self, project_id, run_id):
                world.reads.append(("directions", project_id, run_id))
                return next_of(world.directions)

            async def get_direction(self, project_id, run_id, direction_id):
                world.reads.append(("direction", direction_id))
                return world.made.get(direction_id)

            async def update_direction(self, project_id, run_id, direction_id, fields):
                world.updates.append((direction_id, fields))

        class Queue:
            async def create_rc3_direction_job(self, request, user_id):
                if world.refuse:
                    raise world.refuse
                doc = await Runs().get_run(request.project_id, request.run_id)
                if not route._script_approved(doc):
                    raise Rc3DirectionRefused("script_not_approved", "The run's script is not approved (or changed since)")
                world.created.append((request, user_id))
                world.made["job-1"] = {"status": "running", "scriptDigest": doc["views"]["scriptDigest"]}
                return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=CREATED)

            async def fail_job(self, job_id, code, message, retryable=False):
                world.failed_jobs.append((job_id, code, retryable))

        class Task:
            async def kiq(self, job_id):
                world.queued.append(job_id)

        async def verdict_for(project_id, run):
            # As the real service: the verdict names the script it judged.
            world.verdicts.append((project_id, run))
            if world.verdict is None:
                return None
            return {**world.verdict, "scriptDigest": (run.get("views") or {}).get("scriptDigest")}

        async def put_gate(project_id, run_id, direction_id, doc):
            if world.put_error:
                raise world.put_error
            world.puts.append((project_id, run_id, direction_id, doc))

        async def spend(uid, step):
            world.spends.append((uid, step))

        monkeypatch.setattr(route, "get_settings", lambda: SimpleNamespace(rc3_step3_planning_enabled=on))
        monkeypatch.setattr(route, "get_job_queue_service", lambda: Queue())
        monkeypatch.setattr(route, "get_rc3_run_service", lambda: Runs())
        monkeypatch.setattr(route, "process_rc3_direction_job", Task())
        monkeypatch.setattr(route, "enforce_spend", spend)
        if not real_gate:
            monkeypatch.setattr(gate_service, "verdict_for", verdict_for)
        monkeypatch.setattr(rc3_direction_step3, "put_gate", put_gate)
        monkeypatch.setattr(rc3_step3_approvers, "configured", lambda: frozenset(approvers))


def request(*, override=None, auto=False, run_id="r"):
    return Rc3DirectionJobSubmitRequest(project_id="p", run_id=run_id, step3_override=override,
                                        auto=Rc3AutoStart(trigger="script_approval") if auto else None)


async def refused(req, user=USER):
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_direction_job(req, user)
    return exc.value


# --- off: today's behaviour ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [None, {"reason": REASON, "ids": ["C_MIRA"]}, "anything at all"])
async def test_off_the_gate_reads_and_writes_nothing_and_the_answer_is_todays(monkeypatch, override):
    world = World(monkeypatch, on=False, verdict=STOP, approvers=())
    response = await route.submit_rc3_direction_job(request(override=override), OTHER)
    assert type(response) is JobSubmitResponse
    assert response.model_dump() == {"job_id": "job-1", "status": JobStatus.PENDING, "created_at": CREATED}
    # One read of the run, the job creation's own; nothing of the gate (no read, no direction read, no write).
    assert (world.verdicts, world.puts, world.reads, world.updates) == ([], [], [("run", "p", "r")], [])
    assert world.queued == ["job-1"] and world.spends == [("u2", "rc3_direction")]


# --- on: the verdicts -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ready_starts_and_records_what_the_gate_said(monkeypatch):
    world = World(monkeypatch)
    response = await route.submit_rc3_direction_job(request(), USER)
    assert type(response) is JobSubmitResponse and world.queued == ["job-1"]
    [(project, run, direction, doc)] = world.puts
    assert (project, run, direction) == ("p", "r", "job-1")
    assert (doc["status"], doc["override"], doc["auto"], doc["startedBy"]) == (G.READY, None, False, "u1")
    assert isinstance(doc["startedAt"], datetime) and world.verdicts == [("p", APPROVED_RUN)]


@pytest.mark.asyncio
async def test_a_stop_starts_nothing_and_lists_who_by_script_id_and_role(monkeypatch):
    world = World(monkeypatch, verdict=STOP)
    exc = await refused(request())
    assert exc.status_code == 409
    assert exc.detail == {"code": "step3_not_ready", "message": route._STEP3_MESSAGES["step3_not_ready"],
                          "step3": {"status": G.STOP, "required": [{"ids": ["C_MIRA"], "role": "supporting"}],
                                    "optional": [], "failed": False}}
    assert (world.created, world.queued, world.puts, world.spends) == ([], [], [], [])
    assert "chr_mira" not in str(exc.detail) and "NOT_APPROVED" not in str(exc.detail)


@pytest.mark.asyncio
async def test_records_that_cannot_be_read_stop_with_their_own_words(monkeypatch):
    World(monkeypatch, verdict=G.failed("READ_FAILED"))
    exc = await refused(request())
    assert exc.status_code == 409 and exc.detail["code"] == "step3_not_ready"
    assert exc.detail["message"] == route._STEP3_MESSAGES["failed"] and exc.detail["step3"]["failed"] is True


@pytest.mark.asyncio
async def test_a_stop_overridden_with_a_reason_by_an_approver_starts_and_is_recorded(monkeypatch):
    world = World(monkeypatch, verdict=STOP)
    response = await route.submit_rc3_direction_job(request(override={"reason": f"  {REASON} ", "ids": ["C_MIRA"]}),
                                                    USER)
    assert type(response) is JobSubmitResponse and world.queued == ["job-1"] and len(world.created) == 1
    [(_, _, direction, doc)] = world.puts
    assert direction == "job-1" and doc["status"] == G.STOP and doc["required"] == STOP["required"]
    override = doc["override"]
    assert (override["by"], override["reason"], override["ids"], override["extraIds"]) == ("u1", REASON, ["C_MIRA"], 0)
    assert isinstance(override["at"], datetime) and override["at"].tzinfo is not None
    assert doc["scriptDigest"] == "sd1"  # E04B-R-L3: the script the verdict judged, the created direction's


@pytest.mark.asyncio
async def test_a_failed_read_overridden_with_a_reason_starts(monkeypatch):
    world = World(monkeypatch, verdict=G.failed("READ_FAILED"))
    await route.submit_rc3_direction_job(request(override={"reason": REASON, "ids": []}), USER)
    assert world.queued == ["job-1"] and world.puts[0][3]["override"]["reason"] == REASON


@pytest.mark.asyncio
async def test_an_override_by_a_person_the_approver_rule_does_not_list_is_refused_before_anything_is_read(monkeypatch):
    world = World(monkeypatch, verdict=STOP, approvers=("u9",))
    exc = await refused(request(override={"reason": REASON, "ids": ["C_MIRA"]}))
    assert exc.status_code == 403 and exc.detail["code"] == "step3_override_forbidden" and "step3" not in exc.detail
    assert (world.reads, world.verdicts, world.created, world.puts) == ([], [], [], [])
    # The same answer whatever the project's records hold (a ready project says the same).
    world_ready = World(monkeypatch, verdict=READY, approvers=())
    assert (await refused(request(override={"reason": REASON, "ids": []}))).detail == exc.detail
    assert world_ready.reads == []


@pytest.mark.asyncio
async def test_the_automatic_start_follows_the_gate_and_can_never_be_overridden(monkeypatch):
    world = World(monkeypatch, verdict=STOP)
    exc = await refused(request(auto=True))
    assert exc.status_code == 409 and exc.detail["code"] == "step3_not_ready" and world.created == []
    exc = await refused(request(auto=True, override={"reason": REASON, "ids": ["C_MIRA"]}))
    assert exc.status_code == 422 and exc.detail["code"] == "step3_override_manual_only"
    assert world.created == [] and world.puts == []


@pytest.mark.asyncio
async def test_an_automatic_start_that_passes_is_recorded_as_automatic(monkeypatch):
    world = World(monkeypatch, verdict=READY)
    await route.submit_rc3_direction_job(request(auto=True), USER)
    assert world.puts[0][3]["auto"] is True and world.puts[0][3]["override"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, "", "short", "x" * 1001, "bad\x00reason here"])
async def test_an_override_without_a_valid_reason_is_refused(monkeypatch, reason):
    world = World(monkeypatch, verdict=STOP)
    exc = await refused(request(override={"reason": reason, "ids": ["C_MIRA"]}))
    assert exc.status_code == 422 and exc.detail["code"] == "step3_override_reason"
    assert world.created == [] and world.puts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [{"reason": REASON, "ids": []}, {"reason": REASON, "ids": ["C_OTHER"]},
                                      {"reason": REASON}, {"reason": REASON, "ids": "C_MIRA"}, ["not", "a", "map"]])
async def test_an_override_that_does_not_name_every_listed_character_shows_the_list_again(monkeypatch, override):
    world = World(monkeypatch, verdict=STOP)
    exc = await refused(request(override=override))
    assert exc.status_code == 409 and exc.detail["code"] == "step3_not_ready" and exc.detail["step3"]["required"]
    assert world.created == [] and world.puts == []


@pytest.mark.asyncio
async def test_a_warning_starts_and_the_answer_names_who_is_not_approved_yet(monkeypatch):
    world = World(monkeypatch, verdict=WARN)
    response = await route.submit_rc3_direction_job(request(), USER)
    assert response.step3_gate == {"status": G.WARN, "required": [], "optional": [{"ids": ["G_CROWD"], "role": None}],
                                   "failed": False}
    assert world.puts[0][3]["status"] == G.WARN and world.queued == ["job-1"]


@pytest.mark.asyncio
async def test_an_override_on_a_start_that_needs_none_is_not_recorded(monkeypatch):
    world = World(monkeypatch, verdict=WARN)
    await route.submit_rc3_direction_job(request(override={"reason": REASON, "ids": []}), USER)
    assert world.puts[0][3]["override"] is None


@pytest.mark.asyncio
async def test_the_gate_does_not_apply_when_the_step3_records_cannot_be_read_here(monkeypatch):
    world = World(monkeypatch, verdict=None)  # records switch off, or the project not opted in
    response = await route.submit_rc3_direction_job(request(), USER)
    assert type(response) is JobSubmitResponse and world.puts == [] and world.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("run", [{"script": None}, {**APPROVED_RUN, "approval": {"scriptDigest": "old"}},
                                 {**APPROVED_RUN, "views": {}}, {**APPROVED_RUN, "approval": None}, "not a run"])
async def test_a_run_whose_script_is_not_approved_is_refused_with_the_job_creations_own_answer(monkeypatch, run):
    """E04B-R-M1: refused by the gate itself (never a plain "does not apply"), with the code and words of
    ``create_rc3_direction_job``, before the spend check and the job creation."""
    world = World(monkeypatch, verdict=STOP, run=run)
    exc = await refused(request())
    assert exc.status_code == 409
    assert exc.detail == {"code": "script_not_approved", "message": "The run's script is not approved (or changed since)"}
    assert (world.verdicts, world.spends, world.created, world.queued) == ([], [], [], [])


@pytest.mark.asyncio
async def test_a_missing_run_is_refused_with_the_job_creations_own_answer(monkeypatch):
    world = World(monkeypatch, verdict=STOP, run=None)
    exc = await refused(request())
    assert (exc.status_code, exc.detail) == (404, {"code": "run_not_found", "message": "RC3 run r not found"})
    assert (world.verdicts, world.spends, world.created) == ([], [], [])


UNAPPROVED_RUN = {**APPROVED_RUN, "approval": None}
RE_APPROVED_RUN = {**APPROVED_RUN, "views": {"scriptDigest": "sd2"}, "approval": {"scriptDigest": "sd2"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("approvers", [(), ("u1",)])
async def test_p1_a_script_approved_between_the_gates_read_and_the_jobs_read_starts_nothing(monkeypatch, approvers):
    """The reviewer's probe P1: not approved (gate's read) -> spend -> approved (job's read) -> created. Now the gate
    refuses on its own read: nothing is created, nothing queued, nothing recorded."""
    world = World(monkeypatch, verdict=STOP, runs=[UNAPPROVED_RUN, APPROVED_RUN], approvers=approvers)
    exc = await refused(request(), OTHER)
    assert exc.detail["code"] == "script_not_approved"
    assert (world.created, world.queued, world.puts, world.spends) == ([], [], [], [])


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("verdict", [READY, STOP])
async def test_a_script_changed_and_approved_again_between_the_reads_is_never_queued(monkeypatch, auto, verdict):
    """The second effect of E04B-R-M1: the gate judged script sd1; the job creation read sd2 and made its direction
    from it. The direction is marked failed, its job failed, nothing is queued or recorded (manual and automatic)."""
    world = World(monkeypatch, verdict=verdict, runs=[APPROVED_RUN, RE_APPROVED_RUN])
    override = {"reason": REASON, "ids": ["C_MIRA"]} if verdict is STOP and not auto else None
    if verdict is STOP and auto:
        assert (await refused(request(auto=True))).detail["code"] == "step3_not_ready" and world.created == []
        return
    exc = await refused(request(override=override, auto=auto))
    assert (exc.status_code, exc.detail["code"]) == (409, "step3_script_changed")
    assert world.created and world.queued == [] and world.puts == []
    assert world.updates == [("job-1", {"status": "failed", "error": {
        "stage": "step3_gate", "message": route._STEP3_MESSAGES["step3_script_changed"]}})]
    assert world.failed_jobs == [("job-1", "step3_gate", False)]


@pytest.mark.asyncio
async def test_a_direction_that_cannot_be_read_after_creation_is_never_queued(monkeypatch):
    world = World(monkeypatch)
    real_create = route.get_job_queue_service().create_rc3_direction_job

    async def create_without_doc(req, uid):
        job = await real_create(req, uid)
        world.made.clear()
        return job

    queue = route.get_job_queue_service()
    monkeypatch.setattr(type(queue), "create_rc3_direction_job", lambda self, req, uid: create_without_doc(req, uid))
    exc = await refused(request())
    assert exc.detail["code"] == "step3_script_changed" and world.queued == [] and world.puts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, started", [(READY, True), (WARN, True), (STOP, False)])
async def test_p1b_an_automatic_start_seen_covered_whose_direction_is_made_all_the_same_is_judged_then(
        monkeypatch, verdict, started):
    """The reviewer's probe P1b: the gate sees a covering direction (so it does not judge yet); by the job creation's
    claim the covering one is gone and a direction is made. It is judged then, on the run as it is: a stop is refused
    and the direction failed; a pass is recorded as automatic and queued."""
    covering = {"status": "running", "scriptDigest": "sd1"}
    world = World(monkeypatch, verdict=verdict, directions=[[covering], []])
    if started:
        await route.submit_rc3_direction_job(request(auto=True), USER)
        [(_, _, _, doc)] = world.puts
        assert world.queued == ["job-1"] and doc["auto"] is True and doc["scriptDigest"] == "sd1"
        assert len(world.verdicts) == 1 and doc["status"] == verdict["status"]
    else:
        exc = await refused(request(auto=True))
        assert exc.detail["code"] == "step3_not_ready" and exc.detail["step3"]["required"]
        assert world.queued == [] and world.puts == [] and world.failed_jobs == [("job-1", "step3_gate", False)]
        assert world.updates and world.updates[0][1]["status"] == "failed"


@pytest.mark.asyncio
async def test_p2_the_record_keeps_only_the_ids_the_stop_listed_and_counts_the_rest(monkeypatch):
    """E04B-R-L2 (the reviewer's probe P2): IDs the stop never listed are ignored; their number is kept."""
    world = World(monkeypatch, verdict=STOP)
    extra = [f"C_NOT_SHOWN_{i}" for i in range(198)]  # with C_MIRA twice: 200, the most a request may send
    await route.submit_rc3_direction_job(request(override={"reason": REASON, "ids": ["C_MIRA", *extra, "C_MIRA"]}), USER)
    override = world.puts[0][3]["override"]
    assert (override["ids"], override["extraIds"]) == (["C_MIRA"], 198)


@pytest.mark.asyncio
async def test_an_automatic_start_a_current_direction_covers_keeps_its_quiet_refusal(monkeypatch):
    covering = {"status": "ready", "scriptDigest": "sd1"}
    world = World(monkeypatch, verdict=STOP, directions=[covering],
                  refuse=Rc3DirectionRefused("already_exists", "covered", job_id="d0"))
    exc = await refused(request(auto=True))
    assert exc.detail["code"] == "already_exists" and world.verdicts == []
    # A failed direction does not cover it: the gate is asked.
    world = World(monkeypatch, verdict=STOP, directions=[{**covering, "status": "failed"}])
    assert (await refused(request(auto=True))).detail["code"] == "step3_not_ready" and len(world.verdicts) == 1


@pytest.mark.asyncio
async def test_a_record_that_cannot_be_written_fails_the_submit_and_queues_nothing(monkeypatch):
    world = World(monkeypatch, verdict=STOP, put_error=RuntimeError("firestore down"))
    with pytest.raises(RuntimeError):
        await route.submit_rc3_direction_job(request(override={"reason": REASON, "ids": ["C_MIRA"]}), USER)
    assert world.queued == []
    # E04B-D5 (reviewer's recommendation): the direction and its job are marked failed, best effort.
    assert world.updates[0][1]["status"] == "failed" and world.failed_jobs == [("job-1", "step3_gate", False)]


@pytest.mark.asyncio
async def test_the_gate_is_asked_before_the_spend_check(monkeypatch):
    world = World(monkeypatch, verdict=STOP)
    await refused(request())
    assert world.spends == []


# --- over HTTP: the answer's bytes ------------------------------------------------------------------------------------------


def _client():
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1")
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("on, verdict", [(False, STOP), (True, READY)])
def test_over_http_an_answer_without_a_gate_note_is_exactly_todays(monkeypatch, on, verdict):
    World(monkeypatch, on=on, verdict=verdict)
    response = _client().post("/rc3-direction-jobs/submit", json={"project_id": "p", "run_id": "r"})
    assert response.status_code == 200
    assert response.content == b'{"job_id":"job-1","status":"pending","created_at":"2026-12-03T12:00:00Z"}'


def test_over_http_a_warning_and_a_stop(monkeypatch):
    World(monkeypatch, verdict=WARN)
    body = _client().post("/rc3-direction-jobs/submit", json={"project_id": "p", "run_id": "r"}).json()
    assert body["step3_gate"]["optional"] == [{"ids": ["G_CROWD"], "role": None}]
    World(monkeypatch, verdict=STOP)
    response = _client().post("/rc3-direction-jobs/submit", json={"project_id": "p", "run_id": "r"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "step3_not_ready"


# --- the real gate service on the real QA-S1 package --------------------------------------------------------------------


@pytest.fixture
def records_open(monkeypatch):
    from app import config
    from tests import rc4_e04_support as w

    settings = config.get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", w.PROJECT_ID)
    return settings


@pytest.mark.asyncio
async def test_the_service_builds_one_package_without_paragraphs_and_judges_it(monkeypatch, records_open):
    from tests import rc4_e04_support as w

    store = w.Store(w.world())
    monkeypatch.setattr(gate_service, "_store", lambda: store)
    built = []
    real = gate_service.package_module.build_for_episode

    async def spy(*args, **kwargs):
        built.append(kwargs)
        return await real(*args, **kwargs)

    monkeypatch.setattr(gate_service.package_module, "build_for_episode", spy)
    run = {"script": {"scenes": [w.E4_S1, w.E4_S2]}, "source": w.source()}
    verdict = await gate_service.verdict_for(w.PROJECT_ID, run)
    assert store.calls == [f"projects/{w.PROJECT_ID}"] and [sorted(k) for k in built] == [["paragraphs", "script"]]
    assert built[0]["paragraphs"] == []
    # 하윤 (main) and 미라 (supporting) are approved; 도겸 (supporting) is not; the necklace is a prop, not checked.
    assert verdict["status"] == G.STOP
    assert [(i["ids"], i["role"], i["scenes"]) for i in verdict["required"]] == [(["C_DOGYEOM"], "supporting", ["E4_S2"])]


@pytest.mark.asyncio
@pytest.mark.parametrize("field, value", [("rc3_step3_records_enabled", False), ("rc3_step3_foundation_enabled", False),
                                          ("rc3_step3_records_projects_csv", ""),
                                          ("rc3_step3_records_projects_csv", "IvPqLgt2BOLTYtxQHMAu")])
async def test_the_service_reads_nothing_when_the_step3_rule_refuses(monkeypatch, records_open, field, value):
    from tests import rc4_e04_support as w

    store = w.Store(w.world())
    monkeypatch.setattr(gate_service, "_store", lambda: store)
    monkeypatch.setattr(records_open, field, value)
    project = "IvPqLgt2BOLTYtxQHMAu" if value == "IvPqLgt2BOLTYtxQHMAu" else w.PROJECT_ID
    assert await gate_service.verdict_for(project, {"script": {"scenes": [w.E4_S1]}}) is None
    assert store.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("error, code", [(RuntimeError("down"), G.FAILED_READ), (ValueError("x"), G.FAILED_READ)])
async def test_the_service_fails_closed_when_the_records_cannot_be_read(monkeypatch, records_open, error, code):
    from tests import rc4_e04_support as w

    monkeypatch.setattr(gate_service, "_store", lambda: w.Store(error=error))
    verdict = await gate_service.verdict_for(w.PROJECT_ID, {"script": {"scenes": [w.E4_S1]}})
    assert (verdict["status"], verdict["failed"]) == (G.STOP, code)


@pytest.mark.asyncio
async def test_the_service_fails_closed_on_a_store_refusal_and_a_script_it_cannot_read(monkeypatch, records_open):
    from tests import rc4_e04_support as w

    class Refusal(ValueError):
        code = "UNREADABLE"

    monkeypatch.setattr(gate_service, "_store", lambda: w.Store(error=Refusal("no")))
    assert (await gate_service.verdict_for(w.PROJECT_ID, {"script": {"scenes": []}}))["failed"] == "UNREADABLE"
    monkeypatch.setattr(gate_service, "_store", lambda: w.Store(w.world()))
    verdict = await gate_service.verdict_for(w.PROJECT_ID, {"script": "not a script"})
    assert (verdict["status"], verdict["failed"]) == (G.STOP, "SCRIPT")


@pytest.mark.asyncio
async def test_the_service_fails_closed_when_a_package_cannot_be_judged(monkeypatch, records_open):
    from tests import rc4_e04_support as w

    monkeypatch.setattr(gate_service, "_store", lambda: w.Store(w.world()))
    monkeypatch.setattr(gate_service.gate, "evaluate", lambda package: 1 / 0)
    verdict = await gate_service.verdict_for(w.PROJECT_ID, {"script": {"scenes": [w.E4_S1]}})
    assert (verdict["status"], verdict["failed"]) == (G.STOP, G.FAILED_READ)


@pytest.mark.asyncio
async def test_end_to_end_a_stop_then_a_start_with_a_reason(monkeypatch, records_open):
    from tests import rc4_e04_support as w

    world = World(monkeypatch, run={**APPROVED_RUN, "script": {"scenes": [w.E4_S1, w.E4_S2]}}, real_gate=True)
    monkeypatch.setattr(gate_service, "_store", lambda: w.Store(w.world()))
    req = Rc3DirectionJobSubmitRequest(project_id=w.PROJECT_ID, run_id="r")
    exc = await refused(req)
    assert exc.detail["step3"]["required"] == [{"ids": ["C_DOGYEOM"], "role": "supporting"}]
    req = Rc3DirectionJobSubmitRequest(project_id=w.PROJECT_ID, run_id="r",
                                       step3_override={"reason": REASON, "ids": ["C_DOGYEOM"]})
    await route.submit_rc3_direction_job(req, USER)
    [(_, _, _, doc)] = world.puts
    assert doc["override"]["ids"] == ["C_DOGYEOM"] and doc["required"][0]["recordKey"] == w.world().key("C_DOGYEOM")


def test_no_answer_calls_the_characters_it_stops_on_main_characters():
    """E04B-R-L7: the stop covers supporting characters, unknown roles and IDs with no record too."""
    for code, message in route._STEP3_MESSAGES.items():
        assert "main" not in message.lower(), code


UNAPPROVED_RUN = {**APPROVED_RUN, "approval": {"scriptDigest": "sd0"}}


@pytest.mark.asyncio
async def test_a_covered_start_whose_script_is_no_longer_approved_when_judged_is_refused_as_changed(monkeypatch):
    """Spot-check E04B-S-L1 (probe SP5, mutant R08) and E04B-S-I1: the gate saw a covering direction; the job creation
    made a direction all the same; by the re-judge the run's script is no longer the approved one. The start is refused
    as a changed script, the direction and its job are marked failed, nothing is recorded or queued."""
    covering = {"status": "running", "scriptDigest": "sd1"}
    world = World(monkeypatch, verdict=READY, runs=[APPROVED_RUN, APPROVED_RUN, UNAPPROVED_RUN],
                  directions=[[covering], []])
    exc = await refused(request(auto=True))
    assert exc.status_code == 409 and exc.detail["code"] == "step3_script_changed"
    assert world.queued == [] and world.puts == [] and world.verdicts == []
    assert world.updates[0][1]["status"] == "failed" and world.failed_jobs == [("job-1", "step3_gate", False)]


@pytest.mark.asyncio
async def test_a_read_that_fails_after_the_direction_is_made_marks_it_failed_and_queues_nothing(monkeypatch):
    """Spot-check E04B-S-L4: any failure between the job creation and the record (here the created direction's read)
    marks the direction and its job failed, so it is never left running and unqueued."""
    world = World(monkeypatch, verdict=READY)

    async def broken(self, project_id, run_id, direction_id):
        raise RuntimeError("firestore down")

    runs = route.get_rc3_run_service()
    monkeypatch.setattr(type(runs), "get_direction", broken)
    with pytest.raises(RuntimeError):
        await route.submit_rc3_direction_job(request(), USER)
    assert world.queued == [] and world.puts == []
    assert world.updates[0][1] == {"status": "failed", "error": {
        "stage": "step3_gate", "message": "The approval check could not be completed"}}
    assert world.failed_jobs == [("job-1", "step3_gate", False)]
