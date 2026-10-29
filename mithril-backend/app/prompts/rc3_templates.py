"""RC3 story understanding (01), adaptation script (02), direction (03) storyboard (05) and video request (06) prompts (#980-#983).

The prompt text is the RC3 package's, used as delivered: the system instruction is
`00_common.txt` + a blank line + the stage's `.txt`. The files are read as bytes and
decoded as UTF-8 so a Windows checkout cannot change the rendered text or the hash
(`app/prompts/rc3/.gitattributes` keeps them byte-for-byte).

The `.txt` contents go into `_hash_extra`: `inspect.getsource(_render)` alone would not
notice an edit to a package file.
"""

from pathlib import Path

from app.prompts.base import PromptTemplate
from app.prompts.story_adaptation import MODEL_NAME

_PROMPTS_DIR = Path(__file__).resolve().parent / "rc3" / "prompts"


def _read(name: str) -> str:
    return (_PROMPTS_DIR / name).read_bytes().decode("utf-8")


COMMON_TEXT = _read("00_common.txt")
STORY_UNDERSTANDING_TEXT = _read("01_story_understanding.txt")
ADAPTATION_SCRIPT_TEXT = _read("02_adaptation_script.txt")
DIRECTION_TEXT = _read("03_direction.txt")
STORYBOARD_TEXT = _read("05_storyboard.txt")
VIDEO_REQUEST_TEXT = _read("06_video_request.txt")


def _system_text(stage_text: str) -> str:
    return COMMON_TEXT + "\n\n" + stage_text


def _render_story_understanding() -> str:
    return _system_text(STORY_UNDERSTANDING_TEXT)


def _render_adaptation_script() -> str:
    return _system_text(ADAPTATION_SCRIPT_TEXT)


def _render_direction() -> str:
    return _system_text(DIRECTION_TEXT)


def _render_storyboard() -> str:
    return _system_text(STORYBOARD_TEXT)


def _render_video_request() -> str:
    return _system_text(VIDEO_REQUEST_TEXT)


ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT = PromptTemplate(
    id="rc3_story_understanding",
    version="v1",
    model=MODEL_NAME,
    _render=_render_story_understanding,
    _hash_extra=(COMMON_TEXT, STORY_UNDERSTANDING_TEXT),
)
ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT = PromptTemplate(
    id="rc3_adaptation_script",
    version="v1",
    model=MODEL_NAME,
    _render=_render_adaptation_script,
    _hash_extra=(COMMON_TEXT, ADAPTATION_SCRIPT_TEXT),
)
ACTIVE_RC3_DIRECTION_PROMPT = PromptTemplate(
    id="rc3_direction",
    version="v1",
    model=MODEL_NAME,
    _render=_render_direction,
    _hash_extra=(COMMON_TEXT, DIRECTION_TEXT),
)
ACTIVE_RC3_STORYBOARD_PROMPT = PromptTemplate(
    id="rc3_storyboard",
    version="v1",
    model=MODEL_NAME,
    _render=_render_storyboard,
    _hash_extra=(COMMON_TEXT, STORYBOARD_TEXT),
)
ACTIVE_RC3_VIDEO_REQUEST_PROMPT = PromptTemplate(
    id="rc3_video_request",
    version="v1",
    model=MODEL_NAME,
    _render=_render_video_request,
    _hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT),
)
