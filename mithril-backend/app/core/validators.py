"""Pure output validation functions for async backend workers.

Each function raises VideoJobError.validation_error(stage, message) on failure.
Call these BEFORE any Firestore/S3 project-data write.
"""

from app.core.errors import VideoJobError


def validate_storyboard_output(result: dict, stage: str = "storyboard") -> None:
    """Validate the storyboard generation result dict."""
    if not isinstance(result, dict):
        raise VideoJobError.validation_error(stage, "Result is not a dict")
    scenes = result.get("scenes")
    if not isinstance(scenes, list) or len(scenes) == 0:
        raise VideoJobError.validation_error(stage, "scenes is missing or empty")
    # Video prompts are authored downstream by DirectionAnalysis (Seedance), not the
    # storyboard stage — storyboard no longer emits videoPrompt/cameraTechnique/variants.
    required_clip_fields = [
        "story", "imagePrompt",
        "length", "accumulatedTime", "backgroundPrompt",
    ]
    for si, scene in enumerate(scenes):
        if not isinstance(scene.get("sceneTitle"), str) or not scene["sceneTitle"]:
            raise VideoJobError.validation_error(stage, f"scene[{si}].sceneTitle is missing or empty")
        clips = scene.get("clips")
        if not isinstance(clips, list) or len(clips) == 0:
            raise VideoJobError.validation_error(stage, f"scene[{si}].clips is missing or empty")
        for ci, clip in enumerate(clips):
            for field in required_clip_fields:
                val = clip.get(field)
                if not isinstance(val, str) or not val:
                    raise VideoJobError.validation_error(
                        stage, f"scene[{si}].clips[{ci}].{field} is missing or empty"
                    )


def validate_story_splitter_output(parts: list, stage: str = "storySplitter") -> None:
    """Validate the story splitter result parts list."""
    if not isinstance(parts, list) or len(parts) == 0:
        raise VideoJobError.validation_error(stage, "parts is empty or not a list")
    for pi, part in enumerate(parts):
        if not isinstance(part.get("text"), str) or not part["text"]:
            raise VideoJobError.validation_error(stage, f"part[{pi}].text is missing or empty")
        cliffhangers = part.get("cliffhangers", [])
        if not isinstance(cliffhangers, list):
            raise VideoJobError.validation_error(stage, f"part[{pi}].cliffhangers is not a list")
        for ci, ch in enumerate(cliffhangers):
            for field in ("sentence", "reason"):
                if not isinstance(ch.get(field), str) or not ch[field]:
                    raise VideoJobError.validation_error(
                        stage, f"part[{pi}].cliffhangers[{ci}].{field} is missing or empty"
                    )


def validate_id_converter_glossary_output(entities: list, stage: str = "idConverter.glossary") -> None:
    """Validate the glossary analysis result entities list."""
    if not isinstance(entities, list):
        raise VideoJobError.validation_error(stage, "entities is not a list")
    valid_types = {"CHARACTER", "ITEM", "LOCATION"}
    valid_roles = {"main", "supporting", "extra"}
    for ei, entity in enumerate(entities):
        if not isinstance(entity.get("name"), str) or not entity["name"]:
            raise VideoJobError.validation_error(stage, f"entity[{ei}].name is missing or empty")
        if entity.get("type") not in valid_types:
            raise VideoJobError.validation_error(
                stage, f"entity[{ei}].type '{entity.get('type')}' is invalid"
            )
        # role is only required for CHARACTER entities;
        # ITEM/LOCATION have it stripped by the handler before validation
        if entity.get("type") == "CHARACTER" and entity.get("role") not in valid_roles:
            raise VideoJobError.validation_error(
                stage, f"entity[{ei}].role '{entity.get('role')}' is invalid"
            )
        variants = entity.get("variants")
        if not isinstance(variants, list) or len(variants) == 0:
            raise VideoJobError.validation_error(stage, f"entity[{ei}].variants is missing or empty")
        for vi, variant in enumerate(variants):
            for field in ("id", "description"):
                if not isinstance(variant.get(field), str) or not variant[field]:
                    raise VideoJobError.validation_error(
                        stage, f"entity[{ei}].variants[{vi}].{field} is missing or empty"
                    )


def validate_id_converter_batch_chunk_output(
    chunk_data: dict, chunk_index: int, stage: str = "idConverter.batch"
) -> None:
    """Validate a single batch chunk conversion result dict."""
    if not isinstance(chunk_data, dict):
        raise VideoJobError.validation_error(stage, f"Chunk {chunk_index}: result is not a dict")
    translated = chunk_data.get("translatedText")
    if not isinstance(translated, str) or not translated:
        raise VideoJobError.validation_error(
            stage, f"Chunk {chunk_index}: translatedText is missing or empty"
        )


def validate_image_output(image_bytes: bytes, stage: str = "image") -> None:
    """Validate image generation output bytes."""
    if not isinstance(image_bytes, bytes) or len(image_bytes) == 0:
        raise VideoJobError.validation_error(stage, "Image generation returned empty or invalid bytes")
