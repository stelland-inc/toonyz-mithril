"""Spend gate on the two paid preview tools (A4: P4h-SW-3 with P4g-O-2) and the credit label allow-list (A6: P4k-SW-1),
off-baseline: recorded on the **base** before any code of this slice exists.

The slice adds ``enforce_spend`` (the #1053 spend check) to the TTS preview route and to the series video guide
regeneration route. ``enforce_spend`` does nothing while ``credit_limit_enabled`` is off, so with the switch off both
routes must behave exactly as on the base: the same reads, the same provider call, the same upload, the same spend
record and the same answer. The slice also closes the label set of the direct credit route (``POST /credits/record``);
every label the code sends today is in that set, so for those labels the route must book exactly as on the base.

``fixtures/spend_gate_previews_off_baseline.json`` holds, per scenario, the SHA-256 of the scenario's trace: every call
the route made into its stores, the credits service (admin reads, balance reads, spend records with their cost), the
provider (model, a digest of the whole prompt, the schema, every other argument), the upload, and the answer (the reply,
or the refusal's status and detail). Every scenario runs with ``credit_limit_enabled`` off, and with an account whose
stored balance is zero, so a check that read it would refuse. Offline and $0: every provider, store and upload is a fake.

Written with ``SPEND_GATE_BASELINE_WRITE=<path>`` on a ``git archive`` of the base (only this file added).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
import app.services.credits as credits
import app.services.firestore as firestore
import app.workers.handlers.series_video_guide as guide_handler
from app.api import rc3_spend
from app.api.routes import audio_tts, series_video_guide
from app.api.routes import credits as credits_route
from app.config import get_settings
from app.models.job import AudioTtsPreviewRequest, SeriesVideoGuideRegenerateRequest
from app.providers.llm.base import Usage

GOLDEN = Path(__file__).parent / "fixtures" / "spend_gate_previews_off_baseline.json"
WRITE = os.environ.get("SPEND_GATE_BASELINE_WRITE")
BASE = "3a4a9b931"
OUT: dict[str, str] = {}

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
USERS = {"owner": OWNER, "stranger": STRANGER, "admin": ADMIN}
ADMINS = {"a1"}
SERIES = {"s-own": "u1", "s-theirs": "u2"}
PROJECTS = {
    "solo": {"ownerId": "u1", "seriesId": "s-own"},
    "theirs": {"ownerId": "u2", "seriesId": "s-theirs"},
}
# A stored balance of zero: a spend check that read it would refuse every paid call.
EMPTY_BALANCE = {"granted_usd": 0.0, "total_used_usd": 4.0, "baseline_used_usd": 4.0}
RAW_GUIDE = {
    "series_title": "The Regression",
    "genre": "revenge melodrama",
    "directing_philosophy": "Long static holds.",
    "world_tone": "Cold and gilded.",
    "recurring_visual_motifs": ["crowns tied to loss"],
    "character_directing_notes": [{"character_id": "LEON_PRESENT", "note": "Always framed off-center"}],
    "prohibitions": ["no unmotivated slow motion"],
}
GLOSSARY = [{"name": "Leon", "type": "character", "role": "lead",
             "variants": [{"id": "LEON_PRESENT", "description": "a tired knight"}]}]
PARTS = [{"text": "첫 화의 이야기. " * 40, "cliffhangerSentence": "그가 돌아왔다."}, {"text": "둘째 화. " * 30}]


def _jsonable(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, bytes):
        return {"bytes": hashlib.sha256(value).hexdigest()}
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump())
    if hasattr(value, "__dict__"):
        return _jsonable(vars(value))
    return repr(value)


def _digest(trace) -> str:
    return hashlib.sha256(json.dumps(_jsonable(trace), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class _Credits:
    """The credits service: admin reads, balance reads and spend records, each in the trace."""

    def __init__(self, trace, fail_record=False):
        self._trace, self._fail_record = trace, fail_record

    async def is_admin(self, uid):
        self._trace.append(("credits.is_admin", uid))
        return uid in ADMINS

    async def get_user_summary(self, uid, *args, **kwargs):
        self._trace.append(("credits.get_user_summary", uid))
        return dict(EMPTY_BALANCE)

    async def record_credit(self, **kwargs):
        # 12-17: the cost-ledger detail record (``ledger=``) is new since the base and carries a fresh call key per call;
        # the booking the base pinned is the rest.
        kwargs.pop("ledger", None)
        if str(kwargs.get("job_id", "")).startswith("direct-"):
            kwargs["job_id"] = "direct-<uuid>"
        kwargs["cost_usd"] = round(float(kwargs["cost_usd"]), 12)
        self._trace.append(("credits.record_credit", kwargs))
        if self._fail_record:
            raise RuntimeError("ledger down")

    def __getattr__(self, name):
        async def other(*args, **kwargs):
            self._trace.append((f"credits.{name}", args, kwargs))
            return None

        return other


@pytest.fixture
def world(monkeypatch):
    """Projects, series, the credits service, the spend check's other reads; the switch off, every setting the routes
    read set to its default."""
    trace: list = []
    state = SimpleNamespace(trace=trace, fail_record=False)

    async def get_project(project_id):
        trace.append(("get_project", project_id))
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def series_owner(series_id):
        trace.append(("series_owner", series_id))
        return SERIES.get(series_id)

    monkeypatch.setattr(access, "get_rc3_run_service",
                        lambda: SimpleNamespace(get_project=get_project, series_owner=series_owner))

    def service():
        return _Credits(trace, state.fail_record)

    for module in (credits, rc3_spend, credits_route, guide_handler):
        monkeypatch.setattr(module, "get_credits_service", service)

    async def committed_usd(uid):
        trace.append(("committed_usd", uid))
        return 0.0

    monkeypatch.setattr(rc3_spend, "committed_usd", committed_usd)
    settings = get_settings()
    monkeypatch.setattr(settings, "credit_limit_enabled", False)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "server-eleven")
    monkeypatch.setattr(settings, "gemini_api_key", "server-gemini")
    monkeypatch.setattr(settings, "story_adaptation_llm_provider", "gemini")
    monkeypatch.setattr(settings, "story_adaptation_reasoning_llm_model", "gemini-3.5-flash-lite")
    return state


async def _outcome(call, trace):
    try:
        reply = await call
    except HTTPException as exc:
        trace.append(("refused", exc.status_code, exc.detail))
    else:
        trace.append(("reply", reply))
    return trace


def _check(name, trace):
    digest = _digest(trace)
    if WRITE:
        OUT[name] = digest
        return
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert name in golden["scenarios"], f"{name} is not in the off-baseline"
    assert digest == golden["scenarios"][name], f"{name} differs from the base {golden['base']}"


# ------------------------------------------------------------------------------------------------------- TTS preview

TTS = {
    # name: (user, project, text, voice, api key, server key, provider error, ledger fails)
    "owner": ("owner", "solo", "안녕", "21m00Tcm4TlvDq8ikWAM", None, "server-eleven", False, False),
    "admin-other-project": ("admin", "theirs", "안녕하세요", "21m00Tcm4TlvDq8ikWAM", None, "server-eleven", False,
                            False),
    "acting-note": ("owner", "solo", "C_YOON_TAESEOB_PRESENT [속삭이며]: 조용히 해.", "abc123", None, "server-eleven",
                    False, False),
    "own-key": ("owner", "solo", "안녕", "abc123", "callers-key", "server-eleven", False, False),
    "longest": ("owner", "solo", "가" * 5000, "abc123", None, "server-eleven", False, False),
    "too-long": ("owner", "solo", "가" * 5001, "abc123", None, "server-eleven", False, False),
    "stranger": ("stranger", "theirs", "안녕", "abc123", None, "server-eleven", False, False),
    "missing-field": ("owner", "", "안녕", "abc123", None, "server-eleven", False, False),
    "blank-text": ("owner", "solo", "   ", "abc123", None, "server-eleven", False, False),
    "malformed-voice": ("owner", "solo", "안녕", "a/b", None, "server-eleven", False, False),
    "no-key": ("owner", "solo", "안녕", "abc123", None, "", False, False),
    "provider-fails": ("owner", "solo", "안녕", "abc123", None, "server-eleven", True, False),
    "ledger-fails": ("owner", "solo", "안녕", "abc123", None, "server-eleven", False, True),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(TTS))
async def test_the_tts_preview_with_the_switch_off_is_the_base(world, monkeypatch, name):
    user, project_id, text, voice, api_key, server_key, provider_fails, ledger_fails = TTS[name]
    trace = world.trace
    world.fail_record = ledger_fails
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", server_key)

    async def synthesize_dialogue(spoken, voice_id, key):
        trace.append(("synthesize_dialogue", spoken, voice_id, key))
        if provider_fails:
            raise RuntimeError("provider said no")
        return b"mp3:" + spoken.encode("utf-8")

    async def upload_video(data, key, content_type):
        trace.append(("upload_video", data, key, content_type))
        return f"https://cdn.example.com/{key}"

    monkeypatch.setattr(audio_tts, "synthesize_dialogue", synthesize_dialogue)
    monkeypatch.setattr(audio_tts, "upload_video", upload_video)
    request = AudioTtsPreviewRequest(project_id=project_id, scene_index=1, clip_index=2, text=text, voice_id=voice,
                                     api_key=api_key)
    await _outcome(audio_tts.preview_dialogue_tts(request, USERS[user]), trace)
    _check(f"tts/{name}", trace)


# ------------------------------------------------------------------------------------------- series video guide

GUIDE = {
    # name: (user, project, series, existing guide, splits, api key, genre hint, server key, provider error, ledger)
    "owner": ("owner", "solo", "s-own", {"version": 3, "genre": "old"}, {"parts": PARTS}, None, None,
              "server-gemini", False, False),
    "admin-other-series": ("admin", "theirs", "s-theirs", None, {"parts": PARTS}, None, "thriller", "server-gemini",
                           False, False),
    "first-guide": ("owner", "solo", "s-own", None, None, None, None, "server-gemini", False, False),
    "split-in-s3": ("owner", "solo", "s-own", {"version": 1}, {"resultKey": "splits/solo.json"}, None, None,
                    "server-gemini", False, False),
    "own-key": ("owner", "solo", "s-own", {"version": 1}, {"parts": PARTS}, "callers-key", "romance",
                "server-gemini", False, False),
    "provider-fails": ("owner", "solo", "s-own", {"version": 2}, {"parts": PARTS}, None, None, "server-gemini", True,
                       False),
    "no-key": ("owner", "solo", "s-own", {"version": 2}, {"parts": PARTS}, None, None, "", False, False),
    "ledger-fails": ("owner", "solo", "s-own", {"version": 2}, {"parts": PARTS}, None, None, "server-gemini", False,
                     True),
    "stranger-project": ("stranger", "theirs", "s-theirs", {"version": 2}, {"parts": PARTS}, None, None,
                         "server-gemini", False, False),
    "foreign-series": ("owner", "solo", "s-theirs", {"version": 2}, {"parts": PARTS}, None, None, "server-gemini",
                       False, False),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(GUIDE))
async def test_the_guide_regeneration_with_the_switch_off_is_the_base(world, monkeypatch, name):
    user, project_id, series_id, existing, splits, api_key, genre, server_key, provider_fails, ledger_fails = (
        GUIDE[name])
    trace = world.trace
    world.fail_record = ledger_fails
    monkeypatch.setattr(get_settings(), "gemini_api_key", server_key)

    async def guide_get(sid):
        trace.append(("guide.get", sid))
        return dict(existing) if existing else None

    async def guide_save(sid, guide, version):
        trace.append(("guide.save", sid, guide, version))

    async def get_data(pid):
        trace.append(("id_converter.get_data", pid))
        return {"glossary": GLOSSARY}

    async def get_story_splits(pid):
        trace.append(("story_splits.get", pid))
        return dict(splits) if splits else None

    async def download_json_object(key):
        trace.append(("download_json_object", key))
        return PARTS

    class Provider:
        async def generate_structured(self, model, prompt, schema, **kwargs):
            trace.append(("llm.generate_structured", model, hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                          schema, kwargs))
            if provider_fails:
                raise RuntimeError("provider said no")
            return dict(RAW_GUIDE), Usage(input_tokens=1200, output_tokens=300, total_tokens=1500,
                                          thinking_tokens=90)

    def get_llm_provider(name_):
        trace.append(("get_llm_provider", name_))
        return Provider()

    monkeypatch.setattr(series_video_guide, "get_series_video_guide_service",
                        lambda: SimpleNamespace(get=guide_get, save=guide_save))
    monkeypatch.setattr(series_video_guide, "get_id_converter_service", lambda: SimpleNamespace(get_data=get_data))
    monkeypatch.setattr(series_video_guide, "download_json_object", download_json_object)
    monkeypatch.setattr(firestore, "get_story_splits_service",
                        lambda: SimpleNamespace(get_story_splits=get_story_splits))
    monkeypatch.setattr(guide_handler, "get_llm_provider", get_llm_provider)
    request = SeriesVideoGuideRegenerateRequest(series_id=series_id, project_id=project_id, genre_hint=genre,
                                                api_key=api_key)
    await _outcome(series_video_guide.regenerate_series_video_guide(request, USERS[user]), trace)
    _check(f"guide/{name}", trace)


# ------------------------------------------------------------------------------------------ direct credit route

# Every (job type, provider, cost kind) the app's callers of ``POST /credits/record`` send on the base (the Next.js
# helpers in ``src/lib/ai/recordCredit.ts``; text callers leave the provider at its default, "gemini").
KNOWN = [
    ("bg_plan_prompts", "gemini", "text"), ("bg_analyze", "gemini", "text"),
    ("background", "z_image_turbo", "image"), ("dataset_evaluate", "gemini", "text"),
    ("dataset_repair", "gemini", "text"), ("character_sheet_master", "gemini", "image"),
    ("character_style_lock", "gemini", "text"), ("character_sheet_profile", "gemini", "image"),
    ("manga_detect_character_bbox", "gemini", "text"), ("i2v_extract_characters", "gemini", "text"),
    ("i2v_split_start_end", "gemini", "text"), ("i2v_suggest_palette", "gemini", "text"),
    ("i2v_analyze_storyboard", "gemini", "text"), ("prop_design_sheet", "gemini", "image"),
    ("bg_generate_name", "gemini", "text"), ("prop_generate_name", "gemini", "text"), ("prop_detect", "gemini", "text"),
]
PROJECT_CASES = {"own": "solo", "other": "theirs", "none": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("job_type, provider_id, kind", KNOWN, ids=[k[0] for k in KNOWN])
@pytest.mark.parametrize("project_case", list(PROJECT_CASES))
async def test_the_direct_credit_route_books_every_label_in_use_as_on_the_base(world, job_type, provider_id, kind,
                                                                                project_case):
    trace = world.trace
    body = credits_route.RecordCreditRequest(
        model="gemini-3.8-flash", input_tokens=1000, output_tokens=200, thinking_tokens=50, job_type=job_type,
        provider_id=provider_id, project_id=PROJECT_CASES[project_case], cost_kind=kind)
    await _outcome(credits_route.record_direct_credit(body, OWNER), trace)
    _check(f"record/{job_type}/{provider_id}/{kind}/{project_case}", trace)


def test_zz_write_the_off_baseline():
    """Runs last in this file: with ``SPEND_GATE_BASELINE_WRITE`` set, writes the hashes the other tests made."""
    if not WRITE:
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        assert golden["base"] == BASE
        assert re.fullmatch(r"[0-9a-f]{9}", golden["base"])
        expected = len(TTS) + len(GUIDE) + len(KNOWN) * len(PROJECT_CASES)
        assert len(golden["scenarios"]) == expected
        return
    Path(WRITE).write_text(
        json.dumps({"base": BASE, "scenarios": dict(sorted(OUT.items()))}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )
