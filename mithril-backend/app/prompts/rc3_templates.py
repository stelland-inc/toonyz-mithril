"""RC3 story understanding (01), adaptation script (02), direction (03) storyboard (05), video request (06) and
semantic review (07) prompts (#980-#983, #1059).

The prompt text is the RC3 package's, used as delivered: the system instruction is
`00_common.txt` + a blank line + the stage's `.txt`. The files are read as bytes and
decoded as UTF-8 so a Windows checkout cannot change the rendered text or the hash
(`app/prompts/rc3/.gitattributes` keeps them byte-for-byte).

The language block (`rc3_language.py`, #1010) is appended last and is part of the hash. The story
prompt (01) gets a second Mithril block after it, the place-ID rule (`rc3_place_ids.py`, #1016).
The `.txt` contents go into `_hash_extra`: `inspect.getsource(_render)` alone would not
notice an edit to a package file.
"""

from pathlib import Path

from app.core.rc3_canon import CANON_RULE
from app.prompts.base import PromptTemplate
from app.prompts.rc3_direction_craft import RC3_DIRECTION_CRAFT_RULES
from app.prompts.rc3_direction_editor import RC3_DIRECTION_EDITOR_RULES
from app.prompts.rc3_direction_reading import RC3_DIRECTION_READING_RULES, RC3_TAKE_RULES
from app.prompts.rc3_direction_source import with_source
from app.prompts.rc3_earlier_parts import EARLIER_PARTS_RULE
from app.prompts.rc3_language import (
    ADAPTATION,
    DIRECTION,
    SEMANTIC_REVIEW,
    STORY,
    STORYBOARD,
    VIDEO_REQUEST,
    language_lines,
)
from app.prompts.rc3_learned_rules import LEARNED_RULES
from app.prompts.rc3_learned_rules import render_block as render_learned_rules
from app.prompts.rc3_neighbour_rules import RC3_NEIGHBOUR_RULES
from app.prompts.rc3_place_ids import RC3_PLACE_ID_RULES
from app.prompts.rc3_purpose import RC3_PURPOSE_RULES as PURPOSE_RULES_TEXT
from app.prompts.rc3_review_items import REVIEW_ITEMS
from app.prompts.rc3_review_items import render_block as render_review_items
from app.prompts.rc3_room_rules import RC3_ROOM_RULES
from app.prompts.rc3_shot_budget import RC3_SHOT_BUDGET_RULES
from app.prompts.rc3_shot_rules import RC3_ONE_FRAMING_RULES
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
SEMANTIC_REVIEW_TEXT = _read("07_semantic_review.txt")


# #1077 S2: 02's purpose block, then Mithril's learned-rules block when ``LEARNED_RULES`` has lines. Bound to the name the
# 02 render functions and hashes already use, so with no lines the text, the hash and the render functions' source are
# exactly what they were and no version moves. The candidates (``rc3_candidates``) use ``PURPOSE_RULES_TEXT`` alone.
def _purpose_with_learned(lines: tuple[tuple[str, str], ...]) -> str:
    return PURPOSE_RULES_TEXT + ("\n\n" + render_learned_rules(lines) if lines else "")


RC3_PURPOSE_RULES = _purpose_with_learned(LEARNED_RULES)


def _system_text(
    stage_text: str, stage: str, review_items: tuple[tuple[str, str], ...] | None = None
) -> str:
    """Package text as delivered, then Mithril's language block (#1010). 07 gets its review-items block after that
    (#1077 S2), only when there are items: ``REVIEW_ITEMS`` unless a 07 candidate passes its own (``rc3_candidates``),
    so a trial renders exactly the block that would ship."""
    text = COMMON_TEXT + "\n\n" + stage_text + "\n\n" + language_lines(stage)
    items = REVIEW_ITEMS if review_items is None else review_items
    if stage == SEMANTIC_REVIEW and items:
        text += "\n\n" + render_review_items(items)
    return text


