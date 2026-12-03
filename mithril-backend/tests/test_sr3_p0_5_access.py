"""Phase 0 P0-5 (SR-3, the three verified cases): who may start a story split, a character labeling, or read and set a
part's fidelity contract.

- Story splitter submit and character labeling submit: the project's owner or an admin (``require_project_access``),
  and, where a series is named, the series' owner or an admin (``require_series_access``, read on the series itself).
- Character labeling: an episode text key must be one of the project's own story files.
- RC3 fidelity GET and PUT: the project's owner or an admin, always (PUT: whatever the workflow setting).

An admin is one by ``mithrilUsers/{uid}``, never by the role the proxy forwards. Nothing is created, queued, read or
stored for a refused request.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
from app.api.routes import character_labeling_jobs as labeling
from app.api.routes import rc3_fidelity as fidelity
from app.api.routes import story_splitter_jobs as splitter
from app.models.job import CharacterLabelingJobSubmitRequest, JobStatus, StorySplitterJobSubmitRequest

PROJECTS = {"mine": {"ownerId": "u1"}, "theirs": {"ownerId": "u2"}, "legacy": {"ownerId": ""}, "AbC": {"ownerId": "u1"}}
SERIES = {"s-mine": "u1", "s-theirs": "u2", "s-ownerless": None}  # series/{id}.ownerId as series_owner reads it
ADMINS = {"a1"}
OWNER = SimpleNamespace(uid="u1", role=None)
OTHER = SimpleNamespace(uid="u2", role="user")
ADMIN = SimpleNamespace(uid="a1", role=None)
FORGED = SimpleNamespace(uid="u9", role="admin")  # says admin, is not one


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(reads=[], series_reads=[], admin_reads=[], created=[], queued=[], series_fails=False)

    async def get_project(project_id):
        state.reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def series_owner(series_id):
        state.series_reads.append(series_id)
        if state.series_fails:
            raise RuntimeError("firestore down")
        return SERIES.get(series_id)

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    def job():
        return SimpleNamespace(id=f"j{len(state.created)}", status=JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def create(request, uid):
        state.created.append((request.project_id, uid))
        return job()

    async def queue(job_id, api_key):
        state.queued.append(job_id)

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project, series_owner=series_owner))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    queue_service = SimpleNamespace(create_story_splitter_job=create, create_character_labeling_job=create)
    monkeypatch.setattr(splitter, "get_job_queue_service", lambda: queue_service)
    monkeypatch.setattr(labeling, "get_job_queue_service", lambda: queue_service)
    monkeypatch.setattr(splitter.process_story_splitter_job, "kiq", queue)
    monkeypatch.setattr(labeling.process_character_labeling_job, "kiq", queue)
    return state


def split(project_id, **extra):
    return StorySplitterJobSubmitRequest(project_id=project_id, text="이야기", **extra)


def label(project_id, series_id="s-mine", **extra):
    extra = extra or {"episode_text": "본문"}
    return CharacterLabelingJobSubmitRequest(project_id=project_id, series_id=series_id, **extra)


async def refused(call, code=403):
    with pytest.raises(HTTPException) as caught:
        await call
    assert caught.value.status_code == code
    return caught.value.detail


# --- (a) story splitter submit ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_splits_their_project(world):
    response = await splitter.submit_story_splitter_job(split("mine"), OWNER)
    assert response.job_id == "j1" and world.created == [("mine", "u1")] and world.queued == ["j1"]
    assert world.series_reads == []  # no series named: none read


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,user", [("theirs", OWNER), ("mine", OTHER), ("legacy", OWNER), ("missing", OWNER),
                                             ("missing", ADMIN), ("theirs", FORGED)])
async def test_anyone_else_cannot_split_and_nothing_is_created(world, project_id, user):
    detail = await refused(splitter.submit_story_splitter_job(split(project_id), user))
    assert detail["code"] == "forbidden" and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_admin_splits_any_existing_project(world):
    for project_id in ("mine", "theirs", "legacy"):
        await splitter.submit_story_splitter_job(split(project_id), ADMIN)
    assert [p for p, _ in world.created] == ["mine", "theirs", "legacy"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["", "p/1", "../mine", "mine ", "a" * 129])
async def test_a_project_id_that_is_no_id_is_refused_without_a_read(world, project_id):
    await refused(splitter.submit_story_splitter_job(split(project_id), ADMIN))
    assert world.reads == [] and world.created == []


@pytest.mark.asyncio
async def test_the_split_may_name_only_a_series_of_the_users_own(world):
    await splitter.submit_story_splitter_job(split("mine", series_id="s-mine"), OWNER)
    assert world.created == [("mine", "u1")] and world.series_reads == ["s-mine"]
    for series_id in ("s-theirs", "s-ownerless", "s-missing", "s/1"):
        detail = await refused(splitter.submit_story_splitter_job(split("mine", series_id=series_id), OWNER))
        assert detail["code"] == "forbidden"
    assert world.created == [("mine", "u1")] and world.queued == ["j1"]


@pytest.mark.asyncio
async def test_an_admin_may_name_any_owned_series_but_not_an_ownerless_one(world):
    await splitter.submit_story_splitter_job(split("theirs", series_id="s-theirs"), ADMIN)
    await refused(splitter.submit_story_splitter_job(split("theirs", series_id="s-ownerless"), ADMIN))
    await refused(splitter.submit_story_splitter_job(split("theirs", series_id="s-theirs"), FORGED))
    assert world.created == [("theirs", "a1")]


@pytest.mark.asyncio
async def test_a_blank_series_id_is_a_series_and_is_checked(world):
    """Review O-3: the worker writes a guide and a counter for any truthy series ID, so a blank one is checked too."""
    detail = await refused(splitter.submit_story_splitter_job(split("mine", series_id=" "), OWNER))
    assert detail["code"] == "forbidden" and world.series_reads == [" "] and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_the_project_is_checked_before_the_series(world):
    await refused(splitter.submit_story_splitter_job(split("theirs", series_id="s-mine"), OWNER))
    assert world.series_reads == []


# --- (b) character labeling submit -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_labels_their_episode_in_their_series(world):
    response = await labeling.submit_character_labeling_job(label("mine"), OWNER)
    assert response.job_id == "j1" and world.created == [("mine", "u1")] and world.series_reads == ["s-mine"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,series_id,user", [
    ("theirs", "s-theirs", OWNER),  # another user's project
    ("mine", "s-theirs", OWNER),  # another owner's series: its master characters
    ("mine", "", OWNER),
    ("mine", "s-missing", OWNER),
    ("mine", "s-ownerless", OWNER),
    ("missing", "s-mine", OWNER),
    ("theirs", "s-theirs", FORGED),
])
async def test_anyone_else_cannot_label_and_nothing_is_created(world, project_id, series_id, user):
    detail = await refused(labeling.submit_character_labeling_job(label(project_id, series_id), user))
    assert detail["code"] == "forbidden" and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_admin_labels_any_existing_project_in_any_owned_series(world):
    await labeling.submit_character_labeling_job(label("theirs", "s-theirs"), ADMIN)
    assert world.created == [("theirs", "a1")]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", [
    "mithril/mine/id-converter/source.txt",
    "mithril/mine/id-converter/chapters/f1.txt",
    f"mithril/mine/id-converter/chapters/{'a' * 64}.txt",
])
async def test_the_projects_own_story_files_may_be_labelled(world, key):
    await labeling.submit_character_labeling_job(label("mine", episode_text_s3_key=key), OWNER)
    assert world.created == [("mine", "u1")]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", [
    "mithril/theirs/id-converter/source.txt",  # another project's story
    "mithril/mine-2/id-converter/source.txt",
    "mithril/mine/id-converter/pending.txt",
    "mithril/mine/id-converter/job-1/converted.txt",
    "mithril/mine/../theirs/id-converter/source.txt",
    "mithril/mine/id-converter/chapters/sub/f1.txt",
    "mithril/mine/id-converter/chapters/f1.txt.html",  # the whole key must match
    f"mithril/mine/id-converter/chapters/{'a' * 65}.txt",
    "mithril/mine/id-converter/source.txt\n",
    "/mithril/mine/id-converter/source.txt",
    "projects/mine/rc3/run/source.txt",
])
async def test_any_other_key_is_refused_and_nothing_is_created(world, key):
    detail = await refused(labeling.submit_character_labeling_job(label("mine", episode_text_s3_key=key), OWNER), 422)
    assert detail["code"] == "invalid_source" and world.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,key", [
    ("mine", "mithril/Mine/id-converter/source.txt"),
    ("mine", "mithril/MINE/id-converter/source.txt"),
    ("mine", "mithril/mine/ID-CONVERTER/source.txt"),
    ("mine", "mithril/MINE/id-converter/chapters/f1.txt"),
    ("AbC", "mithril/abc/id-converter/source.txt"),  # project IDs are case-sensitive: "abc" is another project
])
async def test_a_key_whose_project_differs_only_in_letter_case_is_refused(world, project_id, key):
    """Review L-1 (H9): the key is compared exactly, never case-insensitively."""
    request = label(project_id, episode_text_s3_key=key)
    detail = await refused(labeling.submit_character_labeling_job(request, OWNER), 422)
    assert detail["code"] == "invalid_source" and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_a_bad_key_beside_inline_text_is_still_refused(world):
    """Review L-1 (H1): the key is checked whenever one is sent, inline text or not; it would be stored on the job."""
    request = label("mine", episode_text="본문", episode_text_s3_key="mithril/theirs/id-converter/source.txt")
    detail = await refused(labeling.submit_character_labeling_job(request, OWNER), 422)
    assert detail["code"] == "invalid_source" and world.created == [] and world.queued == []


@pytest.mark.asyncio
async def test_an_empty_key_beside_the_text_is_no_key(world):
    await labeling.submit_character_labeling_job(label("mine", episode_text="본문", episode_text_s3_key=""), OWNER)
    assert world.created == [("mine", "u1")]


@pytest.mark.asyncio
async def test_access_is_checked_before_the_key(world):
    await refused(labeling.submit_character_labeling_job(label("theirs", "s-theirs", episode_text_s3_key="x"), OWNER), 403)


@pytest.mark.asyncio
async def test_a_request_without_text_is_still_a_400_before_any_read(world):
    request = CharacterLabelingJobSubmitRequest(project_id="mine", series_id="s-mine")
    await refused(labeling.submit_character_labeling_job(request, OWNER), 400)
    assert world.reads == [] and world.series_reads == []


@pytest.mark.asyncio
async def test_a_failed_series_read_is_an_error_never_access(world):
    world.series_fails = True
    with pytest.raises(RuntimeError):
        await labeling.submit_character_labeling_job(label("mine"), OWNER)
    assert world.created == []


# --- (c) RC3 fidelity GET and PUT ---------------------------------------------------------------------------------


@pytest.fixture
def contracts(world, monkeypatch):
    calls = SimpleNamespace(service=[], downloads=[])

    async def get_fidelity_contract(project_id, part_index):
        calls.service.append(("get_contract", project_id))
        return None

    async def get_run(project_id, run_id):
        calls.service.append(("get_run", project_id))
        return {"source": {"s3Key": "k"}}

    async def set_fidelity_contract(project_id, part_index, contract, editor):
        calls.service.append(("set_contract", project_id))
        return {**contract, "version": 1}

    async def download(key, **_):
        calls.downloads.append(key)
        return "문단"

    service = SimpleNamespace(get_fidelity_contract=get_fidelity_contract, get_run=get_run,
                              set_fidelity_contract=set_fidelity_contract)
    monkeypatch.setattr(fidelity, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(fidelity, "download_text_object", download)
    return calls


@pytest.mark.asyncio
async def test_the_owner_reads_their_parts_contract_and_candidates(contracts):
    out = await fidelity.get_rc3_fidelity("mine", OWNER, run_id="r")
    assert out["contract"] is None and contracts.downloads == ["k"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,user", [("theirs", OWNER), ("mine", OTHER), ("missing", ADMIN), ("theirs", FORGED)])
async def test_anyone_else_reads_nothing(contracts, project_id, user):
    await refused(fidelity.get_rc3_fidelity(project_id, user, run_id="r"))
    assert contracts.service == [] and contracts.downloads == []


@pytest.mark.asyncio
async def test_an_admin_reads_any_existing_projects_contract(contracts):
    await fidelity.get_rc3_fidelity("theirs", ADMIN, run_id="r")
    assert contracts.downloads == ["k"]


@pytest.mark.asyncio
async def test_setting_a_contract_is_the_owners_or_an_admins_whatever_the_workflow_setting(contracts):
    request = fidelity.Rc3FidelityContractRequest(project_id="theirs", run_id="r", locked_lines=[])
    await refused(fidelity.put_rc3_fidelity(request, OWNER))
    await refused(fidelity.put_rc3_fidelity(request, FORGED))
    assert contracts.service == [] and contracts.downloads == []
    await fidelity.put_rc3_fidelity(request, OTHER)  # u2 owns "theirs"
    assert ("set_contract", "theirs") in contracts.service


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,user", [("theirs", OWNER), ("mine", OTHER), ("missing", ADMIN), ("theirs", FORGED)])
async def test_anyone_else_reads_nothing_without_a_run_too(contracts, project_id, user):
    """Review L-1 (H6): without a run the answer is the stored contract alone, and it is checked all the same."""
    await refused(fidelity.get_rc3_fidelity(project_id, user))
    assert contracts.service == [] and contracts.downloads == []


@pytest.mark.asyncio
async def test_the_owner_reads_their_contract_without_a_run(contracts):
    out = await fidelity.get_rc3_fidelity("mine", OWNER)
    assert out["contract"] is None and contracts.service == [("get_contract", "mine")] and contracts.downloads == []


@pytest.mark.asyncio
async def test_setting_a_contract_without_a_run_is_checked_too(contracts):
    """Review L-1 (H7): a contract set without a run is stored as it is, so the check never depends on the run."""
    request = fidelity.Rc3FidelityContractRequest(project_id="theirs", locked_lines=[])
    await refused(fidelity.put_rc3_fidelity(request, OWNER))
    await refused(fidelity.put_rc3_fidelity(request, FORGED))
    assert contracts.service == [] and contracts.downloads == []
    await fidelity.put_rc3_fidelity(request, OTHER)  # u2 owns "theirs"
    assert contracts.service == [("set_contract", "theirs")] and contracts.downloads == []


# --- the series check on its own -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_series_owner_is_read_on_the_series_and_compared_exactly(world):
    await access.require_series_access("s-mine", OWNER)
    for user in (SimpleNamespace(uid="U1", role=None), SimpleNamespace(uid="u1 ", role=None), SimpleNamespace(uid="", role=None)):
        await refused(access.require_series_access("s-mine", user))
    await refused(access.require_series_access(None, ADMIN))  # type: ignore[arg-type]
    assert world.admin_reads == ["U1", "u1 "]  # the owner needs no admin read; an empty uid none either


@pytest.mark.asyncio
async def test_the_new_refusals_have_fixed_bodies_that_name_no_owner_and_echo_no_key(world):
    """Phase gate GS-1 (review E-6.1): the series 403 and the story-key 422 are fixed bodies, word for word. They name
    no owner and do not echo the key that was refused."""
    key = "mithril/theirs/id-converter/source.txt"
    series = await refused(access.require_series_access("s-theirs", OWNER))
    assert series == {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}
    source = await refused(labeling.submit_character_labeling_job(label("mine", episode_text_s3_key=key), OWNER), 422)
    assert source == {"code": "invalid_source", "message": "The episode text must be one of the project's own story files"}
    assert key not in repr(source) and "u2" not in repr(series)


@pytest.mark.asyncio
@pytest.mark.parametrize("series_id", [None, 7, ["s-mine"]])
async def test_a_series_id_that_is_not_text_is_refused_without_a_read(world, series_id):
    """Phase gate GS-1: the series check reads nothing for an ID that is not text, whatever the reader would do."""
    await refused(access.require_series_access(series_id, ADMIN))  # type: ignore[arg-type]
    assert world.series_reads == [] and world.admin_reads == []


@pytest.mark.asyncio
async def test_the_series_check_ignores_the_forwarded_role(world):
    """An admin is one by mithrilUsers only, on the series check by itself too (not only behind the project check)."""
    await refused(access.require_series_access("s-theirs", FORGED))  # says admin, is not
    await refused(access.require_series_access("s-theirs", SimpleNamespace(uid="u3", role="admin")))
    await access.require_series_access("s-theirs", SimpleNamespace(uid="a1", role="user"))  # is admin, says user
    assert world.admin_reads == ["u9", "u3", "a1"]


# --- character labeling status and cancel: only the job's submitter (Phase 0 close-out; pre-existing checks, untested) --


@pytest.fixture
def labeling_jobs(monkeypatch):
    from app.models.job import JobType

    now = datetime.now(timezone.utc)
    job = SimpleNamespace(
        id="cl-1", user_id="u1", type=JobType.CHARACTER_LABELING, status=JobStatus.GENERATING, progress=5,
        series_id="s1", episode_label="ep1", extracted_characters=None, proposed_upserts=None, error_code=None,
        error_message=None, error_retryable=None, created_at=now, updated_at=now, completed_at=None,
    )
    state = SimpleNamespace(marked=[])

    async def get_job(job_id):
        return job if job_id == job.id else None

    async def mark_cancellation_requested(job_id):
        state.marked.append(job_id)
        return True

    monkeypatch.setattr(labeling, "get_job_queue_service", lambda: SimpleNamespace(
        get_job=get_job, mark_cancellation_requested=mark_cancellation_requested))
    return state


@pytest.mark.asyncio
async def test_only_the_submitter_reads_or_cancels_a_character_labeling_job(labeling_jobs):
    for call in (labeling.get_character_labeling_job_status, labeling.cancel_character_labeling_job):
        with pytest.raises(HTTPException) as caught:
            await call("cl-1", SimpleNamespace(uid="u2", role="admin"))
        assert caught.value.status_code == 403
        assert caught.value.detail == "You do not have access to this job"
    assert labeling_jobs.marked == []
    assert (await labeling.get_character_labeling_job_status("cl-1", SimpleNamespace(uid="u1", role=None))).job_id == "cl-1"
    reply = await labeling.cancel_character_labeling_job("cl-1", SimpleNamespace(uid="u1", role=None))
    assert reply["message"] == "Cancellation requested" and labeling_jobs.marked == ["cl-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [OTHER, ADMIN, FORGED, SimpleNamespace(uid="", role=None)])
async def test_only_the_project_s_owner_answers_its_state_review_items(monkeypatch, user):
    """``require_project_owner`` (D-9): the owner only, an admin no exception, with its own fixed refusal (Phase 0
    close-out: tool survivors L110 of ``rc3_access.py``)."""
    async def get_project(project_id):
        return {"p-own": {"ownerId": "u1"}, "p-none": {"ownerId": ""}}.get(project_id)

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    await access.require_project_owner("p-own", OWNER)
    for project_id in ("p-own", "p-none", "p-missing"):
        with pytest.raises(HTTPException) as caught:
            await access.require_project_owner(project_id, user)
        assert caught.value.status_code == 403
        assert caught.value.detail == {"code": "forbidden",
                                       "message": "Only the project's owner can answer its state-review items"}
