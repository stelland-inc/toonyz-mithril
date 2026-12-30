"""Provider readiness: is a provider's key accepted before a run pays for anything? (audit P0.1)

VOX-01/02, PERF-08: a refused ElevenLabs key was found only at the first TTS call of each clip,
after which the clip rendered silent on Seedance, was marked done, and the chain went on, paying
for every dialogue clip of the plan. Readiness is now a precondition, checked once:

- ``check(provider)``: free authenticated reads (moved from ``scripts/rc3_preflight.py``), plus the
  ElevenLabs subscription's remaining characters. Verdicts: ``ok``, ``missing``, ``refused``,
  ``quota``, or ``error`` (the check itself failed: network, 5xx). ``error`` never blocks a run.
- Results are cached for ``TTL_SEC`` in Redis, shared by the API and the workers. Without Redis the
  check runs live.
- ``mark_refused(provider, reason)`` is the breaker. A refusal seen at run time (401/403, quota) is
  stored for ``TTL_SEC``, so later calls fail fast instead of each paying for a render.
- ``plan_problem`` is what Generate asks: which providers this plan needs, and the first one that
  is not ready.

Keys are never logged or returned.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.services.credits import video_provider_id

logger = logging.getLogger(__name__)

TTL_SEC = 600
BLOCKING = ("missing", "refused", "quota")

GEMINI_MODELS = "https://generativelanguage.googleapis.com/v1beta/models"
ARK_PROBE = "https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks/cgt-preflight-0000"
DASHSCOPE_PROBE = "https://{workspace}.ap-southeast-1.maas.aliyuncs.com/api/v1/tasks/preflight-0000"
ELEVENLABS_USER = "https://api.elevenlabs.io/v1/user"
ELEVENLABS_SUBSCRIPTION = "https://api.elevenlabs.io/v1/user/subscription"

AUDIO_PROVIDER_UNAVAILABLE = "AUDIO_PROVIDER_UNAVAILABLE"
VIDEO_PROVIDER_UNAVAILABLE = "VIDEO_PROVIDER_UNAVAILABLE"
SILENT_DRAFT = "silent_draft"

# In-process fallback when Redis is unreachable: provider -> (expires_at, record).
_local: dict[str, tuple[float, dict[str, Any]]] = {}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _record(provider: str, status: str, reason: str = "", **extra: Any) -> dict[str, Any]:
    return {"provider": provider, "status": status, "reason": reason, "checkedAt": _now(), **extra}


def verdict(status: int | None, *, missing_ok: bool = False) -> str:
    """``ok`` / ``refused`` / ``error`` for one HTTP status. ``missing_ok``: a 404 means the key
    passed (the Ark probe asks for a task that does not exist)."""
    if status is None:
        return "error"
    if status == 200 or (missing_ok and status == 404):
        return "ok"
    if status in (401, 403):
        return "refused"
    return "error"


def classify_elevenlabs(message: str) -> str:
    """The kind of an ElevenLabs failure from its error text ("ElevenLabs TTS error 401: {...}").

    ``quota`` (a 401 whose detail says quota_exceeded), ``auth`` (other 401/403), ``rate_limited``
    (429), ``voice_missing`` (a 404 about a voice), ``transient`` (5xx, network) or ``other``.
    """
    text = message.lower()
    match = re.search(r"error (\d{3})", text)
    code = int(match.group(1)) if match else None
    if "quota_exceeded" in text:
        return "quota"
    if code in (401, 403) or "invalid_api_key" in text or "unauthorized" in text:
        return "auth"
    if code == 429:
        return "rate_limited"
    if code == 404 and "voice" in text:
        return "voice_missing"
    if code is None or code >= 500:
        return "transient"
    return "other"


async def _get(client: Any, url: str, **kwargs: Any) -> tuple[int | None, Any]:
    try:
        response = await client.get(url, timeout=20.0, **kwargs)
    except Exception:
        return None, None
    try:
        body = response.json()
    except Exception:
        body = None
    return response.status_code, body


def _refusal_reason(body: Any) -> str:
    detail = body.get("detail") if isinstance(body, dict) else None
    return str(detail.get("status") or "") if isinstance(detail, dict) else ""


async def _check_live(provider: str, settings: Any, client: Any) -> dict[str, Any]:
    if provider == "gemini":
        if not settings.gemini_api_key:
            return _record(provider, "missing")
        status, _ = await _get(client, GEMINI_MODELS, params={"key": settings.gemini_api_key})
        return _record(provider, verdict(status))
    if provider == "ark":
        if not settings.ark_api_key:
            return _record(provider, "missing")
        status, _ = await _get(client, ARK_PROBE, headers={"Authorization": f"Bearer {settings.ark_api_key}"})
        return _record(provider, verdict(status, missing_ok=True))
    if provider == "dashscope":
        if not (settings.dashscope_api_key and settings.dashscope_workspace_id):
            return _record(provider, "missing")
        status, _ = await _get(
            client, DASHSCOPE_PROBE.format(workspace=settings.dashscope_workspace_id.strip()),
            headers={"Authorization": f"Bearer {settings.dashscope_api_key}"})
        return _record(provider, verdict(status, missing_ok=True))
    if provider == "elevenlabs":
        if not settings.elevenlabs_api_key:
            return _record(provider, "missing")
        headers = {"xi-api-key": settings.elevenlabs_api_key}
        status, body = await _get(client, ELEVENLABS_USER, headers=headers)
        result = verdict(status)
        reason = _refusal_reason(body) if result == "refused" else ""
        if reason == "quota_exceeded":
            return _record(provider, "quota", reason)
        if result != "ok":
            return _record(provider, result, reason)
        status, body = await _get(client, ELEVENLABS_SUBSCRIPTION, headers=headers)
        if status == 200 and isinstance(body, dict):
            used, limit = body.get("character_count"), body.get("character_limit")
            if isinstance(used, int) and isinstance(limit, int):
                remaining = max(0, limit - used)
                if remaining == 0:
                    return _record(provider, "quota", "no characters left", remainingChars=0)
                return _record(provider, "ok", remainingChars=remaining)
        return _record(provider, "ok")
    raise ValueError(f"unknown provider {provider!r}")


def _key(provider: str) -> str:
    return f"rc3:readiness:{provider}"


async def _cached(provider: str) -> dict[str, Any] | None:
    try:
        from app.core.rate_limiter import get_redis

        raw = await get_redis().get(_key(provider))
        return json.loads(raw) if raw else None
    except Exception:
        expires, record = _local.get(provider, (0.0, {}))
        return record if expires > time.monotonic() else None


async def _store(provider: str, record: dict[str, Any]) -> None:
    _local[provider] = (time.monotonic() + TTL_SEC, record)
    try:
        from app.core.rate_limiter import get_redis

        await get_redis().set(_key(provider), json.dumps(record), ex=TTL_SEC)
    except Exception:
        logger.warning("[READINESS] could not cache %s in Redis; using the process cache", provider)


async def check(provider: str, *, fresh: bool = False, client: Any = None) -> dict[str, Any]:
    """The provider's readiness record, from the cache unless ``fresh``."""
    if not fresh:
        cached = await _cached(provider)
        if cached:
            return cached
    if client is None:
        import httpx

        async with httpx.AsyncClient() as owned:
            record = await _check_live(provider, get_settings(), owned)
    else:
        record = await _check_live(provider, get_settings(), client)
    if record["status"] != "error":  # a failed check is not remembered
        await _store(provider, record)
    return record