def _render_story_understanding() -> str:
    """Language block, then the place-ID block (#1016), story only."""
    return _system_text(STORY_UNDERSTANDING_TEXT, STORY) + "\n\n" + RC3_PLACE_ID_RULES


def _render_adaptation_script() -> str:
    """Language block, then the purpose block (audit RC3-02), script only.

    RC4 addition: ``RC3_PURPOSE_RULES`` is appended here in Python, not written in
    ``02_adaptation_script.txt``. The .txt is the package wording (hashed and sent as is); when the
    PD refines 02, the purpose block stays here and must be kept in step with it.
    """
    return _system_text(ADAPTATION_SCRIPT_TEXT, ADAPTATION) + "\n\n" + RC3_PURPOSE_RULES


def _render_story_understanding_canon() -> str:
    """Audit P3.2: the story text, then the series canon rule.

    RC4 addition: ``CANON_RULE`` is appended in Python, not in ``01_story_understanding.txt``.
    """
    return _render_story_understanding() + "\n\n" + CANON_RULE


def _render_adaptation_script_canon() -> str:
    """Audit P3.2: the script text, then the series canon rule.

    RC4 addition: ``CANON_RULE`` is appended in Python, not in ``02_adaptation_script.txt``.
    """
    return _render_adaptation_script() + "\n\n" + CANON_RULE


def _render_story_understanding_earlier() -> str:
    """#1143: the story text, then the earlier-parts rule."""
    return _render_story_understanding() + "\n\n" + EARLIER_PARTS_RULE


def _render_adaptation_script_earlier() -> str:
    """#1143: the script text, then the earlier-parts rule."""
    return _render_adaptation_script() + "\n\n" + EARLIER_PARTS_RULE


def _render_story_understanding_canon_earlier() -> str:
    """#1143: the story text, the series canon rule, then the earlier-parts rule."""
    return _render_story_understanding_canon() + "\n\n" + EARLIER_PARTS_RULE


def _render_adaptation_script_canon_earlier() -> str:
    """#1143: the script text, the series canon rule, then the earlier-parts rule."""
    return _render_adaptation_script_canon() + "\n\n" + EARLIER_PARTS_RULE


def _render_direction() -> str:
    return _system_text(DIRECTION_TEXT, DIRECTION)


def _render_direction_one_framing() -> str:
    """Language block, then the one-framing block (batch 1), direction only, behind its gate."""
    return _system_text(DIRECTION_TEXT, DIRECTION) + "\n\n" + RC3_ONE_FRAMING_RULES


def _render_direction_budget() -> str:
    """Language block, then the shot-budget block (batch 2), behind its gate."""
    return _system_text(DIRECTION_TEXT, DIRECTION) + "\n\n" + RC3_SHOT_BUDGET_RULES


def _render_direction_one_framing_budget() -> str:
    """Both batch blocks: one framing first, then the shot budget that bounds the split."""
    return _render_direction_one_framing() + "\n\n" + RC3_SHOT_BUDGET_RULES


def _render_direction_reading() -> str:
    """Step 4 direction reading: both batch blocks, the craft rules, then the reading block, behind
    RC3_DIRECTION_READING_ENABLED."""
    return "\n\n".join((_render_direction_one_framing_budget(), RC3_DIRECTION_CRAFT_RULES, RC3_DIRECTION_READING_RULES))


def _render_direction_editor() -> str:
    """Step 4 editor pass, behind RC3_DIRECTION_EDITOR_ENABLED: what 03 is told, the craft rules, then the edit."""
    return "\n\n".join((_render_direction_one_framing_budget(), RC3_DIRECTION_CRAFT_RULES, RC3_DIRECTION_EDITOR_RULES))


def _render_direction_editor_takes() -> str:
    """The editor pass over a direction made with the reading: the edited shots declare their takes too."""
    return _render_direction_editor() + "\n" + RC3_TAKE_RULES


def _render_storyboard() -> str:
    return _system_text(STORYBOARD_TEXT, STORYBOARD)


