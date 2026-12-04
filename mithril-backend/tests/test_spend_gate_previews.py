"""Spend-gate slice (coordinator decisions A4 and A6, 2026-12-05).

A4 (P4h-SW-3 with P4g-O-2): the TTS preview and the series video guide regeneration call a paid provider on the server
key. Both now ask the #1053 spend check (``enforce_spend``) before the provider call, any upload and the spend record:
with ``credit_limit_enabled`` on, an account whose balance cannot cover the call is refused with 402 and nothing is
paid, uploaded, read for the guide or booked; admins always pass. With the switch off nothing changes (the off-baseline,
``test_spend_gate_previews_off_baseline.py``, recorded on the base). The label the check estimates is the label the call
is booked under, and the preview's estimate is exactly its booked cost.

A6 (P4k-SW-1): the direct credit route books under a closed label set (``DIRECT_CREDIT_LABELS``, the labels the app's
callers send today); any other label is booked as ``other``, at the cost it would have had, so the global stats document
gains no new keys from the route and no cost is dropped.
"""

from __future__ import annotations

import inspect
import logging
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
from app.core import credit_limit
from app.models.job import AudioTtsPreviewRequest, SeriesVideoGuideRegenerateRequest
from app.providers.llm.base import Usage
from app.services.credits import get_credit_cost, get_text_cost, get_tts_cost
from tests.test_credits_balance import _service

OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
ADMINS = {"a1"}
SERIES = {"s-own": "u1", "s-theirs": "u2"}
PROJECTS = {"solo": {"ownerId": "u1", "seriesId": "s-own"}, "theirs": {"ownerId": "u2", "seriesId": "s-theirs"}}
RAW_GUIDE = {"series_title": "T", "genre": "g", "directing_philosophy": "d", "world_tone": "w",
             "recurring_visual_motifs": [], "character_directing_notes": [], "prohibitions": []}
SPOKEN = "조용히 해."
VOICE = "abc123"


@pytest.fixture
def world(monkeypatch):
    """Projects, series, the credits service with one stored account, the provider, the upload and the guide's stores;
    everything each route does is recorded in ``calls``, in order."""
    state = SimpleNamespace(calls=[], account={}, committed=0.0)

    async def get_project(project_id):
        state.calls.append(("get_project", project_id))
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def series_owner(series_id):
        state.calls.append(("series_owner", series_id))
        return SERIES.get(series_id)

    monkeypatch.setattr(access, "get_rc3_run_service",
                        lambda: SimpleNamespace(get_project=get_project, series_owner=series_owner))

    async def is_admin(uid):
        state.calls.append(("is_admin", uid))
        return uid in ADMINS

    async def get_user_summary(uid, *args, **kwargs):
        state.calls.append(("get_user_summary", uid))
        return dict(state.account)

    async def record_credit(**kwargs):
        state.calls.append(("record_credit", kwargs))

    service = SimpleNamespace(is_admin=is_admin, get_user_summary=get_user_summary, record_credit=record_credit)
    for module in (credits, rc3_spend, guide_handler):
        monkeypatch.setattr(module, "get_credits_service", lambda: service)

    async def committed_usd(uid):
        state.calls.append(("committed_usd", uid))
        return state.committed

    monkeypatch.setattr(rc3_spend, "committed_usd", committed_usd)

    async def synthesize_dialogue(spoken, voice_id, key):
        state.calls.append(("synthesize_dialogue", spoken, key))
        return b"mp3"

    async def upload_video(data, key, content_type):
        state.calls.append(("upload_video", key))
        return f"https://cdn.example.com/{key}"

    monkeypatch.setattr(audio_tts, "synthesize_dialogue", synthesize_dialogue)
    monkeypatch.setattr(audio_tts, "upload_video", upload_video)

    async def guide_get(series_id):
        state.calls.append(("guide.get", series_id))
        return {"version": 2}

    async def guide_save(series_id, guide, version):
        state.calls.append(("guide.save", series_id, version))

    async def get_data(project_id):
        state.calls.append(("glossary", project_id))
        return {"glossary": []}

    async def get_story_splits(project_id):
        state.calls.append(("splits", project_id))
        return {"parts": [{"text": "이야기"}]}

    class Provider:
        async def generate_structured(self, model, prompt, schema, **kwargs):
            state.calls.append(("generate_structured", model))
            return dict(RAW_GUIDE), Usage(input_tokens=1000, output_tokens=100, total_tokens=1100)

    monkeypatch.setattr(series_video_guide, "get_series_video_guide_service",
                        lambda: SimpleNamespace(get=guide_get, save=guide_save))
    monkeypatch.setattr(series_video_guide, "get_id_converter_service", lambda: SimpleNamespace(get_data=get_data))
    monkeypatch.setattr(firestore, "get_story_splits_service",
                        lambda: SimpleNamespace(get_story_splits=get_story_splits))
    monkeypatch.setattr(guide_handler, "get_llm_provider", lambda name: Provider())
    settings = get_settings()
    monkeypatch.setattr(settings, "credit_limit_enabled", True)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "server-eleven")
    monkeypatch.setattr(settings, "gemini_api_key", "server-gemini")
    return state


