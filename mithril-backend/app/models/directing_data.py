"""Directing-data collections (#779, epic #778).

Ground-truth data for "which directing technique belongs to which scene", plus the
adaptation record that makes an accuracy baseline measurable. The work order calls
these *tables*; this backend has no SQL database, so they are top-level Firestore
collections written through `app.services.directing_data.DirectingDataService`.

Five collections:

- `reference_log`     — one annotated reference cut. **Never** the source video/frames.
- `directing_pattern` — the pattern vocabulary, including the fixed `NO_PATTERN` row.
- `adaptation_log`    — one director revision of one axis scene, with a reason code.
- `ai_drafts`         — the pre-revision AI draft. Write-once, never overwritten.
- `directing_log`     — the labeled ground truth AI inference is scored against.

Deliberately unrelated to `DIRECTION_PATTERNS` in `app.core.direction_grammar`
(30 hardcoded camera/motion patterns): no merge, no shared ids, no shared vocabulary.
That dict is prompt-time grammar; this is human-labeled measurement data.
"""

from datetime import datetime, timezone
from enum import Enum

from pydantic import Field, field_validator

from app.models.job import CamelCompatModel

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ReasonCode(str, Enum):
    """Why the director overrode the AI draft (work order, 8 fixed values).

    The frontend's adaptation-pair capture (#736) records the same taxonomy under
    short codes (`CUT-01`, `HOOK-01`, ...) in `src/components/Mithril/services/
    firestore/types.ts`. Same eight buckets, different spelling — see
    `REASON_CODE_PAIR_CODES` below for the mapping. They are kept separate rather
    than unified because the pair capture is live data the directors are already
    filling in, and renaming its values would orphan existing documents.
    """

    SCENE_DELETION = "scene_deletion"
    STRONGER_OPENING = "stronger_opening"
    ORDER_CHANGE = "order_change"
    EMOTION_EMPHASIS = "emotion_emphasis"
    CHARACTER_CORRECTION = "character_correction"
    CONTENT_NOT_IN_ORIGINAL = "content_not_in_original"
    ENDING_TREATMENT = "ending_treatment"
    LENGTH_ADJUSTMENT = "length_adjustment"


REASON_CODE_PAIR_CODES: dict[ReasonCode, str] = {
    ReasonCode.SCENE_DELETION: "CUT-01",
    ReasonCode.STRONGER_OPENING: "HOOK-01",
    ReasonCode.ORDER_CHANGE: "ORDER-01",
    ReasonCode.EMOTION_EMPHASIS: "EMO-01",
    ReasonCode.CHARACTER_CORRECTION: "CHAR-01",
    ReasonCode.CONTENT_NOT_IN_ORIGINAL: "SRC-01",
    ReasonCode.ENDING_TREATMENT: "END-01",
    ReasonCode.LENGTH_ADJUSTMENT: "LEN-01",
}


class Emotion(str, Enum):
    """Scene emotion vocabulary shared by `reference_log`, `directing_pattern`
    and `directing_log`.

    A closed vocabulary is the point: agreement rate between AI inference and the
    directing log is only computable if both sides draw from the same set. `OTHER`
    is the escape hatch for a cut the annotator cannot place — it is a real value,
    not a null, so "unclassifiable" stays countable during Stage 1-2 annotation
    instead of silently becoming a missing row.
    """

    SHOCK = "shock"
    TENSION = "tension"
    FEAR = "fear"
    SADNESS = "sadness"
    ANGER = "anger"
    JOY = "joy"
    LONGING = "longing"
    RESOLVE = "resolve"
    CALM = "calm"
    OTHER = "other"

    @classmethod
    def parse(cls, value: str | None) -> "Emotion":
        """Map free-text annotation (spreadsheet import) onto the vocabulary.

        Unknown text becomes `OTHER` rather than raising: the spreadsheet is filled
        by hand and a single typo must not drop a whole reference cut on import.
        """
        if not value:
            return cls.OTHER
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            return cls.OTHER


class PatternStatus(str, Enum):
    """Lifecycle of a `directing_pattern` row.

    `CANDIDATE` is everything proposed before the Day-4 confirmation meeting;
    `CONFIRMED` is the 16-row set Step 5 registers and the suggestion logic is
    allowed to reference. `RETIRED` keeps a pattern's id resolvable for old
    `directing_log` rows after it stops being suggested — rows are never deleted,
    because a deleted id would turn labeled ground truth into a dangling FK.
    """

    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    RETIRED = "retired"


# ---------------------------------------------------------------------------
# NO_PATTERN sentinel
# ---------------------------------------------------------------------------

NO_PATTERN_ID = "NO_PATTERN"
"""Real `directing_pattern` document id meaning "no directing pattern applies here".

`pattern_id = None` means something different and must never be used for this:
it means the cut has **not been labeled yet**. Collapsing the two would make an
unlabeled backlog indistinguishable from a deliberate no-pattern judgment, and the
agreement rate would score the annotator's queue instead of the model.
"""


