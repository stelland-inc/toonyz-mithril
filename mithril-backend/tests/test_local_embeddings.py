"""Tests for #871 (WP4) local_embeddings.py.

`_load_backend` loads CCIP (#875) from staged weights, `.embed` only. Most of this file is
the fail-open contract every caller (`gpu_eval_generation.py`, eventually
`character_similarity.score()`) depends on; the loader tests below pin that unstaged
weights are "no signal" and that the real backend never grows a frame-level fallback.
"""

import io
from pathlib import Path
from types import SimpleNamespace

import anyio
import numpy as np
import pytest
from PIL import Image

from app.services import local_embeddings


@pytest.fixture(autouse=True)
def _weights_dir(monkeypatch):
    """Default every test to "not staged" regardless of the developer's .env, and let a
    test point the loader somewhere else with `_weights_dir(path)`."""

    def _set(path: str) -> None:
        monkeypatch.setattr(
            "app.config.get_settings", lambda: SimpleNamespace(local_face_weights_dir=path)
        )

    _set("")
    local_embeddings._open_ccip.cache_clear()
    yield _set
    local_embeddings._open_ccip.cache_clear()


def _png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class _RecordingSession:
    """Stands in for an onnxruntime InferenceSession: records the tensor it was fed."""

    def __init__(self) -> None:
        self.fed = None

    def get_inputs(self):
        return [SimpleNamespace(name="input")]

    def run(self, outputs, feeds):
        assert outputs == ["output"]
        self.fed = feeds["input"]
        return (np.arange(768, dtype=np.float32)[None],)


def test_embed_face_returns_none_with_no_bytes() -> None:
    assert anyio.run(local_embeddings.embed_face, b"") is None


def test_embed_face_returns_none_when_no_backend_is_configured() -> None:
    """Weights not staged: `_load_backend` raises and the caller reports no signal."""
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
    """Weights not staged. Keys are still present — "asked, got nothing" must be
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


def test_load_backend_raises_when_weights_dir_is_unset() -> None:
    with pytest.raises(RuntimeError, match="local_face_weights_dir"):
        local_embeddings._load_backend()


def test_load_backend_raises_when_weights_are_not_staged(tmp_path, _weights_dir) -> None:
    """A configured-but-empty directory (the compose default before staging) must not
    trigger a download — it raises, and callers fail open."""
    _weights_dir(str(tmp_path))
    with pytest.raises(FileNotFoundError, match="not staged"):
        local_embeddings._load_backend()


def test_weights_path_uses_the_hub_subpath(_weights_dir) -> None:
    _weights_dir("/models/face")
    assert local_embeddings.local_face_weights_path() == Path(
        "/models/face/ccip-caformer-24-randaug-pruned/model_feat.onnx"
    )


def test_ccip_backend_embeds_a_crop_into_a_flat_float_list() -> None:
    session = _RecordingSession()
    backend = local_embeddings.CcipBackend(session)

    vector = backend.embed(_png(Image.new("RGB", (120, 80), (10, 20, 30))))

    assert session.fed.shape == (1, 3, 384, 384)
    assert session.fed.dtype == np.float32
    assert len(vector) == 768 and all(isinstance(v, float) for v in vector)


def test_ccip_preprocess_composites_transparency_onto_white() -> None:
    """Straight `.convert("RGB")` turns transparent pixels black, which is not the input
    the probe scored (imgutils composites onto white)."""
    transparent = local_embeddings._ccip_preprocess(_png(Image.new("RGBA", (8, 8), (0, 0, 0, 0))))
    white = local_embeddings._ccip_preprocess(_png(Image.new("RGB", (8, 8), "white")))

    np.testing.assert_allclose(transparent, white)


def test_real_backend_still_refuses_face_assignment(monkeypatch) -> None:
    """Wiring CCIP must not quietly enable `embed_faces_from_url`: the assignment rule is
    unmeasured (42% 1-NN cross-generation), so the loaded backend has no `.embed_faces`
    and the per-character seam keeps returning all-None."""
    monkeypatch.setattr(
        local_embeddings, "_load_backend", lambda: local_embeddings.CcipBackend(_RecordingSession())
    )

    async def _download(url):
        return _png(Image.new("RGB", (64, 64)))

    monkeypatch.setattr("app.services.s3.download_image", _download)

    result = anyio.run(
        local_embeddings.embed_faces_from_url, "https://cdn.example/f.png", ["Elena"]
    )

    assert result == {"elena": None}


def _staged_ccip_weights() -> Path | None:
    name = local_embeddings.LOCAL_FACE_MODEL.split(":", 1)[1]
    hits = sorted(
        (Path.home() / ".cache/huggingface/hub/models--deepghs--ccip_onnx/snapshots").glob(
            f"{local_embeddings.LOCAL_FACE_MODEL_REVISION}/{name}/model_feat.onnx"
        )
    )
    return hits[0] if hits else None


def test_real_ccip_weights_load_and_separate_images(_weights_dir) -> None:
    """End to end on the real 150 MB model when it is in the local HF cache (it is on a
    machine that ran `probe_face_candidates.py`); skipped elsewhere."""
    pytest.importorskip("onnxruntime")
    weights = _staged_ccip_weights()
    if weights is None:
        pytest.skip("CCIP weights not in the local HF cache")
    _weights_dir(str(weights.parents[1]))

    a = _png(Image.new("RGB", (256, 256), (240, 200, 180)))
    b = _png(Image.new("RGB", (256, 256), (20, 40, 160)))
    va = anyio.run(local_embeddings.embed_face, a)
    vb = anyio.run(local_embeddings.embed_face, b)

    assert len(va) == 768
    assert anyio.run(local_embeddings.embed_face, a) == va
    assert va != vb
