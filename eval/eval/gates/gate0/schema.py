"""Adaptation-label Pydantic schema for the Mithril evaluation harness."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class MediaType(str, Enum):
    webnovel = "webnovel"
    webtoon = "webtoon"
    manga = "manga"


class Genre(str, Enum):
    fantasy = "fantasy"
    romance = "romance"
    action = "action"
    thriller = "thriller"
    slice_of_life = "slice_of_life"
    mystery = "mystery"
    horror = "horror"
    sci_fi = "sci_fi"
    historical = "historical"
    other = "other"


class ScenePurpose(str, Enum):
    intro = "intro"
    danger = "danger"
    betrayal = "betrayal"
    reveal = "reveal"
    regression = "regression"
    confession = "confession"
    awakening = "awakening"
    battle = "battle"
    romance_tension = "romance_tension"
    grief = "grief"
    revenge = "revenge"
    cliffhanger = "cliffhanger"
    other = "other"


class Emotion(str, Enum):
    desire = "desire"
    suspense = "suspense"
    fear = "fear"
    shock = "shock"
    anger = "anger"
    grief = "grief"
    curiosity = "curiosity"
    regret = "regret"
    tenderness = "tenderness"
    triumph = "triumph"
    relief = "relief"
    tension = "tension"
    other = "other"


class HookType(str, Enum):
    H01 = "H01"
    H02 = "H02"
    H03 = "H03"
    H04 = "H04"
    H05 = "H05"
    H06 = "H06"
    H07 = "H07"
    H08 = "H08"
    none = "none"


class CliffhangerType(str, Enum):
    CF01 = "CF01"
    CF02 = "CF02"
    CF03 = "CF03"
    CF04 = "CF04"
    CF05 = "CF05"
    CF06 = "CF06"
    CF07 = "CF07"
    CF08 = "CF08"
    none = "none"


class MediaGrammar(str, Enum):
    MG_N01 = "MG_N01"
    MG_N02 = "MG_N02"
    MG_N03 = "MG_N03"
    MG_N04 = "MG_N04"
    MG_N05 = "MG_N05"
    MG_N06 = "MG_N06"
    MG_N07 = "MG_N07"
    MG_N08 = "MG_N08"
    MG_I01 = "MG_I01"
    MG_I02 = "MG_I02"
    MG_I03 = "MG_I03"
    MG_I04 = "MG_I04"
    MG_I05 = "MG_I05"
    MG_I06 = "MG_I06"
    MG_I07 = "MG_I07"
    MG_I08 = "MG_I08"


class TargetFormat(str, Enum):
    s15 = "15s"
    s30 = "30s"
    s90 = "90s"
    s180 = "180s"


class FormatRole(str, Enum):
    hook = "hook"
    setup = "setup"
    escalation = "escalation"
    conflict = "conflict"
    climax = "climax"
    payoff = "payoff"
    cliffhanger = "cliffhanger"
    ending_hook = "ending_hook"


class AdaptationAction(str, Enum):
    keep = "keep"
    visualize = "visualize"
    compress = "compress"
    cut = "cut"


class AdaptationPriority(str, Enum):
    high = "high"
    medium = "medium"
    low = "low"


class SpoilerLevel(str, Enum):
    none = "none"
    minor = "minor"
    medium = "medium"
    major = "major"


class LabelerStatus(str, Enum):
    ai_draft = "ai_draft"
    in_review = "in_review"
    approved = "approved"
    rejected = "rejected"


class PDDecision(str, Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    revision = "revision"


class TranslationMeta(BaseModel):
    """Records the translation path used for source-text reference chunks."""

    model_config = ConfigDict(extra="forbid")

    translator_model: str = Field(
        description="Model used for KO→EN translation, e.g. 'gemini-2.0-flash-001'"
    )
    translated_at: datetime = Field(
        description="ISO-8601 timestamp of when translation was run"
    )
    spot_check_status: str = Field(
        default="pending",
        description="One of: pending | passed | issues_filed",
    )
    spot_check_note: Optional[str] = None


class SceneLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_id: str
    source_range: str
    source_text_ko: Optional[str] = Field(
        default=None,
        description="Korean source text for this scene chunk (ground truth for faithfulness metrics)",
    )
    source_text_en: Optional[str] = Field(
        default=None,
        description="Machine-translated English of source_text_ko (metrics input)",
    )
    scene_order: int
    scene_summary: str
    scene_purpose: ScenePurpose
    main_emotion: Emotion
    sub_emotion: Optional[Emotion] = None
    hook_strength_score: int = Field(ge=1, le=5)
    visual_potential_score: int = Field(ge=1, le=5)
    hook_type: HookType
    cliffhanger_type: CliffhangerType
    media_grammar: MediaGrammar
    shortform_bracket: str
    viewer_question: str
    must_keep_element: str
    evidence: str
    adapted_text: Optional[str] = None
    adaptation_action: AdaptationAction
    target_format: TargetFormat
    format_role: FormatRole
    adaptation_priority: AdaptationPriority
    spoiler_level: SpoilerLevel
    ai_confidence: int = Field(ge=1, le=5)
    labeler_status: LabelerStatus
    pd_decision: PDDecision
    review_note: Optional[str] = None


class SceneBatch(BaseModel):
    """A labeled set of scenes from one title/work, used as the atomic dataset unit."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    title: str
    media_type: MediaType
    genre: Genre
    translation_meta: Optional[TranslationMeta] = Field(
        default=None,
        description="Translation metadata; set after running the translate command",
    )
    scenes: list[SceneLabel] = Field(min_length=1)


# Backwards-compat alias — remove once all callers are updated.
EpisodeLabel = SceneBatch