def _names(state):
    return [call[0] for call in state.calls]


def _tts(user=OWNER, project_id="solo", text=f"C_YOON_PRESENT [속삭이며]: {SPOKEN}", voice_id=VOICE, api_key=None):
    request = AudioTtsPreviewRequest(project_id=project_id, scene_index=1, clip_index=2, text=text, voice_id=voice_id,
                                     api_key=api_key)
    return audio_tts.preview_dialogue_tts(request, user)


def _guide(user=OWNER, project_id="solo", series_id="s-own", api_key=None):
    request = SeriesVideoGuideRegenerateRequest(series_id=series_id, project_id=project_id, api_key=api_key)
    return series_video_guide.regenerate_series_video_guide(request, user)


PREVIEW_USD = get_tts_cost(len(SPOKEN))
GUIDE_USD = 0.10  # the provisional estimate (asserted below)
PAID_TTS = ["synthesize_dialogue", "upload_video", "record_credit"]
PAID_GUIDE = ["guide.get", "glossary", "splits", "generate_structured", "record_credit", "guide.save"]


# ------------------------------------------------------------------------------------------------------- estimates


def test_a_tts_preview_is_estimated_by_its_characters_at_the_booked_price():
    assert credit_limit.estimate_usd("audio_tts_preview", {"dialogue_chars": 120}) == pytest.approx(get_tts_cost(120))
    assert credit_limit.estimate_usd("audio_tts_preview", {"dialogue_chars": 0}) == 0.0
    assert credit_limit.estimate_usd("audio_tts_preview") == 0.0
    assert credit_limit.estimate_usd("audio_tts_preview", {"dialogue_chars": -5}) == 0.0  # never a negative estimate
    assert credit_limit.estimate_usd("audio_tts_preview", {"dialogue_chars": 1}) == pytest.approx(get_tts_cost(1))


def test_a_guide_regeneration_is_estimated_at_its_flat_provisional_price():
    assert credit_limit.estimate_usd("series_video_guide") == pytest.approx(0.10)
    assert credit_limit.estimate_usd("series_video_guide", {"count": 5}) == pytest.approx(0.10)


def test_the_checked_labels_are_the_booked_labels():
    assert audio_tts.PREVIEW_JOB_TYPE == credit_limit.TTS_PREVIEW_JOB_TYPE == "audio_tts_preview"
    assert series_video_guide.GUIDE_JOB_TYPE == "series_video_guide"
    assert f'job_type="{series_video_guide.GUIDE_JOB_TYPE}"' in inspect.getsource(guide_handler)


