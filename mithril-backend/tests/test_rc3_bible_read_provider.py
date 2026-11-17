"""RC4 E2-4b (R-B): the provider step of reading a Bible view, with the provider, S3 and credit booking faked.

The place-record prompt and parser are reused unchanged: their text, version and schema are pinned here.
"""

import asyncio
import hashlib
from types import SimpleNamespace

import pytest

from app.core import rc3_places
from app.prompts import rc3_place_read
from app.services import credits
from app.services import rc3_bible_placement as placement
from app.services import rc3_bible_views as view_service
from app.workers.handlers import rc3_calls

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PLAN = {"viewId": "view_abc", "wall": "E", "imageRef": "s3://view.png", "model": "gemini-3.5-flash-lite",
        "promptVersion": "v1", "payload": {"name": "Narin's studio", "notes": ""}}
REPLY = {"elements": [{"element": "desk", "identity": "wooden", "wall": "far"}], "light": "day"}
# The place-record prompt as E2-4b found it (S-4: reused unchanged).
PLACE_RECORD_TEXT_SHA256 = "2c5b8484fa4ea495af6fa62b5362035dd2b91e6fc04baba6bcbde89890de22c9"


class _Ledger:
    def __init__(self):
        self.rows = []

    async def record_credit(self, **row):
        self.rows.append(row)


def _fakes(monkeypatch, reply=REPLY, fail_download=False, raise_after_usage=False):
    calls, records, downloads, ledger = [], [], [], _Ledger()

    class Llm:
        async def generate_structured(self, model, user, schema, **kw):
            calls.append({"model": model, "user": user, "schema": schema, **kw})
            usage = SimpleNamespace(input_tokens=1900, output_tokens=600, thinking_tokens=0, total_tokens=2500)
            if raise_after_usage:
                raise RuntimeError("boom")
            return reply, usage

    async def download(ref):
        downloads.append(ref)
        if fail_download:
            raise OSError("gone")
        return PNG

    async def record(key, data):
        records.append(key)

    monkeypatch.setattr(placement, "download_image", download)
    monkeypatch.setattr(placement, "get_llm_provider", lambda provider_id: Llm())
    monkeypatch.setattr(view_service, "get_credits_service", lambda: ledger)
    monkeypatch.setattr(rc3_calls, "upload_json_object", record)
    return SimpleNamespace(calls=calls, records=records, downloads=downloads, ledger=ledger)


def _read(plan=PLAN, api_key="key"):
    return asyncio.run(placement.read(plan, api_key=api_key, owner_uid="u1", root="series/S1",
                                      request_id="req-read-east"))


def test_the_place_record_prompt_and_parser_are_reused_unchanged():
    assert placement.PROMPT is rc3_place_read.ACTIVE_RC3_PLACE_RECORD_PROMPT
    assert (placement.PROMPT.id, placement.PROMPT.version) == ("rc3_place_record", "v1")
    digest = hashlib.sha256(rc3_place_read.RC3_PLACE_RECORD_TEXT.encode("utf-8")).hexdigest()
    assert digest == PLACE_RECORD_TEXT_SHA256


def test_a_read_uses_the_bible_vision_model_the_place_record_schema_and_books_it(monkeypatch):
    fakes = _fakes(monkeypatch)
    out = _read()
    [call] = fakes.calls
    assert call["model"] == "gemini-3.5-flash-lite" and call["thinking_budget"] == 0
    assert call["schema"] == rc3_places.record_schema() and call["meta"]["stage"] == "rc3_bible_view_read"
    assert fakes.downloads == ["s3://view.png"]
    cost = credits.get_text_cost("gemini-3.5-flash-lite", 1900, 600, 0)
    assert out == {"reply": REPLY, "costUsd": cost}
    assert fakes.records == ["rc3-bible/series/S1/view-reads/req-read-east/read.json"]
    assert fakes.ledger.rows == [{"user_id": "u1", "project_id": "series/S1", "job_id": "req-read-east",
                                  "job_type": "rc3_bible_view_read", "provider_id": "gemini_text", "cost_usd": cost,
                                  "update_job_doc": False}]


def test_no_key_or_another_prompt_version_calls_nothing(monkeypatch):
    fakes = _fakes(monkeypatch)
    with pytest.raises(view_service.ViewProviderError, match="no_key"):
        _read(api_key="")
    with pytest.raises(view_service.ViewProviderError, match="prompt_changed"):
        _read(plan={**PLAN, "promptVersion": "v0"})
    assert fakes.calls == fakes.downloads == fakes.ledger.rows == []


def test_an_unreadable_view_calls_nothing(monkeypatch):
    fakes = _fakes(monkeypatch, fail_download=True)
    with pytest.raises(view_service.ViewProviderError, match="view_unreadable"):
        _read()
    assert fakes.calls == [] and fakes.ledger.rows == []


def test_an_unusable_reply_is_paid_for_and_reported(monkeypatch):
    fakes = _fakes(monkeypatch, reply={"elements": "x"})
    with pytest.raises(view_service.ViewProviderError) as err:
        _read()
    assert err.value.code == "provider_error" and err.value.cost_usd > 0 and len(fakes.ledger.rows) == 1
