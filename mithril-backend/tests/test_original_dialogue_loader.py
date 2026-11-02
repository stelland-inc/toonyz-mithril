"""#937: loading the project's original text for `원문 대사` recovery — fail-open."""

from types import SimpleNamespace

import pytest

import app.services.firestore as firestore_module
from app.workers.handlers import original_dialogue as h

_ORIGINAL = "그가 말했다. “윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
_TAGGED = "“C_TAESEOP_PRESENT_POLICE는 C_SUWAN_PRESENT 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"


def _wire(monkeypatch, data, download=None):
    async def get_data(project_id):
        if isinstance(data, Exception):
            raise data
        return data

    calls = []

    async def default_download(key, bucket=None):
        calls.append((key, bucket))
        return _ORIGINAL

    monkeypatch.setattr(
        firestore_module,
        "get_id_converter_service",
        lambda: SimpleNamespace(get_data=get_data),
    )
    monkeypatch.setattr(h, "download_text_object", download or default_download)
    monkeypatch.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    return calls


def test_key_from_url_strips_host_and_decodes():
    url = "https://pics.s3.ap-northeast-2.amazonaws.com/mithril/p1/id%20converter/original.txt"
    assert h._key_from_url(url) == "mithril/p1/id converter/original.txt"


@pytest.mark.asyncio
async def test_reads_s3_upload_from_text_file_url(monkeypatch):
    calls = _wire(monkeypatch, {"textFileUrl": "https://pics.example.com/mithril/p1/original.txt"})
    assert await h.load_original_text("p1", "[T]") == _ORIGINAL
    assert calls == [("mithril/p1/original.txt", "pics")]


@pytest.mark.asyncio
async def test_falls_back_to_legacy_inline_text(monkeypatch):
    calls = _wire(monkeypatch, {"originalFullText": _ORIGINAL})
    assert await h.load_original_text("p1", "[T]") == _ORIGINAL
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [None, {}])
async def test_missing_doc_or_upload_returns_empty(monkeypatch, data):
    _wire(monkeypatch, data)
    assert await h.load_original_text("p1", "[T]") == ""
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]") == []


@pytest.mark.asyncio
async def test_firestore_failure_is_fail_open(monkeypatch):
    _wire(monkeypatch, RuntimeError("firestore down"))
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]") == []


@pytest.mark.asyncio
async def test_s3_failure_is_fail_open(monkeypatch):
    async def broken(key, bucket=None):
        raise ConnectionError("no route")

    _wire(monkeypatch, {"textFileUrl": "https://pics.example.com/k.txt"}, download=broken)
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]") == []


@pytest.mark.asyncio
async def test_recovery_failure_is_fail_open(monkeypatch):
    _wire(monkeypatch, {"originalFullText": _ORIGINAL})

    def boom(original, tagged):
        raise ValueError("bad input")

    monkeypatch.setattr(h, "original_quoted_lines", boom)
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]") == []


@pytest.mark.asyncio
async def test_recovers_original_wording(monkeypatch):
    _wire(monkeypatch, {"originalFullText": _ORIGINAL})
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]") == [
        "“윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    ]


@pytest.mark.asyncio
async def test_pre_read_doc_skips_the_firestore_read(monkeypatch):
    # #970: the Story Adaptation handler reads the doc once for the original and the glossary.
    _wire(monkeypatch, RuntimeError("must not be read"))
    doc = {"originalFullText": _ORIGINAL}
    assert await h.load_original_text("p1", "[T]", doc) == _ORIGINAL
    assert await h.load_original_dialogue_lines("p1", _TAGGED, "[T]", doc) == [
        "“윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    ]


@pytest.mark.asyncio
async def test_pre_read_empty_doc_is_not_read_again(monkeypatch):
    _wire(monkeypatch, {"originalFullText": _ORIGINAL})
    assert await h.load_original_text("p1", "[T]", {}) == ""


@pytest.mark.asyncio
async def test_load_id_converter_doc(monkeypatch):
    _wire(monkeypatch, {"glossary": []})
    assert await h.load_id_converter_doc("p1", "[T]") == {"glossary": []}
    _wire(monkeypatch, None)
    assert await h.load_id_converter_doc("p1", "[T]") == {}
    _wire(monkeypatch, RuntimeError("firestore down"))
    assert await h.load_id_converter_doc("p1", "[T]") is None


def test_recover_reuses_a_loaded_original_without_io():
    # #938: multi-prompt jobs load the original once and recover per slot / batch.
    assert h.recover_original_lines(_ORIGINAL, _TAGGED, "[T]") == [
        "“윤태섭이는 이수완 씨가 아니었어도, 누구라도 그렇게 했을 거야.”"
    ]
    assert h.recover_original_lines("", _TAGGED, "[T]") == []
