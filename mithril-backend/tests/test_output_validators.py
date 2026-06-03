"""Unit tests for app.core.validators — pure Python, no async, no network."""

import pytest
from app.core.errors import ErrorCode, VideoJobError
from app.core.validators import (
    validate_storyboard_output,
    validate_story_splitter_output,
    validate_id_converter_glossary_output,
    validate_id_converter_batch_chunk_output,
    validate_image_output,
)


def _valid_clip():
    return {
        "story": "s", "imagePrompt": "i", "videoPrompt": "v",
        "soraVideoPrompt": "sv", "veoVideoPrompt": "vv",
        "videoPromptA": "a", "videoPromptB": "b", "videoPromptC": "c", "videoPromptD": "d",
        "length": "5", "accumulatedTime": "5", "backgroundPrompt": "bg",
    }


def _valid_storyboard():
    return {"scenes": [{"sceneTitle": "Scene 1", "clips": [_valid_clip()]}]}


class TestValidateStoryboardOutput:
    def test_valid_passes(self):
        validate_storyboard_output(_valid_storyboard())

    def test_empty_scenes_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_storyboard_output({"scenes": []})
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR

    def test_missing_scenes_raises(self):
        with pytest.raises(VideoJobError):
            validate_storyboard_output({})

    def test_not_dict_raises(self):
        with pytest.raises(VideoJobError):
            validate_storyboard_output([])

    def test_empty_clips_raises(self):
        with pytest.raises(VideoJobError):
            validate_storyboard_output({"scenes": [{"sceneTitle": "S1", "clips": []}]})

    def test_clip_missing_field_raises(self):
        clip = _valid_clip()
        del clip["imagePrompt"]
        with pytest.raises(VideoJobError):
            validate_storyboard_output({"scenes": [{"sceneTitle": "S1", "clips": [clip]}]})

    def test_clip_empty_field_raises(self):
        clip = _valid_clip()
        clip["imagePrompt"] = ""
        with pytest.raises(VideoJobError):
            validate_storyboard_output({"scenes": [{"sceneTitle": "S1", "clips": [clip]}]})

    def test_stage_attribute(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_storyboard_output({"scenes": []})
        assert exc_info.value._stage == "storyboard"

    def test_missing_scene_title_raises(self):
        clip = _valid_clip()
        with pytest.raises(VideoJobError):
            validate_storyboard_output({"scenes": [{"sceneTitle": "", "clips": [clip]}]})

    def test_multiple_scenes_valid(self):
        storyboard = {
            "scenes": [
                {"sceneTitle": "Scene 1", "clips": [_valid_clip()]},
                {"sceneTitle": "Scene 2", "clips": [_valid_clip(), _valid_clip()]},
            ]
        }
        validate_storyboard_output(storyboard)


class TestValidateStorySplitterOutput:
    def test_valid_passes(self):
        validate_story_splitter_output([{"text": "some text", "cliffhangers": []}])

    def test_empty_list_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_story_splitter_output([])
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR

    def test_not_list_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output("not a list")

    def test_missing_text_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"cliffhangers": []}])

    def test_empty_text_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"text": "", "cliffhangers": []}])

    def test_cliffhanger_missing_sentence_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"text": "t", "cliffhangers": [{"reason": "r"}]}])

    def test_cliffhanger_missing_reason_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"text": "t", "cliffhangers": [{"sentence": "s"}]}])

    def test_cliffhanger_empty_sentence_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"text": "t", "cliffhangers": [{"sentence": "", "reason": "r"}]}])

    def test_valid_with_cliffhangers(self):
        validate_story_splitter_output([
            {"text": "part1", "cliffhangers": [{"sentence": "s1", "reason": "r1"}]},
            {"text": "part2", "cliffhangers": []},
        ])

    def test_stage_attribute(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_story_splitter_output([])
        assert exc_info.value._stage == "storySplitter"

    def test_non_list_cliffhangers_raises(self):
        with pytest.raises(VideoJobError):
            validate_story_splitter_output([{"text": "t", "cliffhangers": "bad"}])


class TestValidateIdConverterGlossaryOutput:
    def test_empty_list_passes(self):
        validate_id_converter_glossary_output([])

    def test_valid_entity_passes(self):
        validate_id_converter_glossary_output([{
            "name": "Hero", "type": "CHARACTER", "role": "main",
            "variants": [{"id": "hero_v1", "description": "The hero"}],
        }])

    def test_valid_item_entity_passes(self):
        validate_id_converter_glossary_output([{
            "name": "Sword", "type": "ITEM", "role": "extra",
            "variants": [{"id": "I_SWORD", "description": "A sword"}],
        }])

    def test_valid_location_entity_passes(self):
        validate_id_converter_glossary_output([{
            "name": "Castle", "type": "LOCATION", "role": "extra",
            "variants": [{"id": "L_CASTLE", "description": "A castle"}],
        }])

    def test_not_list_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_glossary_output("not a list")
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR

    def test_invalid_type_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_glossary_output([{
                "name": "Hero", "type": "WEAPON", "role": "main",
                "variants": [{"id": "x", "description": "y"}],
            }])
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR

    def test_invalid_role_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_glossary_output([{
                "name": "Hero", "type": "CHARACTER", "role": "protagonist",
                "variants": [{"id": "x", "description": "y"}],
            }])

    def test_empty_variants_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_glossary_output([{
                "name": "Hero", "type": "CHARACTER", "role": "main", "variants": [],
            }])

    def test_variant_missing_id_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_glossary_output([{
                "name": "Hero", "type": "CHARACTER", "role": "main",
                "variants": [{"description": "y"}],
            }])

    def test_variant_missing_description_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_glossary_output([{
                "name": "Hero", "type": "CHARACTER", "role": "main",
                "variants": [{"id": "x"}],
            }])

    def test_missing_name_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_glossary_output([{
                "name": "", "type": "CHARACTER", "role": "main",
                "variants": [{"id": "x", "description": "y"}],
            }])

    def test_stage_attribute(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_glossary_output("not a list")
        assert exc_info.value._stage == "idConverter.glossary"

    def test_item_entity_without_role_passes(self):
        # ITEM/LOCATION entities have role stripped by the handler before validation
        validate_id_converter_glossary_output([{
            "name": "Sword", "type": "ITEM",
            "variants": [{"id": "sword_v1", "description": "A sharp sword"}],
        }])

    def test_location_entity_without_role_passes(self):
        validate_id_converter_glossary_output([{
            "name": "Forest", "type": "LOCATION",
            "variants": [{"id": "forest_v1", "description": "A dark forest"}],
        }])


class TestValidateIdConverterBatchChunkOutput:
    def test_valid_passes(self):
        validate_id_converter_batch_chunk_output({"translatedText": "hello"}, 0)

    def test_missing_field_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_batch_chunk_output({}, 2)
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
        assert "2" in exc_info.value.message

    def test_empty_text_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_batch_chunk_output({"translatedText": ""}, 0)

    def test_not_dict_raises(self):
        with pytest.raises(VideoJobError):
            validate_id_converter_batch_chunk_output("not a dict", 0)

    def test_chunk_index_in_message(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_batch_chunk_output({}, 7)
        assert "7" in exc_info.value.message

    def test_stage_attribute(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_id_converter_batch_chunk_output({}, 0)
        assert exc_info.value._stage == "idConverter.batch"


class TestValidateImageOutput:
    def test_valid_bytes_passes(self):
        validate_image_output(b"png-data")

    def test_empty_bytes_raises(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_image_output(b"")
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR

    def test_non_bytes_raises(self):
        with pytest.raises(VideoJobError):
            validate_image_output(None)

    def test_string_raises(self):
        with pytest.raises(VideoJobError):
            validate_image_output("image data")

    def test_int_raises(self):
        with pytest.raises(VideoJobError):
            validate_image_output(12345)

    def test_stage_attribute(self):
        with pytest.raises(VideoJobError) as exc_info:
            validate_image_output(b"")
        assert exc_info.value._stage == "image"

    def test_large_bytes_passes(self):
        validate_image_output(b"\x89PNG\r\n" + b"\x00" * 10000)