def _render_video_request() -> str:
    return _system_text(VIDEO_REQUEST_TEXT, VIDEO_REQUEST)


def _render_semantic_review() -> str:
    return _system_text(SEMANTIC_REVIEW_TEXT, SEMANTIC_REVIEW)


def _render_video_request_neighbours() -> str:
    """Language block, then the neighbour block (batch 2), video request only, behind its gate."""
    return _system_text(VIDEO_REQUEST_TEXT, VIDEO_REQUEST) + "\n\n" + RC3_NEIGHBOUR_RULES


def _render_storyboard_room() -> str:
    """W-1 (2026-11-19): language block, then the room block (``room_sets``), behind RC3_ROOM_RULES_ENABLED."""
    return _render_storyboard() + "\n\n" + RC3_ROOM_RULES


def _render_video_request_room() -> str:
    """W-1: language block, then the room block."""
    return _render_video_request() + "\n\n" + RC3_ROOM_RULES


def _render_video_request_neighbours_room() -> str:
    """W-1: language block, the neighbour block (batch 2), then the room block."""
    return _render_video_request_neighbours() + "\n\n" + RC3_ROOM_RULES


ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT = PromptTemplate(
    id="rc3_story_understanding",
    # v9: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v9",
    model=MODEL_NAME,
    _render=_render_story_understanding,
    _hash_extra=(
        COMMON_TEXT,
        STORY_UNDERSTANDING_TEXT,
        language_lines(STORY),
        RC3_PLACE_ID_RULES,
    ),
)
ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT = PromptTemplate(
    id="rc3_adaptation_script",
    # v10: PD 02 .txt edit 2026-12-04 (world-building paragraphs need no own scene).
    # v9: PD prompt edit 2026-12-04 (00_common + stage .txt).
    # v8: 02 .txt edited (PD prompt edit); v7 (rc4 <- sandbox merge, #1057): sandbox's 02 .txt (v6) word for word, then rc4's purpose block (rc4 v3).
    version="v10",
    model=MODEL_NAME,
    _render=_render_adaptation_script,
    _hash_extra=(COMMON_TEXT, ADAPTATION_SCRIPT_TEXT, language_lines(ADAPTATION), RC3_PURPOSE_RULES),
)
# Audit P3.2: chosen instead of the two above when RC3_SERIES_CANON_ENABLED is on and the series has
# master characters this episode uses; the payload then carries `series_canon`.
ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT = PromptTemplate(
    id="rc3_story_understanding_canon",
    # v3: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v3",  # v2 (rc4 <- sandbox merge, #1057): sandbox's 01 .txt (v8) under the canon rule
    model=MODEL_NAME,
    _render=_render_story_understanding_canon,
    _hash_extra=(COMMON_TEXT, STORY_UNDERSTANDING_TEXT, language_lines(STORY), RC3_PLACE_ID_RULES, CANON_RULE),
)
ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT = PromptTemplate(
    id="rc3_adaptation_script_canon",
    # v6: as rc3_adaptation_script v10, then the canon rule.
    # v5: PD prompt edit 2026-12-04 (00_common + stage .txt).
    # v4: as rc3_adaptation_script v8, then the canon rule. v3 (rc4 <- sandbox merge, #1057): as v7.
    version="v6",
    model=MODEL_NAME,
    _render=_render_adaptation_script_canon,
    _hash_extra=(COMMON_TEXT, ADAPTATION_SCRIPT_TEXT, language_lines(ADAPTATION), RC3_PURPOSE_RULES, CANON_RULE),
)
# #1143: the four above with the earlier-parts rule last; chosen only when the payload carries `earlier_parts`.
ACTIVE_RC3_STORY_UNDERSTANDING_EARLIER_PROMPT = PromptTemplate(
    id="rc3_story_understanding_earlier",
    version="v1",
    model=MODEL_NAME,
    _render=_render_story_understanding_earlier,
    _hash_extra=(COMMON_TEXT, STORY_UNDERSTANDING_TEXT, language_lines(STORY), RC3_PLACE_ID_RULES, EARLIER_PARTS_RULE),
)
ACTIVE_RC3_ADAPTATION_SCRIPT_EARLIER_PROMPT = PromptTemplate(
    id="rc3_adaptation_script_earlier",
    version="v1",
    model=MODEL_NAME,
    _render=_render_adaptation_script_earlier,
    _hash_extra=(COMMON_TEXT, ADAPTATION_SCRIPT_TEXT, language_lines(ADAPTATION), RC3_PURPOSE_RULES, EARLIER_PARTS_RULE),
)
ACTIVE_RC3_STORY_UNDERSTANDING_CANON_EARLIER_PROMPT = PromptTemplate(
    id="rc3_story_understanding_canon_earlier",
    version="v1",
    model=MODEL_NAME,
    _render=_render_story_understanding_canon_earlier,
    _hash_extra=(
        COMMON_TEXT, STORY_UNDERSTANDING_TEXT, language_lines(STORY), RC3_PLACE_ID_RULES, CANON_RULE, EARLIER_PARTS_RULE,
    ),
)
ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_EARLIER_PROMPT = PromptTemplate(
    id="rc3_adaptation_script_canon_earlier",
    version="v1",
    model=MODEL_NAME,
    _render=_render_adaptation_script_canon_earlier,
    _hash_extra=(
        COMMON_TEXT, ADAPTATION_SCRIPT_TEXT, language_lines(ADAPTATION), RC3_PURPOSE_RULES, CANON_RULE, EARLIER_PARTS_RULE,
    ),
)


