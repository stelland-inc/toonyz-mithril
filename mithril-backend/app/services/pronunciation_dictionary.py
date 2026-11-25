"""ElevenLabs pronunciation dictionaries (audio V3, intent rc3-names-and-languages-drift).

From the API reference read on 2026-11-14:
- ``POST /v1/pronunciation-dictionaries/add-from-rules`` ``{name, rules, description?}`` creates one
  and returns ``id`` and ``version_id``;
- ``POST /v1/pronunciation-dictionaries/{id}/set-rules`` ``{rules}`` replaces every rule and returns
  the new ``version_id``.

A rule is ``{type: "alias", string_to_replace, alias}`` or ``{type: "phoneme", string_to_replace,
phoneme, alphabet: "ipa"}``, each with ``case_sensitive`` and ``word_boundaries``. TTS takes up to
3 ``pronunciation_dictionary_locators`` ``{pronunciation_dictionary_id, version_id}``. No price is
published for dictionaries; they are not booked.
"""

from __future__ import annotations

import httpx

from app.core.http_retry import send_with_retries
from app.core.rate_limiter import distributed_rate_limit

BASE_URL = "https://api.elevenlabs.io/v1/pronunciation-dictionaries"
TIMEOUT_SECONDS = 60.0


async def _post(url: str, body: dict, api_key: str, label: str) -> dict:
    async with distributed_rate_limit("elevenlabs"):
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await send_with_retries(
                lambda: client.post(url, headers={"xi-api-key": api_key, "Content-Type": "application/json"}, json=body),
                label,
            )
    if response.status_code >= 400:
        raise RuntimeError(f"{label} error {response.status_code}: {response.text[:500]}")
    return response.json()


async def create(name: str, rules: list[dict], api_key: str, description: str | None = None) -> tuple[str, str]:
    """(dictionary id, version id) of a new dictionary holding ``rules``."""
    body: dict = {"name": name[:100], "rules": rules}
    if description:
        body["description"] = description[:500]
    data = await _post(f"{BASE_URL}/add-from-rules", body, api_key, "ElevenLabs pronunciation dictionary create")
    if not data.get("id") or not data.get("version_id"):
        raise RuntimeError("ElevenLabs pronunciation dictionary create returned no id")
    return str(data["id"]), str(data["version_id"])


async def set_rules(dictionary_id: str, rules: list[dict], api_key: str) -> str:
    """Replace every rule of the dictionary; returns the new version id."""
    data = await _post(f"{BASE_URL}/{dictionary_id}/set-rules", {"rules": rules}, api_key,
                       "ElevenLabs pronunciation dictionary set rules")
    if not data.get("version_id"):
        raise RuntimeError("ElevenLabs pronunciation dictionary set rules returned no version")
    return str(data["version_id"])
