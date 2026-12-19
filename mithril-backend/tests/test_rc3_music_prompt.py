"""#1044 step 4 - the music brief prompt: registration and render."""

from app.prompts import rc3_music
from app.prompts.registry import ALL_PROMPT_TEMPLATES

T = rc3_music.ACTIVE_RC3_MUSIC_BRIEF_PROMPT


def test_registered_once_with_flash_and_a_bare_version():
    assert [t.id for t in ALL_PROMPT_TEMPLATES].count("rc3_music_brief") == 1
    assert T.version == "v2" and T.model == "gemini-3.5-flash-lite"  # merge #1057: rc4 retired 2.5


def test_render_lists_scenes_in_order_with_the_length():
    out = T.render(purposes=["첫 장면", "반전", "결말"], length_sec=34)
    assert "about 34 seconds" in out
    assert out.index("1. 첫 장면") < out.index("2. 반전") < out.index("3. 결말")


def test_render_pins_instrumental_and_no_references():
    out = T.render(purposes=["a"], length_sec=10)
    assert "Do not name any artist" in out
    assert "Do not ask for vocals" in out
    assert "dialogue stays clear" in out
    assert f"at most {rc3_music.MAX_PROMPT_CHARS} characters" in out


def test_schema_asks_for_prompt_and_mood():
    assert rc3_music.RESPONSE_SCHEMA["required"] == ["prompt", "mood"]


def test_schema_change_moves_the_hash():
    other = rc3_music.PromptTemplate(
        id=T.id, version=T.version, model=T.model, _render=T._render,
        _hash_extra=(repr({"x": 1}),),
    )
    assert other.content_hash != T.content_hash


def test_the_scene_times_are_asked_for_only_when_given():
    plain = T.render(purposes=["a"], length_sec=10)
    assert rc3_music.TIMES_LINE not in plain and T.render(purposes=["a"], length_sec=10, timed=False) == plain
    assert T.render(purposes=["a"], length_sec=10, timed=True).replace(rc3_music.TIMES_LINE, "") == plain
