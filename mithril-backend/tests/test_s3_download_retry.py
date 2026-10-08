import asyncio
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.services import s3


def _client_returning(*outcomes):
    client = MagicMock()
    client.get_object.side_effect = [
        o if isinstance(o, Exception) else {"Body": MagicMock(read=lambda o=o: o)}
        for o in outcomes
    ]
    return client


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def fake_sleep(_):
        return None

    monkeypatch.setattr(s3.asyncio, "sleep", fake_sleep)


def _run(coro):
    return asyncio.run(coro)


def test_retries_transient_error_then_succeeds(monkeypatch):
    err = EndpointConnectionError(endpoint_url="https://s3")
    client = _client_returning(err, err, "원문".encode("utf-8"))
    monkeypatch.setattr(s3, "get_s3_client", lambda: client)
    assert _run(s3.download_text_object("k", bucket="b")) == "원문"
    assert client.get_object.call_count == 3


def test_raises_after_max_attempts(monkeypatch):
    err = EndpointConnectionError(endpoint_url="https://s3")
    client = _client_returning(*[err] * s3._DOWNLOAD_MAX_ATTEMPTS)
    monkeypatch.setattr(s3, "get_s3_client", lambda: client)
    with pytest.raises(EndpointConnectionError):
        _run(s3.download_text_object("k", bucket="b"))
    assert client.get_object.call_count == s3._DOWNLOAD_MAX_ATTEMPTS


def test_client_error_is_not_retried(monkeypatch):
    err = ClientError({"Error": {"Code": "NoSuchKey", "Message": "x"}}, "GetObject")
    client = _client_returning(err)
    monkeypatch.setattr(s3, "get_s3_client", lambda: client)
    with pytest.raises(ClientError):
        _run(s3.download_text_object("k", bucket="b"))
    assert client.get_object.call_count == 1
