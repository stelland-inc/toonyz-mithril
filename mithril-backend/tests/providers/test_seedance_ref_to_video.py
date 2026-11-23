"""Unit tests for Seedance reference-to-video extensions (#387).

Tests verify that reference_video_url / reference_audio_url are wired into
the content[] array in the correct order, that generate_audio reaches the
payload, and that model_override is honoured.

No pytest-asyncio: async functions are run via asyncio.run() inside
plain synchronous test functions so the test file works under asyncio_mode=strict
without requiring a dedicated @pytest.mark.asyncio decorator.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.provider import VideoSubmitRequest
from app.providers.seedance import SEEDANCE_MODEL, SEEDANCE_MODEL_FULL, SeedanceProvider


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _make_request(**kwargs) -> VideoSubmitRequest:
    defaults = dict(
        prompt="Video 1 shows rain on glass, Audio 1 guides the tempo.",
        duration=5,
        aspect_ratio="16:9",
        image_url="https://cdn.example.com/start.jpg",
    )
    defaults.update(kwargs)
    return VideoSubmitRequest(**defaults)


def _mock_httpx_post(task_id: str = "ark-task-abc123"):
    """Return a context-manager mock for httpx.AsyncClient that succeeds on post()."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.is_success = True
    mock_response.json.return_value = {"id": task_id}

    mock_client_instance = MagicMock()
    mock_client_instance.post = AsyncMock(return_value=mock_response)
    mock_client_instance.__aenter__ = AsyncMock(return_value=mock_client_instance)
    mock_client_instance.__aexit__ = AsyncMock(return_value=False)

    return mock_client_instance


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestSeedanceRefToVideo:
    """Payload shape tests for reference_video / reference_audio extensions."""

    def setup_method(self):
        self.provider = SeedanceProvider()

    def test_submit_with_reference_video_only(self):
        """content[] must contain a video_url entry with role=reference_video.

        No audio entry should be present. generate_audio must be False.
        """
        request = _make_request(
            reference_video_url="https://cdn.example.com/ref_video.mp4",
        )

        mock_client = _mock_httpx_post()

        with patch("app.providers.seedance.httpx.AsyncClient", return_value=mock_client):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

        call_kwargs = mock_client.post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs.args[1]

        content = payload["content"]
        types = [entry["type"] for entry in content]

        # video_url entry must be present
        assert "video_url" in types
        # audio_url entry must NOT be present
        assert "audio_url" not in types

        # Find the reference video entry and check role
        ref_video_entry = next(e for e in content if e["type"] == "video_url")
        assert ref_video_entry["role"] == "reference_video"
        assert ref_video_entry["video_url"]["url"] == "https://cdn.example.com/ref_video.mp4"

        assert payload["generate_audio"] is False

    def test_reference_audio_is_not_sent_without_optin(self):
        """Restyle jobs carry reference_audio_url but must never send it.

        The #799 re-voice path sends a reference_audio item, but it gates on the
        explicit send_reference_audio opt-in. Restyle populates
        reference_audio_url with the source clip's audio and sets generate_audio
        for "seedance" audio mode, so inferring intent from those two fields
        would silently change a shipped pipeline. This pins that separation.
        """
        request = _make_request(
            reference_video_url="https://cdn.example.com/ref_video.mp4",
            reference_audio_url="https://cdn.example.com/ref_audio.mp3",
            generate_audio=True,
        )

        mock_client = _mock_httpx_post()

        with patch("app.providers.seedance.httpx.AsyncClient", return_value=mock_client):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

        call_kwargs = mock_client.post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs.args[1]

        content = payload["content"]
        types = [entry["type"] for entry in content]

        assert "video_url" in types
        # audio_url must NOT be present despite reference_audio_url being set
        assert "audio_url" not in types

        ref_video_entry = next(e for e in content if e["type"] == "video_url")
        assert ref_video_entry["role"] == "reference_video"
        assert ref_video_entry["video_url"]["url"] == "https://cdn.example.com/ref_video.mp4"

        # generate_audio flag still reaches the payload
        assert payload["generate_audio"] is True

        # Order: text → video_url → image_url (→ image_end_url)
        video_idx = types.index("video_url")
        image_idx = types.index("image_url")
        assert types[0] == "text"
        assert video_idx < image_idx

    def test_submit_model_override(self):
        """model_override must appear as the model field in the submitted payload."""
        request = _make_request(model_override=SEEDANCE_MODEL_FULL)

        mock_client = _mock_httpx_post()

        with patch("app.providers.seedance.httpx.AsyncClient", return_value=mock_client):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

        call_kwargs = mock_client.post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs.args[1]

        assert payload["model"] == SEEDANCE_MODEL_FULL
        assert payload["model"] != SEEDANCE_MODEL

    def test_submit_default_model_when_no_override(self):
        """When model_override is None the default fast model must be used."""
        request = _make_request()

        mock_client = _mock_httpx_post()

        with patch("app.providers.seedance.httpx.AsyncClient", return_value=mock_client):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

        call_kwargs = mock_client.post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs.args[1]

        assert payload["model"] == SEEDANCE_MODEL