# ----------------------------------------------------------------------------------------------- TTS preview (A4)


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [5.0, PREVIEW_USD], ids=["ample", "exact-fit"])
async def test_the_tts_preview_goes_on_when_the_balance_covers_it(world, granted):
    world.account = {"granted_usd": granted}
    reply = await _tts()

    assert reply.character_count == len(SPOKEN)
    assert _names(world) == ["get_project", "is_admin", "get_user_summary", "committed_usd", *PAID_TTS]
    booked = world.calls[-1][1]
    assert booked["job_type"] == "audio_tts_preview"
    assert booked["cost_usd"] == pytest.approx(PREVIEW_USD)  # the estimate is the booked cost


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "account, committed, code, balance",
    [
        ({"granted_usd": PREVIEW_USD * 0.99}, 0.0, "balance_too_low", PREVIEW_USD * 0.99),
        ({"granted_usd": 0.0}, 0.0, "balance_too_low", 0.0),
        ({"granted_usd": 1.0, "total_used_usd": 1.0}, 0.0, "balance_too_low", 0.0),
        ({"granted_usd": 1.0}, 1.0, "balance_too_low", 1.0),  # held by jobs still running
        ({}, 0.0, "no_credits", None),
        ({"total_used_usd": 3.0}, 0.0, "no_credits", None),
    ],
    ids=["just-short", "zero", "spent", "held-by-running-jobs", "no-account", "no-grant"],
)
async def test_the_tts_preview_is_refused_over_the_limit_before_it_pays_uploads_or_books(world, account, committed,
                                                                                        code, balance):
    world.account, world.committed = account, committed
    with pytest.raises(HTTPException) as caught:
        await _tts()

    assert caught.value.status_code == 402
    detail = caught.value.detail
    assert detail["code"] == code
    assert detail["estimateUsd"] == pytest.approx(PREVIEW_USD)
    assert detail["balanceUsd"] == (None if balance is None else pytest.approx(balance))
    assert not set(PAID_TTS) & set(_names(world))  # no provider call, no upload, no spend record


@pytest.mark.asyncio
async def test_the_tts_preview_on_the_callers_own_key_is_checked_too(world):
    world.account = {"granted_usd": 0.0}
    with pytest.raises(HTTPException) as caught:
        await _tts(api_key="callers-key")
    assert caught.value.status_code == 402
    assert not set(PAID_TTS) & set(_names(world))


@pytest.mark.asyncio
async def test_an_admin_previews_without_a_grant(world):
    await _tts(user=ADMIN, project_id="theirs")
    assert "get_user_summary" not in _names(world)
    assert _names(world)[-3:] == PAID_TTS


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs, status",
    [
        (dict(user=STRANGER, project_id="theirs"), 403),
        (dict(project_id=""), 400),
        (dict(voice_id="a/b"), 400),
        (dict(text="가" * 5001), 400),
    ],
    ids=["stranger", "missing-field", "malformed-voice", "too-long"],
)
async def test_the_tts_preview_refuses_a_bad_request_before_the_balance_is_read(world, kwargs, status):
    world.account = {"granted_usd": 0.0}
    with pytest.raises(HTTPException) as caught:
        await _tts(**kwargs)
    assert caught.value.status_code == status
    assert "get_user_summary" not in _names(world) and not set(PAID_TTS) & set(_names(world))


@pytest.mark.asyncio
async def test_the_tts_preview_without_a_key_is_refused_before_the_balance_is_read(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "")
    world.account = {"granted_usd": 0.0}
    with pytest.raises(HTTPException) as caught:
        await _tts()
    assert caught.value.status_code == 400
    assert "get_user_summary" not in _names(world)


@pytest.mark.asyncio
async def test_the_tts_preview_estimates_the_spoken_line_not_the_speaker_or_the_note(world):
    world.account = {"granted_usd": 0.0}
    with pytest.raises(HTTPException) as caught:
        await _tts(text="C_YOON_TAESEOB_PRESENT [아주 길게 속삭이며 천천히]: 네.")
    assert caught.value.detail["estimateUsd"] == pytest.approx(get_tts_cost(len("네.")))


@pytest.mark.asyncio
async def test_the_tts_preview_with_the_switch_off_reads_no_balance_and_goes_on(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "credit_limit_enabled", False)
    world.account = {"granted_usd": 0.0}
    await _tts()
    assert _names(world) == ["get_project", *PAID_TTS]


