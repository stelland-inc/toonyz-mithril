"""Tests for #871 (WP4) local_embeddings.py.

No local model is wired yet (pending #875 model selection), so the only behavior to
verify today is the fail-open contract every caller (`gpu_eval_generation.py`,
eventually `character_similarity.score()`) already depends on.
"""

import anyio

from app.services import local_embeddings


def test_embed_face_returns_none_with_no_bytes() -> None:
    assert anyio.run(local_embeddings.embed_face, b"") is None


def test_embed_face_returns_none_when_no_backend_is_configured() -> None:
    """The shipped state: `_load_backend` always raises until #875 lands."""
    assert anyio.run(local_embeddings.embed_face, b"fake-image-bytes") is None


def test_embed_face_fails_open_on_a_backend_error(monkeypatch) -> None:
    class ExplodingBackend:
        def embed(self, image_bytes):
            raise RuntimeError("CUDA OOM")

    monkeypatch.setattr(local_embeddings, "_load_backend", lambda: ExplodingBackend())

    assert anyio.run(local_embeddings.embed_face, b"fake-image-bytes") is None


def test_embed_face_calls_a_configured_backend() -> None:
    """The seam a real model plugs into: once `_load_backend` returns something with an
    `.embed(bytes) -> list[float]` method, the public function must call it and pass
    the result through unchanged."""

    class FakeBackend:
        def embed(self, image_bytes):
            assert image_bytes == b"fake-image-bytes"
            return [0.1, 0.2, 0.3]

    original = local_embeddings._load_backend
    local_embeddings._load_backend = lambda: FakeBackend()
    try:
        result = anyio.run(local_embeddings.embed_face, b"fake-image-bytes")
    finally:
        local_embeddings._load_backend = original

    assert result == [0.1, 0.2, 0.3]


def test_embed_face_from_url_returns_none_with_no_url() -> None:
    assert anyio.run(local_embeddings.embed_face_from_url, "") is None


def test_embed_face_from_url_fails_open_when_download_fails(monkeypatch) -> None:
    async def _raise(url):
        raise RuntimeError("network error")

    monkeypatch.setattr("app.services.s3.download_image", _raise)

    result = anyio.run(local_embeddings.embed_face_from_url, "https://cdn.example/img.png")

    assert result is None


def test_embed_face_from_url_embeds_the_downloaded_bytes(monkeypatch) -> None:
    async def _download(url):
        return b"downloaded-bytes"

    monkeypatch.setattr("app.services.s3.download_image", _download)

    class FakeBackend:
        def embed(self, image_bytes):
            assert image_bytes == b"downloaded-bytes"
            return [0.5]

    monkeypatch.setattr(local_embeddings, "_load_backend", lambda: FakeBackend())

    result = anyio.run(local_embeddings.embed_face_from_url, "https://cdn.example/img.png")

    assert result == [0.5]


def test_embed_faces_from_url_returns_all_none_with_no_backend() -> None:
    """The shipped state. Keys are still present — "asked, got nothing" must be
    distinguishable from "never asked"."""
    result = anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena", "Marcus"]
    )

    assert result == {"elena": None, "marcus": None}


def test_embed_faces_from_url_refuses_a_frame_level_fallback(monkeypatch) -> None:
    """A backend that cannot assign faces to characters must degrade to no signal, not
    to one whole-frame vector shared by everyone in the shot — that fallback reports N
    identical scores under N names and inflates #870's false-positive denominator."""

    class NoAssignmentBackend:
        def embed(self, image_bytes):
            return [1.0, 0.0]

    monkeypatch.setattr(local_embeddings, "_load_backend", lambda: NoAssignmentBackend())

    result = anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena", "Marcus"]
    )

    assert result == {"elena": None, "marcus": None}


def test_embed_faces_from_url_passes_a_backends_per_character_result_through(monkeypatch) -> None:
    async def _download(url):
        return b"frame-bytes"

    monkeypatch.setattr("app.services.s3.download_image", _download)

    class AssigningBackend:
        def embed_faces(self, image_bytes, characters):
            assert image_bytes == b"frame-bytes"
            assert characters == ["Elena", "Marcus"]
            return {"elena": [0.1, 0.2]}

    monkeypatch.setattr(local_embeddings, "_load_backend", lambda: AssigningBackend())

    result = anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena", "Marcus"]
    )

    assert result == {"elena": [0.1, 0.2], "marcus": None}


def test_embed_faces_from_url_fails_open_when_download_or_inference_fails(monkeypatch) -> None:
    class AssigningBackend:
        def embed_faces(self, image_bytes, characters):
            raise RuntimeError("CUDA OOM")

    monkeypatch.setattr(local_embeddings, "_load_backend", lambda: AssigningBackend())

    async def _download(url):
        return b"frame-bytes"

    monkeypatch.setattr("app.services.s3.download_image", _download)
    assert anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena"]
    ) == {"elena": None}

    async def _raise(url):
        raise RuntimeError("network error")

    monkeypatch.setattr("app.services.s3.download_image", _raise)
    assert anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena"]
    ) == {"elena": None}


def test_embed_faces_from_url_with_no_url_or_no_characters() -> None:
    assert anyio.run(local_embeddings.embed_faces_from_url, "", ["Elena"]) == {"elena": None}
    assert anyio.run(local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", []) == {}