class TestExtractVideoUrlListContent:
    """Unit tests for _extract_video_url with list-shaped content (ref-to-video response)."""

    def setup_method(self):
        self.provider = SeedanceProvider()

    def test_extract_video_url_list_content(self):
        """_extract_video_url must handle content as a list of typed entries."""
        task_data = {
            "id": "ark-task-xyz",
            "status": "succeeded",
            "content": [
                {
                    "type": "video_url",
                    "video_url": {"url": "https://cdn.example.com/output.mp4"},
                },
                {
                    "type": "text",
                    "text": "Generated video",
                },
            ],
        }

        url = self.provider._extract_video_url(task_data)
        assert url == "https://cdn.example.com/output.mp4"

    def test_extract_video_url_dict_content_still_works(self):
        """The original dict-shaped content must still be handled correctly."""
        task_data = {
            "id": "ark-task-abc",
            "status": "succeeded",
            "content": {"video_url": "https://cdn.example.com/dict_output.mp4"},
        }

        url = self.provider._extract_video_url(task_data)
        assert url == "https://cdn.example.com/dict_output.mp4"

    def test_extract_video_url_returns_none_when_missing(self):
        """Returns None when no video URL is present in any known location."""
        task_data = {
            "id": "ark-task-abc",
            "status": "succeeded",
            "content": [
                {"type": "text", "text": "no video here"},
            ],
        }

        url = self.provider._extract_video_url(task_data)
        assert url is None

    def test_extract_video_url_list_skips_non_video_entries(self):
        """Only entries with type == 'video_url' contribute a URL."""
        task_data = {
            "content": [
                {"type": "audio_url", "audio_url": {"url": "https://cdn.example.com/audio.mp3"}},
                {"type": "image_url", "image_url": {"url": "https://cdn.example.com/frame.jpg"}},
                {"type": "video_url", "video_url": {"url": "https://cdn.example.com/video.mp4"}},
            ]
        }

        url = self.provider._extract_video_url(task_data)
        assert url == "https://cdn.example.com/video.mp4"


@pytest.mark.skip(reason="requires real Ark API key — documents live probe intent only")
def test_live_probe_skipped_without_key():
    """Live probe: submit a real ref-to-video request to the Ark endpoint.

    To run manually:
        ARK_API_KEY=<your-key> pytest tests/providers/test_seedance_ref_to_video.py::test_live_probe_skipped_without_key --no-header -rN -k live
    """
    import os

    api_key = os.environ.get("ARK_API_KEY", "")
    assert api_key, "Set ARK_API_KEY env var to run the live probe"

    provider = SeedanceProvider()
    request = VideoSubmitRequest(
        prompt="Video 1 provides the motion reference. Restyle as 2D animation.",
        reference_video_url="https://cdn.example.com/sample_clip.mp4",
        duration=5,
        aspect_ratio="16:9",
        generate_audio=False,
    )

    result = asyncio.run(provider.submit_job(request, api_key=api_key))
    assert result.job_id
    print(f"Live probe task_id: {result.job_id}")