def script_step_templates(canon: bool, earlier_parts: bool) -> tuple[PromptTemplate, PromptTemplate]:
    """The 01 and 02 templates for what the payload carries."""
    return {
        (False, False): (ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT),
        (True, False): (ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT, ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT),
        (False, True): (ACTIVE_RC3_STORY_UNDERSTANDING_EARLIER_PROMPT, ACTIVE_RC3_ADAPTATION_SCRIPT_EARLIER_PROMPT),
        (True, True): (
            ACTIVE_RC3_STORY_UNDERSTANDING_CANON_EARLIER_PROMPT,
            ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_EARLIER_PROMPT,
        ),
    }[(canon, earlier_parts)]


ACTIVE_RC3_DIRECTION_PROMPT = PromptTemplate(
    id="rc3_direction",
    # v3: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v3",
    model=MODEL_NAME,
    _render=_render_direction,
    _hash_extra=(COMMON_TEXT, DIRECTION_TEXT, language_lines(DIRECTION)),
)
# Batch 1's one-framing block. Since intent/1080-rc3-switches-are-too-many-to-set an unmarked direction gets the template with
# both batch blocks; this one and the budget-only one are kept so earlier records still name a registered template.
ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT = PromptTemplate(
    id="rc3_direction_one_framing",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_direction_one_framing,
    _hash_extra=(COMMON_TEXT, DIRECTION_TEXT, language_lines(DIRECTION), RC3_ONE_FRAMING_RULES),
)
# Batch 2's shot-budget block, alone or with the one-framing block.
ACTIVE_RC3_DIRECTION_BUDGET_PROMPT = PromptTemplate(
    id="rc3_direction_budget",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_direction_budget,
    _hash_extra=(COMMON_TEXT, DIRECTION_TEXT, language_lines(DIRECTION), RC3_SHOT_BUDGET_RULES),
)
ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT = PromptTemplate(
    id="rc3_direction_one_framing_budget",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_direction_one_framing_budget,
    _hash_extra=(
        COMMON_TEXT,
        DIRECTION_TEXT,
        language_lines(DIRECTION),
        RC3_ONE_FRAMING_RULES,
        RC3_SHOT_BUDGET_RULES,
    ),
)


