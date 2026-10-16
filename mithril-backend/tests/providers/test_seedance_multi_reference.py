"""Seedance multi-reference images: extra reference_image_urls become reference_image items."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from app.models.provider import VideoSubmitRequest
from app.providers.seedance import SeedanceProvider


def _request(**kwargs) -> VideoSubmitRequest:
    defaults = dict(
        prompt="@Hero walks through the rain",
        duration=5,
        aspect_ratio="16:9",
        image_url="https://cdn.example.com/start.jpg",
    )
    defaults.update(kwargs)
    return VideoSubmitRequest(**defaults)


def _mock_client():
    response = MagicMock()
    response.status_code = 200
    response.is_success = True
    response.json.return_value = {"id": "ark-task-1"}
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _submitted_content(request: VideoSubmitRequest) -> list[dict]:
    client = _mock_client()
    with patch("app.providers.seedance.httpx.AsyncClient", return_value=client):
        asyncio.run(SeedanceProvider().submit_job(request, api_key="test-key"))
    call = client.post.call_args
    payload = call.kwargs.get("json") or call.args[1]
    return payload["content"]


def _image_urls(content: list[dict]) -> list[str]:
    return [e["image_url"]["url"] for e in content if e["type"] == "image_url"]


def test_extra_references_are_sent_as_reference_images():
    content = _submitted_content(
        _request(reference_image_urls=["https://cdn.example.com/hero.png", "https://cdn.example.com/villain.png"])
    )
    assert _image_urls(content) == [
        "https://cdn.example.com/start.jpg",
        "https://cdn.example.com/hero.png",
        "https://cdn.example.com/villain.png",
    ]
    assert all(e["role"] == "reference_image" for e in content if e["type"] == "image_url")


def test_duplicates_of_the_start_image_are_skipped():
    content = _submitted_content(
        _request(reference_image_urls=["https://cdn.example.com/start.jpg", "https://cdn.example.com/hero.png"])
    )
    assert _image_urls(content) == ["https://cdn.example.com/start.jpg", "https://cdn.example.com/hero.png"]


def test_total_images_are_capped_at_nine():
    urls = [f"https://cdn.example.com/ref{i}.png" for i in range(12)]
    content = _submitted_content(_request(reference_image_urls=urls))
    assert len(_image_urls(content)) == 9


def test_no_extra_references_keeps_the_single_image_behaviour():
    content = _submitted_content(_request())
    assert _image_urls(content) == ["https://cdn.example.com/start.jpg"]