class TestSeedanceReferenceAudio:
    """#799 re-voice path: sending dialogue audio as a reference_audio item.

    Behaviour probed 2026-08-25/26 against dreamina-seedance-2-0-fast-260128 —
    see scripts/probe_seedance_reference_audio.py and the findings on #799.
    """

    def setup_method(self):
        self.provider = SeedanceProvider()

    def _submit(self, request) -> dict:
        mock_client = _mock_httpx_post()
        with patch("app.providers.seedance.httpx.AsyncClient", return_value=mock_client):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))
        call = mock_client.post.call_args
        return call.kwargs.get("json") or call.args[1]

    def test_reference_audio_sent_with_optin(self):
        """With the opt-in, an audio_url item is appended after the image."""
        payload = self._submit(_make_request(
            reference_audio_url="https://cdn.example.com/line.mp3",
            generate_audio=True,
            send_reference_audio=True,
        ))

        content = payload["content"]
        types = [entry["type"] for entry in content]
        assert "audio_url" in types

        audio_entry = next(e for e in content if e["type"] == "audio_url")
        assert audio_entry["role"] == "reference_audio"
        assert audio_entry["audio_url"]["url"] == "https://cdn.example.com/line.mp3"
        assert payload["generate_audio"] is True

        # The companion image must precede it — the API rejects a lone audio ref.
        assert types.index("image_url") < types.index("audio_url")

    def test_reference_audio_requires_companion_reference(self):
        """Alone it 400s server-side with "reference_audio cannot be the only
        reference input", so refuse locally rather than spend the round trip."""
        request = _make_request(
            image_url=None,
            reference_audio_url="https://cdn.example.com/line.mp3",
            generate_audio=True,
            send_reference_audio=True,
        )
        with pytest.raises(ValueError, match="companion reference"):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

    def test_reference_audio_requires_generate_audio(self):
        """Measured: with generate_audio=False the reference produces a silent
        clip and no measurable lip motion, so the combination is meaningless."""
        request = _make_request(
            reference_audio_url="https://cdn.example.com/line.mp3",
            generate_audio=False,
            send_reference_audio=True,
        )
        with pytest.raises(ValueError, match="generate_audio=True"):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))

    def test_reference_audio_list_sends_one_item_per_speaker_in_order(self):
        """#1041 D5: one reference_audio item per URL, order kept, after the image."""
        urls = ["https://cdn.example.com/a.mp3", "https://cdn.example.com/b.mp3"]
        payload = self._submit(_make_request(
            reference_audio_urls=urls,
            generate_audio=True,
            send_reference_audio=True,
        ))
        content = payload["content"]
        audio = [e for e in content if e["type"] == "audio_url"]
        assert [e["audio_url"]["url"] for e in audio] == urls
        assert all(e["role"] == "reference_audio" for e in audio)
        types = [e["type"] for e in content]
        assert types.index("image_url") < types.index("audio_url")

    def test_reference_audio_list_not_sent_without_optin(self):
        payload = self._submit(_make_request(
            reference_audio_urls=["https://cdn.example.com/a.mp3"],
            generate_audio=True,
        ))
        assert "audio_url" not in [e["type"] for e in payload["content"]]

    def test_reference_audio_list_requires_generate_audio(self):
        request = _make_request(
            reference_audio_urls=["https://cdn.example.com/a.mp3"],
            generate_audio=False,
            send_reference_audio=True,
        )
        with pytest.raises(ValueError, match="generate_audio=True"):
            asyncio.run(self.provider.submit_job(request, api_key="test-key"))
