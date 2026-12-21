"""#980 step 3, #981 step 3 — RC3 01/02/03 prompt templates render the package text exactly."""

import hashlib
import importlib
from pathlib import Path

import pytest

from app.prompts import rc3_templates as t
from app.prompts.rc3_language import language_lines
from app.prompts.rc3_place_ids import RC3_PLACE_ID_RULES
from app.prompts.rc3_purpose import RC3_PURPOSE_RULES
from app.prompts.registry import ALL_PROMPT_TEMPLATES

PROMPTS = Path(__file__).resolve().parent.parent / "app" / "prompts" / "rc3" / "prompts"


def _text(name: str) -> str:
    return (PROMPTS / name).read_bytes().decode("utf-8")


@pytest.mark.parametrize(
    "template, stage_file, stage",
    [
        (t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, "01_story_understanding.txt", "story"),
        (t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT, "02_adaptation_script.txt", "adaptation"),
        (t.ACTIVE_RC3_DIRECTION_PROMPT, "03_direction.txt", "direction"),
        (t.ACTIVE_RC3_STORYBOARD_PROMPT, "05_storyboard.txt", "storyboard"),
        (t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT, "06_video_request.txt", "video_request"),
        (t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT, "07_semantic_review.txt", "semantic_review"),
    ],
)
def test_system_text_is_package_text_then_language_block(template, stage_file, stage):
    rendered = template.render()
    package = _text("00_common.txt") + "\n\n" + _text(stage_file)
    # The package text is a byte-identical prefix; our blocks are last (#1010 D2, #1016 D1).
    if stage == "story":
        assert rendered == package + "\n\n" + language_lines(stage) + "\n\n" + RC3_PLACE_ID_RULES
        assert rendered.endswith(RC3_PLACE_ID_RULES)
    elif stage == "adaptation":
        # Audit RC3-02: the purpose block after the language block, 02 only.
        assert rendered == package + "\n\n" + language_lines(stage) + "\n\n" + RC3_PURPOSE_RULES
        assert RC3_PLACE_ID_RULES not in rendered
    else:
        assert rendered == package + "\n\n" + language_lines(stage)
        assert rendered.endswith(language_lines(stage))
        assert RC3_PLACE_ID_RULES not in rendered
    assert rendered.startswith(package)
    assert rendered.count(_text("00_common.txt")) == 1
    assert rendered.count(_text(stage_file)) == 1


def test_ids_versions_and_registration():
    ids = {x.id: x for x in ALL_PROMPT_TEMPLATES}
    assert ids["rc3_story_understanding"] is t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT
    assert ids["rc3_adaptation_script"] is t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT
    # v9: PD prompt edit 2026-12-04 (00_common); v8 sandbox's PD wording (merge #1057).
    assert t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.version == "v10"
    # v10: PD 02 edit 2026-12-04 (world-building); v9 00_common + 02; v8 PD 02 edit.
    assert t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.version == "v11"
    assert ids["rc3_direction"] is t.ACTIVE_RC3_DIRECTION_PROMPT
    assert t.ACTIVE_RC3_DIRECTION_PROMPT.version == "v4"
    assert ids["rc3_storyboard"] is t.ACTIVE_RC3_STORYBOARD_PROMPT
    assert t.ACTIVE_RC3_STORYBOARD_PROMPT.version == "v4"
    assert ids["rc3_video_request"] is t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT
    assert t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.version == "v3"
    assert ids["rc3_semantic_review"] is t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT
    # v2: PD prompt edit 2026-12-04 (00_common + 07).
    assert t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT.version == "v3"


def test_hash_changes_when_a_txt_byte_changes(monkeypatch):
    before = {
        "01": t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash,
        "02": t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash,
        "03": t.ACTIVE_RC3_DIRECTION_PROMPT.content_hash,
        "05": t.ACTIVE_RC3_STORYBOARD_PROMPT.content_hash,
    }
    # Re-import with a changed file read: the hash must follow the .txt contents.
    real_read_bytes = Path.read_bytes

    def patched(self):
        data = real_read_bytes(self)
        if self.name == "02_adaptation_script.txt":
            return data + b" "
        return data

    monkeypatch.setattr(Path, "read_bytes", patched)
    reloaded = importlib.reload(t)
    try:
        assert reloaded.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash != before["02"]
        assert reloaded.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash == before["01"]
        assert reloaded.ACTIVE_RC3_DIRECTION_PROMPT.content_hash == before["03"]
        assert reloaded.ACTIVE_RC3_STORYBOARD_PROMPT.content_hash == before["05"]
    finally:
        monkeypatch.undo()
        importlib.reload(t)