# Step 4 direction reading (STEP4_DIRECTION_TARGET_ARCHITECTURE.md): chosen for a direction marked ``directionReading``
# (every direction created since intent/1080-rc3-switches-are-too-many-to-set); it carries both batch blocks.
ACTIVE_RC3_DIRECTION_READING_PROMPT = PromptTemplate(
    id="rc3_direction_reading",
    # v4: PD prompt edit 2026-12-04 (00_common + 03 / 07 .txt). v5: CD-104, the watcher of a dream, memory or vision
    # (craft rules and take rule).
    version="v5",  # v3: a short reading (what must land) and a take per shot (STEP4_FINAL_QUALITY_REPORT.md)
    model=MODEL_NAME,
    _render=_render_direction_reading,
    _hash_extra=(
        COMMON_TEXT,
        DIRECTION_TEXT,
        language_lines(DIRECTION),
        RC3_ONE_FRAMING_RULES,
        RC3_SHOT_BUDGET_RULES,
        RC3_DIRECTION_CRAFT_RULES,
        RC3_DIRECTION_READING_RULES,
    ),
)

# Step 4 editor pass (STEP4_FINAL_QUALITY_REPORT.md): the second call over a 03 draft, for a direction marked
# ``directionEditor``. Never the first call.
ACTIVE_RC3_DIRECTION_EDITOR_PROMPT = PromptTemplate(
    id="rc3_direction_editor",
    # v2: PD prompt edit 2026-12-04 (00_common + 03 / 07 .txt). v3: CD-104, the watcher rule in the craft rules.
    version="v3",
    model=MODEL_NAME,
    _render=_render_direction_editor,
    _hash_extra=(
        COMMON_TEXT,
        DIRECTION_TEXT,
        language_lines(DIRECTION),
        RC3_ONE_FRAMING_RULES,
        RC3_SHOT_BUDGET_RULES,
        RC3_DIRECTION_CRAFT_RULES,
        RC3_DIRECTION_EDITOR_RULES,
    ),
)
ACTIVE_RC3_DIRECTION_EDITOR_TAKES_PROMPT = PromptTemplate(
    id="rc3_direction_editor_takes",
    # v2: PD prompt edit 2026-12-04 (00_common + 03 / 07 .txt). v3: CD-104, the watcher rule in the craft and take rules.
    version="v3",
    model=MODEL_NAME,
    _render=_render_direction_editor_takes,
    _hash_extra=(
        COMMON_TEXT,
        DIRECTION_TEXT,
        language_lines(DIRECTION),
        RC3_ONE_FRAMING_RULES,
        RC3_SHOT_BUDGET_RULES,
        RC3_DIRECTION_CRAFT_RULES,
        RC3_DIRECTION_EDITOR_RULES,
        RC3_TAKE_RULES,
    ),
)


def direction_editor_template(reading: bool) -> PromptTemplate:
    """The editor pass's template: with takes for a direction made with the reading."""
    return ACTIVE_RC3_DIRECTION_EDITOR_TAKES_PROMPT if reading else ACTIVE_RC3_DIRECTION_EDITOR_PROMPT


def _direction_base_template(one_framing: bool, shot_budget: bool, reading: bool) -> PromptTemplate:
    if reading:
        return ACTIVE_RC3_DIRECTION_READING_PROMPT
    if one_framing and shot_budget:
        return ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT
    if shot_budget:
        return ACTIVE_RC3_DIRECTION_BUDGET_PROMPT
    if one_framing:
        return ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT
    return ACTIVE_RC3_DIRECTION_PROMPT


def direction_template(
    one_framing: bool, shot_budget: bool, reading: bool = False, source: bool = False
) -> PromptTemplate:
    """The 03 template for the batch gates that are on. ``reading`` (a marked direction) wins over both gates: its
    template already carries both blocks. ``source`` (E-02: the request carries ``source_paragraphs``) appends the
    source block last to whichever template that is; without it the template is exactly the one chosen before E-02."""
    base = _direction_base_template(one_framing, shot_budget, reading)
    return DIRECTION_SOURCE_TEMPLATES[base.id] if source else base


