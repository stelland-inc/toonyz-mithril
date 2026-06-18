"""Single translation path: Korean → English via Gemini Flash.

All source-text reference chunks must go through THIS module so that translation
is consistent across all episodes. Never translate source via one path and
adaptation via another — that makes translation errors look like faithfulness misses.

Language-anchoring rule:
  - Automatic metrics (AlignScore, SummaC, BERTScore) run on English pairs:
      (source_text_en, adapted_text)
  - Human evaluation (#312 rubric) stays anchored to the Korean original
    (source_text_ko) as ground truth.

Translator: gemini-2.5-flash
  Chosen for: speed (eval batch jobs), Korean quality, no rate-limit surprise on
  large batches, free-tier availability, same vendor already used in the pipeline.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval.gates.gate0.schema import EpisodeLabel, TranslationMeta

logger = logging.getLogger(__name__)

TRANSLATOR_MODEL = "gemini-2.5-flash"

_SYSTEM_PROMPT = (
    "You are a professional literary translator specialising in Korean web novels and webtoons. "
    "Translate the following Korean text to natural, fluent English. "
    "Preserve character names, honorifics, and genre-specific terminology. "
    "Return ONLY the translated text — no explanation, no preamble, no quotes."
)


def _call_gemini(text_ko: str, api_key: str) -> str:
    """Translate a single Korean chunk to English via Gemini REST."""
    try:
        import google.generativeai as genai  # type: ignore[import-untyped]
    except ImportError as e:
        raise ImportError(
            "google-generativeai is required for translation. "
            "Install it: pip install google-generativeai"
        ) from e

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name=TRANSLATOR_MODEL,
        system_instruction=_SYSTEM_PROMPT,
    )
    response = model.generate_content(text_ko)
    return response.text.strip()


def translate_episode(
    episode: EpisodeLabel,
    api_key: str,
    *,
    sleep_between: float = 0.3,
    overwrite: bool = False,
) -> EpisodeLabel:
    """Translate all source_text_ko fields in an episode to source_text_en.

    Skips scenes that already have source_text_en unless overwrite=True.
    Returns a new EpisodeLabel (does not mutate the input).
    """
    scenes_out = []
    translated_count = 0

    for scene in episode.scenes:
        if scene.source_text_ko is None:
            scenes_out.append(scene)
            continue

        if scene.source_text_en is not None and not overwrite:
            scenes_out.append(scene)
            continue

        logger.info("Translating scene %s …", scene.scene_id)
        translated = _call_gemini(scene.source_text_ko, api_key)
        scenes_out.append(scene.model_copy(update={"source_text_en": translated}))
        translated_count += 1

        if sleep_between > 0:
            time.sleep(sleep_between)

    meta = TranslationMeta(
        translator_model=TRANSLATOR_MODEL,
        translated_at=datetime.now(tz=timezone.utc),
        spot_check_status=episode.translation_meta.spot_check_status
        if episode.translation_meta
        else "pending",
        spot_check_note=episode.translation_meta.spot_check_note
        if episode.translation_meta
        else None,
    )

    result = episode.model_copy(update={"scenes": scenes_out, "translation_meta": meta})
    logger.info(
        "Episode %s: %d scene(s) translated.", episode.episode_id, translated_count
    )
    return result


def translate_dataset(
    dataset_dir: str | Path,
    api_key: str,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Translate all episode files in dataset_dir in-place.

    Returns a summary dict: {total, translated, skipped, errors}.
    """
    dataset_dir = Path(dataset_dir)
    files = sorted(dataset_dir.glob("*.json"))

    if not files:
        logger.warning("No JSON files found in %s", dataset_dir)
        return {"total": 0, "translated": 0, "skipped": 0, "errors": []}

    translated = 0
    skipped = 0
    errors: list[dict[str, str]] = []

    for fpath in files:
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            episode = EpisodeLabel.model_validate(raw)

            has_ko = any(s.source_text_ko for s in episode.scenes)
            if not has_ko:
                logger.info("%s: no source_text_ko fields — skipping.", fpath.name)
                skipped += 1
                continue

            updated = translate_episode(episode, api_key, overwrite=overwrite)
            fpath.write_text(
                updated.model_dump_json(indent=2, exclude_none=False),
                encoding="utf-8",
            )
            translated += 1

        except Exception as exc:
            logger.error("Failed on %s: %s", fpath.name, exc)
            errors.append({"file": fpath.name, "error": str(exc)})

    return {
        "total": len(files),
        "translated": translated,
        "skipped": skipped,
        "errors": errors,
    }


def resolve_api_key(api_key: str | None) -> str:
    """Return api_key or fall back to GEMINI_API_KEY env var."""
    key = api_key or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ValueError(
            "Gemini API key required. Pass --api-key or set GEMINI_API_KEY env var."
        )
    return key
