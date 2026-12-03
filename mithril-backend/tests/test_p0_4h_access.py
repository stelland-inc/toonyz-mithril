"""Phase 0 P0-4h (SR-27, SR-28, SR-29): who may use the QA-review routes, the TTS preview and the monitoring routes.

SR-27: every QA-review route reads the job named in the request (the one read needed to find its project) and checks
that project (``require_project_access``'s rule: the project's owner, or an admin by ``mithrilUsers``) before it reads
anything else of the job (its review, its source text, the jobs its review points at), writes, queues or spends. A
missing, malformed or project-less job, and a project that is missing, malformed or has no owner, get the same refusal
as another user's job. Every job reached through the checked job (the earlier re-run, the re-run to promote) and the
source text a re-run copies must be on the same project. A re-run honours the Pipeline A freeze its submit routes
apply.

SR-28: the TTS preview checks the request's project before the provider call, the upload and the spend record; the
voice ID, which becomes part of the upload's key, must be one path segment.

SR-29: every ``/monitoring`` route is an admin's by ``mithrilUsers`` (``require_admin`` on the router).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import app.api.rc3_access as access
from app.api import deps
from app.api.pipeline_a import FROZEN_MESSAGE, PIPELINE_A_TYPES
from app.api.routes import audio_tts, monitoring, qa_review
from app.config import get_settings
from app.models.job import (
    AudioTtsPreviewRequest,
    HumanReviewSubmitRequest,
    PromoteRegenerationRequest,
    RegeneratePreviewRequest,
    RegenerateRequest,
)

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
FORGED = SimpleNamespace(uid="u9", role="admin", name=None, email=None)  # says admin, is not one
EMPTY = SimpleNamespace(uid="", role=None, name=None, email=None)
ADMINS = {"a1"}
PROJECTS = {
    "solo": {"ownerId": "u1", "projectType": "text-to-video-rc3"},
    "frozen": {"ownerId": "u1", "projectType": "text-to-video"},  # a Pipeline A project
    "theirs": {"ownerId": "u2", "projectType": "text-to-video-rc3"},
    "theirs-frozen": {"ownerId": "u2", "projectType": "webnovel-trailer"},
    "ownerless": {"projectType": "text-to-video-rc3"},
    "odd-owner": {"ownerId": 7},
}
FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}
PROP_GATE, STORY_GATE = "gate7_prop_style_identity", "gate4_story_adaptation_break"


def _job(job_id, project_id, kind="prop_design_sheet", status="completed", **extra):
    fields = dict(
        id=job_id, project_id=project_id, type=SimpleNamespace(value=kind), status=SimpleNamespace(value=status),
        provider_id="wavespeed_gpt_image_2", prop_id="p1", prop_name="Lamp", prop_category="object", prompt="a lamp",
        reference_urls=[], aspect_ratio="1:1", run_id=None, style_anchors_used=[], identity_anchors_used=[],
        style_rules="", max_style_retries=2, part_index=0, genre_hint="", target_duration="5분",
        custom_instruction="", story_adaptation_mode="animation", skip_rag=False, llm_provider=None,
        story_adaptation_text_s3_key=f"story-adaptation/{project_id}/{job_id}/source.txt",
        story_adaptation_result=None,
    )
    fields.update(extra)
    return SimpleNamespace(**fields)


JOBS = {
    "j-own": _job("j-own", "solo"),
    "j-own-story": _job("j-own-story", "solo", "story_adaptation"),
    "j-theirs": _job("j-theirs", "theirs"),
    "j-theirs-story": _job("j-theirs-story", "theirs", "story_adaptation"),
    "j-ownerless": _job("j-ownerless", "ownerless", "story_adaptation"),
    "j-odd-owner": _job("j-odd-owner", "odd-owner", "story_adaptation"),
    "j-no-project": _job("j-no-project", None, "story_adaptation"),
    "j-empty-project": _job("j-empty-project", "", "story_adaptation"),
    "j-bad-project": _job("j-bad-project", "a/b", "story_adaptation"),
    "j-odd-project": _job("j-odd-project", 7, "story_adaptation"),
    "j-missing-project": _job("j-missing-project", "gone", "story_adaptation"),
    "j-frozen": _job("j-frozen", "frozen"),
    "j-frozen-story": _job("j-frozen-story", "frozen", "story_adaptation"),
    "j-theirs-frozen": _job("j-theirs-frozen", "theirs-frozen"),
    # The source text a gate-4 re-run copies, stored on the job: another project's (a forged or stale job document).
    "j-own-story-foreign-text": _job(
        "j-own-story-foreign-text", "solo", "story_adaptation",
        story_adaptation_text_s3_key="story-adaptation/theirs/j-theirs-story/source.txt"),
    "j-own-story-odd-text": _job(
        "j-own-story-odd-text", "solo", "story_adaptation",
        story_adaptation_text_s3_key="story-adaptation/solo/../theirs/source.txt"),
    # A review on the owner's job that points at another project's job (as the earlier re-run, or the one to promote).
    "j-own-foreign-regen": _job("j-own-foreign-regen", "solo", "story_adaptation"),
    "j-own-promote": _job("j-own-promote", "solo", "story_adaptation"),
    "j-own-gone-regen": _job("j-own-gone-regen", "solo", "story_adaptation"),
    "j-own-promote-gone": _job("j-own-promote-gone", "solo", "story_adaptation"),
    "j-own-promote-foreign": _job("j-own-promote-foreign", "solo", "story_adaptation"),
    "j-theirs-promote": _job("j-theirs-promote", "theirs", "story_adaptation"),
    "r-own-done": _job("r-own-done", "solo", "story_adaptation", story_adaptation_result={"clips": ["own"]}),
    "r-theirs-done": _job("r-theirs-done", "theirs", "story_adaptation",
                          story_adaptation_result={"clips": ["theirs"]}),
    "r-theirs-running": _job("r-theirs-running", "theirs", "story_adaptation", status="generating"),
}
REVIEWS = {
    ("j-own-foreign-regen", STORY_GATE): {"regeneration_job_id": "r-theirs-running", "regeneration_attempt_count": 1},
    ("j-own-foreign-regen", PROP_GATE): {"regeneration_job_id": "r-theirs-running"},
    ("j-own-promote", STORY_GATE): {"regeneration_job_id": "r-own-done"},
    ("j-theirs-promote", STORY_GATE): {"regeneration_job_id": "r-theirs-done"},
    ("j-own-gone-regen", STORY_GATE): {"regeneration_job_id": "r-gone", "regeneration_attempt_count": 1},
    ("j-own-promote-gone", STORY_GATE): {"regeneration_job_id": "r-gone"},
    ("j-own-promote-foreign", STORY_GATE): {"regeneration_job_id": "r-theirs-done"},  # another project's re-run
}


class Spent(Exception):
    """The route reached a provider call, an upload or a spend record."""


@pytest.fixture
def store(monkeypatch):
    """Projects, ``mithrilUsers``, the job queue and every side effect, each recorded."""
    state = SimpleNamespace(project_reads=[], admin_reads=[], calls=[], queued=[], downloads=[])

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))

    async def get_job(job_id):
        state.calls.append(("get_job", job_id))
        return JOBS.get(job_id)

    async def get_human_review(job_id, gate):
        state.calls.append(("get_human_review", job_id, gate))
        return dict(REVIEWS[(job_id, gate)]) if (job_id, gate) in REVIEWS else None

    async def write_human_review(job_id, gate, doc):
        state.calls.append(("write_human_review", job_id, gate, doc))

    async def create_prop_design_sheet_job(request, user_id):
        state.calls.append(("create_prop_design_sheet_job", request.project_id, user_id))
        return SimpleNamespace(id="new-prop")

    async def create_story_adaptation_job(request, user_id):
        state.calls.append(("create_story_adaptation_job", request.project_id, request.text, user_id))
        return SimpleNamespace(id="new-story")

    async def has_downstream_story_adaptation_jobs(project_id, part_index):
        state.calls.append(("has_downstream_story_adaptation_jobs", project_id, part_index))
        return False

    async def promote_story_adaptation_result(**kwargs):
        state.calls.append(("promote_story_adaptation_result", kwargs["project_id"], kwargs["job_id"]))

    queue = SimpleNamespace(
        get_job=get_job, get_human_review=get_human_review, write_human_review=write_human_review,
        create_prop_design_sheet_job=create_prop_design_sheet_job,
        create_story_adaptation_job=create_story_adaptation_job,
        has_downstream_story_adaptation_jobs=has_downstream_story_adaptation_jobs,
        promote_story_adaptation_result=promote_story_adaptation_result,
    )
    monkeypatch.setattr(qa_review, "get_job_queue_service", lambda: queue)

    async def download_text_object(key):
        state.downloads.append(key)
        return "the source text"

    monkeypatch.setattr(qa_review, "download_text_object", download_text_object)
    import app.workers.tasks as tasks

    def kiq_for(name):
        async def kiq(job_id, api_key):
            state.queued.append((name, job_id))

        return SimpleNamespace(kiq=kiq)

    for name in ("process_prop_design_sheet_job", "process_story_adaptation_job"):
        monkeypatch.setattr(tasks, name, kiq_for(name))
    monkeypatch.setattr(get_settings(), "pipeline_a_frozen", False)
    return state


def _route_call(route, job_id, gate, user):
    if route == "submit":
        return qa_review.submit_human_review(
            HumanReviewSubmitRequest(job_id=job_id, gate=gate, decision="regenerate_requested"), user)
    if route == "preview":
        return qa_review.preview_regenerate(RegeneratePreviewRequest(job_id=job_id, gate=gate), user)
    if route == "regenerate":
        return qa_review.regenerate(RegenerateRequest(job_id=job_id, gate=gate), user)
    return qa_review.promote_regeneration(PromoteRegenerationRequest(job_id=job_id, gate=gate), user)


QA_ROUTES = ["submit", "preview", "regenerate", "promote"]
WRITES = ("write_human_review", "create_prop_design_sheet_job", "create_story_adaptation_job",
          "promote_story_adaptation_result")


def _gate(route, job_id):
    job = JOBS.get(job_id)
    if route == "promote" or (job is not None and job.type.value == "story_adaptation"):
        return STORY_GATE
    return PROP_GATE


# ------------------------------------------------------------------------------------------------------------ SR-27

REFUSED_TARGETS = [
    # (job, user, the project the check read, or None when no project read is made)
    ("j-theirs", STRANGER, "theirs"),
    ("j-theirs", FORGED, "theirs"),  # the proxy's role is not trusted
    ("j-theirs-story", OWNER, "theirs"),  # a project owner, but not of this job's project
    ("j-own", STRANGER, "solo"),
    ("j-own", EMPTY, "solo"),  # no uid
    ("j-ownerless", OWNER, "ownerless"),  # a project with no owner is nobody's
    ("j-ownerless", EMPTY, "ownerless"),
    ("j-odd-owner", OWNER, "odd-owner"),
    ("j-missing-project", OWNER, "gone"),
    ("j-no-project", OWNER, None),
    ("j-empty-project", OWNER, None),
    ("j-bad-project", OWNER, None),
    ("j-odd-project", OWNER, None),
]
REFUSED_IDS = ["stranger", "forged-admin-role", "owner-of-another-project", "stranger-on-owners-job", "no-uid",
               "ownerless-project", "ownerless-no-uid", "odd-owner", "missing-project", "job-without-project",
               "empty-project", "malformed-project", "not-a-string-project"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", QA_ROUTES)
@pytest.mark.parametrize("job_id, user, project_read", REFUSED_TARGETS, ids=REFUSED_IDS)
async def test_a_qa_review_route_refuses_a_job_whose_project_is_not_the_callers(store, route, job_id, user,
                                                                                 project_read):
    with pytest.raises(HTTPException) as caught:
        await _route_call(route, job_id, _gate(route, job_id), user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert store.calls == [("get_job", job_id)]  # the job's project only: no review, no other job, no write
    assert store.project_reads == ([project_read] if project_read is not None else [])
    assert store.queued == [] and store.downloads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", QA_ROUTES)
@pytest.mark.parametrize("job_id", ["j-gone", "a/b", "", "../j-own", "j own"],
                         ids=["missing", "malformed-slash", "empty", "dot-dot", "space"])
async def test_a_qa_review_route_refuses_a_missing_or_malformed_job_like_another_users(store, route, job_id):
    with pytest.raises(HTTPException) as caught:
        await _route_call(route, job_id, STORY_GATE, OWNER)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN  # the same answer: no way to tell a missing job from another user's
    assert store.calls == ([("get_job", job_id)] if job_id == "j-gone" else [])  # a malformed ID is never read
    assert store.project_reads == []
    assert store.queued == [] and store.downloads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id, user", [("j-own", OWNER), ("j-theirs", ADMIN)], ids=["owner", "admin"])
async def test_the_review_submit_goes_on_for_the_owner_or_an_admin_on_the_checked_job(store, job_id, user):
    reply = await _route_call("submit", job_id, PROP_GATE, user)

    assert reply.job_id == job_id
    assert store.calls[0] == ("get_job", job_id)
    assert store.project_reads == [JOBS[job_id].project_id]
    written = [c for c in store.calls if c[0] == "write_human_review"]
    assert [(c[1], c[2], c[3]["reviewer_user_id"]) for c in written] == [(job_id, PROP_GATE, user.uid)]


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id, user", [("j-own", OWNER), ("j-theirs", ADMIN)], ids=["owner", "admin"])
async def test_the_preview_goes_on_for_the_owner_or_an_admin(store, job_id, user):
    reply = await _route_call("preview", job_id, PROP_GATE, user)

    assert reply.eligible is True
    assert store.calls == [("get_job", job_id), ("get_human_review", job_id, PROP_GATE)]
    assert store.project_reads == [JOBS[job_id].project_id]
    assert store.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id, user", [("j-own", OWNER), ("j-theirs", ADMIN)], ids=["owner", "admin"])
async def test_a_prop_rerun_goes_on_for_the_owner_or_an_admin_in_the_checked_project(store, job_id, user):
    reply = await _route_call("regenerate", job_id, PROP_GATE, user)

    project_id = JOBS[job_id].project_id
    assert reply.regeneration_job_id == "new-prop"
    assert store.project_reads == [project_id]
    assert ("create_prop_design_sheet_job", project_id, user.uid) in store.calls
    assert store.queued == [("process_prop_design_sheet_job", "new-prop")]
    assert [c[1] for c in store.calls if c[0] == "write_human_review"] == [job_id]  # the checked job, no other


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id, user", [("j-own-story", OWNER), ("j-theirs-story", ADMIN)], ids=["owner", "admin"])
async def test_a_story_rerun_copies_only_the_checked_projects_source_text(store, job_id, user):
    reply = await _route_call("regenerate", job_id, STORY_GATE, user)

    project_id = JOBS[job_id].project_id
    assert reply.regeneration_job_id == "new-story"
    assert store.project_reads == [project_id]
    assert store.downloads == [f"story-adaptation/{project_id}/{job_id}/source.txt"]
    assert ("create_story_adaptation_job", project_id, "the source text", user.uid) in store.calls
    assert store.queued == [("process_story_adaptation_job", "new-story")]


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id", ["j-own-story-foreign-text", "j-own-story-odd-text"], ids=["foreign", "malformed"])
async def test_a_story_rerun_refuses_a_source_text_that_is_not_the_jobs_project(store, job_id):
    with pytest.raises(HTTPException) as caught:
        await _route_call("regenerate", job_id, STORY_GATE, OWNER)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert store.downloads == []  # the other project's text is never read
    assert not [c for c in store.calls if c[0] in WRITES]
    assert store.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["preview", "regenerate"])
@pytest.mark.parametrize("gate", [STORY_GATE, PROP_GATE])
async def test_a_rerun_refuses_an_earlier_rerun_on_another_project(store, route, gate):
    with pytest.raises(HTTPException) as caught:
        await _route_call(route, "j-own-foreign-regen", gate, OWNER)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert not [c for c in store.calls if c[0] in WRITES]
    assert store.queued == [] and store.downloads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("job_id, user, regen", [("j-own-promote", OWNER, "r-own-done"),
                                                 ("j-theirs-promote", ADMIN, "r-theirs-done")],
                         ids=["owner", "admin"])
async def test_a_promote_goes_on_for_the_owner_or_an_admin_with_a_rerun_of_the_same_project(store, job_id, user,
                                                                                         regen):
    reply = await _route_call("promote", job_id, STORY_GATE, user)

    project_id = JOBS[job_id].project_id
    assert reply.regeneration_job_id == regen
    assert ("promote_story_adaptation_result", project_id, regen) in store.calls
    assert store.project_reads == [project_id]


@pytest.mark.asyncio
async def test_a_rerun_goes_on_when_the_earlier_rerun_no_longer_exists(store):
    """A review naming a re-run that is gone: nothing to compare, so the re-run is not in flight (as before)."""
    reply = await _route_call("regenerate", "j-own-gone-regen", STORY_GATE, OWNER)

    assert reply.attempt_number == 2
    assert ("get_job", "r-gone") in store.calls
    assert store.queued == [("process_story_adaptation_job", "new-story")]


@pytest.mark.asyncio
async def test_a_promote_answers_a_rerun_that_no_longer_exists_as_not_finished(store):
    with pytest.raises(HTTPException) as caught:
        await _route_call("promote", "j-own-promote-gone", STORY_GATE, OWNER)

    assert caught.value.status_code == 409
    assert not [c for c in store.calls if c[0] in WRITES]


@pytest.mark.asyncio
async def test_a_promote_refuses_a_rerun_of_another_project(store):
    """The owner's job, whose review names another project's finished re-run: its result is never copied in."""
    with pytest.raises(HTTPException) as caught:
        await _route_call("promote", "j-own-promote-foreign", STORY_GATE, OWNER)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert not [c for c in store.calls if c[0] in WRITES or c[0] == "has_downstream_story_adaptation_jobs"]


@pytest.mark.asyncio
async def test_a_promote_still_refuses_another_gate_before_any_read(store):
    with pytest.raises(HTTPException) as caught:
        await _route_call("promote", "j-theirs", PROP_GATE, STRANGER)
    assert caught.value.status_code == 400
    assert store.calls == [] and store.project_reads == []


# --- the Pipeline A freeze (the switch the prop-design and story-adaptation submit routes apply) ---------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("project_type", sorted(PIPELINE_A_TYPES))  # Phase 0 P0-4j (P4h-R-L2): every Pipeline A type
@pytest.mark.parametrize("job_id, gate", [("j-frozen", PROP_GATE), ("j-frozen-story", STORY_GATE)],
                         ids=["prop", "story"])
async def test_a_rerun_in_a_frozen_pipeline_a_project_is_refused_while_the_freeze_is_on(store, monkeypatch, job_id,
                                                                                        gate, project_type):
    monkeypatch.setitem(PROJECTS, "frozen", {"ownerId": "u1", "projectType": project_type})
    monkeypatch.setattr(get_settings(), "pipeline_a_frozen", True)
    with pytest.raises(HTTPException) as caught:
        await _route_call("regenerate", job_id, gate, OWNER)

    assert caught.value.status_code == 423
    assert caught.value.detail == {"code": "pipeline_a_frozen", "message": FROZEN_MESSAGE}  # the guard's own body
    assert store.calls == [("get_job", job_id)]  # after the project check, before the review, any read or queueing
    assert store.project_reads == ["frozen"]  # the project the check read, not a second read
    assert store.queued == [] and store.downloads == []


@pytest.mark.asyncio
async def test_the_freeze_answers_a_stranger_with_the_project_refusal(store, monkeypatch):
    monkeypatch.setattr(get_settings(), "pipeline_a_frozen", True)
    with pytest.raises(HTTPException) as caught:
        await _route_call("regenerate", "j-theirs-frozen", PROP_GATE, STRANGER)
    assert caught.value.status_code == 403  # the project type is never told to a stranger
    assert store.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("frozen, job_id", [(False, "j-frozen"), (True, "j-own")], ids=["switch-off", "rc3-project"])
async def test_a_rerun_goes_on_when_the_freeze_is_off_or_the_project_is_not_pipeline_a(store, monkeypatch, frozen,
                                                                                      job_id):
    monkeypatch.setattr(get_settings(), "pipeline_a_frozen", frozen)
    await _route_call("regenerate", job_id, PROP_GATE, OWNER)
    assert store.queued == [("process_prop_design_sheet_job", "new-prop")]


# ------------------------------------------------------------------------------------------------------------ SR-28


@pytest.fixture
def tts(store, monkeypatch):
    async def synthesize_dialogue(text, voice_id, api_key):
        store.calls.append(("synthesize_dialogue", voice_id, api_key))
        return b"mp3"

    async def upload_video(data, key, content_type):
        store.calls.append(("upload_video", key))
        return f"https://cdn.example.com/{key}"

    async def record(**kwargs):
        store.calls.append(("record_credit", kwargs["user_id"], kwargs["project_id"]))

    monkeypatch.setattr(audio_tts, "synthesize_dialogue", synthesize_dialogue)
    monkeypatch.setattr(audio_tts, "upload_video", upload_video)
    monkeypatch.setattr(audio_tts, "_record_preview_credit", record)
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "server-key")
    return store


def _tts(project_id, user, voice_id="21m00Tcm4TlvDq8ikWAM", api_key=None):
    return audio_tts.preview_dialogue_tts(
        AudioTtsPreviewRequest(project_id=project_id, scene_index=1, clip_index=2, text="안녕", voice_id=voice_id,
                               api_key=api_key), user)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, user, api_key, project_read",
    [
        ("theirs", STRANGER, None, "theirs"),
        ("theirs", FORGED, None, "theirs"),
        ("theirs", OWNER, None, "theirs"),
        ("theirs", STRANGER, "callers-own-key", "theirs"),  # the caller's own key still uploads into the project
        ("solo", EMPTY, None, "solo"),
        ("ownerless", OWNER, None, "ownerless"),
        ("odd-owner", OWNER, None, "odd-owner"),
        ("gone", OWNER, None, "gone"),
        ("a/b", OWNER, None, None),
        ("..", OWNER, None, None),
        ("solo/audio", OWNER, None, None),
    ],
    ids=["stranger", "forged-admin-role", "owner-of-another-project", "callers-key", "no-uid", "ownerless",
         "odd-owner", "missing", "malformed-slash", "dot-dot", "nested"],
)
async def test_the_tts_preview_refuses_a_project_that_is_not_the_callers(tts, project_id, user, api_key,
                                                                         project_read):
    with pytest.raises(HTTPException) as caught:
        await _tts(project_id, user, api_key=api_key)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert tts.calls == []  # no provider call, no upload, no spend record
    assert tts.project_reads == ([project_read] if project_read else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("voice_id", ["a/b", "../../theirs/x", "v id", "v.1", "v_1", "v-1", "x" * 65, "v\n1"],
                         ids=["slash", "dot-dot", "space", "dot", "underscore", "dash", "too-long", "newline"])
async def test_the_tts_preview_refuses_a_voice_id_that_is_not_one_key_segment(tts, voice_id):
    with pytest.raises(HTTPException) as caught:
        await _tts("solo", OWNER, voice_id=voice_id)

    assert caught.value.status_code == 400
    assert caught.value.detail == "voice_id is malformed"
    assert tts.calls == []


@pytest.mark.asyncio
async def test_the_tts_preview_checks_the_project_before_the_voice(tts):
    with pytest.raises(HTTPException) as caught:
        await _tts("theirs", STRANGER, voice_id="a/b")
    assert caught.value.status_code == 403
    assert tts.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, user", [("solo", OWNER), ("theirs", ADMIN)], ids=["owner", "admin"])
async def test_the_tts_preview_goes_on_for_the_owner_or_an_admin_in_the_checked_project(tts, project_id, user):
    reply = await _tts(project_id, user, voice_id="x" * 63 + "A")

    key = reply.s3_file_name
    assert key.startswith(f"projects/{project_id}/audio/preview/s1_c2_{'x' * 63}A_")
    assert tts.project_reads == [project_id]
    assert [c[0] for c in tts.calls] == ["synthesize_dialogue", "upload_video", "record_credit"]
    assert tts.calls[1] == ("upload_video", key)
    assert tts.calls[2] == ("record_credit", user.uid, project_id)


@pytest.mark.asyncio
async def test_the_tts_preview_still_answers_a_missing_field_with_400(tts):
    with pytest.raises(HTTPException) as caught:
        await _tts("", OWNER)
    assert caught.value.status_code == 400
    assert tts.calls == [] and tts.project_reads == []


# ------------------------------------------------------------------------------------------------------------ SR-29

MONITORING_CALLS = [
    "/monitoring/firestore-metrics",
    "/monitoring/job-metrics",
    "/monitoring/provider-metrics",
    "/monitoring/qa-report",
    "/monitoring/qa-report?scan_limit=20000&range=7d",
    "/monitoring/judge-report",
    "/monitoring/judge-report?scan_limit=99999",  # refused before the query is even validated
]


class _Seen:
    """A stand-in: any attribute, called or awaited, is recorded and stops the route."""

    def __init__(self, name, state):
        self._name, self._state = name, state

    def __getattr__(self, attr):
        return _Seen(f"{self._name}.{attr}", self._state)

    def __call__(self, *args, **kwargs):
        self._state.calls.append(self._name)
        raise Spent(self._name)


@pytest.fixture
def monitoring_app(store, monkeypatch):
    for name in ("get_monitoring_service", "health_metrics", "provider_metrics", "get_job_queue_service",
                 "_cache_get", "_cache_set"):
        assert hasattr(monitoring, name), name
        monkeypatch.setattr(monitoring, name, _Seen(f"monitoring.{name}", store))
    application = FastAPI()
    application.include_router(monitoring.router)
    caller = {}
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(**caller["user"])
    return SimpleNamespace(client=TestClient(application, raise_server_exceptions=False), caller=caller, state=store)


@pytest.mark.parametrize("path", MONITORING_CALLS)
@pytest.mark.parametrize(
    "user", [{"uid": "u3", "role": "user"}, {"uid": "u9", "role": "admin"}, {"uid": ""}],
    ids=["user", "forged-admin-role", "no-uid"],
)
def test_a_monitoring_route_refuses_a_non_admin(monitoring_app, path, user):
    monitoring_app.caller["user"] = user
    reply = monitoring_app.client.get(path)
    assert reply.status_code == 403
    assert reply.json() == {"detail": "Admin only"}
    assert monitoring_app.state.calls == []  # no metrics, no cache, no job scan
    assert monitoring_app.state.admin_reads == [user["uid"]]


@pytest.mark.parametrize("path", [p for p in MONITORING_CALLS if "99999" not in p])
def test_a_monitoring_route_goes_on_for_an_admin(monitoring_app, path):
    monitoring_app.caller["user"] = {"uid": "a1"}
    reply = monitoring_app.client.get(path)
    assert reply.status_code != 403
    assert monitoring_app.state.calls  # it went past the check
    assert monitoring_app.state.admin_reads == ["a1"]


def test_every_monitoring_route_carries_the_admin_check():
    routes = [r for r in monitoring.router.routes if isinstance(r, APIRoute)]
    assert len(routes) == 5
    for route in routes:
        assert deps.require_admin in [d.call for d in route.dependant.dependencies], route.path