# ----------------------------------------------------------------------------------- guide regeneration (A4)


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [5.0, GUIDE_USD], ids=["ample", "exact-fit"])
async def test_the_guide_regeneration_goes_on_when_the_balance_covers_it(world, granted):
    world.account = {"granted_usd": granted}
    reply = await _guide()

    assert reply.guide.version == 3
    assert _names(world) == ["get_project", "series_owner", "is_admin", "get_user_summary", "committed_usd",
                             *PAID_GUIDE]
    assert world.calls[-2][1]["job_type"] == series_video_guide.GUIDE_JOB_TYPE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "account, committed, code",
    [
        ({"granted_usd": GUIDE_USD * 0.99}, 0.0, "balance_too_low"),
        ({"granted_usd": 1.0}, 0.95, "balance_too_low"),
        ({}, 0.0, "no_credits"),
    ],
    ids=["just-short", "held-by-running-jobs", "no-grant"],
)
async def test_the_guide_regeneration_is_refused_over_the_limit_before_it_reads_pays_or_books(world, account,
                                                                                              committed, code):
    world.account, world.committed = account, committed
    with pytest.raises(HTTPException) as caught:
        await _guide(api_key="callers-key")

    assert caught.value.status_code == 402
    assert caught.value.detail["code"] == code
    assert caught.value.detail["estimateUsd"] == pytest.approx(GUIDE_USD)
    assert not set(PAID_GUIDE) & set(_names(world))  # nothing read for the guide, no provider call, no record, no save


@pytest.mark.asyncio
async def test_an_admin_regenerates_without_a_grant(world):
    await _guide(user=ADMIN, project_id="theirs", series_id="s-theirs")
    assert "get_user_summary" not in _names(world)
    assert _names(world)[-len(PAID_GUIDE):] == PAID_GUIDE


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [dict(user=STRANGER, project_id="theirs", series_id="s-theirs"),
                                    dict(series_id="s-theirs")], ids=["stranger-project", "foreign-series"])
async def test_the_guide_regeneration_checks_access_before_the_balance(world, kwargs):
    world.account = {"granted_usd": 0.0}
    with pytest.raises(HTTPException) as caught:
        await _guide(**kwargs)
    assert caught.value.status_code == 403
    assert "get_user_summary" not in _names(world) and not set(PAID_GUIDE) & set(_names(world))


@pytest.mark.asyncio
async def test_the_guide_regeneration_with_the_switch_off_reads_no_balance_and_goes_on(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "credit_limit_enabled", False)
    world.account = {"granted_usd": 0.0}
    await _guide()
    assert _names(world) == ["get_project", "series_owner", *PAID_GUIDE]


# --------------------------------------------------------------------------------------- closed label set (A6)

REPO = Path(__file__).resolve().parents[2]  # tests/ -> mithril-backend/ -> the checkout
HELPER = REPO / "src" / "lib" / "ai" / "recordCredit.ts"
_CALL = re.compile(r"\brecord(Text|Image)Credit\(\{")


def _resolve(expr: str, source: str, where: str) -> set[str]:
    """The labels a TypeScript expression can take: a string, a ternary of strings, or a module ``const``."""
    expr = expr.strip()
    if re.fullmatch(r"""(["'])[^"']*\1""", expr):
        return {expr[1:-1]}
    if "?" in expr and ":" in expr:
        branches = expr.split("?", 1)[1].split(":")  # the condition's own strings are not labels
        assert len(branches) == 2, f"{where}: cannot read the labels of {expr!r}"
        return set().union(*(_resolve(branch, source, where) for branch in branches))
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", expr):
        found = re.findall(rf"""\bconst {expr}\s*=\s*["']([^"']*)["']""", source)
        assert len(found) == 1, f"{where}: cannot resolve {expr!r}"
        return set(found)
    raise AssertionError(f"{where}: cannot read the label {expr!r}; add a reader or a literal")


