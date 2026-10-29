"""#980 step 3, #981 step 3 — RC3 01/02/03 prompt templates render the package text exactly."""

import hashlib
import importlib
from pathlib import Path

import pytest

from app.prompts import rc3_templates as t
from app.prompts.registry import ALL_PROMPT_TEMPLATES

PROMPTS = Path(__file__).resolve().parent.parent / "app" / "prompts" / "rc3" / "prompts"


def _text(name: str) -> str:
    return (PROMPTS / name).read_bytes().decode("utf-8")


@pytest.mark.parametrize(
    "template, stage_file",
    [
        (t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, "01_story_understanding.txt"),
        (t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT, "02_adaptation_script.txt"),
        (t.ACTIVE_RC3_DIRECTION_PROMPT, "03_direction.txt"),
        (t.ACTIVE_RC3_STORYBOARD_PROMPT, "05_storyboard.txt"),
        (t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT, "06_video_request.txt"),
    ],
)
def test_system_text_is_common_plus_stage_exactly_once(template, stage_file):
    rendered = template.render()
    assert rendered == _text("00_common.txt") + "\n\n" + _text(stage_file)
    assert rendered.count(_text("00_common.txt")) == 1
    assert rendered.count(_text(stage_file)) == 1


def test_ids_versions_and_registration():
    ids = {x.id: x for x in ALL_PROMPT_TEMPLATES}
    assert ids["rc3_story_understanding"] is t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT
    assert ids["rc3_adaptation_script"] is t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT
    assert t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.version == "v1"
    assert t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.version == "v1"
    assert ids["rc3_direction"] is t.ACTIVE_RC3_DIRECTION_PROMPT
    assert t.ACTIVE_RC3_DIRECTION_PROMPT.version == "v1"
    assert ids["rc3_storyboard"] is t.ACTIVE_RC3_STORYBOARD_PROMPT
    assert t.ACTIVE_RC3_STORYBOARD_PROMPT.version == "v1"
    assert ids["rc3_video_request"] is t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT
    assert t.ACTIVE_RC3_VIDEO_REQUEST_PROMPT.version == "v1"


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
    ):
        assert hashlib.sha256((PROMPTS / name).read_bytes()).hexdigest() == sums[f"prompts/{name}"]