def test_common_text_change_moves_both_hashes(monkeypatch):
    before = (
        t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash,
        t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash,
        t.ACTIVE_RC3_DIRECTION_PROMPT.content_hash,
        t.ACTIVE_RC3_STORYBOARD_PROMPT.content_hash,
    )
    real_read_bytes = Path.read_bytes

    def patched(self):
        data = real_read_bytes(self)
        return data + b" " if self.name == "00_common.txt" else data

    monkeypatch.setattr(Path, "read_bytes", patched)
    reloaded = importlib.reload(t)
    try:
        assert reloaded.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash != before[0]
        assert reloaded.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash != before[1]
        assert reloaded.ACTIVE_RC3_DIRECTION_PROMPT.content_hash != before[2]
        assert reloaded.ACTIVE_RC3_STORYBOARD_PROMPT.content_hash != before[3]
    finally:
        monkeypatch.undo()
        importlib.reload(t)


def test_prompt_files_match_delivered_checksums():
    sums = {
        line.split("  ", 1)[1]: line.split("  ", 1)[0]
        for line in (PROMPTS.parent / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    }
    for name in (
        "00_common.txt",
        "01_story_understanding.txt",
        "02_adaptation_script.txt",
        "03_direction.txt",
        "05_storyboard.txt",
        "07_semantic_review.txt",
    ):
        assert hashlib.sha256((PROMPTS / name).read_bytes()).hexdigest() == sums[f"prompts/{name}"]
    schema = PROMPTS.parent / "schemas" / "review.schema.json"
    assert hashlib.sha256(schema.read_bytes()).hexdigest() == sums["schemas/review.schema.json"]


def test_language_block_names_only_the_stage_own_fields():
    story, storyboard, video = (
        language_lines("story"),
        language_lines("storyboard"),
        language_lines("video_request"),
    )
    assert "start_state" in storyboard and "visual_instruction" in storyboard
    assert "provider_prompt" not in storyboard and "start_state" not in video
    assert "provider_prompt" in video
    assert "start_state" not in story and "provider_prompt" not in story
    for stage in ("story", "adaptation", "direction", "storyboard", "video_request", "semantic_review"):
        assert "issues[].message" in language_lines(stage)


def test_english_fields_are_only_the_provider_bound_ones():
    # Stages with an English field say "영어" for it; the Korean-only stages never do as a target.
    assert "영어로 작성한다" in language_lines("storyboard")
    assert "영어로 작성한다" in language_lines("video_request")
    for stage in ("story", "adaptation", "direction"):
        assert "영어로 작성한다" not in language_lines(stage)


def test_place_block_is_part_of_the_story_hash_only(monkeypatch):
    from app.prompts import rc3_place_ids

    others = (
        "ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT",
        "ACTIVE_RC3_DIRECTION_PROMPT",
        "ACTIVE_RC3_STORYBOARD_PROMPT",
        "ACTIVE_RC3_VIDEO_REQUEST_PROMPT",
    )
    before_story = t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash
    before_others = {name: getattr(t, name).content_hash for name in others}
    monkeypatch.setattr(rc3_place_ids, "RC3_PLACE_ID_RULES", "changed")
    reloaded = importlib.reload(t)
    try:
        assert reloaded.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.content_hash != before_story
        for name in others:
            assert getattr(reloaded, name).content_hash == before_others[name]
    finally:
        monkeypatch.undo()
        importlib.reload(t)


def test_language_block_is_part_of_the_hash(monkeypatch):
    from app.prompts import rc3_language

    before = t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.content_hash
    monkeypatch.setitem(rc3_language.RC3_LANGUAGE_RULES, "video_request", "changed")
    reloaded = importlib.reload(t)
    try:
        assert reloaded.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.content_hash != before
    finally:
        monkeypatch.undo()
        importlib.reload(t)


def test_the_02_prompt_maps_every_purpose_value_and_defaults_to_a_regular_episode():
    """Audit RC3-02: each brief.purpose value the Script step can send is named, with the package's own clause."""
    rendered = t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.render()
    for value in ("`trailer`", "`series_regular`", "`series_final`"):
        assert value in rendered
    assert "결말, 갈등의 해소, 정체나 반전의 답은 보여주지 않으며" in rendered  # a trailer keeps the ending hidden
    assert "`brief.purpose`가 없거나 위 값이 아니면 `series_regular`로 본다." in rendered  # earlier runs unchanged
    assert t.ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT.render().startswith(rendered)
    assert RC3_PURPOSE_RULES not in t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.render()


def test_semantic_review_language_block_names_the_review_fields():
    review = language_lines("semantic_review")
    for field in ("findings[].observation", "findings[].suggested_fix", "unverified_items[]"):
        assert field in review
        for other in ("story", "adaptation", "direction", "storyboard", "video_request"):
            assert field not in language_lines(other)
    for foreign in ("start_state", "provider_prompt", "beats[]", "shots[]", "entities[]"):
        assert foreign not in review


def test_hash_of_the_review_template_follows_its_own_file(monkeypatch):
    before = t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT.content_hash
    script = t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash
    real_read_bytes = Path.read_bytes

    def patched(self):
        data = real_read_bytes(self)
        return data + b" " if self.name == "07_semantic_review.txt" else data

    monkeypatch.setattr(Path, "read_bytes", patched)
    reloaded = importlib.reload(t)
    try:
        assert reloaded.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT.content_hash != before
        assert reloaded.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.content_hash == script
    finally:
        monkeypatch.undo()
        importlib.reload(t)