def make_no_pattern_record() -> "DirectingPattern":
    """The fixed `NO_PATTERN` row, seeded by `DirectingDataService.ensure_no_pattern`."""
    return DirectingPattern(
        id=NO_PATTERN_ID,
        pattern_name=NO_PATTERN_ID,
        emotion=Emotion.OTHER,
        description=(
            "Sentinel: the cut was reviewed and no directing pattern applies. "
            "Distinct from an unlabeled cut, which carries pattern_id = null."
        ),
        ref_count=0,
        status=PatternStatus.CONFIRMED,
    )


# ---------------------------------------------------------------------------
# Collection models
# ---------------------------------------------------------------------------

_MEDIA_REF_PREFIXES = ("http://", "https://", "s3://", "gs://", "data:", "file://")


class ReferenceLog(CamelCompatModel):
    """One annotated cut from a reference work (`reference_log`).

    Text annotation only. The source video, extracted frames, thumbnails and any
    URL pointing at them are out of scope by rule — `title` + `timecode` is the
    whole provenance record, and it is enough to find the cut again in the
    original work without this system ever holding a copy of it.
    """

    id: str
    title: str
    timecode: str
    scene_desc: str
    emotion: Emotion
    cut_length: float = Field(ge=0, description="Cut length in seconds.")
    technique_note: str = ""
    pattern_name: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("title", "timecode", "scene_desc", "technique_note", "pattern_name")
    @classmethod
    def _no_media_references(cls, value: str) -> str:
        """Reject media references outright.

        A guard rather than a docstring because the annotation flow is a
        spreadsheet import: pasting a video URL into a note is the natural way this
        rule gets broken, and it would otherwise be discovered only at review time.
        """
        lowered = (value or "").strip().lower()
        if lowered.startswith(_MEDIA_REF_PREFIXES):
            raise ValueError(
                "reference_log stores text annotation only — never source video, "
                "frames, or links to them"
            )
        return value


class DirectingPattern(CamelCompatModel):
    """One directing pattern in the vocabulary (`directing_pattern`).

    `ref_count` is how many `reference_log` cuts support the pattern — the
    evidence count the Day-4 confirmation is decided on, not a live join.
    """

    id: str
    pattern_name: str
    emotion: Emotion
    description: str = ""
    ref_count: int = Field(default=0, ge=0)
    status: PatternStatus = PatternStatus.CANDIDATE
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime | None = None


class AiDraft(CamelCompatModel):
    """The AI adaptation draft as generated, before any director edit (`ai_drafts`).

    Write-once. The service refuses to overwrite an existing id; without that the
    revision half of every adaptation pair loses its baseline and the 15-20
    Stage-3 adaptations would have to be redone.
    """

    id: str
    adaptation_id: str
    draft_content: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AdaptationLog(CamelCompatModel):
    """One director revision of one axis scene (`adaptation_log`).

    `ai_draft_id` points at the frozen `ai_drafts` row; `director_revision` is the
    revised text. Both sides are kept because the reason code is only interpretable
    against the specific pair it describes.
    """

    id: str
    episode_cluster: str
    axis_scene: str
    ai_draft_id: str
    director_revision: str
    reason_code: ReasonCode
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DirectingLog(CamelCompatModel):
    """One labeled cut of ground truth (`directing_log`).

    Pattern references are carried twice on purpose (work order constraint 4):
    before the Day-4 confirmation the annotators only have pattern *names*, so
    `pattern_name` / `pattern_2nd` are the live fields; after confirmation those
    names are migrated onto `pattern_id` / `pattern_2nd_id` FKs. A row is fully
    migrated when `pattern_id` is set.

    `pattern_id = None` means unlabeled. "Reviewed, nothing applies" is
    `pattern_id = NO_PATTERN_ID`.

    `is_holdout=True` marks a measurement-only row: never read by rule tuning or
    prompt iteration, only by the Step 9 scoring pass. The service enforces this by
    excluding holdout rows from listing unless they are asked for explicitly.
    """

    id: str
    episode: str
    cut_no: int = Field(ge=0)
    scene_desc: str
    emotion: Emotion
    pattern_id: str | None = None
    pattern_2nd_id: str | None = None
    pattern_name: str | None = Field(
        default=None, description="Pre-confirmation text reference to the primary pattern."
    )
    pattern_2nd: str | None = Field(
        default=None, description="Pre-confirmation text reference to the secondary pattern."
    )
    is_holdout: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime | None = Field(
        default=None, description="Set when name references are migrated to pattern_id FKs."
    )

    @field_validator("pattern_id", "pattern_2nd_id")
    @classmethod
    def _no_empty_fk(cls, value: str | None) -> str | None:
        """An empty string is not a null FK — reject it rather than let `""` become
        a third state alongside `None` and a real pattern id."""
        if value is None:
            return None
        if not value.strip():
            raise ValueError(
                "pattern_id must be a real pattern id, NO_PATTERN, or null (unlabeled)"
            )
        return value

    @property
    def is_labeled(self) -> bool:
        """True once a human has judged this cut, including a `NO_PATTERN` judgment."""
        return self.pattern_id is not None or bool(self.pattern_name)