async def mark_refused(provider: str, reason: str) -> None:
    """The breaker: a refusal seen at run time holds for ``TTL_SEC``, so later calls fail fast."""
    status = "quota" if reason in ("quota", "quota_exceeded") else "refused"
    logger.error("[READINESS] %s refused at run time (%s); later calls fail fast", provider, reason)
    await _store(provider, _record(provider, status, reason, seenAtRunTime=True))


async def is_refused(provider: str) -> dict[str, Any] | None:
    """The cached blocking record, or None. Never calls the provider."""
    record = await _cached(provider)
    return record if record and record.get("status") in BLOCKING else None


def plan_has_dialogue(plan_doc: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any],
                      shot_ids: set[str] | None = None) -> bool:
    """Does any job of the plan (limited to ``shot_ids`` when given) speak a line?"""
    from app.core import rc3_dialogue

    direction = (direction_doc or {}).get("direction") or {}
    for job in (plan_doc.get("plan") or {}).get("jobs") or []:
        if shot_ids is not None and not shot_ids & set(job.get("shot_ids") or []):
            continue
        if "text" in rc3_dialogue.job_line(job, direction, script or {}):
            return True
    return False


def _message(provider: str, record: dict[str, Any]) -> str:
    label = {"elevenlabs": "ElevenLabs", "ark": "Seedance (Ark)", "dashscope": "HappyWan (DashScope)", "gemini": "Gemini"}[provider]
    why = {"missing": "has no API key configured", "refused": "rejected the API key",
           "quota": "has no quota left"}[record["status"]]
    reason = f" ({record['reason']})" if record.get("reason") else ""
    return f"{label} {why}{reason}. Nothing was rendered or charged."


async def plan_problem(
    plan_doc: dict[str, Any],
    direction_doc: dict[str, Any] | None,
    script: dict[str, Any] | None,
    *,
    shot_ids: set[str] | None = None,
    audio_mode: str | None = None,
    revoice: bool = False,
) -> dict[str, Any] | None:
    """The first provider this Generate, Redo or Re-voice needs that is not ready, or None.

    Returns ``{code, provider, status, reason, message}``. The video model's key is always needed
    (except for a re-voice); ElevenLabs when the shots speak, unless the PD chose a silent draft.
    """
    needs = [] if revoice else ["dashscope" if video_provider_id(get_settings()) == "happywan" else "ark"]
    silent = (audio_mode or plan_doc.get("audioMode")) == SILENT_DRAFT
    if revoice or (not silent and plan_has_dialogue(plan_doc, direction_doc or {}, script or {}, shot_ids)):
        needs.append("elevenlabs")
    for provider in needs:
        record = await check(provider)
        if record.get("status") in BLOCKING:
            code = AUDIO_PROVIDER_UNAVAILABLE if provider == "elevenlabs" else VIDEO_PROVIDER_UNAVAILABLE
            return {"code": code, "provider": provider, "status": record["status"],
                    "reason": record.get("reason") or "", "message": _message(provider, record)}
    return None
