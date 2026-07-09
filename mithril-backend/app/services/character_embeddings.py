"""Gemini image embeddings feeding CR-1's face-structure term (character_similarity.py).

CR-2 (docs/character-runtime-leftover-issues.md). Probed against the live API:
`gemini-embedding-2` accepts image input via `embed_content` (`text-embedding-004`
does not support embedContent at all — 404). Same image embedded twice cosines to
1.0; two distinct images cosine to ~0.71, so the model does carry real visual
signal rather than a degenerate constant vector. This is a new, dedicated
image-embedding space — separate from the `mithril_examples` ChromaDB collection
in chroma.py (text-only, scene-adaptation examples), per the issue's resolved
"Option B" decision.

Fails open (returns None) on any error — a missing embedding is exactly the
"no signal" case character_similarity.py already degrades gracefully from.
"""

import asyncio
import logging

from google import genai

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "gemini-embedding-2"


async def embed_character_image(image_bytes: bytes, api_key: str) -> list[float] | None:
    """Embed a character crop/reference image. Returns None on any failure."""
    if not api_key or not image_bytes:
        return None
    try:
        from PIL import Image
        import io

        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        client = genai.Client(api_key=api_key)
        result = await asyncio.to_thread(
            client.models.embed_content,
            model=EMBEDDING_MODEL,
            contents=[image],
        )
        return list(result.embeddings[0].values)
    except Exception:
        logger.warning("[CHARACTER-EMBEDDINGS] Failed to embed character image", exc_info=True)
        return None


async def embed_character_image_from_url(url: str, api_key: str) -> list[float] | None:
    """Download and embed a character image by S3/CDN URL. Returns None on any failure."""
    if not url:
        return None
    try:
        from app.services.s3 import download_image

        image_bytes = await download_image(url)
    except Exception:
        logger.warning("[CHARACTER-EMBEDDINGS] Failed to download image %s", url[:80], exc_info=True)
        return None
    return await embed_character_image(image_bytes, api_key)