def _call_site_labels() -> dict[str, set[str]]:
    """Every job type and provider the app's callers of ``POST /credits/record`` send, read from their source."""
    helper = HELPER.read_text(encoding="utf-8")
    defaults = set(re.findall(r"""provider_id: params\.providerId \?\? ["']([^"']*)["']""", helper))
    assert len(re.findall(r"provider_id: params\.providerId", helper)) == 2 and len(defaults) == 1, defaults
    labels: dict[str, set[str]] = {"job_type": set(), "provider_id": set()}
    sites = 0
    for path in sorted((REPO / "src").rglob("*")):
        if path.suffix not in {".ts", ".tsx", ".js", ".jsx"} or path == HELPER:
            continue
        if ".test." in path.name or "/src/test/" in path.as_posix():
            continue
        source = path.read_text(encoding="utf-8")
        for match in _CALL.finditer(source):
            depth, end = 1, match.end()
            while depth:
                depth += {"{": 1, "}": -1}.get(source[end], 0)
                end += 1
            body = source[match.end():end - 1]
            where = f"{path.relative_to(REPO)}:{source[:match.start()].count(chr(10)) + 1}"
            job = re.findall(r"\bjobType:\s*([^,\n}]+)", body)
            assert len(job) == 1, f"{where}: no single jobType"
            labels["job_type"] |= _resolve(job[0], source, where)
            provider = re.findall(r"\bproviderId:\s*([^,\n}]+)", body)
            labels["provider_id"] |= _resolve(provider[0], source, where) if provider else defaults
            sites += 1
    assert sites >= 16, f"only {sites} call sites found (16 on the base); is the scan reading src/?"
    return labels


def test_the_helper_is_the_only_caller_of_the_direct_credit_route():
    callers = []
    for root in ("src", "trigger", "scripts", "mithril-backend/app", "mithril-backend/scripts"):
        for path in (REPO / root).rglob("*"):
            if path.suffix in {".ts", ".tsx", ".js", ".jsx", ".py"} and ".test." not in path.name:
                if "credits/record" in path.read_text(encoding="utf-8", errors="ignore"):
                    callers.append(path.relative_to(REPO).as_posix())
    assert callers == ["src/lib/ai/recordCredit.ts"]


def test_every_call_sites_label_is_in_the_closed_set_and_the_set_holds_nothing_else():
    labels = _call_site_labels()
    assert labels == {field: set(values) for field, values in credits_route.DIRECT_CREDIT_LABELS.items()}


def test_the_closed_set_is_one_read_only_constant_of_route_safe_labels():
    labels = credits_route.DIRECT_CREDIT_LABELS
    assert set(labels) == {"job_type", "provider_id"}
    with pytest.raises(TypeError):
        labels["job_type"] = frozenset()  # type: ignore[index]
    pattern = re.compile(credits_route._LABEL)
    for values in labels.values():
        assert isinstance(values, frozenset) and values
        assert all(pattern.fullmatch(v) for v in values)
        assert credits_route.OTHER_LABEL not in values
    assert pattern.fullmatch(credits_route.OTHER_LABEL)


@pytest.fixture
def booked(monkeypatch):
    rows: list[dict] = []

    async def record_credit(**kwargs):
        rows.append(kwargs)

    async def has_project_access(project_id, user):
        return project_id == "solo"

    monkeypatch.setattr(credits_route, "get_credits_service", lambda: SimpleNamespace(record_credit=record_credit))
    monkeypatch.setattr(credits_route, "has_project_access", has_project_access)
    return rows


def _record(**body):
    fields = dict(model="gemini-3.8-flash", input_tokens=1000, output_tokens=200, thinking_tokens=50,
                  job_type="bg_analyze", project_id="solo")
    fields.update(body)
    return credits_route.record_direct_credit(credits_route.RecordCreditRequest(**fields), OWNER)


TEXT_USD = get_text_cost("gemini-3.8-flash", 1000, 200, 50)
# Read with a fallback only so that this file collects on the base for the fail-first run (no set there).
_SET = getattr(credits_route, "DIRECT_CREDIT_LABELS", {})


