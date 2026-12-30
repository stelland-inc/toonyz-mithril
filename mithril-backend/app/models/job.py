"""Job models for the video and image generation queue."""

import re
from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.reference_roles import validate_reference_roles
from app.runtime import errors as runtime_errors

# Step 3 M1 H-1: the shape of ``JobDocument.rc3_original``, checked the same way by the Script submit (before it copies a
# conversion's record onto a run) and by U3 (before it binds). The patterns are U1's (``rc3_step3_text_context.DIGEST``
# and ``_CHAPTER_ID``); a test keeps them equal. At most RC3_ORIGINAL_MAX_CHAPTERS entries keeps a copied record far
# below Firestore's 1 MiB document limit.
_RC3_DIGEST = re.compile(r"[0-9a-f]{64}")
_RC3_CHAPTER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
RC3_ORIGINAL_MAX_CHAPTERS = 2000


def _rc3_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(_RC3_DIGEST.fullmatch(value))


def rc3_original_problem(original: Any) -> str | None:
    """Why ``original`` is not a well-formed ``rc3_original`` (what the conversion worker records); None when it is.

    Exactly ``{"kind": "file", "digest"}`` or ``{"kind": "chapters", "chapters": [{"id", "digest"}, ...]}``: digests are
    64 lowercase hex characters, chapter IDs are distinct and of U1's form, and there is at least one chapter and at most
    ``RC3_ORIGINAL_MAX_CHAPTERS``. Anything else (another key, another type, bytes, a Firestore value) is a problem, so a
    record that could not be stored or serialised is never copied or used."""
    if not isinstance(original, dict):
        return "no original"
    if original.get("kind") == "file":
        return None if set(original) == {"kind", "digest"} and _rc3_digest(original["digest"]) else "a malformed original"
    if original.get("kind") == "chapters":
        chapters = original.get("chapters")
        whole = (set(original) == {"kind", "chapters"} and isinstance(chapters, list)
                 and 0 < len(chapters) <= RC3_ORIGINAL_MAX_CHAPTERS and all(
                     isinstance(c, dict) and set(c) == {"id", "digest"} and isinstance(c["id"], str)
                     and bool(_RC3_CHAPTER_ID.fullmatch(c["id"])) and _rc3_digest(c["digest"]) for c in chapters))
        if not whole or len({c["id"] for c in chapters}) != len(chapters):
            return "a malformed original"
        return None
    return "an original of no known kind"


def _to_camel(value: str) -> str:
    """Convert snake_case field names to camelCase aliases."""
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


class CamelCompatModel(BaseModel):
    """Base model that accepts both snake_case and camelCase payloads."""

    model_config = ConfigDict(
        populate_by_name=True,
        alias_generator=_to_camel,
    )


class JobType(str, Enum):
    """Job type enumeration."""

    VIDEO = "video"
    IMAGE = "image"
    BACKGROUND = "background"
    PROP_DESIGN_SHEET = "prop_design_sheet"
    PANEL = "panel"
    ID_CONVERTER_GLOSSARY = "id_converter_glossary"
    ID_CONVERTER_BATCH = "id_converter_batch"
    STORY_SPLITTER = "story_splitter"
    CHARACTER_LABELING = "character_labeling"
    PANEL_SPLITTER = "panel_splitter"
    STORYBOARD = "storyboard"
    I2V_STORYBOARD = "i2v_storyboard"
    STORYBOARD_EDITOR = "storyboard_editor"
    PANEL_COLORIZER = "panel_colorizer"
    WEBTOON_PANEL = "webtoon_panel"
    WEBTOON_BUBBLE_DETECT = "webtoon_bubble_detect"
    STYLE_CONVERTER = "style_converter"
    KREA_STYLE_CONVERTER = "krea_style_converter"
    MODELSLAB_STYLE_CONVERTER = "modelslab_style_converter"
    VIDEO_INPAINT = "video_inpaint"
    STORY_ADAPTATION = "story_adaptation"
    RC3_SCRIPT = "rc3_script"
    RC3_DIRECTION = "rc3_direction"
    RC3_STORYBOARD = "rc3_storyboard"
    RC3_FRAME = "rc3_frame"
    RC3_VIDEO_REQUEST = "rc3_video_request"
    RC3_CLIP = "rc3_clip"
    RC3_CUT = "rc3_cut"
    RC3_MUSIC = "rc3_music"
    RC3_FINISHED_VIDEO = "rc3_finished_video"  # #1186: cut times of an uploaded finished video
    RC3_SEMANTIC_REVIEW = "rc3_semantic_review"
    DIRECTION_ANALYSIS = "direction_analysis"
    VIDEO_SPLITTER = "video_splitter"
    VIDEO_RESTYLE = "video_restyle"
    VIDEO_ASSEMBLE = "video_assemble"
    AUDIO_EXPORT = "audio_export"
    AUDIO_EMBED = "audio_embed"
    GPU_EVAL = "gpu_eval"


class JobStatus(str, Enum):
    """Job status enumeration."""

    PENDING = "pending"
    SUBMITTED = "submitted"  # Video: submitted to provider
    POLLING = "polling"  # Video: polling provider for completion
    PREPARING = "preparing"  # Image: fetching reference images from S3
    GENERATING = "generating"  # Image: calling AI provider
    UPLOADING = "uploading"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ErrorCode(str, Enum):
    """Error code enumeration."""

    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    INVALID_REQUEST = "invalid_request"
    PROVIDER_ERROR = "provider_error"
    TIMEOUT = "timeout"
    INTERNAL_ERROR = "internal_error"
    CANCELLED = "cancelled"
    # RC4 SA-P4 P4-C-2: a stamped scene state that cannot be read (no v2 reader, an unwalked scene, a
    # tampered stamp). The value is the runtime's one definition (app/runtime/errors.py), never retyped.
    STATE_UNAVAILABLE = runtime_errors.STATE_UNAVAILABLE
    # Phase 0 P0C-SW-2 (review P0CSW2-R-M1): every code the app stores on a job is a member, so the status routes and
    # the project job list, which build ``JobError(code=job.error_code)``, read it back instead of answering 500.
    # The job's project names a series its user may not use (``rc3_job_access.SERIES_REFUSED_CODE``).
    SERIES_FORBIDDEN = "series_forbidden"
    # A direction job abandoned by the Step 3 gate (``rc3_direction_jobs._abandon``; P0CSW2-R-I2).
    STEP3_GATE = "step3_gate"
    # The reaper's final failure of a job whose worker died (``firestore`` reaper path).
    LOST_WORKER = "lost_worker"
    # RC3 script and semantic review, and story adaptation: the story's glossary or source text could not be read.
    GLOSSARY_UNAVAILABLE = "glossary_unavailable"
    SOURCE_TEXT_UNAVAILABLE = "source_text_unavailable"
    # RC3 semantic review: the review could not be queued.
    QUEUE_FAILED = "queue_failed"
    # RC3 script, #1077 (Sandbox only, behind rc3_candidates_enabled): the project's candidate could not be read, or it
    # names no registered candidate. Added at the 2026-12-05 sandbox sync so P0C-SW-2's rule (every stored code is a
    # member) holds for sandbox's new codes.
    CANDIDATE_UNAVAILABLE = "candidate_unavailable"
    UNKNOWN_CANDIDATE = "unknown_candidate"
    # The worker-side codes of ``app.core.errors.ErrorCode`` that handlers store as ``error.code.value``.
    NOT_FOUND = "not_found"
    STYLE_DRIFT = "style_drift"
    VALIDATION_ERROR = "validation_error"
    CONTENT_POLICY = "content_policy"
    # S-1 (CD-88): a saved result whose job or record write failed after every try (``app/workers/completion_guard``);
    # the first is stored as ``error_code`` on a failed job, the second as ``post_completion_error_code`` on a completed one.
    OUTPUT_SAVED_JOB_WRITE_FAILED = "output_saved_job_write_failed"
    OUTPUT_SAVED_RECORD_WRITE_FAILED = "output_saved_record_write_failed"


class CharacterRefFormat(str, Enum):
    """How prompts refer to characters (#978). The absence of a value is the default format."""

    ID_ONLY = "id_only"
    ID_APPEARANCE = "id_appearance"


class PromptSource(BaseModel):
    """Where a video job's prompt text came from (#987). Client-written provenance for tracing:
    the worker never reads it, and it never gates or prices a job."""

    kind: Literal[
        "direction_analysis", "manual", "csv", "override_unknown", "provider_field", "storyboard_fallback"
    ]
    format: Literal["beat", "legacy", "multi_shot"] | None = None  # kind == direction_analysis
    da_prompt_version: str | None = None  # directionAnalysis.videoPromptVersion; None on docs from before #987
    da_job_id: str | None = None  # directionAnalysis.jobId
    translated_from_ko: bool = False  # manual edit committed in Korean (#803)
    visual_style_id: str | None = None  # selectedVisualStyleId, when set
    project_style: bool = False  # the project style line was added instead
    movement_style_id: str | None = None  # selectedStyleId, when it added movement tokens


class JobError(BaseModel):
    """Error information for failed jobs."""

    code: ErrorCode
    message: str
    retryable: bool = False
    retry_after: int | None = None  # Seconds to wait before retry


class JobSubmitRequest(BaseModel):
    """Request model for submitting a video generation job."""

    project_id: str
    scene_index: int
    clip_index: int
    provider_id: Literal["sora", "veo3", "grok_i2v", "grok_imagine_i2v", "wan_i2v", "wan22_i2v", "seedance"]
    prompt: str
    image_url: str | None = None
    image_end_url: str | None = None  # Optional end frame
    # Extra reference images (character sheets, uploads). Only providers that accept several
    # references (Seedance) use them; the rest keep using image_url alone.
    reference_image_urls: list[str] = Field(default_factory=list, max_length=9)
    # Glossary ID per reference image (`C_X` for a character sheet, None for uploads),
    # same length and order as reference_image_urls, or empty (#963).
    reference_ids: list[str | None] = Field(default_factory=list, max_length=9)
    # The format the clip's Direction Analysis was made with (#978), sent by the browser. Only
    # `id_only` changes the video prompt; an unknown value is Default, never a rejected submit.
    character_ref_format: CharacterRefFormat | None = None
    prompt_source: PromptSource | None = None  # Where `prompt` came from (#987); tracing only
    duration: int = Field(ge=4, le=240)
    aspect_ratio: Literal["16:9", "9:16"]
    api_key: str | None = None  # Custom API key (optional)
    correlation_id: str | None = None  # End-to-end correlation ID for tracing
    is_trailer_mode: bool = False  # True when submitted from the WebnovelTrailer stage (#676 Gate 10 scoping)

    # Render provenance: which storyboard clip this video was generated FROM.
    #
    # `scene_index`/`clip_index` above are the video job's own addressing scheme,
    # not storyboard coordinates — the WebnovelTrailer stage submits (0, rowIndex),
    # which is a position in that stage's frame list. So a completed render cannot
    # be traced back to the ClipDocument whose intent produced it, and an audit of
    # the existing corpus found zero clips carrying both a rendered video and its
    # `directionAnalysis`. That join is what every output-vs-intent evaluator needs
    # (ShotSpec, #867), so it is stamped here at submit time.
    #
    # All optional: callers that cannot resolve a storyboard origin (CSV-imported
    # frames, the I2V paths) simply omit them, and the fields stay None rather than
    # asserting a coordinate that was never true.
    origin_part_index: int | None = None
    origin_scene_index: int | None = None
    origin_clip_index: int | None = None
    origin_variant: Literal["a", "b", "c", "d"] | None = None
    # Preferred over the positional triple once present on stored clips (#806/#807).
    # Currently null across historical data; stamped when the caller has it.
    origin_clip_uid: str | None = None
    origin_scene_uid: str | None = None
    # Hash of the direction-analysis text the PD saw when the hard-scene badge was shown (#971).
    # `prompt` carries a style suffix and PD edits, so hashing it matched the DA text for 1 clip
    # in 28 in the probe; the caller stamps the hash it looked the assessment up by.
    hard_scene_text_hash: str | None = None

    # Seedance re-voicing (#799). The caller sends the same (dialogue, voiceId,
    # hash) triple it would send to the audio-embed job; the worker only acts on
    # it when dialogue_lipsync_enabled is on and the provider is Seedance. The
    # hash is what lets us reuse the #800 prewarmed TTS instead of paying twice.
    revoice_dialogue: str | None = None
    revoice_voice_id: str | None = None
    revoice_dialogue_hash: str | None = None
    # PD override for the eleven_v3 delivery tag, e.g. "angry" (#1009). Empty/None falls back
    # to the emotion parsed from the dialogue. Hashed into the v3 cache key.
    revoice_delivery: str | None = None
    # Ask the provider for its own sound (#1165). Default off: every existing caller stays silent.
    generate_audio: bool = False

    @field_validator("character_ref_format", mode="before")
    @classmethod
    def _unknown_format_is_default(cls, value: object) -> object:
        try:
            return CharacterRefFormat(value) if value is not None else None
        except ValueError:
            return None

    @model_validator(mode="after")
    def _reference_ids_match_urls(self) -> "JobSubmitRequest":
        if self.reference_ids and len(self.reference_ids) != len(self.reference_image_urls):
            raise ValueError("reference_ids must be empty or the same length as reference_image_urls")
        return self