# E-02 (D9, the 03 part): each 03 template with the cited-source block appended last, chosen only when the request
# carries ``source_paragraphs`` (RC4_DIRECTION_SOURCE_PARAGRAPHS_ENABLED on and a scene cites a known paragraph).
DIRECTION_SOURCE_TEMPLATES: dict[str, PromptTemplate] = {
    template.id: with_source(template)
    for template in (
        ACTIVE_RC3_DIRECTION_PROMPT,
        ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT,
        ACTIVE_RC3_DIRECTION_BUDGET_PROMPT,
        ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT,
        ACTIVE_RC3_DIRECTION_READING_PROMPT,
    )
}


ACTIVE_RC3_STORYBOARD_PROMPT = PromptTemplate(
    id="rc3_storyboard",
    # v3: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v3",
    model=MODEL_NAME,
    _render=_render_storyboard,
    _hash_extra=(COMMON_TEXT, STORYBOARD_TEXT, language_lines(STORYBOARD)),
)
ACTIVE_RC3_VIDEO_REQUEST_PROMPT = PromptTemplate(
    id="rc3_video_request",
    # v3: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v3",
    model=MODEL_NAME,
    _render=_render_video_request,
    _hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT, language_lines(VIDEO_REQUEST)),
)
# #1059: the meaning review of a script before the PD approves it.
ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT = PromptTemplate(
    id="rc3_semantic_review",
    # v2: PD prompt edit 2026-12-04 (00_common + 03 / 07 .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_semantic_review,
    _hash_extra=(COMMON_TEXT, SEMANTIC_REVIEW_TEXT, language_lines(SEMANTIC_REVIEW))
    + ((render_review_items(REVIEW_ITEMS),) if REVIEW_ITEMS else ()),
)
# Chosen instead of ACTIVE_RC3_VIDEO_REQUEST_PROMPT when RC3_NEIGHBOUR_CONTEXT_ENABLED is on
# (batch 2); the payload then carries `neighbour_states`.
ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT = PromptTemplate(
    id="rc3_video_request_neighbours",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_video_request_neighbours,
    _hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT, language_lines(VIDEO_REQUEST), RC3_NEIGHBOUR_RULES),
)
# W-1 (2026-11-19; ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION): chosen when RC3_ROOM_RULES_ENABLED is on and the direction's
# backgrounds have a place record; the payload then carries `room_sets`, and 05 / 06 name only those fixed elements
# and never place them.
ACTIVE_RC3_STORYBOARD_ROOM_PROMPT = PromptTemplate(
    id="rc3_storyboard_room",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_storyboard_room,
    _hash_extra=(COMMON_TEXT, STORYBOARD_TEXT, language_lines(STORYBOARD), RC3_ROOM_RULES),
)
ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT = PromptTemplate(
    id="rc3_video_request_room",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_video_request_room,
    _hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT, language_lines(VIDEO_REQUEST), RC3_ROOM_RULES),
)
ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT = PromptTemplate(
    id="rc3_video_request_neighbours_room",
    # v2: PD prompt edit 2026-12-04 (00_common + stage .txt).
    version="v2",
    model=MODEL_NAME,
    _render=_render_video_request_neighbours_room,
    _hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT, language_lines(VIDEO_REQUEST), RC3_NEIGHBOUR_RULES, RC3_ROOM_RULES),
)


def storyboard_template(room: bool) -> PromptTemplate:
    """The 05 template: with the room block when the payload carries ``room_sets`` (W-1)."""
    return ACTIVE_RC3_STORYBOARD_ROOM_PROMPT if room else ACTIVE_RC3_STORYBOARD_PROMPT


def video_request_template(neighbours: bool, room: bool) -> PromptTemplate:
    """The 06 template for the blocks that are on: neighbours (batch 2), room (W-1)."""
    if neighbours and room:
        return ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_ROOM_PROMPT
    if room:
        return ACTIVE_RC3_VIDEO_REQUEST_ROOM_PROMPT
    if neighbours:
        return ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT
    return ACTIVE_RC3_VIDEO_REQUEST_PROMPT
