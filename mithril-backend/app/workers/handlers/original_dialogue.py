"""Load a project's original (untagged) text for dialogue recovery (#937, epic #899).

The IdConverter doc keeps the uploaded novel in S3 (`textFileUrl`) or, on legacy
projects, inline (`originalFullText`). Story Adaptation and the Storyboard only
receive the tagged text, so they read the original here to recover each quoted
line in the speaker's own wording (`app.core.original_dialogue`).
"""

import logging
from urllib.parse import unquote, urlparse

from app.config import get_settings
from app.core.original_dialogue import original_quoted_lines
from app.services.s3 import download_text_object

logger = logging.getLogger(__name__)
settings = get_settings()


def _key_from_url(url: str) -> str:
    """S3 object key of an upload URL (`https://<bucket host>/<key>`)."""
    return unquote(urlparse(url).path.lstrip("/"))


async def load_id_converter_doc(project_id: str, log_prefix: str) -> dict | None:
    """The project's IdConverter doc (`{}` when it has none), or None when the read failed.

    A caller that needs the doc for more than the original text reads it once here and passes
    it on as `doc=`, instead of each loader reading it again. Fail-open like the loaders.
    """
    try:
        from app.services.firestore import get_id_converter_service

        return await get_id_converter_service().get_data(project_id) or {}
    except Exception:
        logger.warning(
            "%s failed to read the IdConverter doc for project %s",
            log_prefix, project_id, exc_info=True,
        )
        return None


async def load_original_text(project_id: str, log_prefix: str, doc: dict | None = None) -> str:
    """The project's original text, or "" when unavailable.

    `doc` is the IdConverter doc when the caller already read it; None reads it here.

    **Fail-open**: a missing doc, a missing upload or a failed read returns ""
    and the caller runs without the original lines. This must never fail a job.
    """
    try:
        if doc is None:
            from app.services.firestore import get_id_converter_service

            doc = await get_id_converter_service().get_data(project_id)
        data = doc or {}
        url = data.get("textFileUrl")
        if url:
            return await download_text_object(
                _key_from_url(url), bucket=settings.pictures_bucket
            )
        return data.get("originalFullText") or ""
    except Exception:
        logger.warning(
            "%s failed to load original text for project %s; proceeding without it",
            log_prefix, project_id, exc_info=True,
        )
        return ""


async def load_original_dialogue_lines(
    project_id: str, tagged_part: str, log_prefix: str, doc: dict | None = None
) -> list[str]:
    """Original wording of the quoted lines in `tagged_part`; [] when unrecoverable."""
    original = await load_original_text(project_id, log_prefix, doc)
    return recover_original_lines(original, tagged_part, log_prefix)


def recover_original_lines(original: str, tagged_part: str, log_prefix: str) -> list[str]:
    """`load_original_dialogue_lines` for a caller that already holds the original.

    A job that renders several prompts (storyboard slots, trailer batches) loads the
    original once with `load_original_text` and calls this per prompt, instead of
    downloading the whole novel again each time. Fail-open like the loader.
    """
    if not original:
        return []
    try:
        lines = original_quoted_lines(original, tagged_part)
    except Exception:
        logger.warning("%s original quoted-line recovery failed", log_prefix, exc_info=True)
        return []
    logger.info("%s recovered %d original quoted line(s)", log_prefix, len(lines))
    return lines