class DirectionTestSubmitRequest(BaseModel):
    """Direction test submit (#1165). No project or provider fields: the route fixes both.

    The limits repeat ``core.direction_test`` (importing it here is circular through ``app.core``);
    a test keeps them equal.
    """

    start_image_url: str = Field(min_length=1)
    reference_image_urls: list[str] = Field(default_factory=list, max_length=8)
    prompt: str = Field(min_length=1, max_length=4000)
    duration: Literal[5, 8, 10] = 5
    aspect_ratio: Literal["16:9", "9:16"] = "16:9"

    @field_validator("prompt", mode="before")
    @classmethod
    def _strip_prompt(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class JobSubmitResponse(BaseModel):
    """Response model after submitting a job."""

    job_id: str
    status: JobStatus = JobStatus.PENDING
    created_at: datetime


class JobStatusResponse(BaseModel):
    """Response model for job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    provider_job_id: str | None = None
    video_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class JobDocument(BaseModel):
    """Firestore document model for job_queue collection."""

    id: str
    type: JobType = JobType.VIDEO  # Job type (video or image)
    project_id: str
    scene_index: int
    clip_index: int
    provider_id: str

    # Per-job text-LLM provider override (story_adaptation/storyboard only).
    # None means "use the deploy-wide *_LLM_PROVIDER env default" — see
    # app/core/llm_stage_selection.py.
    llm_provider: Literal["gemini", "openai", "anthropic"] | None = None

    # Request parameters
    prompt: str
    image_url: str | None = None  # Video: source image for video generation
    image_end_url: str | None = None  # Video: optional end frame
    video_reference_image_urls: list[str] = []  # Video: extra reference images (multi-reference providers)
    video_reference_ids: list[str | None] = []  # Video: glossary ID per reference image, parallel to the URLs (#963)
    character_ref_format: CharacterRefFormat | None = None  # Video: format of the clip's Direction Analysis (#978)
    prompt_source: PromptSource | None = None  # Video: where `prompt` came from (#987); None = job made before it
    resolved_prompt: str | None = None  # Video: prompt as sent, `{ID}` placeholders resolved; `prompt` keeps the placeholder form
    duration: int | None = None  # Video only
    aspect_ratio: str
    api_key_hash: str | None = None  # Hashed for audit

    # Image-specific fields
    frame_id: str | None = None
    frame_label: str | None = None
    style_prompt: str | None = None
    reference_urls: list[str] = []  # S3 URLs for reference images (backgrounds, characters)
    # One short label per reference_urls entry ("Character: ...", "Item: ...", "Background: ..."), so the model
    # knows which image shows what. Same length and order as reference_urls, or empty.
    reference_labels: list[str] = []
    # What each reference is, parallel to reference_urls: sheet | background | master | ref_frame |
    # prior_frame | upload. Empty = a client that predates roles (#967).
    reference_roles: list[str] = []
    # Written by the worker after the fetch stage: True where reference_urls[i] was downloaded.
    # A failed fetch does not fail the job, so this is the only record of what the model saw (#967).
    reference_loaded: list[bool] = []

    # Background-specific fields (for type=BACKGROUND)
    bg_id: str | None = None  # Background ID
    bg_angle: str | None = None  # Angle: "Front View", "Worm View", etc.
    bg_name: str | None = None  # Background name for display
    # RC3 place drawings (#1161); see BgJobSubmitRequest.
    source: str | None = None
    task: str | None = None
    negatives: str | None = None
    connected_places: list[str] = []
    home: dict | None = None  # {"url", "name", "relation"}
    # #1209: an RC3 webtoon place also uses `panel_urls` (below): its comic panels
    style_url: str | None = None  # #1209: drawing-style picture of an RC3 place without panels

    # Prop design sheet-specific fields (for type=PROP_DESIGN_SHEET)
    prop_id: str | None = None  # Prop ID
    prop_name: str | None = None  # Prop name for display
    prop_category: str | None = None  # "character" or "object"

    # Style consistency fields (prop_design_sheet type only)
    run_id: str | None = None
    max_style_retries: int = 2
    style_retry_count: int = 0
    style_rules: str = ""
    style_score: float | None = None
    style_pass: bool | None = None
    style_drift: str | None = None
    style_reason: str | None = None
    style_attempt: int = 0
    style_anchors_used: list[str] = []
    style_attempts: list[dict] = []

    # Canonical sheet(s) of THIS character (a variant's base character sheet). Subset of
    # reference_urls, split back out by the handler and labelled as the character's
    # canonical appearance instead of as a generic prop reference.
    identity_anchors_used: list[str] = []

    # #1071: a prop design sheet job that edits the current picture. ``prompt`` stays the sheet prompt a fresh
    # draw would have sent; the worker renders the edit instruction from these.
    edit_base_url: str | None = None
    edit_before: str | None = None
    edit_after: str | None = None
    style_text: str | None = None
    edit_correction: str | None = None  # style drift of the last edit attempt, for the retry's instruction
    # 12-17: "text_to_video" when the text-to-video flow (RC3 Steps 1-7) asked for this sheet; only then may OpenAI
    # draw it (``app.providers.image.openai.TEXT_TO_VIDEO``). Other pages leave it empty and keep Gemini.
    draw_flow: str | None = None
    # #1209: the identity pictures include comic panels; the sheet is never drawn without all of them.
    from_panels: bool = False

    # Panel editor-specific fields (for type=PANEL)
    session_id: str | None = None  # Session ID for standalone panel editor
    panel_id: str | None = None  # Panel ID within session
    file_name: str | None = None  # Original filename
    source_image_base64: str | None = None  # Base64 encoded source image
    source_mime_type: str | None = None  # MIME type of source image
    refinement_mode: str | None = None  # "default", "zoom", "expand", "inpaint", or "background"

    # Inpaint-specific fields (for type=PANEL with refinement_mode="inpaint")
    inpaint_prompt: str | None = None
    inpaint_mask_url: str | None = None
    inpaint_source_url: str | None = None
    inpaint_strength: float | None = None
    inpaint_width: int | None = None
    inpaint_height: int | None = None

    # Panel colorizer-specific fields (for type=PANEL_COLORIZER)
    global_prompt: str | None = None  # Scene description (lighting, atmosphere)
    reference_image_count: int | None = None  # Number of reference images provided
    time_of_day: str | None = None  # Lighting: "Morning", "Daylight", "Evening", "Night"
    colorizer_mode: str | None = None  # "colorize" (default) or "remix" (no master prompt)

    # Webtoon bubble detect-specific fields (for type=WEBTOON_BUBBLE_DETECT)
    bubble_page_image_ref: str | None = None  # S3 key/URL of the full manga page
    bubble_panel_bboxes: list[dict] | None = None  # [{x, y, w, h}] per panel
    bubble_detect_result: list[dict] | None = None  # Serialized BubbleItem list

    # Webtoon panel reframe-specific fields (for type=WEBTOON_PANEL)
    webtoon_panel_image_ref: str | None = None  # S3 key of the colorized source panel
    webtoon_target_width: int | None = None  # Target pixel width for webtoon format
    webtoon_target_aspect_ratio: float | None = None  # Target height/width ratio
    webtoon_reserved_regions: list[dict] | None = None  # Bubble bboxes [{x,y,w,h}] to protect
    webtoon_previous_reframed_ref: str | None = None  # S3 key of a prior reframe for style consistency
    webtoon_reframed_image_ref: str | None = None  # S3 key of the completed reframed output
    webtoon_is_nsfw: bool | None = None  # True when project is NSFW; adjusts generation prompts

    # Style converter-specific fields (for type=STYLE_CONVERTER)
    pixai_prompts: str | None = None  # PixAI prompt text
    pixai_image_weight: float | None = None  # PixAI media weight

    # Krea style converter-specific fields (for type=KREA_STYLE_CONVERTER)
    krea_prompts: str | None = None  # Krea AI prompt text

    # ModelsLab style converter-specific fields (for type=MODELSLAB_STYLE_CONVERTER)
    modelslab_prompts: str | None = None  # ModelsLab prompt text
    modelslab_reference_images: list[str] = Field(default_factory=list)  # Character sheet URLs for init_image[1..n]

    # ID Converter-specific fields (for type=ID_CONVERTER_GLOSSARY or ID_CONVERTER_BATCH)
    original_text: str | None = None  # Full text for glossary analysis
    file_uri: str | None = None  # Gemini File API URI
    glossary_result: list[dict] | None = None  # Extracted entities
    # #984: what the series character registry did (joins, registered, candidates, skipped).
    # Kept on the job doc; the idConverter doc is near the 1 MiB limit on long novels. Not read by the frontend.
    character_registry_report: dict | None = None
    # #985: what the series place registry did, same shape (candidates always empty for places).
    place_registry_report: dict | None = None
    total_chunks: int | None = None  # For batch conversion
    completed_chunks: int | None = None  # Completed chunk count
    completed_chunk_indexes: list[int] | None = None  # Chunks done, any order (#898 parallel tagging); completed_chunks stays the count
    # Audit RC3-01: "span" when this batch tags an RC3 project by references (settings.rc3_span_tagging_enabled);
    # absent for every other job. Set once, so a retried or resumed job never mixes formats.
    tagging_mode: str | None = None
    tag_report: dict | None = None  # RC3-01: totals of the span tagging report (the per-chunk report is in S3)
    current_chunk_index: int | None = None  # Currently processing chunk
    chunks_data: list[dict] | None = None  # Legacy inline chunk data (pre-#895 jobs only)
    source_key: str | None = None  # S3 key (PICTURES_BUCKET) of the uploaded source text (#895)
    chapter_sources: list[dict] | None = None  # #1035: ordered [{id, key}] chapter files (Single Chapter)
    # Step 3 M1 H-1: the original a span-tagged batch read, as the conversion worker read it, so a script run can be bound
    # against a record only the server writes (once Firestore rules R1 keep clients out of job documents):
    # {"kind": "file", "digest"} or {"kind": "chapters", "chapters": [{"id", "digest"}, ...]} in chapter_sources order
    # (SHA-256 of each text); see rc3_original_problem. Absent on every other job and on jobs from before H-1.
    rc3_original: dict | None = None

    # Story Splitter-specific fields (for type=STORY_SPLITTER)
    story_text: str | None = None  # Full story text to split
    story_text_s3_key: str | None = None  # S3 key for the uploaded story text
    guidelines: str | None = None  # Genre-specific splitting guidelines
    num_parts: int | None = None  # Number of parts to split into
    split_result: list[dict] | None = None  # Array of {text, cliffhangers} parts
    split_result_s3_key: str | None = None  # S3 key for the JSON split result
    part_event_counts: list[int] | None = None  # QA: events per part (Stage 2)
    guardrail_violation: bool | None = None  # QA: char-length guardrail fell back
    # Gate 2 episode auto-count (#679). When auto_episodes is set, num_parts is
    # ignored and the model decides the episode count itself.
    auto_episodes: bool | None = None
    episode_min_chars: int | None = None  # Planner-supplied episode size range
    episode_max_chars: int | None = None
    start_episode_number: int | None = None  # First episode number of this job
    episodes: list[dict] | None = None  # Resolved Episode records (see core/episode_splitting)
    reading_batch_count: int | None = None  # Reading-sized passes used (technical unit)

    # Character Labeling-specific fields (for type=CHARACTER_LABELING)
    series_id: str | None = None  # User-assigned series ID for character master matching
    episode_label: str | None = None  # Optional human-readable episode/chapter label
    character_labeling_text: str | None = None  # Inline episode text fallback
    character_labeling_text_s3_key: str | None = None  # S3 key/ref for episode text
    extracted_characters: list[dict] | None = None  # AI-extracted episode characters
    proposed_upserts: list[dict] | None = None  # Review-only master/override upsert proposals

    # Panel Splitter-specific fields (for type=PANEL_SPLITTER)
    page_id: str | None = None  # Page ID from frontend
    page_index: int | None = None  # Page index in sequence
    reading_direction: str | None = None  # 'rtl' or 'ltr'
    detected_panels: list[dict] | None = None  # Array of detected panels with box_2d

    # I2V Storyboard-specific fields (for type=I2V_STORYBOARD)
    panel_urls: list[str] = []  # S3 URLs of panel images
    panel_labels: list[str] = []  # Labels for each panel
    camera_compositions: list[dict | None] = []  # Structured per-panel camera composition (same index as panel_urls)
    target_duration: str | None = None  # Target duration (MM:SS format)

    # Storyboard Editor-specific fields (for type=STORYBOARD_EDITOR)
    frame_type: str | None = None  # "start" or "end"
    operation: str | None = None  # "generate" or "remix"
    original_image_url: str | None = None  # For remix: S3 URL of source image
    original_context: str | None = None  # For remix: original prompt context
    remix_prompt: str | None = None  # For remix: modification instructions
    asset_image_urls: list[str] = []  # S3 URLs for color reference assets

    # Video Inpaint-specific fields (for type=VIDEO_INPAINT)
    video_gcs_uri: str | None = None   # gs:// URI of source video (set after S3→GCS transfer when s3_video_url used)
    s3_video_url: str | None = None    # CloudFront/S3 URL of source video (alternative to video_gcs_uri)
    mask_gcs_uri: str | None = None    # gs:// URI of binary mask PNG
    negative_prompt: str | None = None

    # Video Splitter-specific fields (for type=VIDEO_SPLITTER)
    source_video_url: str | None = None  # Source S3/CloudFront URL of the video to split
    audio_mode: str | None = None        # "original" or "seedance"
    audio_url: str | None = None         # S3 URL of extracted audio
    shot_manifest: list[dict] | None = None  # List of ShotSegment dicts

    # Video Restyle-specific fields (for type=VIDEO_RESTYLE)
    reference_video_url: str | None = None   # Reference video URL for style transfer
    reference_audio_url: str | None = None   # Reference audio URL for audio-guided generation
    generate_audio: bool | None = None       # Whether to generate audio in the output
    parent_assemble_id: str | None = None    # Parent assemble job ID for batch tracking
    model_override: str | None = None        # Provider model override (e.g. "full" for Seedance full model)

    # Seedance re-voicing (#799, for type=VIDEO). Inputs mirror JobSubmitRequest;
    # `revoice_applied` is the result the frontend reads to decide whether the
    # clip still needs the audio-embed mux. It is only ever True when the clip
    # was actually generated speaking the line — a soft-fail leaves it False and
    # the ordinary #801 mux takes over.
    revoice_dialogue: str | None = None
    revoice_voice_id: str | None = None
    revoice_dialogue_hash: str | None = None
    revoice_applied: bool = False
    revoice_delivery: str | None = None

    # Lip-synced dialogue (#1009, for type=VIDEO). All optional; old docs load without them.
    # `revoice_applied` is written at completion and is True only when lip-sync passed.
    lipsync_status: Literal["applied", "fallback", "skipped"] | None = None
    # One entry per failed render: {"attempt": int, "reason": str}
    lipsync_attempts: list[dict] | None = None
    lipsync_reason: str | None = None             # why not applied (skipped / fallback)
    seedance_raw_s3_file_name: str | None = None  # the unmodified Seedance render that was used
    lipsync_report_s3_key: str | None = None      # JSON report in S3

    # Render provenance (for type=VIDEO) — the storyboard clip this render came
    # from. Mirrors JobSubmitRequest; see the comment there for why the existing
    # scene_index/clip_index pair cannot serve as this join key.
    origin_part_index: int | None = None
    origin_scene_index: int | None = None
    origin_clip_index: int | None = None
    origin_variant: str | None = None
    origin_clip_uid: str | None = None
    origin_scene_uid: str | None = None
    hard_scene_text_hash: str | None = None  # see JobSubmitRequest (#971)

    # Video Assemble-specific fields (for type=VIDEO_ASSEMBLE)
    restyle_job_ids: list[str] = []          # IDs of child video_restyle jobs
    assembled_video_url: str | None = None   # S3/CloudFront URL of assembled video

    # Audio Export-specific fields (for type=AUDIO_EXPORT)
    audio_export_clips: list[dict] = []          # Clip descriptors submitted with the job
    audio_export_url: str | None = None          # S3/CloudFront URL of the finished zip
    audio_export_completed_count: int | None = None  # Clips packaged so far

    # Audio Embed-specific fields (for type=AUDIO_EMBED, #801)
    audio_embed_scene_index: int | None = None
    audio_embed_clip_index: int | None = None
    audio_embed_variant: str | None = None
    audio_embed_video_s3_file_name: str | None = None
    audio_embed_dialogue: str | None = None
    audio_embed_voice_id: str | None = None
    audio_embed_dialogue_hash: str | None = None
    audio_embed_cached_audio_s3_key: str | None = None
    audio_embed_muxed_s3_file_name: str | None = None   # result, set on completion
    audio_embed_result_audio_s3_key: str | None = None  # newly-synthesized (or reused cached) audio key
    audio_embed_cache_hit: bool = False
    # #800: prewarm-only jobs synthesize TTS into the content-addressed cache
    # (keyed by dialogue_hash) as soon as dialogue/voiceId are known, in
    # parallel with video generation — no video, no mux, no per-job result.
    audio_embed_prewarm_only: bool = False

    # GPU Eval-specific fields (for type=GPU_EVAL, #868 WP2). Runs on the second
    # "mithril_eval_gpu" Taskiq queue, dispatched by evaluator name to whichever WP5/WP7
    # module owns it. Subordinate to `gpu_eval_source_job_id` (the job the evaluation is
    # about) — a failure here must never DLQ or touch that job's own status.
    gpu_eval_source_job_id: str | None = None  # The job_id whose output is being evaluated
    gpu_eval_evaluator: str | None = None      # Evaluator/gate name, e.g. "noop"
    gpu_eval_payload: dict | None = None       # Evaluator-specific input (e.g. a ShotSpec dict)
    gpu_eval_verdict: dict | None = None       # Result, also mirrored onto the source job's eval_scores

    # Story Adaptation-specific fields (for type=STORY_ADAPTATION)
    story_adaptation_text: str | None = None  # Source text for adaptation
    story_adaptation_text_s3_key: str | None = None  # S3 key for uploaded text
    genre_hint: str | None = None  # Genre hint for adaptation
    target_duration: str | None = None  # Target video duration
    story_adaptation_mode: str | None = None  # "animation" or "trailer"
    story_adaptation_result: dict | None = None  # {adaptedScenes, genre, adaptationNotes, ...}
    cliffhanger_sentence: str | None = None  # #704: this part's cliffhanger, if the episode-split path produced one — steers emotionCurve's endpoint
    project_type: str | None = None  # #759: frontend ProjectType, picks sourceSegmentId's format
    # "Generate all parts": parts still to adapt after this one, in order, as
    # [{part_index, text_s3_key}]. The worker submits the head as a new job when this
    # one completes, carrying the tail — so the run survives the user leaving the page.
    story_adaptation_chain: list[dict] = []
    chained_from_job_id: str | None = None  # Previous job in a "generate all parts" run

    # RC3 script-specific fields (for type=RC3_SCRIPT, #980). The run doc id is the job id.
    rc3_text_s3_key: str | None = None  # S3 key of the uploaded source text
    rc3_brief: dict | None = None  # RC3 brief as entered
    # Step 3 M1 H-1: the run's source as the server fixed it at submit, the only input U3 binds against:
    # {"conversionJobId", "original" (a copy of that conversion's rc3_original), "textDigest" (SHA-256 of the submitted
    # text)}. None when the page named no usable conversion: such a run is never bound.
    rc3_provenance: dict | None = None
    # RC3 direction-specific fields (for type=RC3_DIRECTION, #981). The direction doc id is the job id.
    rc3_run_id: str | None = None  # Run whose approved script this direction is for
    # RC3 storyboard / frame fields (for type=RC3_STORYBOARD / RC3_FRAME, #982). The storyboard doc id is the
    # RC3_STORYBOARD job id; a frame job names the storyboard it draws for and the shot.
    rc3_direction_id: str | None = None  # Approved direction the storyboard is for
    rc3_storyboard_id: str | None = None
    rc3_shot_id: str | None = None
    # RC3 video fields (for type=RC3_VIDEO_REQUEST / RC3_CLIP, #983). The video plan doc id is the
    # RC3_VIDEO_REQUEST job id; a clip job names the plan and the shot; rc3_chain starts the next
    # queued shot when the job ends.
    rc3_plan_id: str | None = None
    rc3_chain: bool = False
    # A frame chain that also redraws later shots already drawn (intent rc3-redraws-run-out-of-order).
    rc3_chain_redraw: bool = False
    # Audit P2.3 (PERF-13): an automatic redraw carries its corrections and the job it redraws.
    rc3_qa_correction: list[str] | None = None
    rc3_auto_redraw_of: str | None = None
    # Audio V5: a clip job that re-voices the finished clip instead of rendering it.
    rc3_revoice: bool = False
    rc3_revoice_reason: str | None = None
    # RC3 final cut (for type=RC3_CUT, #1017). The cut doc id is the job id. The clips are the
    # request's (ids and keys, never URLs); the handler checks every key against the clip docs.
    rc3_cut_clips: list[dict] | None = None
    rc3_cut_captions_enabled: bool = True
    rc3_cut_options: dict | None = None
    # #1044: the picked music track and the clips muted for it (D10); None = no music.
    rc3_cut_music: dict | None = None
    # RC3 music track (for type=RC3_MUSIC, #1044). The track doc id is the job id; the length is
    # the timeline's current length in seconds, rounded and clamped by the handler.
    rc3_music_length_sec: float | None = None
    # The timeline's clips in order, ``{shot_id, sec}``: sent only with rc4_story_music_enabled.
    rc3_music_shots: list[dict[str, Any]] | None = None
    # RC3 semantic review (for type=RC3_SEMANTIC_REVIEW, #1059). The review doc id is the job id; the digest is the
    # script's when the review was queued, and `rc3_review_trigger` is "auto" or "manual".
    rc3_script_digest: str | None = None
    rc3_review_trigger: str | None = None

    # Direction Analysis-specific fields (for type=DIRECTION_ANALYSIS)
    direction_analysis_clips_count: int | None = None
    direction_analysis_completed_count: int | None = None

    # Storyboard-specific fields (for type=STORYBOARD)
    source_text: str | None = None  # Source text for storyboard generation
    part_index: int | None = None  # Part index from story splitter
    target_time: str | None = None  # Target duration (MM:SS format) — legacy, prefer clip_count
    clip_count: int | None = None  # Exact number of clips to generate
    story_condition: str | None = None  # Story generation conditions
    image_condition: str | None = None  # Image prompt conditions
    video_condition: str | None = None  # Video prompt conditions
    sound_condition: str | None = None  # Sound conditions
    image_guide: str | None = None  # Additional image guide
    video_guide: str | None = None  # Additional video guide
    custom_instruction: str | None = None  # Custom story instructions
    background_instruction: str | None = None  # Background ID rules
    negative_instruction: str | None = None  # Negative prompts
    video_instruction: str | None = None  # Video prompt rules
    image_instruction: str | None = None  # Image prompt package instructions
    image_prompt_qa: str | None = None  # Image guide package for A/B/C/D prompt generation
    selected_trailer_script: str | None = None  # JSON-stringified trailer script lines
    is_trailer_mode: bool = False  # True when submitted from WebnovelTrailerStoryboardGenerator
    skip_rag: bool = False  # When True, bypasses ChromaDB RAG context injection (for A/B evaluation)
    persist_result: bool = True  # When False, worker skips writing canonical storyAdaptation/data doc (comparison run)
    detected_locations: list[dict] | None = None  # Location entities from ID Converter [{id, name, description}]
    locations_source: str | None = None  # 'glossary' | 'empty' | 'unavailable' — how detected_locations was obtained (#768)
    adapted_scenes: list[dict] | None = None  # AdaptedScene list from story adaptation job
    prev_part_context: dict | None = None  # Background registry + state from previous part for cross-part continuity
    storyboard_result: dict | None = None  # {scenes: [...], voicePrompts: [...]}
    qa_report: dict | None = None  # Non-blocking sequence-QA harness report (#280)
    direction_analysis_skipped_reason: str | None = None  # Set when the storyboard job did not chain DA (#956)
    location_binding: dict | None = None  # How clip places were bound to glossary numbers (#985); absent = binding off
    prompt_engine_version: str | None = None  # Storyboard prompt-engine version, for A/B QA grouping (#281)
    character_appearances: dict[str, str] | None = None  # characterId → appearance string (#291)

    # Status tracking
    status: JobStatus = JobStatus.PENDING
    provider_job_id: str | None = None
    progress: float = 0.0

    # Results
    video_url: str | None = None  # Video result
    image_url: str | None = None  # Image result
    s3_file_name: str | None = None

    # Error handling
    error_code: str | None = None
    error_message: str | None = None
    error_retryable: bool | None = None
    validation_stage: str | None = None
    retry_count: int = 0
    max_retries: int = 3

    # Cancellation
    cancellation_requested: bool = False
    cancelled_at: datetime | None = None

    # Cost tracking
    cost_usd: float = 0.0

    # Timestamps
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None = None
    completed_at: datetime | None = None

    # Metadata
    user_id: str
    batch_id: str | None = None
    worker_id: str | None = None
    correlation_id: str | None = None  # End-to-end correlation ID for tracing


class BatchSubmitRequest(BaseModel):
    """Request model for submitting multiple jobs."""

    project_id: str
    jobs: list[JobSubmitRequest]
    api_key: str | None = None


class BatchSubmitResponse(BaseModel):
    """Response model for batch job submission."""

    batch_id: str
    jobs: list[JobSubmitResponse]
    total_count: int
    status: str = "submitted"


# ============================================================================
# Image Job Models
# ============================================================================


class ImageJobSubmitRequest(BaseModel):
    """Request model for submitting an image generation job."""

    project_id: str
    frame_id: str
    scene_index: int
    clip_index: int
    frame_label: str
    prompt: str
    style_prompt: str | None = None
    reference_urls: list[str] = []  # Pre-uploaded S3 URLs for reference images
    reference_labels: list[str] = []  # What each reference shows (same order as reference_urls)
    reference_roles: list[str] = []  # Role of each reference (same order), or empty (#967)
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "16:9"
    api_key: str | None = None  # Custom API key (optional)
    correlation_id: str | None = None  # End-to-end correlation ID for tracing

    @model_validator(mode="after")
    def _check_reference_roles(self) -> "ImageJobSubmitRequest":
        validate_reference_roles(self.reference_roles, self.reference_urls)
        return self


class ImageJobStatusResponse(BaseModel):
    """Response model for image job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class ImageBatchSubmitRequest(BaseModel):
    """Request model for submitting multiple image jobs."""

    project_id: str
    jobs: list[ImageJobSubmitRequest]
    api_key: str | None = None


class ImageBatchSubmitResponse(BaseModel):
    """Response model for batch image job submission."""

    batch_id: str
    jobs: list[JobSubmitResponse]
    total_count: int
    status: str = "submitted"


# ============================================================================
# Background Job Models
# ============================================================================


class BgHomeReference(BaseModel):
    """The picture of the place an RC3 place is part of (``home``) or opens onto (``connected``)."""

    url: str
    name: str = ""
    relation: Literal["home", "connected"] = "home"


class BgJobSubmitRequest(BaseModel):
    """Request model for submitting a background angle generation job."""

    project_id: str
    bg_id: str
    bg_angle: str  # "Front View", "Worm View", etc.
    bg_name: str
    prompt: str
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "16:9"
    reference_url: str | None = None  # Master reference image URL for style consistency
    api_key: str | None = None
    # RC3 place drawings (#1161). All optional: without ``source`` a job is exactly what it was.
    source: Literal["rc3"] | None = None  # "rc3": drawn like the page route did; the page applies the picture
    task: Literal["location_image"] | None = None  # the model-routing task that draws it
    negatives: str | None = None  # the "Do not include any of these" text (style + base negative)
    connected_places: list[str] = []  # names of the places this one opens onto
    home: BgHomeReference | None = None
    # #1209: the project's own stored pictures of an RC3 webtoon place: its comic panels, or without any, a style image.
    panel_urls: list[str] = Field(default_factory=list, max_length=4)
    style_url: str | None = None


class BgJobStatusResponse(BaseModel):
    """Response model for background job status queries."""

    job_id: str
    bg_id: str
    bg_angle: str
    bg_name: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class BgBatchSubmitRequest(BaseModel):
    """Request model for submitting multiple background jobs."""

    project_id: str
    jobs: list[BgJobSubmitRequest]
    api_key: str | None = None  # Batch-level fallback


class BgBatchSubmitResponse(BaseModel):
    """Response model for batch background job submission."""

    batch_id: str
    jobs: list[JobSubmitResponse]
    total_count: int
    status: str = "submitted"


# ============================================================================
# Prop Design Sheet Job Models
# ============================================================================


class PropDesignSheetJobSubmitRequest(BaseModel):
    """Request model for submitting a prop design sheet generation job."""

    project_id: str
    prop_id: str
    prop_name: str
    category: Literal["character", "object"]
    prompt: str
    reference_urls: list[str] = []  # Pre-uploaded S3 URLs for reference images
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "1:1"
    api_key: str | None = None  # Custom API key for Gemini fallback (optional)
    provider: Literal["gemini", "wavespeed_gpt_image_2"] = "wavespeed_gpt_image_2"
    run_id: str | None = None
    style_anchor_urls: list[str] = []
    identity_anchor_urls: list[str] = []
    style_rules: str = ""
    max_style_retries: int = 2
    # #1071: edit the current picture instead of drawing from text alone.
    edit_base_url: str | None = None
    edit_before: str | None = None
    edit_after: str | None = None
    style_text: str | None = None
    # 12-17: "text_to_video" from the text-to-video flow's sheets; only those may be drawn by OpenAI.
    draw_flow: Literal["text_to_video"] | None = None
    # #1209: see ``JobDocument.from_panels``.
    from_panels: bool = False

    @model_validator(mode="after")
    def _edit_fields_together(self) -> "PropDesignSheetJobSubmitRequest":
        # #1071 review: an edit needs the picture and both texts; a part of one would send an instruction with
        # empty quotes. Blank counts as absent, as job creation reads it.
        given = [bool((v or "").strip()) for v in (self.edit_base_url, self.edit_before, self.edit_after)]
        if any(given) and not all(given):
            raise ValueError("edit_base_url, edit_before and edit_after go together: all three or none")
        return self


class PropDesignSheetJobStatusResponse(BaseModel):
    """Response model for prop design sheet job status queries."""

    job_id: str
    prop_id: str
    prop_name: str
    category: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class PropDesignSheetBatchSubmitRequest(BaseModel):
    """Request model for submitting multiple prop design sheet jobs."""

    project_id: str
    jobs: list[PropDesignSheetJobSubmitRequest]
    api_key: str | None = None  # Batch-level fallback


class PropDesignSheetBatchSubmitResponse(BaseModel):
    """Response model for batch prop design sheet job submission."""

    batch_id: str
    jobs: list[JobSubmitResponse]
    total_count: int
    status: str = "submitted"


# ============================================================================
# Panel Editor Job Models
# ============================================================================


class PanelJobSubmitRequest(BaseModel):
    """Request model for submitting a panel editor job."""

    project_id: str  # Project ID for S3 storage (consistent with ImageSplitter)
    session_id: str  # Session ID for real-time tracking
    panel_id: str  # Panel ID within session
    file_name: str  # Original filename
    image_base64: str = ""  # Base64 encoded source image (empty for inpaint mode)
    mime_type: str = "image/png"  # MIME type of source image
    target_aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4"] = "16:9"
    refinement_mode: Literal["default", "zoom", "expand", "inpaint", "background"] = "default"
    api_key: str | None = None  # Custom API key (optional)
    provider: Literal["gemini", "gemini_flash", "grok", "z_image_turbo", "flux2_dev"] = "gemini"  # Image generation provider
    # Inpaint fields (only used when refinement_mode="inpaint")
    inpaint_prompt: str | None = None
    inpaint_mask_base64: str = ""  # Mask PNG as base64 — passed through task queue, NOT stored in Firestore
    inpaint_source_url: str | None = None
    inpaint_strength: float = 0.7
    inpaint_width: int | None = None
    inpaint_height: int | None = None


class PanelJobStatusResponse(BaseModel):
    """Response model for panel job status queries."""

    job_id: str
    panel_id: str
    session_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Panel Colorizer Job Models
# ============================================================================


class PanelColorizerReferenceImage(CamelCompatModel):
    """A single reference image for colorization (character sheet).

    Either ``base64`` or ``url`` must be provided. ``url`` is preferred — the
    frontend uploads to S3 and sends the URL to avoid Vercel's 4.5 MB request
    body limit; the backend resolves it to base64 on submit.
    """

    base64: str = ""  # Base64 encoded image data (optional if url is provided)
    mime_type: str = "image/png"  # MIME type
    url: str | None = None  # S3/CloudFront URL alternative to base64


class PanelColorizerJobSubmitRequest(CamelCompatModel):
    """Request model for submitting a panel colorizer job."""

    project_id: str  # Project ID for S3 storage
    session_id: str  # Session ID for real-time tracking
    panel_id: str  # Panel ID within session
    file_name: str  # Original filename
    image_base64: str = ""  # Base64 encoded source manga panel (optional if image_url is provided)
    image_url: str | None = None  # S3 URL of source panel (resolved to base64 on submit)
    mime_type: str = "image/png"  # MIME type of source image
    reference_images: list[PanelColorizerReferenceImage] = Field(default_factory=list)  # Character sheets for color extraction
    global_prompt: str = ""  # Scene description (lighting, atmosphere)
    target_aspect_ratio: Literal["original", "1:1", "16:9", "9:16", "4:3", "3:4"] = "16:9"
    api_key: str | None = None  # Custom API key (optional)
    provider: Literal["gemini", "gemini_flash", "grok", "z_image_turbo", "flux2_dev", "flux_klein"] = "flux_klein"  # Image generation provider
    time_of_day: str | None = None  # Lighting: "Morning", "Daylight", "Evening", "Night"
    colorizer_mode: Literal["colorize", "remix", "inpaint", "cleanup"] = Field(
        default="colorize",
        validation_alias=AliasChoices("colorizer_mode", "colorizerMode", "mode"),
    )  # colorize=default, remix=no master prompt, inpaint=region edit, cleanup=remove text/bubbles
    inpaint_mask_base64: str | None = None  # Base64 PNG mask (white=edit, black=keep) for inpaint mode
    inpaint_prompt: str | None = None  # Prompt for inpaint region
    inpaint_source_url: str | None = None  # URL of colorized image to inpaint
    inpaint_strength: float | None = None  # Inpaint strength (0.0–1.0)
    inpaint_width: int | None = None  # Source image width in pixels
    inpaint_height: int | None = None  # Source image height in pixels
    cascade_image_base64: str = ""  # Base64 of nearest preceding colorized panel for cascade color continuity
    cascade_image_url: str | None = None  # S3 URL of cascade panel (resolved to base64 on submit)
    user_characters: list[dict] = Field(default_factory=list)  # Per-character color assignments [{name, description, reference_base64, reference_mime_type, reference_url, colors: [{role, hex}]}]


class PanelColorizerJobStatusResponse(BaseModel):
    """Response model for panel colorizer job status queries."""

    job_id: str
    panel_id: str
    session_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Style Converter (PixAI) Job Models
# ============================================================================


class StyleConverterJobSubmitRequest(BaseModel):
    """Request model for submitting a style converter (pixAI img2img) job."""

    project_id: str       # Project ID for S3 storage
    session_id: str       # Session ID for real-time Firestore tracking
    panel_id: str         # Panel ID within session
    file_name: str        # Original filename
    image_base64: str     # Base64 encoded source image
    mime_type: str = "image/jpeg"
    prompts: str          # PixAI prompt text
    image_weight: float = 0.26
    target_aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4"] = "9:16"
    api_key: str | None = None  # Custom PixAI key (optional, falls back to server key)


class StyleConverterJobStatusResponse(BaseModel):
    """Response model for style converter job status queries."""

    job_id: str
    panel_id: str
    session_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Krea Style Converter Job Models
# ============================================================================


class KreaStyleConverterJobSubmitRequest(BaseModel):
    """Request model for submitting a Krea AI style converter job."""

    project_id: str       # Project ID for S3 storage
    session_id: str       # Session ID for real-time Firestore tracking
    panel_id: str         # Panel ID within session
    file_name: str        # Original filename
    image_base64: str     # Base64 encoded source image
    mime_type: str = "image/jpeg"
    prompts: str          # Krea AI prompt text
    target_aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4"] = "9:16"
    api_key: str | None = None  # Custom Krea key (optional, falls back to server key)


class KreaStyleConverterJobStatusResponse(BaseModel):
    """Response model for Krea style converter job status queries."""

    job_id: str
    panel_id: str
    session_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# ModelsLab Style Converter Job Models
# ============================================================================


class ModelsLabStyleConverterJobSubmitRequest(BaseModel):
    """Request model for submitting a ModelsLab style converter job."""

    project_id: str       # Project ID for S3 storage
    session_id: str       # Session ID for real-time Firestore tracking
    panel_id: str         # Panel ID within session
    file_name: str        # Original filename
    image_base64: str     # Base64 encoded source image
    mime_type: str = "image/jpeg"
    prompts: str          # ModelsLab prompt text
    target_aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4"] = "9:16"
    api_key: str | None = None  # Custom ModelsLab key (optional, falls back to server key)
    reference_image_urls: list[str] = Field(default_factory=list)  # Character sheet S3 URLs to wire as init_image[1..n]


class ModelsLabStyleConverterJobStatusResponse(BaseModel):
    """Response model for ModelsLab style converter job status queries."""

    job_id: str
    panel_id: str
    session_id: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# ID Converter Job Models
# ============================================================================


class ChapterSource(BaseModel):
    """One pre-split chapter file for Single Chapter ID conversion (#1035)."""

    id: str = Field(min_length=1)  # Frontend file id; names the per-chapter output object
    key: str = Field(min_length=1)  # S3 key (PICTURES_BUCKET) of the chapter text


def _check_chapter_sources(
    chapter_sources: "list[ChapterSource] | None", others_set: bool, others: str
) -> None:
    """#1035: chapter_sources replaces the other source kinds, never combines with them."""
    if chapter_sources is None:
        return
    if not chapter_sources:
        raise ValueError("chapter_sources must not be empty")
    if others_set:
        raise ValueError(f"chapter_sources cannot be combined with {others}")
    ids = [c.id for c in chapter_sources]
    if len(set(ids)) != len(ids):
        raise ValueError("chapter_sources ids must be unique")


class IdConverterGlossaryJobSubmitRequest(BaseModel):
    """Request model for submitting a glossary analysis job."""

    project_id: str
    # Exactly one of these. `source_key` is preferred (#895): the job doc stores the
    # key, not the novel, so it stays under the 1 MiB Firestore limit.
    original_text: str | None = None  # Legacy: full text inline
    source_key: str | None = None  # S3 key of the uploaded source text
    file_uri: str | None = None  # Optional Gemini File API URI
    # #1035: ordered pre-split chapters; replaces original_text/source_key when set.
    chapter_sources: list[ChapterSource] | None = None
    api_key: str | None = None  # Custom API key (optional)

    @model_validator(mode="after")
    def _require_text_or_key(self) -> "IdConverterGlossaryJobSubmitRequest":
        _check_chapter_sources(
            self.chapter_sources,
            bool(self.original_text or self.source_key),
            "original_text or source_key",
        )
        if self.chapter_sources:
            return self
        if not self.original_text and not self.source_key:
            raise ValueError(
                "Either original_text, source_key or chapter_sources is required"
            )
        return self


class IdConverterBatchJobSubmitRequest(BaseModel):
    """Request model for submitting a batch chunk conversion job."""

    project_id: str
    glossary: list[dict]  # List of entity objects with variants
    # Exactly one of these. `source_key` is preferred (#895): the worker downloads
    # and chunks the text itself, and writes tagged chunks to S3.
    chunks: list[dict] | None = None  # Legacy: list of {originalIndex, originalText}
    source_key: str | None = None  # S3 key of the uploaded source text
    # #1035: ordered pre-split chapters; replaces chunks/source_key when set.
    chapter_sources: list[ChapterSource] | None = None
    api_key: str | None = None  # Custom API key (optional)

    @model_validator(mode="after")
    def _require_chunks_or_key(self) -> "IdConverterBatchJobSubmitRequest":
        _check_chapter_sources(
            self.chapter_sources,
            bool(self.chunks or self.source_key),
            "chunks or source_key",
        )
        if self.chapter_sources:
            return self
        if not self.chunks and not self.source_key:
            raise ValueError(
                "Either chunks, source_key or chapter_sources is required"
            )
        return self


class IdConverterChunkData(BaseModel):
    """Data model for a single chunk in batch conversion."""

    original_index: int
    original_text: str
    translated_text: str = ""
    status: Literal["pending", "processing", "completed", "error"] = "pending"


class IdConverterJobStatusResponse(BaseModel):
    """Response model for ID converter job status queries."""

    job_id: str
    job_type: Literal["glossary", "batch"]
    status: JobStatus
    progress: float = 0.0
    # Glossary job results
    entities: list[dict] | None = None
    entities_count: int | None = None
    # Batch job results
    total_chunks: int | None = None
    completed_chunks: int | None = None
    current_chunk_index: int | None = None
    # Error handling
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Story Splitter Job Models
# ============================================================================


class StorySplitterJobSubmitRequest(BaseModel):
    """Request model for submitting a story splitter job."""

    project_id: str
    text: str  # Full story text to split
    guidelines: str = ""  # Genre-specific splitting guidelines
    num_parts: int = Field(ge=2, le=50, default=8)  # Number of parts to split into
    api_key: str | None = None  # Custom API key (optional)
    # Gate 2 (#679): let the model decide the episode count. When true,
    # `num_parts` is ignored entirely.
    auto_episodes: bool = False
    # Series the manuscript belongs to. Drives serialization: episode numbers
    # continue from the series' persisted counter instead of restarting at 1.
    series_id: str | None = None
    # #702: submission-time genre hint, forwarded to the Series Video Guide's
    # single inference call. Advisory only — the guide's model may override it.
    genre_hint: str | None = None
    # Planner-supplied episode char-count range. Omitted values fall back to the
    # `EPISODE_MIN_CHARS` / `EPISODE_MAX_CHARS` settings.
    episode_min_chars: int | None = Field(default=None, ge=200, le=200000)
    episode_max_chars: int | None = Field(default=None, ge=200, le=200000)

    @model_validator(mode="after")
    def _check_episode_range(self) -> "StorySplitterJobSubmitRequest":
        lo, hi = self.episode_min_chars, self.episode_max_chars
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(
                f"episode_min_chars ({lo}) must not exceed episode_max_chars ({hi})"
            )
        return self


class StorySplitterConfigResponse(BaseModel):
    """Server-side StorySplitter configuration the UI needs at render time (#679).

    Episode mode is selected by the deploy flag, not by the user, so the
    frontend cannot know which controls are meaningful without asking. Read-only
    and non-secret: flags and char-count bounds only.
    """

    episode_mode_enabled: bool
    episode_min_chars: int
    episode_max_chars: int
    max_batch_chars: int


class StorySplitterCliffhanger(BaseModel):
    """Cliffhanger analysis for a story part."""

    sentence: str
    reason: str


class StorySplitterPart(BaseModel):
    """A single part of the split story."""

    text: str
    cliffhangers: list[StorySplitterCliffhanger] = []
    eventCount: int | None = None  # QA: narrative events assigned to this part
    # Gate 2 episode fields (#679); None on the classic fixed-num_parts path.
    episodeNumber: int | None = None
    cliffhangerSentence: str | None = None
    charCount: int | None = None


class StorySplitterEpisode(BaseModel):
    """One AI-decided episode (Gate 2, #679).

    Char indices are derived in code from the verbatim cliffhanger sentence —
    never taken from the model. `end_char_index` is exclusive.
    """

    episode_number: int
    start_char_index: int
    end_char_index: int
    char_count: int
    cliffhanger_sentence: str
    reason: str = ""


class StorySplitterJobStatusResponse(BaseModel):
    """Response model for story splitter job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    # Result
    parts: list[StorySplitterPart] | None = None
    parts_count: int | None = None
    # QA: Stage 2 event-balance diagnostics
    part_event_counts: list[int] | None = None
    guardrail_violation: bool | None = None
    # Gate 2 episode auto-count (#679)
    episodes: list[StorySplitterEpisode] | None = None
    start_episode_number: int | None = None
    reading_batch_count: int | None = None
    qa_report: dict | None = None  # Non-blocking Gate 2 auto-check report
    # Error handling
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Character Labeling Job Models
# ============================================================================


class CharacterLabelingJobSubmitRequest(CamelCompatModel):
    """Request model for submitting a character labeling job."""

    project_id: str
    series_id: str
    episode_text: str | None = None  # Episode text payload, if already available inline
    episode_text_s3_key: str | None = None  # Existing S3 key/ref for episode text
    episode_label: str | None = None
    api_key: str | None = None  # Custom Gemini API key (optional)


class CharacterLabelingExtractedCharacter(CamelCompatModel):
    """Character extracted from an episode text segment."""

    name: str
    role: str
    is_protagonist: bool = False
    age: str = ""
    gender: str = ""
    traits: str = ""
    appearance: str = ""
    clothing: str = ""
    personality: str = ""
    background_story: str = ""


class CharacterLabelingProposal(CamelCompatModel):
    """Review-only proposal for later character master/override upserts."""

    character_name: str
    proposed_character_id: str
    match_status: Literal["new", "changed", "unchanged", "ambiguous"] = "new"
    confidence_score: float = 0.0
    needs_confirmation: bool = False
    matched_character_id: str | None = None
    match_reason: str = ""
    candidates: list[dict] = Field(default_factory=list)
    master_patch: dict = Field(default_factory=dict)
    episode_override_patch: dict = Field(default_factory=dict)
    evidence: str = ""


class CharacterLabelingJobStatusResponse(BaseModel):
    """Response model for character labeling job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    series_id: str
    episode_label: str | None = None
    extracted_characters: list[CharacterLabelingExtractedCharacter] | None = None
    proposed_upserts: list[CharacterLabelingProposal] | None = None
    extracted_count: int | None = None
    proposal_count: int | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Panel Splitter Job Models
# ============================================================================


class PanelSplitterJobSubmitRequest(BaseModel):
    """Request model for submitting a panel splitter job."""

    project_id: str
    page_id: str  # Page ID for tracking
    page_index: int  # Page index in sequence
    file_name: str  # Original filename
    image_url: str  # S3/CloudFront URL of the uploaded page image
    reading_direction: Literal["rtl", "ltr"] = "rtl"
    api_key: str | None = None  # Custom API key (optional)


class DetectedPanel(BaseModel):
    """A single detected panel."""

    id: str
    box_2d: list[int]  # [ymin, xmin, ymax, xmax] in 0-1000 scale
    label: str = ""
    imageUrl: str | None = None  # S3 URL of cropped panel


class PanelSplitterJobStatusResponse(BaseModel):
    """Response model for panel splitter job status queries."""

    job_id: str
    page_id: str
    page_index: int
    file_name: str
    status: JobStatus
    progress: float = 0.0
    detected_panels: list[DetectedPanel] | None = None
    panel_count: int | None = None
    image_url: str | None = None  # S3 URL of source page
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class PanelSplitterPageItem(BaseModel):
    """A single page item in a batch panel splitter request."""

    page_id: str
    page_index: int
    file_name: str
    image_url: str
    reading_direction: Literal["rtl", "ltr"] | None = None  # Override batch-level
    api_key: str | None = None  # Override batch-level


class PanelSplitterBatchSubmitRequest(BaseModel):
    """Request model for submitting multiple panel splitter jobs."""

    project_id: str
    pages: list[PanelSplitterPageItem]
    reading_direction: Literal["rtl", "ltr"] = "rtl"
    api_key: str | None = None  # Batch-level fallback


class PanelSplitterBatchSubmitResponse(BaseModel):
    """Response model for batch panel splitter job submission."""

    batch_id: str
    jobs: list[JobSubmitResponse]
    total_count: int
    status: str = "submitted"


# ============================================================================
# Storyboard Generation Job Models
# ============================================================================


class StoryboardJobSubmitRequest(BaseModel):
    """Request model for submitting a storyboard generation job."""

    project_id: str
    source_text: str  # Source text for storyboard generation
    part_index: int = 0  # Part index from story splitter
    skip_rag: bool = False  # When True, bypasses ChromaDB RAG context injection (for A/B evaluation)
    target_time: str = "03:00"  # Legacy — prefer clip_count
    clip_count: int | None = None  # Exact number of clips to generate
    # Conditions
    story_condition: str = ""
    image_condition: str = ""
    video_condition: str = ""
    sound_condition: str = ""
    # Guides
    image_guide: str = ""
    video_guide: str = ""
    # Additional instructions
    custom_instruction: str = ""
    background_instruction: str = ""
    negative_instruction: str = ""
    video_instruction: str = ""
    image_instruction: str = ""  # Image prompt package instructions
    image_prompt_qa: str = ""  # Image guide package for A/B/C/D prompt generation
    selected_trailer_script: str = ""  # JSON-stringified trailer script lines
    is_trailer_mode: bool = False  # True when submitted from WebnovelTrailerStoryboardGenerator
    detected_locations: list[dict] | None = None  # Location entities from ID Converter [{id, name, description}]
    locations_source: str | None = None  # 'glossary' | 'empty' | 'unavailable' — how detected_locations was obtained (#768)
    adapted_scenes: list[dict] | None = None  # AdaptedScene list from Stage 4a; fallback to raw source_text if absent
    prev_part_context: dict | None = None  # Background registry + state from previous part for cross-part continuity
    genre_hint: str | None = None  # Genre (from Stage 4a adaptation); drives production-template selection
    # #703: series this episode belongs to. Only used to look up the frozen Series
    # Video Guide; omitting it generates the storyboard exactly as before.
    series_id: str | None = None
    # API key
    api_key: str | None = None
    correlation_id: str | None = None  # End-to-end correlation ID for tracing
    character_appearances: dict[str, str] | None = None
    # Maps characterId (e.g. "LEON_PRESENT") → appearance string from the character sheet
    # Per-job override of the deploy-wide STORYBOARD_LLM_PROVIDER default (also drives the
    # two-stage derive pass's provider). Omitted/None uses the backend-configured provider.
    llm_provider: Literal["gemini", "openai", "anthropic"] | None = None


class StoryboardClip(BaseModel):
    """A single clip in a storyboard scene."""

    story: str
    attentionDevice: str = ""
    attentionAction: str = ""
    attentionExpression: str = ""
    attentionMood: str = ""
    imagePromptA: str = ""
    imagePromptB: str = ""
    imagePromptC: str = ""
    imagePromptD: str = ""
    imagePrompt: str
    imagePromptEnd: str | None = None
    # DEPRECATED: video/camera prompts are authored downstream by DirectionAnalysis
    # (Seedance), not the storyboard stage. Kept optional for backward compatibility
    # with older stored clips and manual/CSV-imported prompts.
    videoPrompt: str = ""
    videoApi: str = "Grok"
    soraVideoPrompt: str = ""
    veoVideoPrompt: str = ""
    videoPromptA: str = ""
    videoPromptB: str = ""
    videoPromptC: str = ""
    videoPromptD: str = ""
    cameraTechnique: str = ""
    emotionIntensity: int = 0
    pixAiPrompt: str = ""
    backgroundPrompt: str
    backgroundId: str
    dialogue: str
    dialogueEn: str
    # #938: glossary ID of who speaks `dialogue`; glossary IDs left in the TTS-read text
    # fields, per field, absent when clean (warn-only).
    speaker: str | None = None
    glossaryIdLeaks: dict[str, list[str]] | None = None
    narration: str = ""
    narrationEn: str = ""
    sfx: str
    sfxEn: str
    bgm: str
    bgmEn: str
    length: str
    accumulatedTime: str
    trailerScriptKo: str = ""
    trailerScriptEn: str = ""
    referenceImageIndex: int = 0
    refFileName: str = ""
    pixAiPrompt: str = ""
    facePresent: bool | None = None
    storyDetailKo: str = ""
    storyGroupLabel: str = ""
    storyGroupSize: int | None = None
    patternBeat: str | None = None        # e.g. 'consequence_shown_first'
    patternBeatIndex: int | None = None   # ordinal within the scene's sequence
    directionRuleIds: list[str] | None = None  # e.g. ['S-04'] — rule trace (#813 3/3)
    cameraComposition: dict | None = None  # Structured per-panel camera composition (I2V)


class StoryboardScene(BaseModel):
    """A single scene in the storyboard."""

    sceneTitle: str
    clips: list[StoryboardClip]


class StoryboardVoicePrompt(BaseModel):
    """Voice prompt for a character."""

    promptKo: str
    promptEn: str


class StoryboardCharacterIdSummary(BaseModel):
    """Character ID summary entry."""

    characterId: str
    description: str


class StoryboardJobStatusResponse(BaseModel):
    """Response model for storyboard job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    # Result
    scenes: list[StoryboardScene] | None = None
    voice_prompts: list[StoryboardVoicePrompt] | None = None
    character_id_summary: list[StoryboardCharacterIdSummary] | None = None
    genre: str | None = None
    scene_count: int | None = None
    clip_count: int | None = None
    qa_report: dict | None = None  # Non-blocking sequence-QA harness report (#280)
    prompt_engine_version: str | None = None  # Storyboard prompt-engine version, for A/B QA grouping (#281)
    # Error handling
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# I2V Storyboard Generation Job Models
# ============================================================================


class I2VStoryboardJobSubmitRequest(BaseModel):
    """Request model for submitting an I2V storyboard generation job."""

    project_id: str
    panel_urls: list[str]  # S3 URLs of panel images
    panel_labels: list[str]  # Labels for each panel
    camera_compositions: list[dict | None] = []  # Structured per-panel camera composition (same index as panel_urls)
    source_text: str = ""  # Optional context text
    target_duration: str = "03:00"  # Target duration (MM:SS format)
    # Conditions
    story_condition: str = ""
    image_condition: str = ""
    video_condition: str = ""
    sound_condition: str = ""
    # Guides
    image_guide: str = ""
    video_guide: str = ""
    # Additional instructions
    custom_instruction: str = ""
    background_instruction: str = ""
    negative_instruction: str = ""
    video_instruction: str = ""
    # API key
    api_key: str | None = None


# ============================================================================
# Storyboard Editor Job Models
# ============================================================================


class StoryboardEditorJobSubmitRequest(BaseModel):
    """Request model for submitting a storyboard editor job (generate or remix)."""

    project_id: str
    scene_index: int
    clip_index: int
    frame_type: Literal["start", "end"]  # A or B frame
    operation: Literal["generate", "remix"]
    prompt: str  # Image prompt (for generate) or unused (for remix)
    reference_image_url: str | None = None  # S3 URL of manga panel reference
    asset_image_urls: list[str] = []  # S3 URLs of asset reference images
    # Remix-specific fields
    original_image_url: str | None = None  # S3 URL of image to remix
    original_context: str = ""  # Original image prompt for context
    remix_prompt: str = ""  # Modification instructions
    aspect_ratio: Literal["1:1", "16:9", "9:16"] = "16:9"
    api_key: str | None = None


class StoryboardEditorJobStatusResponse(BaseModel):
    """Response model for storyboard editor job status queries."""

    job_id: str
    scene_index: int
    clip_index: int
    frame_type: str
    operation: str
    status: JobStatus
    progress: float = 0.0
    image_url: str | None = None
    s3_file_name: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Video Inpaint Job Models
# ============================================================================


class VideoInpaintSubmitRequest(BaseModel):
    """Request model for submitting a video inpainting (object insertion) job."""

    project_id: str
    video_gcs_uri: str | None = None  # gs://bucket/path/to/video.mp4 (required if s3_video_url absent)
    s3_video_url: str | None = None   # CloudFront/S3 URL alternative to video_gcs_uri
    mask_gcs_uri: str         # gs://bucket/path/to/mask.png  (white = insert area)
    prompt: str               # Text description of object to insert
    aspect_ratio: Literal["16:9", "9:16"] = "16:9"
    negative_prompt: str | None = None


class VideoInpaintJobStatusResponse(BaseModel):
    """Response model for video inpaint job status queries."""

    video_url: str | None = None
    s3_file_name: str | None = None
# Story Adaptation Job Models
# ============================================================================


class StoryAdaptationChainPart(BaseModel):
    """One queued part of a "generate all parts" run."""

    part_index: int
    text: str


class StoryAdaptationJobSubmitRequest(BaseModel):
    """Request model for submitting a story adaptation job."""

    project_id: str
    text: str  # Source story text
    part_index: int | None = None  # Which part of the story splitter
    genre_hint: str = ""
    target_duration: str = "5분"
    custom_instruction: str = ""
    adaptation_mode: str = "animation"  # "animation" or "trailer"
    location_entities: list[dict] = []  # [{id, name, description}] from ID Converter
    skip_rag: bool = False  # When True, bypasses ChromaDB RAG context injection (for A/B evaluation)
    persist_result: bool = True  # When False, worker skips writing canonical storyAdaptation/data doc (comparison run)
    cliffhanger_sentence: str | None = None  # #704: this part's cliffhanger (StorySplitterPart.cliffhangerSentence), episode-split path only
    # #702: series the episode belongs to. Only used to look up the frozen Series
    # Video Guide; absent series_id (or no guide) adapts exactly as before.
    series_id: str | None = None
    # #759: frontend ProjectType (e.g. "text-to-video", "webtoon-to-video"). Only used to
    # pick sourceSegmentId's format ("seg_{ep}_{para}" vs "ep{ep}_c{cut}") and
    # compressionNote's semantics (dropped narration vs cut-count). Absent defaults to the
    # web-novel form, matching every caller before this field existed.
    project_type: str | None = None
    api_key: str | None = None
    # Per-job override of the deploy-wide STORY_ADAPTATION_LLM_PROVIDER default.
    # Omitted/None uses the backend-configured provider, unchanged.
    llm_provider: Literal["gemini", "openai", "anthropic"] | None = None
    # "Generate all parts": parts to adapt one after another once this job completes,
    # with the same settings. Empty adapts this part only, as before.
    chain_parts: list[StoryAdaptationChainPart] = []


class AdaptedClip(CamelCompatModel):
    clip_index: int
    # Narrative
    action: str
    dialogue: str | None = None
    # #937: glossary ID of who speaks `dialogue`; the thinker of `internal_thought` is `focus_character`.
    speaker: str | None = None
    internal_thought: str | None = None
    # #937: glossary IDs left in dialogue / internalThought, per field; absent when clean (warn-only).
    glossary_id_leaks: dict[str, list[str]] | None = None
    emotional_beat: str
    # Characters
    characters_featured: list[str] = []
    character_emotions: dict[str, str] = {}
    focus_character: str | None = None
    # Cinematics
    shot_type: str
    camera_movement: str
    # #969: "pass_b" when Pass B planned shot_type / camera_movement; absent = Pass A placeholder.
    shot_plan_source: str | None = None
    transition_out: str
    # Visual direction
    color_palette: list[str] = []
    lighting_mood: str
    atmosphere: str
    # Production hints
    estimated_duration_seconds: float
    background_context: str | None = None
    prop_notes: str | None = None
    sound_design_hint: str | None = None
    # Per-clip causal narrative emitted by the stage-05 action-script pass.
    clip_narrative: str | None = None


class AdaptedScene(CamelCompatModel):
    """A single scene from story adaptation."""

    scene_title: str
    narrative_beat: str
    hook_type: str
    adaptation_action: str | None = None
    characters_featured: list[str] = []
    direction_archetype: str | None = None
    direction_style_mood: str | None = None
    cinematic_approach: str | None = None
    follows_reference_index: int | None = None
    scene_purpose: str | None = None
    # Layer 1 direction grammar (§4.2 spec)
    direction_goal: str | None = None          # 'shock' | 'tension' | 'emotion'
    direction_pattern_id: str | None = None    # e.g. 'S-04'
    direction_pattern_confidence: float | None = None
    direction_matched_triggers: list[str] | None = None
    # How directionGoal/directionPatternId were chosen: the LLM's raw answer, each
    # correction step (parse fallbacks, reasoning override), and the final source.
    # Built by app.core.story_reasoning.select_direction_pattern. None on older docs.
    direction_selection_trace: dict | None = None
    # B5a (#677) — curiosity/spoiler telemetry for the Gate 4 story-break judge.
    # Only populated when story_adaptation_open_question_fields_enabled is on; None on
    # every legacy document and whenever the model omitted the field.
    open_question_count: int | None = None
    spoiler_score: float | None = None
    # EVS new scene fields (#686/#691): free-text, optional. directing_intent feeds #687's
    # subject-split decision + storyboard composition; emotion is the scene-level emotional
    # flow, distinct from clip-level emotional_beat.
    directing_intent: str | None = None
    emotion: str | None = None
    # #704: beat array (spec §5.2). `str` tolerated for legacy docs written before
    # the array format (pre-#704) — the EVS projection normalizes either shape.
    action_script: str | list[str] | None = None
    # Episode Video Script scene-tier promotion (#686/#690). All optional, all inherited by
    # clips via the #643 pattern (app.core.production_context effective_* resolvers): the
    # clip's own field wins if present, else the scene's.
    movement: str | None = None       # clip cameraMovement overrides
    shot_transition: str | None = None  # clip transitionOut overrides
    sound_cue: str | None = None      # clip soundDesignHint overrides
    rhythm: str | None = None         # falls back to derive_pacing() when absent
    # Source-provenance fields (#759, A4 sheet). All optional — absent on documents
    # written before this landed.
    source_excerpt: str | None = None
    compression_note: str | None = None
    source_segment_id: str | None = None
    # #970: the location ID this scene is set in, and where it came from ("text" | "carried" |
    # "outside" | "none"). Only written when story_adaptation_place_continuity_enabled is on.
    place_id: str | None = None
    place_source: str | None = None
    clips: list[AdaptedClip] = []


class RagReference(CamelCompatModel):
    """RAG reference metadata for scene attribution. All fields optional since RAG metadata can be partial."""

    structure_slot: str | None = None
    adaptation_action: str | None = None
    hook_strength: int | None = None
    key_line: str | None = None
    transition_note: str | None = None
    mg_scene_type: str | None = None
    mg_direction: str | None = None
    hook_type_en: str | None = None
    hook_definition: str | None = None


class StoryAdaptationResult(CamelCompatModel):
    """Result of story adaptation."""

    adapted_scenes: list[AdaptedScene]
    genre: str
    # Global tier foundation (issue #635, epic #634) — frozen pass-0 values, project-wide.
    # Optional: absent on legacy docs generated before this field existed.
    tech_level: str | None = None
    visual_theme: str | None = None
    adaptation_notes: str
    estimated_total_duration: str
    character_summary: list[str]
    total_clip_count: int | None = None
    rag_references: list[RagReference] = []
    rag_skipped: bool = False
    # Episode Video Script §5.1 (#704) — top-level, not per-scene since Pass A produces
    # scenes. Optional: the action-script pass is fail-open.
    episode_goal: str | None = None
    emotion_curve: str | None = None
    episode_video_script: dict | None = None
    # Source-coverage report (#909): {status, coveredRatio, gaps, ...}. Absent on legacy docs.
    coverage: dict | None = None
    # Structural-reference lint on clip `action` (#927): {flaggedCount, clipCount, samples}.
    # Warn-only. Absent on legacy docs.
    action_lint: dict | None = None
    # Which LLM produced this result (#865). Optional: absent on legacy docs.
    llm_provider: str | None = None
    llm_model: str | None = None


class StoryAdaptationJobStatusResponse(BaseModel):
    """Response model for story adaptation job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    result: StoryAdaptationResult | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3ScriptJobSubmitRequest(BaseModel):
    """Request model for submitting an RC3 story-understanding + script job (#980)."""

    project_id: str
    part_index: int | None = None  # Story Splitter part the text came from, if any
    text: str  # Source text
    brief: dict  # RC3 brief (data/brief.example.json shape)
    # Same override Story Adaptation takes; "openai" is refused by the handler.
    llm_provider: Literal["gemini", "openai", "anthropic"] | None = None
    # Audit RC3-03: the applied story the page read the text from (idConverter/data.sourceRevision). The submit is
    # refused when it is no longer the applied one; absent from older pages, which are not checked.
    source_revision: str | None = None
    # Step 3 M1 H-1: the conversion the page names (the applied story's batchJobId, read when the run is asked for; a field
    # clients can write until blocker B). Only a selector: the server checks that it is a completed ID-converter batch of
    # this project with a well-formed recorded original, and takes everything else from that job's own document. Missing
    # or not usable, the submit goes ahead as before and the run is never bound (U3). A value that is not text counts as
    # missing, so it never refuses a submit.
    conversion_job_id: str | None = None

    @field_validator("conversion_job_id", mode="before")
    @classmethod
    def _conversion_job_id_text_or_none(cls, value: Any) -> str | None:
        return value if isinstance(value, str) else None


class Rc3ScriptJobStatusResponse(BaseModel):
    """Response model for RC3 script job status queries.

    The result is the run doc `projects/{projectId}/rc3Runs/{jobId}`, read by the
    frontend through Firestore; the job only reports progress.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3Editor(BaseModel):
    """Who made a script edit. The frontend proxy fills it from the session (#995 D10)."""

    id: str
    name: str


class Rc3ScriptEditRequest(BaseModel):
    """Edit one beat's text/speaker, or reset to the model's script (#995 D2).

    ``beat_id`` + ``text``/``speaker`` edits; ``reset="beat"`` needs ``beat_id``;
    ``reset="all"`` needs none. ``base_digest`` is the optimistic lock (D3).
    """

    project_id: str
    run_id: str
    base_digest: str
    beat_id: str | None = None
    text: str | None = None
    speaker: str | None = None
    reason: str | None = None
    # #1072: a correction category (app/core/rc3_corrections.py); checked and kept only with the switch on.
    category: str | None = None
    reset: Literal["beat", "all"] | None = None
    editor: Rc3Editor


class Rc3ScriptEditResponse(BaseModel):
    script_digest: str
    views: dict
    edits_appended: int


class Rc3DirectionEditRequest(BaseModel):
    """Edit one direction shot's fields/assets, or reset to the model's direction (#996 D2).

    ``fields`` may hold the seven text fields, ``acting`` and ``asset_ids``; the core
    refuses any other key with ``unknown_field``. ``reset="shot"`` needs ``shot_id``;
    ``reset="all"`` needs none. ``base_digest`` is the optimistic lock.
    """

    project_id: str
    run_id: str
    direction_id: str
    base_digest: str
    shot_id: str | None = None
    fields: dict[str, Any] | None = None
    reason: str | None = None
    reset: Literal["shot", "all", "keep"] | None = None
    editor: Rc3Editor


class Rc3DirectionEditResponse(BaseModel):
    direction_digest: str
    edits_appended: int


class Rc3StoryboardEditRequest(BaseModel):
    """Edit one frame's text, or reset to the model's storyboard (#997 D2).

    ``fields`` may hold ``start_state`` and ``visual_instruction``, and, where the frames show the
    Direction's own words, ``acting`` (one text per acting entry), ``exit_state`` and ``camera_movement``;
    the core refuses any other key with ``unknown_field``. ``reset="shot"`` needs ``shot_id``; ``reset="all"``
    needs none. ``base_digest`` is the optimistic lock.
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    base_digest: str
    shot_id: str | None = None
    fields: dict[str, Any] | None = None
    # The PD's Korean original per edited field, kept as a reading copy (#1010 D6). Optional.
    source_ko: dict[str, str | None] | None = None
    reason: str | None = None
    # Slice 6: "resync" checks one frame's words again against the approved records now (after the recompile, with the
    # render contract on) and, when they still fit, records the versions it was checked against.
    reset: Literal["shot", "all", "keep", "recompile", "resync"] | None = None
    # Stage 5 (rc4_picture_from_approved_enabled): the person was asked and said that the change moves nobody and no door.
    positions_stay: bool = False
    editor: Rc3Editor


class Rc3StoryboardEditResponse(BaseModel):
    storyboard_digest: str
    edits_appended: int


class Rc3StoryboardBindingRequest(BaseModel):
    """R0.3 (owner decisions D3, D4): repair one frame's background binding.

    ``use_scene_background`` replaces the frame's backgrounds with its scene's own; ``mark_no_background`` records
    that the shot has no background on purpose (``reason`` required) and drops any background it had. ``base_digest``
    is the optimistic lock.
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    base_digest: str
    shot_id: str
    action: Literal["use_scene_background", "mark_no_background"]
    reason: str | None = None
    editor: Rc3Editor


class Rc3ReviewContinueRequest(BaseModel):
    """Continue an RC3 direction, storyboard or video plan the model marked ``review``.

    ``storyboard_id`` is required for a storyboard or video plan, ``plan_id`` for a video plan.
    ``editor_name`` is shown on the record; the editor id is always the authenticated user.
    """

    kind: Literal["direction", "storyboard", "video"]
    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str | None = None
    plan_id: str | None = None
    editor_name: str | None = None
    reason: str


class Rc3ReviewContinueResponse(BaseModel):
    kind: str
    status: str
    queued_frames: list[str] = Field(default_factory=list)
    failed_frames: list[str] = Field(default_factory=list)


class Rc3AutoStart(BaseModel):
    """Marks a submit as the auto-start that follows a PD approval (#1023 S2).

    Absent = a manual submit, behaving exactly as before. The backend copies who approved
    from the upstream doc, never from this request.
    """

    trigger: Literal["script_approval", "direction_approval", "storyboard_approval"]


class Rc3DirectionJobSubmitRequest(BaseModel):
    """Request model for submitting an RC3 direction (03) job (#981)."""

    project_id: str
    run_id: str  # RC3 run whose script the PD approved
    auto: Rc3AutoStart | None = None  # set when the page starts this right after the approval
    # E-04b (S3-110): ``{reason, ids}``, a manual start past the readiness gate's stop with a written reason. Read only
    # while ``rc3_step3_planning_enabled`` is on (``app.core.rc3_step3_gate.override_errors`` checks it then); with the
    # switch off it is ignored, as any unknown field is today.
    step3_override: Any = None


class Rc3DirectionJobSubmitResponse(JobSubmitResponse):
    """E-04b (S3-110): a direction submit's answer. ``step3_gate`` is set only when the readiness gate ran (its switch
    on) and lists records that are not approved yet (a warning, or a stop overridden); the route leaves out a field
    that is None, so every other answer is exactly today's ``JobSubmitResponse``."""

    step3_gate: dict[str, Any] | None = None


class Rc3DirectionJobStatusResponse(BaseModel):
    """Response model for RC3 direction job status queries.

    The result is the direction doc
    `projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`, read by the frontend
    through Firestore; the job only reports progress.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3StoryboardJobSubmitRequest(BaseModel):
    """Request model for submitting an RC3 storyboard (05) job (#982)."""

    project_id: str
    run_id: str
    direction_id: str  # Direction the PD approved
    auto: Rc3AutoStart | None = None
    # Partial readiness: write the storyboard although some shots are held by the fact gate. The held shots stay held
    # (never drawn); with no shot passing the gate, nothing is written. Default: any held shot stops it, at no cost.
    continue_with_held: bool = False
    # G7 (audit 2026-12-19): the words of the project's chosen style, which only the page knows. Used for the keyframes
    # before the run's own style, as the sheets use it; left out when the project chose none.
    project_style: str | None = Field(default=None, max_length=2000)


class Rc3StoryboardJobStatusResponse(BaseModel):
    """Response model for RC3 storyboard job status queries.

    The result is the storyboard doc
    `projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{jobId}`,
    read by the frontend through Firestore; the job only reports progress.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3FrameJobSubmitRequest(BaseModel):
    """Request model for drawing (or redrawing) one RC3 shot's first frame (#982)."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    shot_id: str
    # Batch 3 sequential keyframes: when this frame is done, draw the next shot of its scene.
    chain: bool = False
    # Intent rc3-redraws-run-out-of-order: redraw this shot and then every later shot of its scene,
    # one after another, each from the frame before it, even when they are already drawn.
    redraw_following: bool = False
    # A first drawing (the start action and its chain): refused when the shot already has a picture, so it can only
    # ever draw a shot that has none. A redraw is always the person's own request for that shot.
    only_undrawn: bool = False


class Rc3FramesReadinessRequest(BaseModel):
    """Which shots of a storyboard can be drawn now, and what drawing them would cost. Reads only."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str


class Rc3FramesStartRequest(Rc3FramesReadinessRequest):
    """Draw the first frames of the shots the person confirmed, from the storyboard text they saw."""

    storyboard_digest: str | None = None
    shot_ids: list[str] = Field(min_length=1, max_length=500)


class Rc3FrameRestoreRequest(BaseModel):
    """Swap one earlier first frame back in for the current one (#1019 S5).

    ``image_key`` is the history entry to restore; ``base_image_key`` is the frame's
    ``imageKey`` as the page saw it (the optimistic lock).
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    shot_id: str
    image_key: str
    base_image_key: str


class Rc3FrameFactsAcceptRequest(BaseModel):
    """Fact authority, Slice 5: the owner accepts a keyframe that failed its hard fact checks and waits for them
    (``visualFacts.status`` ``owner_review``), as it is, with a reason. ``image_key`` is the picture as the page saw it
    (the optimistic lock): a picture drawn since is never accepted by this."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    shot_id: str = Field(min_length=1, max_length=128)
    image_key: str = Field(min_length=1, max_length=1024)
    reason: str = Field(min_length=1, max_length=500)


class Rc3FrameRestoreResponse(BaseModel):
    """The restored frame's image key (#1019)."""

    image_key: str


class Rc3FrameJobStatusResponse(BaseModel):
    """Response model for RC3 frame job status queries.

    The result is the frame doc `.../storyboards/{storyboardId}/frames/{shotId}`.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    shot_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3VideoRequestJobSubmitRequest(BaseModel):
    """Request model for building an RC3 generation plan and running 06 on it (#983)."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str  # Storyboard whose frames the PD approved
    budget_usd: float  # Hard cap on the plan's recorded clip cost
    auto: Rc3AutoStart | None = None


class Rc3PlanBudgetRequest(BaseModel):
    """Change the cost limit of a video plan that exists (step 6 check, 2026-12-18).

    A clip stopped at the limit could only go on in a new plan. This changes the number alone: nothing is made, and
    every clip still asks first.
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    budget_usd: float = Field(gt=0, le=10_000, allow_inf_nan=False)


class Rc3PromptEditRequest(BaseModel):
    """Edit one shot's video prompt, or reset to the model's (#998 D2).

    ``shot_id`` + ``prompt`` edits; ``reset="shot"`` needs ``shot_id``; ``reset="all"`` needs
    none; ``reset="keep"`` (#1026 S5) needs ``shot_id`` and keeps that shot's prompt as it is,
    clearing its "frame text changed" note. ``base_revision`` is the optimistic lock on the plan's ``promptRevision`` (D4).
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    base_revision: int
    shot_id: str | None = None
    prompt: str | None = None
    # The PD's Korean original of the edited prompt, kept as a reading copy (#1010 D6). Optional.
    source_ko: str | None = None
    reason: str | None = None
    reset: Literal["shot", "all", "keep"] | None = None
    editor: Rc3Editor


class Rc3PromptEditResponse(BaseModel):
    prompt_revision: int
    edits_appended: int


class Rc3VideoRequestJobStatusResponse(BaseModel):
    """Response model for RC3 video request (06) job status queries.

    The result is the plan doc
    `.../storyboards/{storyboardId}/videoPlans/{jobId}`, read by the frontend through Firestore.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3ClipJobSubmitRequest(BaseModel):
    """Request model for generating (or redoing) one RC3 shot's silent clip (#983).

    ``chain`` queues every not-yet-done shot of the plan from ``shot_id`` on and makes each
    clip job start the next queued shot when it ends (Generate); without it only this shot runs
    (Redo).
    """

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    shot_id: str
    chain: bool = False
    # Batch 9: a job a lane filler starts for an already queued (claimed) shot. It queues no
    # other shot, so a lane never re-queues a shot that failed elsewhere in the plan.
    lane: bool = False
    # Audio V5: voice the finished clip's line again onto its stored raw render (no Seedance).
    revoice: bool = False
    revoice_reason: str | None = None
    # Audit P0.1: "silent_draft" is the PD's explicit choice to render without voice when the voice
    # provider is not ready; it is recorded on the plan (and later on the cut). None keeps the
    # plan's current mode.
    audio_mode: Literal["voiced", "silent_draft"] | None = None


class Rc3TimelineEditEntry(BaseModel):
    """One entry of the PD's Step 7 timeline, as the page stores it (camelCase, as on the plan doc)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    shotId: str = Field(min_length=1, max_length=200)  # noqa: N815 (the plan doc's own field names)
    videoKey: str = Field(min_length=1, max_length=1000)  # noqa: N815
    trimIn: float = Field(ge=0, le=3600)  # noqa: N815
    trimOut: float = Field(ge=0, le=3600)  # noqa: N815
    playbackRate: float | None = Field(default=None, gt=0, le=8)  # noqa: N815
    volume: float | None = Field(default=None, ge=0, le=4)
    fadeIn: float | None = Field(default=None, ge=0, le=60)  # noqa: N815
    fadeOut: float | None = Field(default=None, ge=0, le=60)  # noqa: N815
    musicMuted: bool | None = None  # noqa: N815

    @model_validator(mode="after")
    def _trim_order(self) -> "Rc3TimelineEditEntry":
        if self.trimOut < self.trimIn:
            raise ValueError("trimOut is before trimIn")
        return self


class Rc3TimelineEditShot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shotId: str = Field(min_length=1, max_length=200)  # noqa: N815
    videoKey: str = Field(min_length=1, max_length=1000)  # noqa: N815


class Rc3TimelineEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    entries: list[Rc3TimelineEditEntry] = Field(max_length=240)  # 60 clips (RC3_CUT_MAX_CLIPS), each split or copied
    shots: list[Rc3TimelineEditShot] = Field(max_length=240)  # 60 clips (RC3_CUT_MAX_CLIPS), each split or copied


class Rc3TimelineSaveRequest(BaseModel):
    """Handoff P1 (persistence): the PD's Step 7 timeline, saved by the backend. The page cannot write it itself: the
    Firestore rules let a page change only a few named fields of a video plan, and ``timelineEdit`` is not one."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    timeline_edit: Rc3TimelineEdit | None = None
    # Handoff open item: the PD's choice to burn captions into the export (on unless turned off), kept on the plan.
    captions_enabled: bool | None = None

    @model_validator(mode="after")
    def _something_to_save(self) -> "Rc3TimelineSaveRequest":
        if self.timeline_edit is None and self.captions_enabled is None:
            raise ValueError("Give timeline_edit, captions_enabled or both")
        return self


class Rc3CutAcceptRequest(BaseModel):
    """Audit P0.4: the PD accepts a cut the export check blocked, as the project's final video."""

    reason: str = Field(min_length=10, max_length=500)


class Rc3ClipJobStatusResponse(BaseModel):
    """Response model for RC3 clip job status queries.

    The result is the clip doc `.../videoPlans/{planId}/clips/{shotId}`.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    shot_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# Same as video_cut.MAX_CLIPS: a cut over one render graph is rendered in groups and joined.
RC3_CUT_MAX_CLIPS = 60
RC3_CUT_MAX_CUES = 50
RC3_CUT_MAX_CUE_CHARS = 500
# Keeps the job doc well under Firestore's 1 MiB limit.
RC3_CUT_MAX_CAPTION_CHARS = 20000


class Rc3CutCue(BaseModel):
    """One caption line in the clip's source-video seconds (before trim and rate)."""

    start_sec: float
    end_sec: float
    text: str = Field(max_length=RC3_CUT_MAX_CUE_CHARS)


class Rc3CutClip(BaseModel):
    """One entry of the cut, in timeline order. ``video_key`` is checked against the clip doc.

    A shot may have several entries (a split clip's halves, a copy), each with its own trim; all of
    them name the same draw (``rc3_cut_clips_refusal``).
    """

    shot_id: str
    video_key: str
    trim_in: float | None = None
    trim_out: float | None = None
    playback_rate: float | None = None
    volume: float | None = None
    fade_in: float | None = None
    fade_out: float | None = None
    caption: str | None = Field(default=None, max_length=RC3_CUT_MAX_CUE_CHARS)
    caption_cues: list[Rc3CutCue] = Field(default_factory=list, max_length=RC3_CUT_MAX_CUES)


class Rc3CutMusic(BaseModel):
    """The music bed for a cut (#1044 D10): a track id (never a URL) and the muted clips."""

    track_id: str
    muted_shot_ids: list[str] = Field(default_factory=list, max_length=RC3_CUT_MAX_CLIPS)


class Rc3CutJobSubmitRequest(BaseModel):
    """Request model for exporting one RC3 plan's clips as a single video (#1017 D13)."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    clips: list[Rc3CutClip] = Field(min_length=1, max_length=RC3_CUT_MAX_CLIPS)
    captions_enabled: bool = True
    export_options: dict | None = None
    music: Rc3CutMusic | None = None

    @model_validator(mode="after")
    def _caption_total(self) -> "Rc3CutJobSubmitRequest":
        total = sum(
            len(c.caption or "") + sum(len(cue.text) for cue in c.caption_cues)
            for c in self.clips
        )
        if total > RC3_CUT_MAX_CAPTION_CHARS:
            raise ValueError(f"Caption text is limited to {RC3_CUT_MAX_CAPTION_CHARS} characters")
        return self


class Rc3CutJobStatusResponse(BaseModel):
    """Response model for RC3 cut job status queries.

    The result is the cut doc `.../videoPlans/{planId}/cuts/{jobId}`.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


RC3_MUSIC_MIN_SEC = 10.0
RC3_MUSIC_MAX_SEC = 180.0


class Rc3MusicShot(BaseModel):
    """One clip of the timeline a track is made for: its shot and how long it is on screen."""

    shot_id: str = Field(min_length=1, max_length=200)
    sec: float = Field(gt=0, le=RC3_MUSIC_MAX_SEC)


class Rc3MusicJobSubmitRequest(BaseModel):
    """Request model for making one RC3 music track for a plan's timeline (#1044 D2)."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    # The timeline's current length. Over the cut limit is refused; the handler rounds up and
    # raises anything under RC3_MUSIC_MIN_SEC.
    length_sec: float = Field(gt=0, le=RC3_MUSIC_MAX_SEC)
    shots: list[Rc3MusicShot] | None = Field(default=None, max_length=500)


_DOC_ID = r"^[A-Za-z0-9_-]{1,128}$"


class Rc3FinishedVideoJobSubmitRequest(BaseModel):
    """Request model for finding the cuts of a finished video uploaded for one direction (#1186)."""

    project_id: str
    run_id: str = Field(pattern=_DOC_ID)  # one path segment each
    direction_id: str = Field(pattern=_DOC_ID)
    s3_video_url: str = Field(min_length=1, max_length=2000)


class Rc3FinishedVideoCutsRequest(BaseModel):
    """The cuts a person fixed (#1186 D14). ``app.core.finished_video.check_cuts`` checks them against the shots."""

    project_id: str
    run_id: str = Field(pattern=_DOC_ID)  # one path segment each
    direction_id: str = Field(pattern=_DOC_ID)
    job_id: str  # of the video being edited; another one means it was replaced
    cuts: list[float] = Field(max_length=500)
    guessed_cuts: list[float] = Field(default_factory=list, max_length=500)
    picks: dict[str, Annotated[float, Field(ge=0, le=1)]] | None = Field(default=None, max_length=500)


class Rc3MusicJobStatusResponse(BaseModel):
    """Response model for RC3 music job status queries.

    The result is the track doc `.../videoPlans/{planId}/musicTracks/{jobId}`.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class Rc3SemanticReviewJobSubmitRequest(BaseModel):
    """Request model for starting one RC3 meaning review by hand (#1059 D8)."""

    project_id: str
    run_id: str
    # The script the page shows; refused when the run's script is another one.
    script_digest: str


class Rc3SemanticReviewJobStatusResponse(BaseModel):
    """Response model for RC3 semantic review job status queries.

    The result is the review doc `projects/{projectId}/rc3Runs/{runId}/semanticReviews/{jobId}`.
    """

    job_id: str
    status: JobStatus
    progress: float = 0.0
    run_id: str
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class VideoInpaintSignedUrlRequest(BaseModel):
    """Request model for generating a GCS signed upload URL."""

    project_id: str
    file_name: str        # e.g. "video.mp4" or "mask.png"
    content_type: str     # e.g. "video/mp4" or "image/png"
    file_type: Literal["video", "mask"]


class VideoInpaintSignedUrlResponse(BaseModel):
    """Response model with a signed GCS upload URL."""

    signed_url: str
    gcs_uri: str
# ============================================================================
# Direction Analysis Job Models
# ============================================================================


class DirectionAnalysisJobSubmitRequest(BaseModel):
    """Request model for submitting a direction analysis job."""

    project_id: str
    part_index: int | None = None  # Which storyboard part to analyze
    skip_rag: bool = False  # When True, bypasses ChromaDB RAG context injection (for A/B evaluation)
    api_key: str | None = None


class DirectionAnalysis(BaseModel):
    """Direction analysis for a single clip."""

    archetype_category: str  # 'action' | 'general' | 'dialogue'
    scene_archetype: str     # One of 9 archetypes
    style_mood: str
    dynamic_description_a: str
    dynamic_description_b: str
    dynamic_description_c: str
    dynamic_description_d: str
    static_description: str
    audio_notes: str | None = None


class DirectionAnalysisJobStatusResponse(BaseModel):
    """Response model for direction analysis job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    clips_count: int | None = None
    completed_count: int | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Webtoon Bubble Detect Job Models
# ============================================================================


class WebtoonBubbleDetectRequest(BaseModel):
    """Request model for submitting a webtoon bubble detection job."""

    project_id: str
    page_index: int
    page_image_ref: str  # S3 key/URL of the full manga page
    panel_bboxes: list[dict]  # [{x, y, w, h}] in page pixels, one per panel
    session_id: str | None = None
    api_key: str | None = None


class WebtoonBubbleDetectResponse(BaseModel):
    """Response model after submitting a webtoon bubble detect job."""

    job_id: str
    status: JobStatus


class BubbleItem(BaseModel):
    """A single detected speech/thought bubble on a manga page."""

    id: str
    owner_panel_index: int  # Index into panel_bboxes
    bbox_on_page: dict      # {x, y, w, h} in page pixels
    bbox_on_panel: dict     # {x, y, w, h} relative to panel origin
    text: str               # OCR text inside bubble
    image_ref: str          # S3 key of the cropped bubble PNG


class WebtoonBubbleDetectResult(BaseModel):
    """Result of a webtoon bubble detection job."""

    bubbles: list[BubbleItem]


class WebtoonBubbleDetectStatusResponse(BaseModel):
    """Response model for webtoon bubble detect job status queries."""

    job_id: str
    page_index: int
    status: JobStatus
    progress: float = 0.0
    result: WebtoonBubbleDetectResult | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Webtoon Panel Reframe Job Models
# ============================================================================


class WebtoonPanelRequest(BaseModel):
    """Request model for submitting a webtoon panel reframe job."""

    project_id: str
    panel_image_ref: str  # S3 key of the colorized panel image
    page_index: int
    panel_index: int
    target_width: int  # Target pixel width for webtoon format (e.g. 800)
    target_aspect_ratio: float  # Target height/width ratio (e.g. 0.75)
    reserved_regions: list[dict] = []  # Bubble bboxes [{x, y, w, h}] from bubble detect job
    style_prompt: str | None = None  # Optional style guidance for reframe
    previous_reframed_ref: str | None = None  # S3 key of a prior reframe for style consistency
    session_id: str | None = None
    api_key: str | None = None
    is_nsfw: bool = False


class WebtoonPanelResponse(BaseModel):
    """Response model after submitting a webtoon panel reframe job."""

    job_id: str
    status: JobStatus


class WebtoonPanelResult(BaseModel):
    """Result of a completed webtoon panel reframe job."""

    reframed_image_ref: str  # S3 key of the output reframed image


class WebtoonPanelStatusResponse(BaseModel):
    """Response model for webtoon panel reframe job status queries."""

    job_id: str
    page_index: int
    panel_index: int
    status: JobStatus
    progress: float = 0.0
    reframed_image_ref: str | None = None  # S3 key of the completed output
    image_url: str | None = None  # CloudFront URL of the completed output
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Video Splitter Job Models
# ============================================================================


class AudioMode(str, Enum):
    """Audio extraction mode for video splitter."""

    ORIGINAL = "original"
    SEEDANCE = "seedance"


class ShotSegment(BaseModel):
    """A single shot segment from video splitter output."""

    shot_index: int
    segment_index: int
    start_sec: float
    end_sec: float
    duration: float
    s3_clip_url: str


class VideoSplitterJobSubmitRequest(BaseModel):
    """Request model for submitting a video splitter job."""

    project_id: str
    s3_video_url: str
    aspect_ratio: str
    audio_mode: AudioMode = AudioMode.ORIGINAL
    style_prompt: str | None = None  # Scene-level style guidance for restyle
    api_key: str | None = None  # Custom API key (optional)


class VideoSplitterJobStatusResponse(BaseModel):
    """Response model for video splitter job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    shots: list[ShotSegment] | None = None
    audio_url: str | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


# ============================================================================
# Video Restyle Job Models
# ============================================================================


class VideoRestyleJobSubmitRequest(BaseModel):
    """Request model for submitting a video restyle (style-transfer) job."""

    project_id: str
    shot_index: int
    segment_index: int
    reference_video_url: str
    reference_audio_url: str | None = None
    style_prompt: str
    audio_mode: AudioMode = AudioMode.ORIGINAL
    duration: int = 5
    aspect_ratio: str = "16:9"
    model_override: str | None = None
    parent_assemble_id: str | None = None
    api_key: str | None = None


# Alias for video restyle status — same shape as the base video job response
VideoJobStatusResponse = JobStatusResponse


class VideoAssembleJobSubmitRequest(BaseModel):
    """Request model for submitting a video assemble job."""

    project_id: str
    restyle_job_ids: list[str]
    audio_url: str | None = None      # S3 URL of extracted original audio (Route A)
    audio_mode: AudioMode = AudioMode.ORIGINAL
    aspect_ratio: str = "16:9"


class VideoAssembleJobStatusResponse(BaseModel):
    """Response model for video assemble job status."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    assembled_video_url: str | None = None
    restyle_job_ids: list[str] = []
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AudioExportClip(BaseModel):
    """One clip in an audio export job.

    Field names are camelCase to match the frontend payload shape that the
    Next.js export route already sends (#795).
    """

    sceneIndex: int
    clipIndex: int
    videoS3FileName: str
    voiceId: str
    # Dialogue text already resolved to the requested language by the frontend
    # (ClipDocument stores authored Korean in `dialogue`, English in `dialogueEn`).
    dialogue: str | None = None


class AudioExportJobSubmitRequest(BaseModel):
    """Request model for submitting an audio export job."""

    project_id: str
    clips: list[AudioExportClip]
    # Which dialogue column the clips were resolved from; recorded for logging
    # and so a future per-language model choice has the information it needs.
    dialogue_language: Literal["en", "ko"] = "en"
    api_key: str | None = None  # ElevenLabs key override; falls back to settings


class AudioExportJobStatusResponse(BaseModel):
    """Response model for audio export job status."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    audio_export_url: str | None = None
    clip_count: int = 0
    completed_count: int = 0
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime


class AudioEmbedJobSubmitRequest(CamelCompatModel):
    """Request model for submitting a single-clip audio embed job (#801).

    Auto-triggered by the frontend the moment a clip's video generation
    completes — accepts a content hash of dialogue+voiceId so an unchanged
    clip regen can reuse the previously synthesized audio instead of
    re-hitting ElevenLabs.
    """

    project_id: str
    scene_index: int
    clip_index: int
    variant: Literal["A", "B", "C", "D"]
    video_s3_file_name: str | None = None  # required unless prewarm_only
    dialogue: str
    voice_id: str
    dialogue_hash: str
    cached_audio_s3_key: str | None = None
    api_key: str | None = None  # ElevenLabs key override; falls back to settings
    # #800: fire TTS synth alone (no video, no mux) the moment dialogue/voiceId
    # are known, concurrently with video generation.
    prewarm_only: bool = False


class AudioEmbedJobStatusResponse(BaseModel):
    """Response model for audio embed job status."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    scene_index: int
    clip_index: int
    variant: Literal["A", "B", "C", "D"]
    muxed_s3_file_name: str | None = None
    dialogue_audio_s3_key: str | None = None
    dialogue_hash: str | None = None
    cache_hit: bool = False
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    completed_at: datetime | None = None


class AudioTtsPreviewRequest(BaseModel):
    """Request model for a single-clip TTS preview (no job document)."""

    project_id: str
    scene_index: int
    clip_index: int
    text: str
    voice_id: str
    api_key: str | None = None  # ElevenLabs key override; falls back to settings


class AudioTtsPreviewResponse(BaseModel):
    """Response model for a single-clip TTS preview."""

    s3_file_name: str
    audio_url: str
    character_count: int


class HumanReviewSubmitRequest(BaseModel):
    """Request model for submitting a human QA review decision (#682)."""

    job_id: str
    gate: str
    decision: Literal["released", "regenerate_requested", "acknowledged"]
    reviewer_note: str | None = None


class HumanReviewResponse(BaseModel):
    """Response model for a submitted human QA review decision (#682)."""

    job_id: str
    gate: str
    decision: str
    reviewed_at: str


class RegeneratePreviewRequest(BaseModel):
    """Request model for a regenerate cost/eligibility preview (#696)."""

    job_id: str
    gate: str


class RegeneratePreviewResponse(BaseModel):
    """Preview shown before a human confirms 'Request regenerate' (#696).

    No side effects — read-only. `eligible=False` means the confirm button
    should stay disabled; `reason` explains why (unsupported gate, in-flight
    regen already running, attempt cap hit).
    """

    job_id: str
    gate: str
    eligible: bool
    reason: str | None = None
    estimated_cost_usd: float
    cost_is_estimate: bool = True
    attempt_number: int
    max_attempts: int


class RegenerateRequest(BaseModel):
    """Request model to actually enqueue a regeneration re-run (#696)."""

    job_id: str
    gate: str


class RegenerateResponse(BaseModel):
    """Response model after a regeneration job has been enqueued (#696)."""

    job_id: str
    gate: str
    regeneration_job_id: str
    regeneration_job_type: str
    attempt_number: int
    requested_at: str


class PromoteRegenerationRequest(BaseModel):
    """Request model to promote a completed gate4 regeneration (#696)."""

    job_id: str
    gate: str


class PromoteRegenerationResponse(BaseModel):
    """Response model after a regeneration result has been promoted (#696)."""

    job_id: str
    gate: str
    regeneration_job_id: str
    part_index: int
    promoted_at: str


# ============================================================================
# Production Template Models
# ============================================================================


class TemplateSlot(BaseModel):
    """A single beat/slot in a production template."""

    order: int
    structure_slot: str
    mg_id: str
    hook_id: str
    target_hook_strength: int
    shot_type: str
    angle: str
    movement: str
    technique: str
    color_hex: str
    notes: str = ""


class ProductionTemplate(BaseModel):
    """Genre-specific episode skeleton stored in production_templates/{genre}."""

    genre: str
    version: int
    updated_by: str = Field(alias="updatedBy", default="seed_import")
    slots: list[TemplateSlot]

    model_config = ConfigDict(populate_by_name=True)


# ============================================================================
# Series Video Guide (#702, spec Part A)
# ============================================================================


class SeriesVideoGuide(BaseModel):
    """A.1 schema — the series' frozen directing identity."""

    seriesId: str
    seriesTitle: str = ""
    genre: str = ""
    directingPhilosophy: str = ""
    worldTone: str = ""
    recurringVisualMotifs: list[str] = []
    characterDirectingNotes: dict[str, str] = {}
    prohibitions: list[str] = []
    version: int = 1


class SeriesVideoGuideRegenerateRequest(BaseModel):
    """Explicit regeneration request (A.5) — never silently overwrites; the
    caller must call this route intentionally."""

    series_id: str
    project_id: str
    genre_hint: str | None = None
    api_key: str | None = None


class SeriesVideoGuideRegenerateResponse(BaseModel):
    """The freshly regenerated + frozen guide, with its bumped version."""

    guide: SeriesVideoGuide
    previous_version: int | None = None


class SeriesVideoGuideResponse(BaseModel):
    """Read response for the Video Script view (spec §3.5).

    `guide` is None when the series has no frozen guide — the default state
    while `SERIES_VIDEO_GUIDE_ENABLED` is OFF. §3.5: "Missing guide -> omit the
    section entirely", so this is a normal 200 with a null body, not a 404.
    """

    guide: SeriesVideoGuide | None = None


class SeriesVideoGuideUpdateRequest(BaseModel):
    """Manual edit of the frozen guide from the Video Script view (A.4).

    Every field is optional; omitted fields keep their current value, so the
    view can PATCH just the paragraph the user touched. Only the human-authored
    fields are editable — `seriesId` and `version` are owned by the server.
    """

    series_id: str
    seriesTitle: str | None = None
    genre: str | None = None
    directingPhilosophy: str | None = None
    worldTone: str | None = None
    recurringVisualMotifs: list[str] | None = None
    characterDirectingNotes: dict[str, str] | None = None
    prohibitions: list[str] | None = None


# ============================================================================
# GPU Eval Job Models (#868, WP2 of the AWS GPU eval lane)
# ============================================================================


class GpuEvalJobSubmitRequest(BaseModel):
    """Request model for submitting a GPU evaluator job.

    Chained server-side by the pipeline handler that owns the completed job
    (e.g. the video-generation handler, mirroring how the storyboard handler
    kicks DirectionAnalysis) — the frontend never calls this directly. `payload`
    is opaque here; each evaluator (WP5 VLM intent check, WP7 revision check, ...)
    defines and validates its own shape.
    """

    project_id: str
    source_job_id: str  # The job whose output this evaluates
    evaluator: str  # Evaluator/gate name, e.g. "noop"
    payload: dict = {}

    # One verdict doc exists per (source job, evaluator) — `eval_scores/judge_{gate}` —
    # and a human reviewer's decision joins to it by that same pair
    # (`human_review/{gate}`, see `judge_rollup`). So a second evaluation of the same pair
    # does not add a data point, it REPLACES one, and if the first was already reviewed the
    # decision silently transfers to a verdict nobody judged. That corrupts the only number
    # gating an evaluator's promotion (#870's false-positive rate).
    #
    # Submitting a duplicate is therefore rejected rather than deduplicated silently. Set
    # this to re-evaluate deliberately: the superseded verdict is archived rather than
    # destroyed (see `write_judge_verdict`), but the replacement is still yours to own.
    replace_existing: bool = False


class GpuEvalJobStatusResponse(BaseModel):
    """Response model for GPU evaluator job status queries."""

    job_id: str
    status: JobStatus
    progress: float = 0.0
    verdict: dict | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