@pytest.mark.asyncio
@pytest.mark.parametrize("job_type", sorted(_SET.get("job_type", ())))
@pytest.mark.parametrize("provider_id", sorted(_SET.get("provider_id", ())))
async def test_a_label_in_the_set_is_booked_as_sent(booked, job_type, provider_id):
    reply = await _record(job_type=job_type, provider_id=provider_id)
    [row] = booked
    assert (row["job_type"], row["provider_id"], row["project_id"]) == (job_type, provider_id, "solo")
    assert row["cost_usd"] == pytest.approx(TEXT_USD)
    assert reply == {"recorded": True, "cost_usd": round(TEXT_USD, 6)}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "job_type, provider_id, booked_as",
    [
        ("made_up_stage", "gemini", ("other", "gemini")),
        ("bg_analyze", "made_up_provider", ("bg_analyze", "other")),
        ("made_up_stage", "made_up_provider", ("other", "other")),
        ("character_sheet_judge", "gemini", ("other", "gemini")),  # an old label no caller sends today
        ("BG_ANALYZE", "Gemini", ("other", "other")),  # labels are exact
        ("other", "other", ("other", "other")),
    ],
    ids=["job-type", "provider", "both", "retired", "case", "other-itself"],
)
async def test_a_label_outside_the_set_is_booked_as_other_at_the_same_cost(booked, caplog, job_type, provider_id,
                                                                           booked_as):
    with caplog.at_level(logging.WARNING, logger=credits_route.logger.name):
        reply = await _record(job_type=job_type, provider_id=provider_id)
    [row] = booked
    assert (row["job_type"], row["provider_id"]) == booked_as
    assert row["user_id"] == "u1" and row["project_id"] == "solo"
    assert row["cost_usd"] == pytest.approx(TEXT_USD)  # never dropped, never changed
    assert reply == {"recorded": True, "cost_usd": round(TEXT_USD, 6)}
    warned = [r.getMessage() for r in caplog.records if "closed set" in r.getMessage()]
    labels = credits_route.DIRECT_CREDIT_LABELS
    expected = [f"[CREDITS] direct record: {field} {label!r} is not in the closed set; booked as 'other'"
                for field, label in (("job_type", job_type), ("provider_id", provider_id))
                if label not in labels[field]]
    assert warned == expected


@pytest.mark.asyncio
async def test_an_image_with_a_label_outside_the_set_costs_what_its_sent_label_costs(booked):
    await _record(job_type="made_up_stage", provider_id="made_up_provider", cost_kind="image")
    await _record(job_type="character_sheet_master", provider_id="gemini", cost_kind="image")
    await _record(job_type="panel", provider_id="gemini", cost_kind="image")  # priced, but sent by no direct caller
    assert [(r["job_type"], r["provider_id"]) for r in booked] == [("other", "other"),
                                                                     ("character_sheet_master", "gemini"),
                                                                     ("other", "gemini")]
    assert booked[0]["cost_usd"] == pytest.approx(get_credit_cost("made_up_stage", "made_up_provider"))
    assert booked[1]["cost_usd"] == pytest.approx(get_credit_cost("character_sheet_master", "gemini"))
    assert booked[2]["cost_usd"] == pytest.approx(get_credit_cost("panel", "gemini"))
    assert get_credit_cost("panel", "gemini") != get_credit_cost("other", "gemini")  # the sent label sets the price


@pytest.mark.asyncio
async def test_many_free_labels_add_no_key_to_the_global_stats(monkeypatch):
    """Through the real ``record_credit``: a hundred made-up labels write only the ``other`` keys of the global doc."""
    service, _, batch = _service(monkeypatch, {"granted_usd": 10.0})
    keys: set[str] = set()

    async def has_project_access(project_id, user):
        return True

    monkeypatch.setattr(credits_route, "get_credits_service", lambda: service)
    monkeypatch.setattr(credits_route, "has_project_access", has_project_access)
    for i in range(100):
        await _record(job_type=f"stage_{i}", provider_id=f"provider_{i}")
        keys |= set(batch.sets["global"])
    await _record(job_type="bg_analyze", provider_id="gemini")
    keys |= set(batch.sets["global"])
    stages = {k.split(".")[1] for k in keys if k.startswith("stages.")}
    providers = {k.split(".")[1] for k in keys if k.startswith("providers.")}
    assert stages == {"other", "bg_analyze"} and providers == {"other", "gemini"}
