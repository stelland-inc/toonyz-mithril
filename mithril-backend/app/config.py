"""Application configuration using Pydantic Settings."""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# RC4 SA-P4 P4-C-7b (owner decision B2; spec F7): the switches the verified v4 staging path needs. Without the workflow
# contract, approval would not read the STATE_REVIEW codes; without the v2 readers, no stamped graph could be read.
V4_STAGING_PREREQUISITES = (
    "rc3_scene_graph_enabled",
    "rc3_constrained_staging_enabled",
    "rc3_state_v2_readers_enabled",
)


def _warn_blocking_rules_without_v4(settings: "Settings") -> None:
    """SC-2 (review SC2-R-L2): the blocking prompt rules act on the v4 staging path only. On without it, they do nothing;
    said once at startup, so the setting is never mistaken for one that works."""
    if settings.rc3_blocking_prompt_enabled and not settings.rc3_constrained_staging_v4_enabled:
        logging.getLogger(__name__).warning(
            "rc3_blocking_prompt_enabled is on but rc3_constrained_staging_v4_enabled is off: the blocking prompt rules "
            "act on the v4 staging path only, so nothing changes")
    if settings.rc3_staging_first_picture_enabled and not settings.rc3_constrained_staging_v4_enabled:
        logging.getLogger(__name__).warning(
            "rc3_staging_first_picture_enabled is on but rc3_constrained_staging_v4_enabled is off: it acts on the v4 "
            "staging path only, so nothing changes")


def _refuse_v4_staging_without_its_prerequisites(settings: "Settings") -> None:
    """Refuse the settings (at startup, before any direction runs) when v4 staging is on without every prerequisite."""
    if not settings.rc3_constrained_staging_v4_enabled:
        return
    missing = [name for name in V4_STAGING_PREREQUISITES if not getattr(settings, name)]
    if missing:
        raise ValueError(f"rc3_constrained_staging_v4_enabled needs {', '.join(missing)} on")


def _refuse_candidates_outside_sandbox(settings: "Settings") -> None:
    """#1077 S3/P1: refuse the settings (at startup, in every process that builds them) when RC3 candidates are on and the
    process isn't the Sandbox. Production cannot have the switch on at all."""
    if not settings.rc3_candidates_enabled:
        return
    from app.core.app_environment import evidence_against_sandbox, is_sandbox

    if not is_sandbox(settings):
        against = "; ".join(evidence_against_sandbox(settings)) or "the sandbox guard did not confirm this process"
        raise ValueError(f"rc3_candidates_enabled is on, but this process is not the Sandbox ({against})")


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("id_converter_chunk_thinking_budget", mode="before")
    @classmethod
    def _empty_thinking_budget_is_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @model_validator(mode="after")
    def _apply_rc3_quality_profile(self):
        from app.core.rc3_profiles import apply_profile

        apply_profile(self)
        # RC4 SA-P4 P4-C-7b (owner decision B2): checked after the profile, so the profile's switches count.
        _refuse_v4_staging_without_its_prerequisites(self)
        _warn_blocking_rules_without_v4(self)
        _refuse_candidates_outside_sandbox(self)
        return self

    # What this environment calls itself (app/core/app_environment.py). The compose files set it: "development" locally
    # and on the sandbox stack, "production" in docker-compose.prod.yml. A label: no feature turns on by it, and only
    # "production" is read, as evidence that this is not the Sandbox. An unknown value is refused at startup.
    app_environment: Literal["", "development", "production"] = ""

    @field_validator("app_environment", mode="before")
    @classmethod
    def _plain_app_environment(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    # Redis
    redis_url: str = "redis://localhost:6379"

    # Firebase
    firebase_project_id: str = ""
    firebase_service_account_json: str = ""
    # google-cloud-firestore reads this straight from os.environ at client-construction
    # time, not through Settings -- pydantic-settings loading it from .env into this
    # field does NOT make it visible to the SDK by itself. main.py's lifespan startup
    # hook copies it into os.environ explicitly (safe: get_db() constructs the client
    # lazily on first real use, which always happens after startup completes).
    firestore_emulator_host: str = ""

    # AWS S3
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    # This is the BUCKET's region, not the region any given process runs in (#868
    # amendment deploy note). The GPU eval box lives in us-east-2; its .env must still
    # set AWS_REGION=ap-northeast-2 here, or every S3 call from that box fails or
    # redirects. Do not "fix" this to match wherever the box happens to be.
    aws_region: str = "ap-northeast-2"
    videos_bucket: str = ""
    pictures_bucket: str = ""  # Separate bucket for images (characters, backgrounds, props)
    cloudfront_domain: str = ""

    # Provider API Keys (fallback)
    sora_api_key: str = ""
    gemini_api_key: str = ""
    xai_api_key: str = ""       # xAI API key (grok panel image generation)
    xai_video_api_key: str = ""  # xAI API key (grok video generation)
    modelslab_api_key: str = ""  # ModelsLab API key (z-image-turbo)
    worldlabs_api_key: str = ""  # WorldLabs API key (3D world generation)
    pixai_api_key: str = ""      # PixAI API key (style converter)
    krea_api_key: str = ""       # Krea AI API key (krea style converter)
    wavespeed_api_key: str = ""  # WaveSpeed API key (GPT-Image-2-Edit)
    ark_api_key: str = ""        # ByteDance Ark API key (Seedance video generation)
    elevenlabs_api_key: str = ""  # ElevenLabs API key (dialogue TTS, #793/#795)

    # ElevenLabs TTS tuning, set from our Creator tier (verified 2026-08-21).
    # Creator: $22/mo for 121k credits, 5 concurrent requests. eleven_multilingual_v2
    # bills 1 credit per text character, so 22 / 121_000 = $0.000182 per character.
    # Both stay env-overridable so a tier change is a config edit, not a deploy.
    elevenlabs_max_concurrent: int = 5
    elevenlabs_cost_per_char: float = 0.000182

    # Per-stage text LLM provider selection (backend-only, see #585).
    # Provider IDs resolve via app.providers.llm.get_llm_provider.
    storyboard_llm_provider: str = "gemini"
    storyboard_llm_model: str = "gemini-3.8-flash"
    story_splitter_llm_provider: str = "gemini"
    story_splitter_llm_model: str = "gemini-3.8-flash"
    story_adaptation_llm_provider: str = "gemini"
    story_adaptation_llm_model: str = "gemini-3.8-flash"
    story_adaptation_reasoning_llm_model: str = "gemini-3.5-flash-lite"
    direction_analysis_llm_provider: str = "gemini"
    direction_analysis_llm_model: str = "gemini-3.8-flash"
    id_converter_llm_provider: str = "gemini"
    id_converter_llm_model: str = "gemini-3.5-flash-lite"
    # #897: Gemini thinking budget for the chunk-tagging call only (glossary keeps
    # default thinking). 0 asks for the least thinking: off on 2.5 Flash, the lowest
    # thinking level on the approved 3.x models (D-5); empty/unset env restores the
    # provider default. Only sent when provider is Gemini and the model accepts it.
    id_converter_chunk_thinking_budget: int | None = 0
    # #884: tag-only chunk prompt (ID replacement, no translation). Default ON as of
    # #887 (WP3's #885 A/B read clean) — new conversions keep the Korean original
    # instead of round-tripping it through English. Flip to False to restore the old
    # fused translate+tag behavior; existing converted chunks are unaffected either way
    # (#882 "What does not migrate" — the gate changes new conversions only).
    id_converter_tag_only_enabled: bool = True
    # #984: series character registry. After the glossary LLM call and before the save, the
    # name part of named characters' variant IDs is rewritten from `series/{id}/characterRegistry/map`
    # (keyed on the Korean name), so one person keeps one ID across the projects of a series.
    # Needs a `series_id` on the job; fails open. Default OFF until the sandbox check passes.
    character_registry_enabled: bool = False
    # #985: series place registry. Right after the #984 character rewrite and before the save,
    # single-variant places' `L_` slugs are rewritten from `series/{id}/placeRegistry/map`
    # (keyed on the Korean name; bare generic names like 카페 never join), so one place keeps
    # one ID across a series. Independent of the character gate; either one puts the project's
    # `series_id` on the job. Fails open. Default OFF until the sandbox check passes.
    place_registry_enabled: bool = False
    # #968: glossary source-facts prompt (per-variant gender from source cues with a
    # verbatim quote, lasting-look-only descriptions, `_PRESENT` for the present-day
    # variant). Default OFF. Applies only to a project's FIRST conversion; a project that
    # already has a glossary keeps the v1 prompt so its IDs and props don't change.
    id_converter_glossary_source_facts_enabled: bool = False
    # #970: place tags. The chunk tagger uses a location ID only for the exact place the text
    # names (owner's broader location when the room has no entry, never another character's
    # place), and the glossary adds an owner-qualified LOCATION granularity rule. The glossary
    # half also needs id_converter_glossary_source_facts_enabled and, like it, runs on a
    # project's FIRST conversion only. Adds a warn-only location-owner QA item. Default OFF.
    id_converter_place_tags_enabled: bool = False
    # #898: tag chunks in parallel (tag-only output makes chunk i-1's ORIGINAL tail
    # equivalent context), then re-run any chunk whose entity variant flips across a
    # boundary. OFF = the sequential loop, unchanged. Only applies to the S3 path with
    # id_converter_tag_only_enabled on. Default OFF until the sandbox sanity run passes.
    id_converter_parallel_chunks_enabled: bool = False
    # Audit RC3-01: for RC3 projects only (text-to-video-rc3, webnovel-trailer-rc3), A2 asks the model for a list of
    # references (line, words, ID) instead of a rewritten chunk, and the backend tags the original text, which never
    # changes (app/core/span_tagging.py). A reply that cannot be read leaves the chunk as the original text; a failed
    # chunk is never sent again. Also: the RC3 item list per paragraph counts exact item names, and v4 staging accepts
    # a paragraph that names an entity. Pipeline A projects never use it. Default OFF.
    rc3_span_tagging_enabled: bool = False
    # Audit RC3-06 / RC3-13: after R1 and R2 of an RC3 script run, compare the StoryPack and the script with the source
    # paragraphs and the glossary (app/core/rc3_source_checks.py) and store the findings as `sourceChecks` on the run.
    # Warn-only: never added to checkErrors, so approval and Direction are unaffected. No model call. Default OFF.
    rc3_source_checks_enabled: bool = False
    # #1059: the semantic review (prompt 07, its own job when a script run becomes ready; always on since
    # intent/1080-rc3-switches-are-too-many-to-set) has its own provider and model, apart from the script writer's. gemini or anthropic only; any other fails the review.
    rc3_semantic_review_llm_provider: str = "gemini"
    rc3_semantic_review_llm_model: str = "gemini-3.8-flash"
    # Per-job in-flight chunk calls. The cross-job/cross-worker cap is the
    # "gemini_text" entry in app/core/rate_limiter.py.
    id_converter_chunk_concurrency: int = 5
    # Whole-project cap on concurrent Gemini TEXT calls (separate from the "gemini"
    # image slot so tagging cannot starve image jobs). Size it to the text quota.
    gemini_text_max_concurrent: int = 10
    storyboard_derive_llm_provider: str = "gemini"
    storyboard_derive_llm_model: str = "gemini-3.5-flash-lite"

    # Single OpenAI key: used by non-Gemini text stages (when *_LLM_PROVIDER=openai)
    # and the eval judge. Accepts either env name; LIVE_EVAL_OPENAI_API_KEY kept for
    # backward compatibility with existing .env files.
    openai_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENAI_API_KEY", "LIVE_EVAL_OPENAI_API_KEY"),
    )

    # 12-17 (owner: "ganti ke openAI khusus untuk generate image untuk keseluruhan step 1-7 hanya untuk alur text to
    # video"): which model draws the text-to-video flow's pictures (RC3 Steps 1-7: keyframes, character and prop sheets
    # the flow asks for, place sheets, states and views, effects). "auto" (default): OpenAI
    # (``app.core.image_models.OPENAI_IMAGE_MODEL``) when ``openai_api_key`` is set, Gemini when it is not; "openai":
    # always OpenAI; "gemini": always Gemini. 12-17 (migration): it is now the legacy switch of every routed picture
    # task (``app/core/model_routing.py``: keyframes, sheets, places, props, backgrounds, thumbnails, final assets, the
    # image and background generators, anime backgrounds, 3D render): "openai"/"gemini" pin them all, "auto" leaves
    # each to its ``<TASK>_PROVIDER`` and then ``ai_default_provider``. Manga, colorizer, inpaint, storyboard-editor and
    # webtoon-reframe stay on Gemini. The frontend reads IMAGE_DRAW_PROVIDER for the flow's place sheets.
    # #1200: "seedream" draws every picture task with Seedream 4.5 (needs ``ark_api_key``); "auto" never picks it.
    image_draw_provider: str = "auto"
    # OpenAI image quality when it draws: "low", "medium", "high" (the benchmark's).
    openai_image_quality: str = "high"

    # Anthropic (Claude) key: used by non-Gemini text stages (when *_LLM_PROVIDER=anthropic).
    anthropic_api_key: str = ""

    # 12-17 OpenAI migration (CONTRACTS §1, ``app/core/model_routing.py``): which provider answers each AI task.
    # "auto" (default): OpenAI when ``openai_api_key`` is set, Gemini when it is not; "openai", "gemini" or "anthropic"
    # pin every task that has no setting of its own. Never a fallback: a task runs on the provider it resolves to or
    # fails. An explicit, non-default ``*_LLM_PROVIDER``/``*_LLM_MODEL`` (and a non-"auto" ``image_draw_provider`` for
    # pictures) still wins over this.
    ai_default_provider: str = "auto"

    @field_validator("ai_default_provider", mode="before")
    @classmethod
    def _known_default_provider(cls, v):
        # A typo stops the process at startup instead of failing every AI call (auto, openai, gemini, anthropic).
        from app.core.model_routing import check_default_provider

        return check_default_provider(v) if isinstance(v, str) else v
    # Per task (env ``<TASK>_PROVIDER``, ``<TASK>_MODEL``, ``<TASK>_REASONING_EFFORT``): empty = the routing default
    # (the owner's model and effort on OpenAI, today's model on Gemini). The effort applies to OpenAI only and is
    # checked against what the model accepts; a value it does not accept stops the call before it is sent.
    story_understanding_provider: str = ""
    story_understanding_model: str = ""
    story_understanding_reasoning_effort: str = ""
    story_adaptation_provider: str = ""
    story_adaptation_model: str = ""
    story_adaptation_reasoning_effort: str = ""
    narrative_analysis_provider: str = ""
    narrative_analysis_model: str = ""
    narrative_analysis_reasoning_effort: str = ""
    storyboard_writing_provider: str = ""
    storyboard_writing_model: str = ""
    storyboard_writing_reasoning_effort: str = ""
    direction_analysis_provider: str = ""
    direction_analysis_model: str = ""
    direction_analysis_reasoning_effort: str = ""
    story_reasoning_provider: str = ""
    story_reasoning_model: str = ""
    story_reasoning_reasoning_effort: str = ""
    visual_qa_provider: str = ""
    visual_qa_model: str = ""
    visual_qa_reasoning_effort: str = ""
    visual_qa_character_provider: str = ""
    visual_qa_character_model: str = ""
    visual_qa_character_reasoning_effort: str = ""
    visual_qa_location_provider: str = ""
    visual_qa_location_model: str = ""
    visual_qa_location_reasoning_effort: str = ""
    visual_qa_critical_provider: str = ""
    visual_qa_critical_model: str = ""
    visual_qa_critical_reasoning_effort: str = ""
    visual_qa_secondary_provider: str = ""
    visual_qa_secondary_model: str = ""
    visual_qa_secondary_reasoning_effort: str = ""
    keyframe_image_provider: str = ""
    keyframe_image_model: str = ""
    keyframe_image_reasoning_effort: str = ""
    character_sheet_image_provider: str = ""
    character_sheet_image_model: str = ""
    character_sheet_image_reasoning_effort: str = ""
    location_image_provider: str = ""
    location_image_model: str = ""
    location_image_reasoning_effort: str = ""
    prop_image_provider: str = ""
    prop_image_model: str = ""
    prop_image_reasoning_effort: str = ""
    background_image_provider: str = ""
    background_image_model: str = ""
    background_image_reasoning_effort: str = ""
    thumbnail_image_provider: str = ""
    thumbnail_image_model: str = ""
    thumbnail_image_reasoning_effort: str = ""
    final_asset_image_provider: str = ""
    final_asset_image_model: str = ""
    final_asset_image_reasoning_effort: str = ""
    id_conversion_provider: str = ""
    id_conversion_model: str = ""
    id_conversion_reasoning_effort: str = ""
    story_splitting_provider: str = ""
    story_splitting_model: str = ""
    story_splitting_reasoning_effort: str = ""
    content_review_provider: str = ""
    content_review_model: str = ""
    content_review_reasoning_effort: str = ""
    judge_provider: str = ""
    judge_model: str = ""
    judge_reasoning_effort: str = ""
    series_guide_provider: str = ""
    series_guide_model: str = ""
    series_guide_reasoning_effort: str = ""
    scene_tagging_provider: str = ""
    scene_tagging_model: str = ""
    scene_tagging_reasoning_effort: str = ""

    # Chroma vector DB
    chroma_persist_path: str = "./chroma_data"

    @field_validator("chroma_persist_path", mode="after")
    @classmethod
    def resolve_chroma_path(cls, v: str) -> str:
        p = Path(v)
        if not p.is_absolute():
            # Anchor relative paths to mithril-backend/ regardless of cwd
            return str(Path(__file__).resolve().parent.parent / p)
        return str(p)
    # Vertex AI (video inpainting)
    vertex_ai_project_id: str = ""
    vertex_ai_location: str = "us-central1"
    gcs_input_bucket: str = ""   # For video + mask uploads
    gcs_output_bucket: str = ""  # For Vertex AI output
    vertex_service_account_json: str = ""  # JSON string (service account credentials)
    # Application
    debug: bool = False
    log_level: str = "INFO"
    max_concurrent_jobs_per_project: int = 10

    # Sentry error monitoring. Empty DSN disables it entirely, so an unset
    # deploy behaves exactly as before. API and worker share one project and
    # are separated by the `service` tag — see app/observability.py.
    sentry_dsn: str = ""
    sentry_environment: str = "development"
    sentry_release: str = ""              # Commit SHA or version; blank = untagged
    sentry_traces_sample_rate: float = 0.0  # Performance tracing off; errors only
    sentry_scrub_content: bool = True    # Drop user prompts/story text from events
    # Forces a video job to fail so the Sentry wiring can be verified.
    # "" = off (default), "handled" = VideoJobError (tagged message event),
    # "unhandled" = RuntimeError (full stack trace). Ignored in production.
    sentry_smoke_test: str = ""

    # Per-slot template validation (template-driven storyboard generation)
    slot_validation_enabled: bool = True       # Gate generated shots against their slot contract
    slot_validation_max_retries: int = 2       # Extra slot regenerations after the first attempt

    # Character-sheet lighting-panel fix (UNWIRED — kept as config record only). Regenerated each
    # DAYLIGHT/BACKLIT/NIGHT figure standalone on white and composited it back, but the composite
    # position/scale never landed cleanly (inconsistent figure heights, residual framing). Pulled from
    # the handler; see app/core/lighting_panels.py + memory project_night_panel_fix. Default OFF.
    lighting_panel_fix_enabled: bool = False

    # Scene-frame reference roles (#967). On: a gemini image request that carries `reference_roles`
    # names each reference by role and tells the model earlier frames are identity-only. Off
    # (default): the request is byte-identical to before.
    image_reference_roles_enabled: bool = False

    # Character-sheet head-crop repair pass (#PropDesigner). The one-shot sheet prompt already
    # asks for neck-down body panels; this is a second image-to-image pass for when it disobeys.
    # Measured 4/11 -> 11/11 panels headless between prompt v1 and v2 (scripts/probe_sheet_headcrop_edit.py).
    # Doubles the Pro image model calls on character sheets. Default OFF.
    head_crop_pass_enabled: bool = False

    # Story adaptation regen gate (soft, OFF by default).
    # Enforces a minimum reorder/visualize share by regenerating weak-but-valid results.
    story_adaptation_min_reorder_visualize_ratio: float = 0.0  # Threshold 0.0-1.0; 0.0 = gate disabled
    story_adaptation_gate_max_attempts: int = 2                # Total generation attempts the gate may make (>= 1)
    # #909: regenerate once (animation mode) when scenes leave a stretch of the source uncovered.
    # Shares the gate's attempt budget (max(gate, 2)); the coverage report is persisted either way.
    story_adaptation_coverage_retry_enabled: bool = False
    # #944: regenerate once (animation mode) when scenes after the hook are out of source order.
    # Same shared attempt budget as the coverage retry; coverage wins when both fire. The order
    # report is persisted either way. ON in sandbox for the client's re-test, OFF in prod.
    story_adaptation_order_retry_enabled: bool = False
    # #940: total attempts per Story Adaptation LLM call when the parsed output has a runaway
    # free-text field (repetition loop / junk dump). After the last attempt the field is cut
    # back to its clean prefix. 1 = never regenerate, only trim.
    story_adaptation_degeneration_max_attempts: int = 2

    # B5a (#677) — per-scene openQuestionCount / spoilerScore telemetry for the Gate 4
    # story-break judge. Default OFF: flipping it on adds two schema properties and one
    # prompt block to the touchiest stage, so it stays behind this flag until the A/B
    # probe (scripts/probe_story_adaptation_ab.py) shows no adaptation-quality regression.
    story_adaptation_open_question_fields_enabled: bool = False

    # #970: each scene carries a `place_id` (a location ID from the part's text or the place the
    # previous part ended in), and the prompt tells the model to stay in the carried place until
    # the text names another. Default OFF: adds one prompt section and one schema property to the
    # touchiest stage, so the rendered prompt and schema are byte-identical to the prior version
    # until flipped. `placeContext` itself is written whatever this says.
    story_adaptation_place_continuity_enabled: bool = False

    # Camera choreography regen gate (storyboard cameraTechnique distribution).
    # Enforces a balanced camera-technique distribution across a clip sequence by
    # regenerating valid-but-imbalanced results (e.g. every cut defaulting to "fixed").
    camera_choreography_gate_enabled: bool = True
    camera_choreography_gate_max_attempts: int = 2

    # Storyboard two-stage split (#613): creative call + derive call for imagePromptA-D /
    # backgroundIdA-D. Default OFF, no behavior change until flipped.
    storyboard_two_stage_enabled: bool = False

    # Storyboard location binding (#985): glossary places are numbered before the model runs
    # (registry numbers for a series, local otherwise), the prompt lists those numbers, and
    # any other clip place gets a reserved number. Default OFF: prompt, registry writes and
    # numbers are what they were before.
    storyboard_location_binding_enabled: bool = False

    # Multi-shot clips (#667/#668): stage 05 may tag a clip shot_count=2, which
    # unlocks the 12s Seedance grid slot and DA's Shot 1/Shot 2 rendering.
    # Default OFF, no behavior change until flipped. Capped at 2 shots (15s/3-shot
    # slot exists on the grid but is not reachable yet — identity drift unmeasured).
    multi_shot_clips_enabled: bool = False

    # Clip subject-change splitting (#686/#687): stage 05 may declare 2 `shots` on a
    # clip; when their `subject` differs, the clip is deterministically split into one
    # clip per shot instead of kept as one multi-shot clip. Separate gate from
    # multi_shot_clips_enabled per the addendum's rollout note — same-subject reframe
    # (Case B) and subject-change split (Case A) must be measurable independently.
    # Default OFF, no behavior change until flipped.
    clip_splitting_enabled: bool = False

    # RC3 kill-switch (#991): every /rc3-*-jobs route returns 404 unless ON. ON in the sandbox and in production.
    # The only switch RC3 needs: a feature that runs well in the sandbox loses its own switch before the merge that
    # takes it to production (intent/1080-rc3-switches-are-too-many-to-set). Default OFF.
    rc3_enabled: bool = False

    # #1077: lets an eval project run a candidate 02 text (project field `rc3Candidate`, app/prompts/rc3_candidates.py).
    # Refused at startup unless the Sandbox guard confirmed the process. In no quality profile. Default OFF.
    rc3_candidates_enabled: bool = False

    # RC3 quality profile (audit P0.6, intent rc3-fixes-ship-as-loose-gates): one named set of
    # switches (app/core/rc3_profiles.py). The profile sets each of its switches unless the
    # environment sets that switch explicitly. "legacy" sets nothing, so the default changes nothing.
    rc3_quality_profile: Literal["legacy", "rc3.v1", "rc3.v2", "rc3.v3", "rc3.v4"] = "legacy"

    # Provider readiness (audit P0.1, intent rc3-a-refused-key-still-pays-for-renders): Generate,
    # Redo and Re-voice are refused (409) when a provider the plan needs has a missing, refused or
    # exhausted key; a dialogue clip whose voice is refused at run time stops before Seedance, and
    # the chain stops with it; a refusal is remembered for 10 minutes so later calls fail fast.
    # A silent draft is the PD's explicit choice. Changes business logic (fail-closed audio), so
    # default OFF; ON in the rc3.v1 profile.
    rc3_provider_readiness_enabled: bool = False

    # Export contract (audit P0.4, intent rc3-a-silent-overlong-cut-is-delivered): every cut is
    # measured (ffprobe; each dialogue line's span by volumedetect) and checked by the package's
    # check_final; the manifest's verdict decides whether the cut becomes the project's final video.
    # A blocked cut becomes final only when the PD accepts it with a written reason; a silent draft
    # never does. Changes business logic (a cut is no longer final by default), so default OFF; ON in
    # the rc3.v1 profile.
    rc3_export_contract_enabled: bool = False

    # Durable job runtime (audit P0.2, intent rc3-a-lost-worker-loses-the-job): RC3 jobs hold a
    # refreshed lease; the reaper (every rc3_reaper_interval_seconds) re-enqueues expired leases and due
    # retries, at most 3 times, then fails them as lost_worker with their stage doc; a transient
    # provider error becomes a stored retry; a clip re-run resumes polling its Seedance task instead
    # of paying for a new one. Default OFF; ON in rc3.v1.
    rc3_durable_runtime_enabled: bool = False
    rc3_reaper_interval_seconds: int = 60

    # Fidelity contract (audit P1.1, intent rc3-every-run-drops-different-moments): locked source lines,
    # required moments (source paragraphs) and a dialogue policy, per project and part; 02 reads them
    # and the script check enforces them; every dialogue beat gets a verbatim record. Default OFF;
    # ON in rc3.v2.
    rc3_fidelity_contract_enabled: bool = False

    # ShotSpec (audit P1.2, intent rc3-two-authors-write-one-keyframe): a keyframe's cast, framing and
    # references come from one spec built from staging; a visible character with no sheet blocks the
    # draw, listeners get their sheets, off-screen references are dropped, FRAMING leads the prompt,
    # and only an approved or check-passing frame anchors the next shot. Default OFF; ON in rc3.v2.
    rc3_shot_spec_enabled: bool = False
    # Audit P1.3 (RC-03, VIS-04/06/08/12/14): identity assets. Keyframes and clips get crops cut from
    # each character sheet (never the whole sheet); a source constraint (a face never shown) outranks
    # the sheet; a source-changed outfit with no drawn image sends the face crop only; outfits become
    # W4 state sheets; the project style profile's anchor goes to every keyframe. Default OFF; ON in rc3.v2.
    rc3_identity_assets_enabled: bool = False
    # Step 3 M0 (S3-001; intent/rc3-step3-foundation/activation-register.md): the Step 3 foundation switch. With it
    # on, the sheets step marks a character card whose description states no look (S3-004 a), suggests that the
    # glossary's versions of one person may be one person (S3-005, only with identity assets on), and the server logs
    # (shadow, S3-007) when a direction's pinned image is no longer on its sheet, refusing nothing for it. It changes
    # no request sent to a model. Default OFF; in no quality profile.
    rc3_step3_foundation_enabled: bool = False
    # Step 3 M0 (S3-007 SW-1, owner decision O-10): sheet image pinning enforcement. Counts only together with
    # ``rc3_step3_foundation_enabled``. With both on, a new direction is marked ``sheetPinImage`` (O-8, forward only)
    # and a marked direction whose pinned image is no longer on its sheet is refused (``sheets_changed``) on every
    # route that checks the sheets. Directions made before (unmarked) are never refused for their image. Default OFF;
    # in no quality profile.
    rc3_step3_sheet_pin_enforcement_enabled: bool = False
    # Step 3 M0 (S3-004 b): the sheets step suggests the personality and scene-moment clauses of a character's story
    # description for the producer to leave out (owner decision O-11): the sheet image request changes only when the
    # producer accepts, as their own edit of the description. Read only together with ``rc3_step3_foundation_enabled``.
    # Default OFF; in no quality profile.
    rc3_step3_sheet_prompt_guard_enabled: bool = False
    # Step 3 M1 (U3; docs/audit/m1-identity-foundation/M1_U3_BINDING_WRITER_PLAN_2026-11-26.md): the binding writer.
    # With it on, the script worker binds each new run to the original text it was tagged from, once, before any model
    # call, and keeps the result in the run's ``textBinding/v1`` sub-document (never the run document). Fail-open, within
    # 20 seconds. It changes no request sent to a model. Default OFF; in no quality profile and no environment default
    # (owner decision 3, 2026-11-26).
    rc3_source_binding_enabled: bool = False
    # Audit P1.4 (RC-04, VIS-02/15/16): place sets. A camera-independent place record (elements by
    # wall, no positions), plates picked by the wall the camera faces, the SET block and rule in
    # place of KEEP_THE_PLACE and position-bearing cards, a previous-shot note that does not copy the
    # composition, a place check against the record, and a people check on every background and plate.
    # Default OFF; ON in rc3.v2.
    rc3_place_sets_enabled: bool = False
    # Audit P1.5 (RC-06, DUR-01/02/03/05/07, VOX-07, STY-16): the speech-first duration planner. The
    # script records its speech load against the target; the plan times every shot from its speech
    # (measured, else estimated) and solves render lengths of 4-15 s within tolerance of the target
    # (dp-v1), never truncating a line; an over-target plan is reported with ranked remedies before
    # any render; Korean lines are matched by syllables, not whitespace words. Default OFF; ON in rc3.v2.
    rc3_duration_planner_enabled: bool = False
    # Audit P1.6 (VOX-09, VOX-12): voice identity enforced. A line is voiced only by the speaker's
    # approved Voice Bible profile, or a draft the PD acknowledged for the run at that version; no
    # hash fallback. The plan is refused before any TTS while a speaker has no such voice, and a clip
    # whose voice is not allowed stops before Seedance. A clip that shipped silent can be re-voiced
    # over its own render (no new Seedance render). Needs RC3_VOICE_BIBLE_ENABLED. Default OFF; ON in rc3.v2.
    rc3_voice_identity_enabled: bool = False
    # Audit P2.2 (PERF-20, UX-13): progress and observability. Every running RC3 job writes its phase
    # and an ETA (on the job and its stage doc), stuck work and stored retries are alerted and counted,
    # and an RC3 health endpoint reads them. Default OFF; ON in rc3.v3.
    rc3_progress_enabled: bool = False
    # Audit P2.1 (PERF-09/12/15/16/18): throughput. Every Seedance render holds a slot of a fair,
    # atomic, heartbeated limit across all projects (RC3_SEEDANCE_INFLIGHT); a clip waiting for one
    # is queued_for_provider. The budget check counts this clip and the lip-sync renders; references
    # and the cut's clips are fetched in parallel; a lip-sync raw render is uploaded once.
    # Default OFF; ON in rc3.v3.
    rc3_throughput_enabled: bool = False
    rc3_seedance_inflight: int = 3
    # Audit P2.4 (DUR-08/09/10/12, VOX-15): assembly polish. J/L cuts fire from the final cut (a trim
    # equal to the whole clip is untouched) and an L cut stays inside the line; caption cues are held
    # long enough to read; a scene change dips; the export keeps the clips' frame rate (24). Default
    # OFF; ON in rc3.v3, which also turns on transitions, J/L cuts and mouth rules.
    rc3_assembly_enabled: bool = False
    # Audit P2.3 (VIS-07/19, PERF-13): vision QA calibration. Counts, hair and garments are answered
    # in fields and compared in code; a crowd correction says which way the count is off; an unsure
    # answer to a hard question is soft; hard findings are asked again of the escalation model; a
    # redraw kind acts only once the stored calibration marks it ready (κ ≥ 0.6 on ≥ 50 PD labels);
    # corrections ride on the redraw job. (A frame never gets two live jobs, whatever this says.) Default
    # OFF; ON in rc3.v3.
    rc3_qa_calibration_enabled: bool = False
    rc3_visual_qa_escalation_model: str = "gemini-3.8-flash"
    # Audit P2.5 (SER-01/02/05, STY-10, VIS-22): series identity for assets. After 01, a new place
    # ID is mapped back onto the ID an earlier run used for the same place when that ID has a sheet
    # (``placeIdRepairs``; unclear ones go to ``placeIdQueue``); the sheets step offers the sheet
    # another episode drew for the same series identity, copied in with no redraw; relationship
    # facts reach staging with their evidence. Default OFF; ON in rc3.v3 (with the W2 report in
    # shadow mode).
    rc3_series_assets_enabled: bool = False
    # Audit P3.1 (VOX-08/10): emotional voice delivery. One eleven_v3 take per line is used
    # everywhere: lip-sync, every fallback, a line too long to sync, the re-voice and the Seedance
    # reference audio (no flat v2 read). The compiler grades emotion by intensity, takes the PD's
    # per-line direction (tag, loudness, pace) instead of being switched off by it, adds voice-only
    # states (hoarse, sniffling, out of breath) and keeps two tags per segment. Each clip records
    # its take (``lipsyncTake``); a re-voice that would not change the audio is flagged. Default OFF;
    # ON in rc3.v4 with the performance gates.
    rc3_voice_delivery_enabled: bool = False
    # Audit P3.2 (SER-06): the series canon in RC3. 01 and 02 get each recurring character's fixed
    # facts and relationships from ``characterMasters`` (with their evidence) and a rule to keep
    # them; the sheets step also offers a master's identity sheet. Default OFF; ON in rc3.v4.
    rc3_series_canon_enabled: bool = False
    # Audit P3.3 (decided 2026-11-15): Pipeline A frozen. Generation requests for a text-to-video or
    # webnovel-trailer project that is not RC3 are refused (423); reads, cancels and exports are not.
    # In no quality profile: turn it on per deployment, and only where RC3 serves text-to-video.
    pipeline_a_frozen: bool = False
    # RC4 E1c (intent rc3-scenes-have-no-physical-world, design §6, §8; S0 monitor): after staging, the
    # Scene State engine walks the episode and stores its snapshots (``directions/{d}/sceneState``) and a
    # summary (``sceneStateSummary``) with the continuity findings. Recorded only: nothing is shown, blocked
    # or changed. Needs ``rc3_scene_graph_enabled``. In no quality profile.
    rc3_scene_state_enabled: bool = False
    # RC4 E1c (design §6.5, D6): constrained staging. Each scene's staging call receives ``room_context``
    # (the Bible room's zones and essential objects) and ``initial_state`` (what the previous scene left,
    # and how much a time skip releases) instead of ``previous_state``, the SPACE AND CONTINUITY rules, and
    # the ``cross`` and ``reblock`` verbs. Changes the staging prompt: validate with one paid re-staging
    # (E1d) before turning it on. In no quality profile.
    rc3_constrained_staging_enabled: bool = False
    # RC4 SA-P4 P4-C-7b (owner decisions B1, B2): the verified v4 staging path. Builds on constrained staging and
    # replaces its v1 path when on: the v2 engine evaluates, repairs, verifies, stamps and chains each scene, and the
    # direction carries STATE_REVIEW codes and a stateValidationSummary. A Settings check refuses it unless the
    # workflow contract, the scene graph, constrained staging and the v2 readers are all on (F7). Off by default, in no
    # quality profile; the v4 prompt has never been sent to a provider, so turning it on needs its own paid probe.
    rc3_constrained_staging_v4_enabled: bool = False
    # SC-2 / E-01 (owner decision E12, 2026-12-03; ported from 3153c3bf): on the v4 staging path only, the BLOCKING
    # rules are appended to the v4 staging prompt (``BLOCKING_STAGING_PROMPTS``) and each shot whose take
    # names faces is sent its ``faces_seen``. The reply schema, the calls and the checks are v4's, unchanged. OFF in
    # every environment, development included, and in no quality profile: it has not been run on the real model, and
    # turning it on anywhere needs the owner's paid staging check first. Off, every staging request is byte-identical
    # (tests/test_rc3_sc2_staging_off_baseline.py); off the v4 path it does nothing.
    # SC-2c (app/core/rc3_presence.py): on, it also runs the staging presence check, whose findings ride in each
    # scene's one repair call (at most one extra call for a scene nothing else sent to repair). AC-SC2C-1: MUST NOT be
    # turned on anywhere until the SC-2c paid check on QA-S1 (docs packet sc2c-2026-12-03, 06-paid-check-plan) has run
    # on the owner's own yes and is not refuted; AC-SC2C-2 to AC-SC2C-5 are in
    # intent/rc3-step3-foundation/activation-register.md (section "SC-2c").
    rc3_blocking_prompt_enabled: bool = False
    # Spatial ownership, stage 2 (2026-12-23): on the v4 staging path only, staging may say, of any action, whether it is over, under
    # way or yet to come in a shot's first picture (``timing``), who touches whom there (``contacts``), what it cannot put
    # into a field (``not_staged``) and that somebody stands in a doorway (``doorway``):
    # ``app/prompts/rc3_first_picture_blocks.py``, ``app/core/rc3_first_picture.py``. The reply schema grows
    # by fields the provider has never been sent in this form, so turning it on anywhere needs the owner's paid check first. OFF
    # everywhere and in no quality profile. Off, every staging request is byte-identical
    # (tests/test_rc3_sc2_staging_off_baseline.py); off the v4 path it does nothing.
    rc3_staging_first_picture_enabled: bool = False
    # Spatial ownership, stage 2F (2026-12-23, ``app/core/rc4_staging_versions.py``): a Direction's Staging has versions. Each scene as
    # staged is kept (``directions/{d}/sceneVersions``), the approval names the Staging it approved and stops standing when that
    # changes, and a picture or clip made from other positions than its shot has now is not used. No request to a model
    # changes, no paid call is added. OFF everywhere and in no quality profile; off, nothing is read, written or refused anew
    # (tests/test_rc4_staging_versions.py), except that a Direction which already has the record keeps it true.
    rc4_staging_versions_enabled: bool = False
    # Spatial ownership, stage 3 (2026-12-24, ``app/prompts/rc4_direction_positions.py``, ``app/core/rc4_direction_positions.py``): 03 and
    # its editor also write, at the end of each shot, who is where and how the doors are in its first picture and at its end, as
    # data (``directionPositions``), so that where Direction wants somebody need not be read out of sentences. Only a direction made
    # with the reading. Nothing reads it but the comparison with staging, which nothing calls yet. No extra call, but longer
    # replies, and a schema the provider has never been sent: turning it on anywhere needs the owner's paid check first. OFF
    # everywhere and in no quality profile. Off, every request and every stored field is byte-identical
    # (tests/test_rc4_direction_positions.py).
    rc4_direction_positions_enabled: bool = False
    # Spatial ownership, stage 4A (2026-12-24, ``app/core/rc4_position_review.py``): where Direction's positions (stage 3) and the
    # staging differ, the page asks a person what is right, with what each side says. The answers are kept and correct nothing yet
    # (stage 4B, 4C): a question holds the approval of the Direction until nothing differs or a person says both mean the same,
    # and no written reason lifts it. No call, no price. OFF everywhere and in no quality profile. Off, nothing is read, asked or
    # held (tests/test_rc4_position_review.py). Of no use without ``rc4_direction_positions_enabled``.
    rc4_position_review_enabled: bool = False
    # Spatial ownership, stage 4A fixes (2026-12-24, ``app/core/rc4_position_names.py``): where a place has no plan, staging is also sent
    # the short names Direction's positions use for its rooms and doors, never who is where, and says in the same reply which of its
    # own zones and openings each one is, so that the comparison need not guess by words. No extra call, a slightly longer request and
    # reply, and a schema the provider has never been sent: turning it on anywhere needs the owner's paid check first. OFF everywhere and
    # in no quality profile. Off, every request and every stored field is byte-identical (tests/test_rc4_position_names.py).
    # Of no use without ``rc4_direction_positions_enabled``. On, the repair of a staging also asks for nobody in a shot whom those
    # positions say it does not show, and for nobody as a witness whom Direction does not have in the shot (``rc3_presence.check``).
    rc4_position_names_enabled: bool = False
    # Spatial ownership, stage 4B (2026-12-25, ``app/core/rc4_scene_restage.py``): a person has one scene staged again with what they
    # decided (stage 4A). They see the price first; one call at most is made for it, and never again by itself. Of the reply only what
    # a decision is about is taken, the whole chain of scenes is worked out again, and nothing is used before they approve it; it can be
    # undone. A PAID call of a form the provider has never been sent: turning it on anywhere needs the owner's paid check first. Works
    # only with ``rc4_position_review_enabled``, ``rc4_staging_versions_enabled`` and the v4 staging with its readers. OFF everywhere and
    # in no quality profile. Off, its addresses answer 404 and nothing else changes (tests/test_rc4_scene_restage.py).
    rc4_scene_restage_enabled: bool = False
    # Spatial ownership, stage 4C (2026-12-28, ``app/core/rc4_direction_rewrite.py``): a person has the words of the shots they decided
    # about written again in Direction, the same way stage 4B stages a scene again: the price first, one call at most, nothing used before
    # they approve it, and it can be undone. Shot numbers, script lines, shot boundaries and every other shot are kept by code. A PAID call:
    # turning it on anywhere needs the owner's paid check first. Works only with ``rc4_scene_restage_enabled`` and all that needs. OFF
    # everywhere and in no quality profile. Off, nothing changes (tests/test_rc4_direction_rewrite.py).
    rc4_direction_rewrite_enabled: bool = False
    # Spatial ownership, stage 4D (2026-12-28, ``app/core/rc4_scene_split.py``): where a decision cannot be told inside a shot, a person has
    # that one scene divided into shots again, sees the new shots, has them staged, and approves both together; it can be undone. Every other
    # scene keeps its shots, and the new ones get numbers no shot of the scene ever had. Two PAID calls, one for each step: turning it on
    # anywhere needs the owner's paid check first. Works only with ``rc4_direction_rewrite_enabled`` and all that needs. OFF everywhere and in no
    # quality profile. Off, nothing changes (tests/test_rc4_scene_split.py).
    rc4_scene_split_enabled: bool = False
    # Spatial ownership, stage 5 (2026-12-28, ``app/core/rc4_approved_picture.py``): a keyframe shows the positions approved in Step 4. Who is
    # in the first picture, the room, the doorway, the doors, the side of the frame and who touches whom come from the approved staging and
    # Direction's own data, and no longer from Direction's sentences read once more; the layout may move nobody farther than a step from
    # their spot; and a request that would show something else is held before anything is paid. Direction is also asked in which room the
    # camera stands (one more field in its request: turning it on anywhere needs the owner's paid check first). Clips are not changed.
    # Works only with ``rc4_position_review_enabled`` and all that needs, and with ``rc4_shot_agreement_enabled`` and
    # ``rc3_place_plan_enabled``; a shot without that data is drawn as before and says so. OFF everywhere and in no quality profile. Off,
    # nothing changes (tests/test_rc4_approved_picture.py).
    rc4_picture_from_approved_enabled: bool = False
    # Spatial ownership, stage 6 (``app/core/rc4_approved_clip.py``, owner 2026-12-29): a clip whose first picture was drawn as approved in
    # Step 4 is told by the same record: who is there when it opens, who only comes in later, how the doors are, and one short line on how
    # it ends. The clip is held before anything is paid where its text would open otherwise than its picture, and one picture that is not
    # ready holds its own clip (and the one that goes straight on from it), not every clip; the final video still waits for all of them.
    # A last picture (``rc4_end_picture_enabled``) whose door the shot opens is then made in two steps, the door alone first, and a nearly
    # right one is put right in itself: at most four images and four checks more (test 6D-2, 2026-12-30).
    # Works only with ``rc4_picture_from_approved_enabled`` and all that needs, ``rc4_staging_versions_enabled``,
    # ``rc3_scene_graph_enabled`` and ``rc4_story_in_clips_enabled``. A shot whose picture was drawn the older way is told as before. It
    # changes what a paid model is asked: turning it on anywhere needs the owner's paid check first. OFF everywhere and in no quality
    # profile. Off, nothing changes (tests/test_rc4_approved_clip.py).
    rc4_clip_from_approved_enabled: bool = False
    # Three rules the PD's edit of 2026-12-21 no longer says (owner 2026-12-28, ``app/prompts/rc4_script_scene_rules.py``): places and
    # times that differ are kept apart, spoken words are dialogue beats, and the script goes on to its last required result. Added to 01, 02
    # and 07 as Mithril's own block. It changes what is asked of the model: turning it on anywhere needs the owner's paid check first. OFF
    # everywhere and in no quality profile. A call made with it says so in its prompt version. Off, every request is unchanged
    # (tests/test_rc4_script_scene_rules.py).
    rc4_script_scene_rules_enabled: bool = False
    # RC4 SA-P4 P4-C-1: each Taskiq worker process registers the 17 RC4 v2 scene-state readers at
    # WORKER_STARTUP, before it fetches a task, and refuses to start if the registry is not exactly those
    # readers (app/workers/worker_startup.py). Off: nothing is registered or imported, and a stamped graph
    # still fails closed. Nothing in production stamps a graph yet. Worker processes only: the API never
    # runs it. In no quality profile. Step 4's blocking plan does not need it (``rc3_blocking._engine``).
    rc3_state_v2_readers_enabled: bool = False
    # RC4 E1 P1b (D5 (c); owner decisions P1b-Q1 to Q5): the production door fix. Each scene staged on the v1 path
    # (gate off, or constrained without v4) is stamped ``{"doorModel": "v2"}`` before it is checked, and for a graph
    # with that stamp ``open``/``close`` honour ``to`` ("ajar" is real) and ALREADY_* fires only when nothing changes;
    # frames and visual QA then say "ajar". No prompt change. The readers follow the stamp, never this flag, so a
    # stamped direction keeps its doors when the flag is turned off (D5 rollback). Off by default, in no quality
    # profile; turning it on in production is a separate approval.
    rc3_door_model_v2_enabled: bool = False
    # RC4 E3-3 (shadow only; owner decisions T-1..T-7, 2026-11-18): each keyframe job also computes what the camera
    # core (``rc3_camera``) would send for the shot in its Bible room (the wall, the visible set text, the covering
    # view, the check questions) and records it on the frame doc as ``cameraShadow``. Nothing sent to the image model
    # or the check changes, nothing reads the record back (except W-1's SET block, below, which reads its solved wall),
    # and any failure stays in the record. Off by default, in no
    # quality profile; the active mode (``rc3_visible_set_enabled``) is not built until paid validation is allowed.
    rc3_camera_solver_enabled: bool = False
    # W-1 of ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION (owner 2026-11-19: "Ya, mulai W-1"): the room's existing data
    # reaches the prompts. Prompts 05 and 06 get each place's fixed elements (``room_sets``, from the place record) and
    # a block that forbids placing or adding furniture in their prose. A keyframe whose camera the solver placed
    # (``rc3_camera_solver_enabled``) gets its SET block grouped by wall: the wall the camera faces, the side walls, and
    # "behind the camera, so not in this picture". W-2: a doorway shot the solver left unknown is placed by the doorway
    # rule. W-3: a clip is sent the room as its keyframe was drawn, the same background picture (a plate or a zone view,
    # not always the wide master) and the same SET block. Off by default, in no quality profile.
    rc3_room_rules_enabled: bool = False
    # R0 of the room audit (owner 2026-11-19: "Approve all, build R0"). What every stage used is recorded always
    # (``envConfig``, ``runConfig``, ``roomResolution``, ``envTrace``: additive, no provider call). These three switches
    # turn the guards on; each is off by default and in no quality profile:
    # - staging guard (R0.2): a direction edited after staging carries STAGING_STALE (strict approval needs a reason),
    #   and a keyframe or clip whose STAGING would be dropped is refused before anything is paid;
    # - background binding check (R0.3): a shot or frame whose scene background is missing or replaced by another
    #   place's is a check error, and its keyframe is refused;
    # - reference integrity (R0.4): references are fitted to the provider maximum by an explicit priority (mandatory
    #   ones never dropped), a stale plate or view is never picked, a failed people check falls back to another picture
    #   of the same background, and an active state sheet is not replaced by a plate or view.
    rc3_staging_guard_enabled: bool = False
    rc3_background_binding_check_enabled: bool = False
    rc3_reference_integrity_enabled: bool = False
    # R0.1 (decision D10): the build the process runs, recorded in ``envConfig``; empty means unknown.
    app_build_sha: str = ""

    # RC3 source paragraphs (batch 1, intent rc3-citations-cover-whole-scenes): cut the source on
    # every line break instead of on blank lines, so beat citations and item linking are per
    # paragraph of a web novel, not per scene block. New runs only; the rule is recorded on the
    # run. Default OFF (changes generated output); ON in sandbox to measure.
    rc3_line_paragraphs_enabled: bool = False

    # RC3 clip references (batch 1, intent rc3-visible-characters-have-no-sheet): a clip also
    # references the assets its storyboard frame drew beyond the direction shot's own list
    # (listeners, POV subjects), up to the reference limit. New plans only. Default OFF.
    rc3_frame_refs_in_clip_enabled: bool = False

    # RC3 review override (batch 1, intent rc3-review-is-a-dead-end): the PD may continue a
    # direction, storyboard or video plan the model marked `review`, with a recorded reason.
    # Default OFF: the PD reruns the stage, as decided in #982.
    rc3_review_override_enabled: bool = False

    # RC3 neighbour states for prompt 06 (batch 2, intent rc3-clips-ignore-the-shot-before): the
    # video request gets each job's previous and next shot states and a block telling it to start
    # where the previous shot ended. Default OFF: 06 gets one context with null neighbours, as now.
    rc3_neighbour_context_enabled: bool = False

    # RC3 first-frame mode (batch 2, intent rc3-clip-opening-frame-is-only-a-hint): the approved
    # storyboard frame is sent as Seedance's first frame (no sheets; that mode cannot carry them)
    # unless lip-sync audio or a character the frame lacks needs the reference mode, and every
    # clip asks for its last frame, kept next to the clip. Default OFF: frame and sheets go as
    # reference images and the opening frame is only named in the prompt, as now.
    rc3_first_frame_mode_enabled: bool = False

    # RC3 clip checks (batch 2, intent rc3-clip-defects-reach-the-final-cut): ffmpeg measures each
    # shipped clip for cuts inside it, fades to black and an opening that is not the approved
    # frame (SSIM), and the clip card shows the flags. Warn-only, no provider cost. Default OFF.
    rc3_clip_checks_enabled: bool = False

    # RC3 scene graph v1 (batch 3, intent rc3-shots-have-no-scene-state): after direction, one
    # staging call per scene writes geography, entry state and per-shot events; code computes
    # every shot's state, checks it, and compiles a STAGING block into frame and clip prompts.
    # Default OFF: no staging call, no block.
    rc3_scene_graph_enabled: bool = False

    # RC3 sequential keyframes (batch 3): within a scene each storyboard frame is drawn after the
    # previous one, with that frame as a `previous_shot` reference (place, light, clothes, held
    # objects, who is where). Scenes still draw in parallel. Default OFF: all frames at once.
    rc3_sequential_keyframes_enabled: bool = False

    # Owner decisions R-1 and R-2 (2026-11-18), for drawing frames in parallel: a keyframe the PD redraws is sent
    # its scene neighbours for continuity (light, clothes, held objects): the end of the previous shot's current
    # clip (its stored last frame, else one read from the clip with ffmpeg) or else the previous shot's frame, and
    # the next shot's frame, with a short text of what happens just before and after. While a shot is being drawn,
    # the PD cannot redraw the shots next to it in its scene (a neighbour lock). First draws, the storyboard's own
    # queue and the check's redraws are unchanged. Default OFF, in no quality profile.
    rc3_neighbour_redraw_enabled: bool = False

    # RC3 performance (batch 4, intent rc3-performances-are-generic; needs the scene graph gate):
    # the staging call also writes a performance for every character in frame and a salience
    # per event; code checks reactions and emotion jumps and compiles a PERFORMANCE block from
    # the lexicon into frame and clip prompts. Default OFF.
    rc3_performance_enabled: bool = False

    # RC3 transitions (batch 5, intent rc3-cuts-have-no-transition-kind; needs the scene graph
    # gate): the staging call writes each shot's transition_in; a continuous shot starts from
    # the previous clip's last frame (first-frame mode, at most 3 in a row); the final cut dips
    # through black at time skips and dream exits. Default OFF.
    rc3_transitions_enabled: bool = False

    # RC3 visual QA (batch 6, intent rc3-frames-and-clips-are-not-checked-against-the-plan; needs
    # the scene graph gate): code writes yes/no questions from the scene graph and performances,
    # a vision model answers them on each keyframe and clip, code judges. Warn-only: the result
    # is stored as `visualQa`; nothing redraws or stops. One Flash call per frame and per clip
    # (well under $0.01 each). Default OFF.
    rc3_visual_qa_enabled: bool = False
    rc3_visual_qa_model: str = "gemini-3.5-flash-lite"
    # Batch 15 (intent rc3-failed-checks-need-a-person-to-act): check kinds calibrated to act
    # (comma list, e.g. "crowd,text"; set only after scripts/rc3_visual_qa_calibrate.py gives
    # kappa >= 0.6 over 50 items). A hard failure of such a kind redraws a keyframe once with the
    # corrections, and stops a Generate chain at that clip with a redo suggestion. Empty = none.
    rc3_visual_qa_redraw_kinds: str = ""

    # RC3 mouth rules (batch 7, intent rc3-episodes-are-silent-between-lines; #973): a lip-synced
    # line names its speaker and closes every other mouth; a shot without one closes every
    # mouth. Default OFF.
    rc3_mouth_rules_enabled: bool = False

    # RC3 sound bed (batch 7; needs the scene graph gate): a sound plan from the scene graphs
    # (ambience per place and time, one music cue per scene, Foley listed only), rendered by
    # ElevenLabs sound generation and music, cached per project, and mixed under the final
    # cut's dialogue with music ducked under speech. Default OFF.
    rc3_sound_bed_enabled: bool = False
    # Estimates booked per second of rendered audio (ElevenLabs pay-as-you-go, 2026-11:
    # sound effects $0.12/min, music $0.15/min); confirm against the invoice.
    rc3_sound_effect_usd_per_sec: float = 0.002
    rc3_music_usd_per_sec: float = 0.0025
    # RC3 Foley (batch 17, intent rc3-foley-has-no-timing; needs the sound bed and visual QA
    # gates): the clip check also times each sound-making event, and the final cut lays a short
    # rendered effect at that moment (2 s, cached per project, ~$0.004 each). Default OFF.
    rc3_foley_enabled: bool = False
    # RC3 J/L cuts (batch 18, intent rc3-cuts-never-overlap-dialogue; needs the transitions and
    # scene graph gates): at a reaction boundary the picture cuts to the listener before the
    # line ends (L); at a shot/reverse-shot boundary the next speaker's line starts under the
    # shot before (J). Picture is trimmed, the line's audio is laid across. Default OFF.
    rc3_jl_cuts_enabled: bool = False

    # Audio V0 (intent rc3-dialogue-audio-breaks-on-ordinary-lines). RC3 only, default OFF:
    # language-aware STT per line, Korean delivery tags mapped to English for eleven_v3, a
    # mismatched line transcript renders once and falls back instead of failing the clip, a
    # refused submit with reference audio is retried silently, and the fallback line is laid at
    # the render's speech onset with dialogueTiming.
    rc3_audio_fixes_enabled: bool = False
    # STT model (scribe_v1 today; scribe_v3 takes secondary languages) and its estimated rate.
    elevenlabs_stt_model: str = "scribe_v1"
    elevenlabs_stt_usd_per_hour: float = 0.20
    # Sound bed and Foley model (eleven_text_to_sound_v2 is removed on 2027-03-01).
    rc3_sound_model: str = "eleven_text_to_sound_v3"
    # Master loudness (audio V0): two-pass loudnorm of every final cut to these targets, with
    # the measured result stored on the cut. Default OFF.
    rc3_master_loudness_enabled: bool = False
    rc3_master_lufs: float = -16.0
    rc3_master_true_peak: float = -1.5
    rc3_master_lra: float = 11.0

    # RC3 carry-forward (batch 8, intent rc3-episodes-forget-the-episode-before; needs the scene
    # graph gate): a completed cut stores the episode's end state on the project; the next
    # episode (predecessorId) sends it to 01 as previous_state. Default OFF.
    rc3_carry_forward_enabled: bool = False
    # W0 (intent rc3-continuity-leaks-between-episodes; story world audit §9): series facts from
    # earlier episodes only, no scene-scoped facts carried, the first scene staged from the previous
    # episode, the script's time of day sent to staging, props and their condition in STAGING,
    # condition questions in the vision checks, and the end state's location_ref. Default OFF.
    rc3_continuity_fixes_enabled: bool = False
    # Master QA plan Q0 (intent rc3-qa-evidence-can-mislead): evidence belongs to the draw it
    # describes. A new keyframe or clip draw clears the previous draw's checks, lip-sync timing and
    # last frame instead of leaving them on the doc, and a frame restore brings back the restored
    # draw's own evidence. (Recording a frame's model and full prompt is always on.) Default OFF.
    rc3_evidence_fixes_enabled: bool = False
    # QA Q2 (intent rc3-staging-text-overrides-the-sheets): the sheet sets how a character looks.
    # Staging's own outfit words (written for everyone, with no source) are no longer printed into
    # keyframe and clip prompts or asked of the vision model; only an outfit a sourced change gave is.
    # A neutral condition ("normal") is neither printed nor asked. Default OFF.
    rc3_sheet_look_enabled: bool = False
    # QA Q2 (intent rc3-keyframe-draws-every-step): a keyframe's PERFORMANCE gives each character only
    # the starting expression (a "…, then …" path in a still was drawn as one copy per step), and the
    # keyframe head count is held to the number the vision model wrote it saw. Default OFF.
    rc3_keyframe_fixes_enabled: bool = False
    # QA Q2 (intent rc3-one-background-for-every-zone): a background can have more views than its
    # medium angle (``angles`` entries with ``rc3View``); a keyframe is sent the view whose
    # description fits the zone on screen (the hallway, not the room). Default OFF.
    rc3_zone_views_enabled: bool = False
    # QA Q2 overhaul (intent rc3-keyframes-drift-from-their-sheets): keyframes name their references
    # by role and by character name; each sheet and background image gets a card (one cached vision
    # call) whose hair, face, costume and place facts lead the prompt and are checked; a scene that
    # goes on in the same place starts from the last shot of the scene before; the storyboard text
    # loses its ids. Hair, costume and place mismatches count as hard. Default OFF.
    rc3_keyframe_consistency_enabled: bool = False
    # W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order (from the
    # predecessor chain, or set by the PD) for the ledger and the previous episode, and each
    # scene's timeline (main, flashback, dream, imagined, alternate); non-main scenes propose no
    # ledger facts and do not form the end state. Default OFF.
    rc3_story_timeline_enabled: bool = False
    # W2 (intent rc3-entities-have-no-series-identity): one identity key per character, place and
    # item across a series, computed from the glossaries and the #984/#985 registry docs (no ID is
    # rewritten). "shadow": the PD's series report and decisions, and the ledger check also runs
    # by identity, stored apart; "on": the carried state and the ledger check use identity.
    rc3_entity_registry_mode: Literal["off", "shadow", "on"] = "off"
    # W3 (intent rc3-lasting-facts-cannot-change-or-end): ledger v2 (key, detail, permanence,
    # validUntil), world verbs in staging (heal, change_hair, damage, destroy, repair, burn,
    # extinguish, flood), the state resolved from earlier episodes for 01, every staging call and
    # the ledger check, and the PD's ledger route. Default OFF.
    rc3_world_state_enabled: bool = False
    # W4 (intent rc3-lasting-state-never-reaches-the-picture; needs the world state gate): each
    # shot's visible lasting state is stored at staging; frames and clips swap in a PD-approved
    # state sheet, drop a destroyed object's reference and name the lasting states; the PD draws
    # state sheets on demand (a paid Gemini image edit). Default OFF.
    rc3_state_refs_enabled: bool = False
    # W5 (intent rc3-continuity-is-checked-only-at-the-edges; needs the world state gate): plan
    # and script continuity checks on every scene (`worldChecks`, warn-only), and lasting-state
    # questions in the keyframe and clip checks (needs W4's shot states). Default OFF.
    rc3_world_checks_enabled: bool = False
    # W5: a performance may carry `nuance_path` (up to three expression steps inside one shot),
    # written by staging and used by PERFORMANCE and the voice. Needs performances. Default OFF.
    rc3_nuance_path_enabled: bool = False
    # W6 (intent rc3-flashbacks-carry-the-present; needs the story timeline gate): the staging
    # chain follows each scene's timeline, a flashback resolves its world state as of the PD's
    # anchor (none without one), timeline checks, and the dream_enter transition. Default OFF.
    rc3_timeline_state_enabled: bool = False
    # W7 (intent rc3-abilities-have-no-shape; needs the world state gate): typed ability profiles
    # per series (PD-approved), use/lose/gain ability verbs in staging, ability ledger facts, the
    # effect reference and look in frames and clips, and ability checks. Default OFF.
    rc3_abilities_enabled: bool = False
    # W8 (intent rc3-relationships-and-personas-are-not-data; needs the world state gate): typed
    # relationships and identity states per series (PD-approved), both in the staging payload, the
    # switch_identity/transform verbs, identity states as lasting states with their own sheets and
    # voice, and the wrong-address check. Default OFF.
    rc3_relationships_enabled: bool = False

    # RC3 series voices (batch 8): one stored voice per character identity (age variants share
    # it), kept per series or per project, a new identity taking an unused voice. Default OFF.
    rc3_series_voices_enabled: bool = False
    # Audio V1 (intent rc3-voices-have-no-identity): one versioned voice profile per character at
    # `series/{s}/voiceBible` (or the project's). Lip-sync and speech timing take the profile's
    # voice; a character without one gets a draft. Takes precedence over the series voices gate.
    rc3_voice_bible_enabled: bool = False
    # VS (owner decisions VS-1..VS-9, 2026-11-19): a character whose glossary variants carry two or
    # more ages (ageCategory) gets one Voice Bible profile per age, each approved on its own. Off:
    # one profile per character, as before. In no quality profile (VS-8).
    rc3_voice_stages_enabled: bool = False
    # Paid: ElevenLabs Voice Design previews from a profile's traits (needs the Bible gate too).
    rc3_voice_design_enabled: bool = False
    rc3_voice_design_model: str = "eleven_ttv_v3"
    # The provider does not publish a Voice Design price; booked as this estimate per call.
    rc3_voice_design_usd_per_call: float = 0.25
    # Audio V2 (intent rc3-lines-are-voiced-with-one-word): the staging call writes each speaker's
    # line fields, and the line is voiced with per-sentence tags, bounded settings and a seed
    # compiled from the performance and scene state. Needs RC3_PERFORMANCE_ENABLED.
    rc3_voice_performance_enabled: bool = False
    # Audio V3 (intent rc3-names-and-languages-drift): each line's language goes to TTS (one
    # language only), the series pronunciation lexicon is synced to an ElevenLabs dictionary that
    # every RC3 line uses, and the Voice Bible holds a voice and reference samples per language.
    rc3_voice_language_enabled: bool = False
    # Audio V4 (intent rc3-line-timing-is-guessed-by-stt): word times come from ElevenLabs forced
    # alignment of the known text (TTS line, Seedance audio, shipped audio, fallback line); STT
    # only checks the words. Booked at the STT rate.
    rc3_alignment_enabled: bool = False
    # Paid (one more render on a fallback): a talking render that cannot be synced is replaced by
    # a closed-mouth render with the line laid over it.
    rc3_closed_mouth_fallback_enabled: bool = False
    rc3_closed_mouth_lead_sec: float = 0.3
    # Audio V5 (intent rc3-audio-ships-unchecked-and-costs-a-render-to-fix): every finished clip
    # and cut with audio is measured (ffmpeg only) into a warn-only audio QA record.
    rc3_audio_qa_enabled: bool = False
    # The PD can re-voice a finished clip's line onto its stored raw render: TTS and STT only,
    # never a Seedance render.
    rc3_revoice_enabled: bool = False
    # Audio V6 (intent rc3-shots-with-two-speakers-ship-silent): an episode dialogue record on the
    # plan; a job lip-syncs at most one on-screen speaker and lays its other lines in order
    # (off-screen); ellipses stay as pauses; the cut checks attribution.
    rc3_dialogue_director_enabled: bool = False
    rc3_layer_pause_sec: float = 0.3
    rc3_interrupt_overlap_sec: float = 0.15
    # A product decision: the brief allows voice-over and the script check accepts it (narration).
    rc3_voiceover_enabled: bool = False
    # Audio V7 (intent rc3-voices-have-no-body-or-room): vocal cues (pain, gasps, sobs, breath)
    # from events, reactions and conditions in each character's voice, laid at the event's time;
    # each clip's dialogue gets the speaker's room (reverb) and screen side (pan) in the cut.
    rc3_vocal_layer_enabled: bool = False

    # RC3 clip lanes (batch 9, intent rc3-clips-render-one-at-a-time): how many clips of a plan
    # render at once. 1 keeps the one-at-a-time chain. With more, a chained job fills the free
    # lanes (claimed in a transaction), a continuous shot waits for the clip it continues from,
    # and the cap reserves the estimated cost of clips in flight (seconds x the rate below,
    # Seedance 2.0 fast at 720p).
    rc3_clip_lanes: int = 1

    # RC3 no lettering (V-04): keyframes and clips are told to draw no captions, speech bubbles
    # or sound-effect text. Default OFF.
    rc3_no_lettering_enabled: bool = False

    # RC3 speech timing (batch 10, intent rc3-shots-are-timed-without-their-speech; needs the
    # lip-sync gate): each dialogue line is synthesized (cached, the clip reuses it) and measured
    # when the video plan is built, and its shot is lengthened to the shortest allowed length the
    # line fits. A line that fits none is a plan warning (SPEECH_DOES_NOT_FIT). Default OFF.
    rc3_speech_timing_enabled: bool = False

    # RC3 clip reuse (batch 13, intent rc3-unchanged-shots-are-paid-again): a chained clip whose
    # Seedance request and spoken line match a clip already made in the project reuses it at no
    # cost; every finished clip is stored by that input digest. A Redo always renders. Default OFF.
    rc3_clip_reuse_enabled: bool = False
    rc3_clip_reserve_usd_per_sec: float = 0.121

    # Account spend limit (#1053 S7): when ON, RC3 submits and the clip chain are refused for an
    # account with no grant or too little balance (admins are never refused). Balance display
    # and booking are always on. Default OFF, no behavior change until flipped.
    credit_limit_enabled: bool = False

    # RC3 final cut (#1017 D16): the Korean caption font drawtext reads. A file, not a system
    # font: the worker image has no CJK font. Ships inside ``app/`` (the Dockerfile's COPY).
    rc3_cut_font_path: str = str(
        Path(__file__).parent / "assets" / "fonts" / "NotoSansKR-Variable.ttf"
    )

    # RC3 music bed (#1044 D1/D5): the PD opts in on the final cut step.
    # ElevenLabs Music API price per minute (read 2026-11-20), booked per generated track.
    elevenlabs_music_cost_per_min: float = 0.15

    # Direction Analysis beat timestamps (#923, gated by the #918 probe). Beats are always
    # emitted; this only decides whether the video prompt renders `[Ns]` before each beat
    # (on) or plain ordered sentences (off). Stamped onto the DA doc as `beatTimestamps`,
    # so the frontend assembler follows the flag the doc was generated under. Default OFF
    # until #918 reports go; flipping it applies to newly analysed clips only.
    direction_beat_timestamps_enabled: bool = False

    # #969: write `directionAnalysis.finalShot` on every analysed clip — the opening/closing
    # shot and main move read from the text that reaches the models (core/final_shot.py),
    # instead of the Pass A `medium`/`static` placeholder. Default OFF: with it off the saved
    # doc is byte-identical to before.
    direction_final_shot_enabled: bool = False

    # #969: Story Adaptation Pass B plans a shot size and camera move per clip, consistent with
    # its own `cinematicApproach` (sibling template `story_adaptation_direction_shot_plan`). The
    # storyboard `Shot:` hint then follows the plan, and the Pass A placeholder `static` stops
    # masking `scene.movement`. Default OFF: with it off the Pass B prompt, schema, saved docs
    # and storyboard hint are byte-identical to before.
    story_adaptation_shot_plan_enabled: bool = False

    # #969: a scene with no goal and no pattern from the model and no scenePurpose takes its
    # directionGoal from hookType (opening_hook/reveal -> shock, escalation/cliffhanger/climax ->
    # tension, resolution -> emotion), and the family default fills the pattern. scenePurpose stays
    # null. Default OFF: with it off those scenes keep a null goal and pattern as before. The table
    # is pending PD review (spec Q2).
    direction_goal_hook_fallback_enabled: bool = False

    # Lip-synced dialogue (#1009). Seedance renders the line into the prompt + reference audio
    # so the mouth moves to our words; the shipped audio is eleven_v3 warped onto that clip's
    # word timing. This switch is WebnovelTrailer's (video_generation.py), default OFF. RC3 (rc3_clip_generation.py)
    # always lip-syncs, with #1041's native audio on top, since intent/1080-rc3-switches-are-too-many-to-set.
    # Thresholds are starting values, tuned on the sandbox validation set (plan step 12).
    dialogue_lipsync_enabled: bool = False
    # Merge of integration/rc4-redesign into sandbox (owner decision 2026-11-24): sandbox's #1027 per-shot currency,
    # off by default so integration/rc4-redesign's rules hold. On: new directions, storyboards and plans pin per-shot
    # text (``shotBeats``, ``shotDirections``, ``shotContexts``), new frames and clips record ``inputReferences`` and
    # ``spokenLine``, frames and clips read sheet images live, and current frames and clips of earlier storyboards and
    # plans are copied instead of drawn again. Off: none of that is written or done. A document already written with
    # #1027 pins is still read the #1027 way (forward only).
    rc3_per_shot_currency_enabled: bool = False
    # Merge of integration/rc4-redesign into sandbox (owner decision 2026-11-24): sandbox's #1030 dialogue path (v2
    # reads sped up to at most 1.15x, several speakers muxed, the plan step measures every line), off by default so
    # integration/rc4-redesign's path holds everywhere (owner decision R1: the line's own eleven_v3 take, never a v2
    # read). On, the #1030 path runs unless an RC4 audio switch is on (``rc3_lipsync.rc4_audio``).
    rc3_dialogue_1030_enabled: bool = False
    lipsync_max_regenerations: int = 2      # 3 Seedance renders at most
    lipsync_stretch_min: float = 0.70
    lipsync_stretch_max: float = 1.35
    lipsync_max_audio_early_ms: int = 45    # backend defaults, never user settings
    lipsync_max_audio_late_ms: int = 125
    lipsync_word_cer_max: float = 0.15
    lipsync_verify_sample_rate: float = 1.0  # share of clips that get the re-transcribe check

    # Seedance reference binding (#962/#963). On = `{C_X}` placeholders in a video
    # prompt resolve to "from Image N" from the final reference order at submit.
    # Off = placeholders are stripped and the prompt equals today's text.
    seedance_reference_binding_enabled: bool = False

    # Hard-scene tagging (#971) — warn-only generation-risk flags on a finished Direction
    # Analysis clip. Default OFF: nothing dispatches, no clip doc changes. Policy
    # `0.1-m1` reports code D as "not checked" (a clip has no location path); `0.1`
    # is the PM doc's strict rule. Disabled codes are dropped after validation.
    hard_scene_tagging_enabled: bool = False
    hard_scene_llm_provider: str = "gemini"
    hard_scene_llm_model: str = "gemini-3.5-flash-lite"
    hard_scene_max_clips_per_call: int = 10
    hard_scene_policy_version: str = "0.1-m1"
    hard_scene_disabled_codes_csv: str = ""

    # Live eval
    live_eval_enabled: bool = False

    # Gate 1 eval — held-out project IDs (comma-separated).
    # When set, these IDs are excluded from all RAG retrieval so held-out titles
    # never leak into the model's prompt context during Gate 1 evaluation runs.
    heldout_project_ids_csv: str = ""

    # Path B judge gates (#672) — warn-only, sampled, never gate/reroll a job.
    # Gate 7: PropDesigner style/identity judge (#674). Default OFF, no behaviour
    # change until flipped; sample rate only takes effect once enabled.
    judge_gate7_enabled: bool = False
    judge_gate7_sample_rate: float = 0.30

    # Gate 3 (#675): CharacterLabeling role-classification judge only — the
    # CharSheet style/identity checks (1+2 in the issue) are parked; CharSheetGenerator
    # is a synchronous frontend route with no backend job_id for the B1 harness to
    # attach to. Default OFF, no behaviour change until flipped.
    judge_gate3_enabled: bool = False
    judge_gate3_sample_rate: float = 0.30

    # Gate 10 (#676): WebnovelTrailer frame-sample camera judge. Scoped to
    # is_trailer_mode VIDEO jobs only. Climax/cliffhanger mandatory human review
    # is a separate, unconditional surface (frontend issue #685) — not driven by
    # this sampled judge. Default OFF, 15% sample when enabled.
    judge_gate10_enabled: bool = False
    judge_gate10_sample_rate: float = 0.15

    # Gate 4 (#677 B5b): StoryAdaptation dual-model story-break judge. The most
    # expensive gate in Path B — two LLM calls per sampled job — so it is cost-gated
    # three ways: the flag, the sample rate, and scene scoping (only `reorder` and
    # `visualize` scenes are judged, since those are the transformations that can
    # actually break the story; `keep`/`compress`/`omit`/`merge` are skipped).
    # `judge_gate4_max_scenes` bounds the prompt for pathological jobs.
    # Models A and B must be DIFFERENT — two independent opinions are the whole
    # mechanism; a disagreement routes to human review and never auto-fails.
    judge_gate4_enabled: bool = False
    judge_gate4_sample_rate: float = 0.30
    judge_gate4_max_scenes: int = 12
    judge_gate4_model_a_provider: str = "gemini"
    judge_gate4_model_a_model: str = "gemini-3.8-flash"
    judge_gate4_model_b_provider: str = "openai"
    judge_gate4_model_b_model: str = "gpt-4o"

    # Gate 2 (#679, epic #678): web-novel episode auto-count on StorySplitter.
    # Two separate units, easy to conflate — keep them apart:
    #   * `episode_split_max_batch_chars` is READING-SIZED SLICING (technical): the
    #     most source text the model digests in one pass. Nothing to do with where
    #     an episode ends.
    #   * `episode_min_chars` / `episode_max_chars` is EPISODE SIZE (story): the
    #     range the AI's chosen episode boundaries should land in.
    # The episode range is a PLANNER-SUPPLIED number (doc page 25: count 10-20
    # popular titles). Until the planner confirms it, these defaults are a
    # placeholder and the range check is warn-only, never a gate.
    #
    # `episode_auto_split_enabled` is the MODE SELECTOR, not a permission bit:
    # with it on, StorySplitter runs episode mode for every job on the deploy.
    # There is no per-user toggle by design. A job may still set `auto_episodes`
    # on the request to force the path while the flag is off (probe / eval only).
    episode_auto_split_enabled: bool = False
    # #886 WP4 item 4 — a look, not a retune. `episode_split_max_batch_chars` is a
    # technical context-budget cap, not a content-size decision, so it does not need
    # the same correction #882 applies to episode_min_chars/episode_max_chars. But its
    # actual manuscript-per-batch content roughly doubles once IdConverter's tag-only
    # gate (#884) is on: 50k Korean characters (denser per char than English, no KO->EN
    # expansion) carries more story than 50k of the old translated-English output.
    # Only matters while episode_auto_split_enabled is on (currently False deploy-wide).
    # No change made here — revisit if evaluate_reading_batch_qa (episode_splitting.py:518)
    # or the model's context budget shows strain once auto-split ships for real.
    episode_split_max_batch_chars: int = 50000
    episode_min_chars: int = 4000
    episode_max_chars: int = 7000

    # Gate 2 judge (#679): "does this episode ending create curiosity?" Warn-only,
    # sampled through the B1 harness (#673). Default OFF, ~3/10 when enabled.
    judge_gate2_enabled: bool = False
    judge_gate2_sample_rate: float = 0.30
    judge_gate2_max_episodes: int = 12

    # GPU evaluator lane (#868, WP2). One `gpu_eval_{evaluator}_enabled` /
    # `_sample_rate` pair per evaluator, resolved by name in
    # `handlers/gpu_eval_generation.py` — same shape and same default-OFF discipline
    # as the judge_gate* block above, because these write to the same `eval_scores`
    # subcollection and roll up through the same `judge_rollup`.
    #
    # A missing pair reads as disabled (`getattr(..., False)`), so a new evaluator is
    # inert until someone adds its flags on purpose. That is the required direction:
    # #870 gives no evaluator blocking authority until its false-positive rate clears
    # a threshold set in advance, and this is the switch that holds it warn-only.
    #
    # Sample rate 1.0 on `noop` because it is plumbing, not a judge — it asserts
    # nothing, so there is nothing to sample down. Real evaluators default to a
    # fraction, and Golden Set calibration runs at 1.0 regardless (sampling is
    # deterministic per evaluated job, so a 30% sample of a 500-clip set is not an
    # FP rate you can trust).
    gpu_eval_noop_enabled: bool = False
    gpu_eval_noop_sample_rate: float = 1.0

    # Gate "identity" (#871, WP4): identity continuity across consecutive shots in a
    # scene. "Light" residency (small face-embedding model, not the 32B VLM). Sample
    # rate is a placeholder, not a calibrated value — #870 requires the FP rate to be
    # measured on real hardware before any evaluator gets blocking authority, and
    # `local_embeddings.py` has no model wired until #875 lands, so today this can only
    # ever return `not_applicable`. Default OFF regardless.
    gpu_eval_identity_enabled: bool = False
    gpu_eval_identity_sample_rate: float = 0.30

    # Directory holding the staged CCIP weights `local_embeddings._load_backend()` reads
    # (`<dir>/<LOCAL_FACE_MODEL name>/model_feat.onnx`). Empty means "not staged" and the
    # identity evaluator fails open to `not_applicable`. Deliberately a local path, never
    # a hub id: the worker must not pull weights at container start. Stage once onto EBS
    # with `scripts/stage_face_weights.py` (the instance store is wiped on stop/start),
    # and docker-compose.gpu.yml mounts it read-only at /models/face.
    local_face_weights_dir: str = ""

    # Gate "intent" (WP5): does the rendered clip show what it was generated to show?
    # "vlm" residency — a ~64GB Qwen2.5-VL-32B checkpoint held resident by one consumer,
    # so this cannot share a queue with the light evaluators.
    #
    # Sample rate 0.20 is a cost guard, not a calibrated value: at ~16 frames and three
    # questions per clip this is the most expensive evaluator in the lane, and #870 still
    # requires the FP rate to be measured before any blocking authority. The evaluator
    # cannot return `fail` at all (see `intent_verdict.py`), so the worst a bad sample
    # rate costs is GPU time. Default OFF regardless.
    gpu_eval_intent_enabled: bool = False
    gpu_eval_intent_sample_rate: float = 0.20

    # The VLM checkpoint the "intent" evaluator loads. Overridable so the 7B/32B choice
    # is a setting rather than an edit: it was picked on cost plus a deliberate asymmetry
    # (see `local_vlm.py`), NOT on an accuracy comparison — that comparison needs the
    # #875 labelled set. If a smaller model later matches it, change this and take the
    # speedup.
    gpu_eval_vlm_model: str = "Qwen/Qwen2.5-VL-32B-Instruct"

    # GPU queue residency (#868 amendment, 2026-09-11): one 4-GPU box, not the
    # two-tier fleet the plan assumed, so model residency dictates the queue,
    # not the job type — a 32B VLM checkpoint can't be loaded/unloaded per job,
    # so a heavy VLM job and a small identity job must not share a consumer.
    # Queue names are env-driven (not hardcoded in gpu_broker.py) so ops can
    # repin without a code change; which evaluator uses which queue is a fact
    # about the evaluator, not the deployment, so that mapping stays in code
    # (`EVALUATOR_QUEUE` in `handlers/gpu_eval_generation.py`).
    gpu_eval_queue_vlm: str = "mithril_eval_gpu"
    gpu_eval_queue_light: str = "mithril_eval_gpu_light"

    # Redis for the GPU lane specifically. Empty means "use redis_url" — the
    # single-box local `docker compose` path (#868/#879's no-GPU acceptance
    # run) where there is only one Redis. On the real deploy this MUST be a
    # Redis local to the GPU box: the box is us-east-2, `redis_url` is Seoul,
    # and a GPU worker doing BRPOP across regions is a latency/cost mistake,
    # not a feature. `gpu_poller.py` is what bridges the two — it reads
    # Firestore (global, already this architecture's cross-region channel —
    # see CLAUDE.md's Request Flow) and enqueues onto THIS Redis, so nothing
    # GPU-side ever talks to the Seoul Redis.
    gpu_eval_redis_url: str = ""

    # How often `gpu_poller.py` sweeps Firestore for pending gpu_eval jobs.
    gpu_eval_poll_interval_seconds: float = 2.0

    # Hard ceiling on one sweep. The GPU box runs for weeks without a restart, so the
    # poller's failure mode that matters is not a crash (the restart policy handles that)
    # but a HANG: an awaited Firestore read that never returns wedges the single-task loop
    # silently, nothing is ever enqueued again, and all four GPUs idle at full burn for
    # the rest of the lease. `asyncio.wait_for` turns that into a logged exception the
    # loop recovers from. Generous relative to a sweep that normally takes milliseconds —
    # this is a deadlock breaker, not a latency budget.
    gpu_eval_poll_sweep_timeout_seconds: float = 60.0

    # A sweep that keeps raising (revoked credential, a wedge the timeout above caught)
    # leaves the heartbeat stale instead of refreshing it, which is what the poller's
    # container healthcheck reads. Must exceed poll interval + sweep timeout with room to
    # spare, or a single slow-but-recovering sweep reports unhealthy.
    gpu_eval_poll_heartbeat_max_age_seconds: float = 300.0

    # Claim reaper. `ListQueueBroker` is BRPOP with no ack and no visibility timeout: the
    # moment a worker picks a message up it is out of Redis and only in that worker's
    # memory. A CUDA OOM, a deploy restart, or a SIGKILL therefore loses the message
    # outright, and the job doc is left in SUBMITTED/GENERATING where nothing looks at it
    # again (`list_pending_gpu_eval_jobs` queries PENDING only). The reaper is what makes
    # delivery at-least-once.
    #
    # THIS THRESHOLD MUST EXCEED THE SLOWEST EVALUATOR'S RUNTIME. Reclaiming a job that is
    # in fact still running double-runs it, and because a verdict is written to the single
    # doc `eval_scores/judge_{gate}`, the second run silently overwrites the first — which
    # is exactly the corruption that breaks #870's false-positive denominator if a human
    # review already pointed at the earlier verdict. When WP5's self-consistency voting
    # lands and a pass takes minutes, raise this, do not lower it.
    gpu_eval_reclaim_after_seconds: float = 1800.0

    # A job that is reclaimed, dies again, and is reclaimed forever is a poison pill that
    # would occupy a GPU for the rest of the lease. After this many attempts it goes to
    # FAILED instead, which is queryable — the point is that it stops being invisible,
    # not that it eventually succeeds.
    gpu_eval_reclaim_max_attempts: int = 3

    # Reaping cadence, independent of `gpu_eval_poll_interval_seconds`: the reclaim
    # threshold is in minutes, so sweeping for stale claims every 2s would be pure
    # Firestore read cost for nothing.
    gpu_eval_reclaim_interval_seconds: float = 300.0

    # Video technical QC (#869, WP6). ffprobe + one ffmpeg decode pass on the EXISTING
    # CPU worker — decode errors, black frames, resolution, fps, duration. Deliberately
    # NOT on the GPU queue: it is a container read, not inference, and the g7e's 48 vCPU
    # are needed to feed batched inference rather than to decode (#869 amendment).
    # Warn-only through the same B1 harness, default OFF like every other gate.
    #
    # It also owns the duration check WP5 would otherwise spend VLM seconds on:
    # `ShotSpec.duration_seconds` vs the container's actual duration is a subtraction.
    #
    # `video_technical_qc_frame_count` frames are extracted here and written to
    # `video_technical_qc_frames_bucket` (empty = the videos bucket) so the GPU box is
    # handed URLs instead of re-pulling and re-decoding media cross-region on every pass.
    # 0 disables the frame artifact without disabling the QC.
    video_technical_qc_enabled: bool = False
    video_technical_qc_sample_rate: float = 0.30
    video_technical_qc_frame_count: int = 8
    video_technical_qc_frames_bucket: str = ""
    # Thresholds. Black ratio is the fraction of clip duration the blackdetect filter
    # flagged; a fade-to-black ending is normal, a mostly-black render is not.
    video_technical_qc_black_ratio_threshold: float = 0.20
    video_technical_qc_min_fps: float = 8.0
    video_technical_qc_min_height: int = 480

    # Series Video Guide (#702, spec Part A): a series' directing identity,
    # judged once from the glossary + one prose slice per episode, frozen and
    # inherited by every later StorySplitter job for the same series. Default
    # OFF; "a function, not a job type" — chained in-process off the
    # StorySplitter handler, never a Taskiq task (A.6).
    series_video_guide_enabled: bool = False

    # Health alerting (#786) — periodic threshold checker over the phase 1/2
    # Redis counters (#784/#785). Default OFF: every threshold below is a
    # placeholder until a week of real traffic calibrates it — same
    # measure-first discipline as the grid retry gate / BG depth gate probes.
    # An alert nobody trusts is worse than no alert.
    health_alerting_enabled: bool = False
    health_check_interval_seconds: int = 300     # gap between threshold evaluations
    health_alert_cooldown_seconds: int = 1800    # suppress repeat Sentry events per breach

    health_queue_depth_threshold: int = 500
    health_queue_depth_sustained_seconds: int = 300  # must stay breached this long before firing

    health_failure_rate_window_minutes: int = 15
    health_failure_rate_threshold: float = 0.25      # share of resolved jobs failing
    health_failure_rate_min_sample: int = 10         # ignore job_types below this resolved count

    health_dlq_growth_window_hours: int = 1
    health_dlq_growth_threshold: int = 20

    health_provider_success_rate_window_minutes: int = 60
    health_provider_success_rate_threshold: float = 0.70
    health_provider_success_rate_min_sample: int = 10

    # Maintenance scheduler (#786) — cleanup_stale_jobs (app/workers/tasks.py) had
    # no invoker until now. Runs unconditionally, not gated by health_alerting_enabled.
    stale_job_cleanup_interval_seconds: int = 1800   # matches the 30-min stale threshold

    # Character canon (#828, Gap 3 canon slice 2/5): series master + episode
    # override loader for Stage 05 story adaptation. Default OFF; issue 2/5 adds
    # only the loader with no caller, so this gate has no observable effect yet
    # until the injection issue (3/5) reads it.
    character_canon_enabled: bool = False

    # Common required rules (#977): one rules block in front of Story Adaptation, Storyboard
    # and Direction Analysis prompts, with each stage's own copies of those rules left out.
    # Default OFF; OFF renders every in-scope prompt byte-identical to before. Read once at
    # the start of each job and recorded as `common_rules` in the job's LLM meta.
    common_prompt_rules_enabled: bool = False

    # Character consistency (CC-001..CC-012, AnimeAdapter spec 2026-09-23). Research
    # work that runs only in the isolated sandbox deploy (`sandbox/`, own Firebase
    # project + VM). Default OFF so nothing it gates can reach prod by accident.
    character_consistency_enabled: bool = False

    # Step 3 Stream G wave 1 (M1-9, S3-201): the character page on the Step 3 records, and its routes
    # (``app/api/routes/rc3_step3_records.py``). Counts only together with ``rc3_step3_foundation_enabled``. With both on,
    # the sheets step shows one card per person with each look fact by its origin, and the PD can type a value or accept
    # a suggestion (a change of the record, in the PD's name). It changes no image, clip or video request and calls no
    # model. Default OFF; in no quality profile.
    rc3_step3_records_enabled: bool = False
    # Question C (opt-in per existing project, D6): the projects whose Step 3 records the routes read and change, comma
    # separated. Server configuration only; the frozen evidence project is refused whatever is listed. Owner decision
    # 2026-12-19: the cards are open to every project, so the default is "*" (every project). Who may change a card is
    # still the writers list below.
    rc3_step3_records_projects_csv: str = "*"
    # K-2 / the D6 approver rule (b): who may change a Step 3 record from the page, comma separated user IDs. Server
    # configuration only, never a browser-writable document; before design A it holds only the owner's user ID. Store
    # Phase 5 (A-08) owns the approver allowlist for approving; this one gates the page's changes until it lands.
    # Default: nobody.
    rc3_step3_records_writers_csv: str = ""

    # #1186: a project may fill its storyboard, video and final cut steps from one uploaded video. Each project turns it
    # on for itself (``videoStoryboard`` on the project). Default OFF: the routes answer 404.
    rc3_video_storyboard_enabled: bool = False

    @property
    def rc3_step3_records_projects(self) -> frozenset[str]:
        return frozenset(x.strip() for x in self.rc3_step3_records_projects_csv.split(",") if x.strip())

    @property
    def rc3_step3_records_writers(self) -> frozenset[str]:
        return frozenset(x.strip() for x in self.rc3_step3_records_writers_csv.split(",") if x.strip())

    @property
    def heldout_project_ids(self) -> frozenset[str]:
        return frozenset(x.strip() for x in self.heldout_project_ids_csv.split(",") if x.strip())

    # Internal service auth (for Next.js proxy calls)
    internal_service_secret: str = ""

    @property
    def cloudfront_url(self) -> str:
        """Get the CloudFront base URL."""
        if self.cloudfront_domain:
            return f"https://{self.cloudfront_domain}"
        return ""

    # --- Stream C · render hand-off (master plan 2026-11-27 §2, §3). Append-only; every switch off by default, and
    # off sends byte-identical requests (request snapshots in tests/test_rc4_render_*). ---------------------------
    # C-01 (S3-208 part, PC-12): a character whose face the source never shows (the identity record's face_hidden
    # constraint) gets no facial expression in the PERFORMANCE block of keyframes and clips, and neither visual check
    # asks about one.
    rc4_hidden_face_rules_enabled: bool = False
    # C-02: the reference-roles legend (#967, image_reference_roles v5) for RC3 keyframes only, through the request's
    # own opt-in (reference_roles_always). Fixes neighbour redraws, whose neighbour frames were sent under the "draw
    # every named reference exactly" header. Bible views, zone views and Pipeline A frames never read it; the global
    # IMAGE_REFERENCE_ROLES_ENABLED is unchanged.
    rc4_rc3_reference_roles_enabled: bool = False
    # C-03 (S3-409, owner decision D3): a clip is sent the references its keyframe was actually drawn with, read from
    # the frame document's `references`: the shot's own assets first and never trimmed (their face crops never dropped
    # to make room), then the keyframe's other assets, each with the keyframe's picture. A new switch: the declined
    # rc3_frame_refs_in_clip_enabled (R-5) stays off and is not read; its storyboard-text source is never used.
    rc4_clip_keyframe_refs_enabled: bool = False
    # C-04 (contract K-5, Feature 2 step 4): one rc3.request_record.v1 per distinct keyframe or clip request sent to the
    # image or video model (job, kind, model, digest of the sent text, references with role and version, package
    # version, switches, a server-assigned clientId), in projects/{id}/rc3RequestRecords. Written just before the call,
    # fail-open: a record that cannot be written never stops or changes the request.
    rc4_request_record_enabled: bool = False
    # C-08 (D9, the 06 part): the video-instruction step (06) is shown each shot's approved keyframe (the frame doc's
    # approved image, scaled down) as a reference, with a payload input naming them. Gemini runs only; with another
    # provider 06 runs unchanged. Not first-frame mode: clips are still rendered from their references. The blocks
    # half of D9 waits for SC-2.
    rc4_video_request_keyframes_enabled: bool = False
    # C-05 (S3-309, S3-305; decision CD-36, option A): with rc3_place_sets_enabled and rc3_room_rules_enabled also on, a
    # keyframe's SET block comes from the approved room of its background (contract K-4), wall by wall: the objects of
    # the wall the camera faces, of each side wall and (by name) behind the camera, with their looks, thirds, mounts and
    # count constraints; and its clip is sent the same block (W-3). The room is found through one resolver seam
    # (app/services/rc3_approved_rooms.room_key_for), which asks Stream B's K-4b only for a project on
    # rc4_room_records_projects (never the frozen one). K-4b answers None today (no record states the Bible's walls,
    # K4B-Q1), so the requests stay byte-identical. A room not approved, or whose walls do not follow the Background
    # Bible's, keeps today's text.
    rc4_approved_room_text_enabled: bool = False
    # C-07 (S3-407A, M7): each keyframe and clip records which views, crops and sheets it was sent and which Step 3
    # record versions it was drawn from (renderPins, from the Step 3 package, K-3 / A-19, read only through its entry
    # point and only for a project its gate lets in: rc3_step3_records_enabled with the foundation
    # switch, the opt-in list, never the frozen project). A clip checks its keyframe's pins against the sheets, views,
    # crops and records as they are now and records what changed since (renderPins.keyframe): reported, never
    # redrawn. No request changes; off, nothing is read or written.
    rc4_render_pins_enabled: bool = False
    # CC-3 (character consistency audit 2026-12-11, G-03/G-15; app/services/rc4_step3_staleness.py): a Direction whose
    # approved Step 3 records changed since it stored its package feeds nothing. Direction approval, the storyboard
    # (05), a frame draw or restore, the video plan (06), a clip (and its re-voice) and the final cut each refuse
    # ``step3_changed`` (409) naming the changed script IDs, and a carry-over copies frames and clips only from a
    # Direction built from the same approved records. Compares the package the Direction stored (E-03) with one built now
    # (C-07's gated reader): an unknown answer (no stored package, records switch off, a read that fails) refuses
    # nothing. Phase B review M-4: the storyboard, frame, video-plan and clip jobs (re-voice too) also ask when they run,
    # before anything is paid for, against the job's own build (the job's one-package memo opens with this switch), and
    # a refused job fails with ``step3_changed`` (``errorCode``, or the clip's error code), shown in the page's words.
    # Off: nothing is read and every response and document is as before. In no quality profile.
    rc4_step3_staleness_enabled: bool = False
    # CC-7 (character consistency audit 2026-12-11, G-05; app/core/rc4_record_voice.py): a clip's voices come from the
    # speakers' approved Step 3 records and the Voice Bible. The native clip's voice references (#1041) are the Voice
    # Bible voices the plan measured and gated (``choose_voice``), not the #1033 pick or a hash, and a voice the Bible does
    # not allow stops the clip (VOICE_NOT_APPROVED); in the clip, its re-voice and the plan's line measurement, a
    # speaker's gender is the approved record's (else the glossary's) and a staged character's life stage is its record
    # state's where the glossary has that stage (the plan's voice gate uses the same rule). Each native reference records
    # its profile and record. Reads the Step 3 package through C-07's gated reader; with no package a speaker's gender and
    # stage come from the glossary, but the native voice is still the measured one (with the Voice Bible off, the listed
    # voice the measurement uses, no longer the #1033 description cue). Turn on only with rc4_step3_staleness_enabled
    # (review M-1: the plan and its clips must read the same approved records). Off: nothing is read and every request
    # is as before. In no profile.
    rc4_record_voices_enabled: bool = False
    # CC-13 (character consistency audit 2026-12-11, G-14; owner decision D-CC-3 of 2026-12-14;
    # app/core/rc4_first_frame_voice.py): with rc3_first_frame_mode_enabled, a voiced shot also opens on its approved
    # keyframe as Seedance's real first frame. No reference audio is made or sent (that mode cannot carry it); Seedance
    # speaks the line in its own voice, and the clip is marked ``voiceAfter``: a re-voice (Audio V5; this switch acts only
    # with rc3_revoice_enabled) is queued that lays the line in the speaker's approved voice and keeps the render's own
    # track (effects, ambience) under it, ducked while a voice speaks (owner, 2026-12-15, Q2), and the final cut refuses
    # the unvoiced render until it is voiced. A shot the re-voice cannot voice (several speakers, layered lines, no
    # voice, no key) is marked ``unavailable``, keeps Seedance's voice (its speakers still pass the Voice Bible gate) and
    # is shown as needing a listen (Q1); a failed re-voice is marked ``failed`` and the clip is held from the cut until a
    # re-voice works or it is made again (Q4). Without this switch (or without re-voice), first-frame mode sends a
    # voiced shot in the reference mode with its voice references, as it should have before (the conflict fix). Off:
    # every request is as before. In no profile.
    rc4_first_frame_voiced_enabled: bool = False
    # CC-10 (character consistency audit 2026-12-11, G-20; app/core/rc4_identity_drift.py): a shadow identity drift
    # metric. After a keyframe is drawn (and kept: not sent back for a redraw by its checks), each person whose face crop
    # was sent with it is found in the drawn picture by the identity crop call (the same vision prompt as the sheet
    # crops), that face is embedded with gemini-embedding-2 and compared (cosine) with the embedding of the face crop it
    # was sent (cached once per crop picture in projects/{p}/rc4IdentityEmbeddings). The frame doc records
    # ``identityScore`` (per person: a score, or ``unscored`` with the reason). scripts/rc3_identity_drift_report.py
    # reports an episode's score distribution and each person's drift across shots. Record only: it never blocks,
    # redraws, holds or gates anything, and a failure never fails the keyframe. Any gate waits for an AUC >= 0.8 on
    # owner-labelled frames and the owner's word. Cost when on: one crop call and one embedding per scored person per
    # frame, plus one embedding per new crop picture (expected <= $0.05 per frame; run card
    # docs/audit/character-identity-2026-12-11/RUN_CARD_CC10_DRIFT.md, not approved). Acts only with
    # rc3_identity_assets_enabled (the face crops it compares with). Off: nothing is read, called or written. In no
    # profile.
    rc4_identity_drift_enabled: bool = False
    # CC-6 (character consistency audit 2026-12-11, G-04; app/core/rc4_video_plan_look.py): the video plan (06) is sent
    # each character's approved Step 3 look (C-12's words: shared traits, the base age state, the ID's own state; costume
    # included; the face left out where it is hidden) as that character asset's description, in place of the Korean
    # sheet description; asset IDs are unchanged. A character with no usable approved look keeps its description. The
    # plan records which characters were described from which record version (videoPlanLook). Reads the Step 3 package
    # through C-07's gated reader and the face-hidden constraints. Turn on only with rc4_step3_staleness_enabled (a plan
    # written from records that later change must not feed clips). Off: nothing is read and the 06 request is as before.
    # In no profile.
    rc4_video_plan_look_enabled: bool = False
    # CC-11 (character consistency audit 2026-12-11, G-13; app/core/rc4_record_names.py): the pictures of one person at
    # two ages are told apart in their reference labels: when the approved Step 3 record links IDs at different ages,
    # each ID's keyframe labels, crop labels, clip roster lines and native speaker labels add its age ("Narin (child)'s
    # face"). Names are never replaced and prompt text is unchanged. Reads the Step 3 package through C-07's gated
    # reader. Off: nothing is read and every label is as before. In no profile.
    rc4_record_names_enabled: bool = False
    # CC-1 (character consistency audit 2026-12-11, G-01/G-02/G-10; app/core/rc4_picture_pins.py): with the fact gate on,
    # a person's sheet picture is approved only by the owner's pin (POST /rc4-picture-pins: the picture the state's sheet
    # card holds, its SHA-256, under the record's current approved version), never by the Direction's approval. A pin made
    # under an older version, for another card, or for another picture holds the shot; the keyframe also holds when the
    # bytes at the pinned address are not the pinned bytes. Needs rc4_fact_gate_enabled to act. Off: nothing is read and
    # every request is as before. In no profile.
    rc4_picture_pins_enabled: bool = False
    # CC-2 (character consistency audit 2026-12-11, G-02): the identity crops of a person's pinned picture are cut when
    # the owner asks in Step 3 (one cheap vision call, to new files every time) and approved or rejected by the owner,
    # with each crop's SHA-256 stored in the pin. Keyframes and clips then use only the approved crops of the pinned
    # picture: no crop is cut while drawing, an auto or rejected crop is never sent, and a person whose pinned picture has
    # no approved crops holds the shot (FACT_CAST_NO_REFERENCE) instead of sending the whole sheet. An approved state
    # sheet is sent whole (never cut automatically). Needs rc4_picture_pins_enabled (and so the fact gate) and
    # rc3_identity_assets_enabled to act. Off: nothing is read and every request is as before. In no profile.
    rc4_approved_crops_enabled: bool = False
    # CC-4 (character consistency audit 2026-12-11, section 6.2): one cast context per consumer profile
    # (app/core/rc4_cast_context.py): keyframes, clips, storyboards and video plans store castContext (the profile, the
    # digest of what each was sent of the approved versions and pictures, the versions). A keyframe, clip, storyboard or
    # video plan job builds the Step 3 package once (a memo shared by every reader of the job) with this switch or with
    # CC-6, CC-7 or CC-11 on (Phase B review M-3: the memo changes no request). Direction's planning profile is not
    # offered (CD-61). Off (and those three off): every build and document as before. In no profile.
    rc4_cast_context_enabled: bool = False
    # CC-8 (character consistency audit G-09): a keyframe's references, identity crops and cast context travel with its
    # picture into history and come back with it on a restore (never the outgoing draw's). Built on R0.4's reference
    # budget (rc3_reference_integrity_enabled, its prerequisite). Slice 2 (G-11): with the shot spec
    # (rc3_shot_spec_enabled), a keyframe sends no character sheet of someone staging does not place in the shot (neither
    # in its visible cast nor a partner at the frame edge), even someone the scene's graph does not know; recorded as
    # specCheck.outsideScene. Off: history entries, restores and the sheets sent as before. In no profile.
    rc4_cast_integrity_enabled: bool = False
    # C-06 (S3-205, M7): with the scene graph's staging and the sheet look on, the LOOK block of a keyframe gives each
    # character with an approved Step 3 record version for its state in the scene that version's look text (shared
    # traits filled in, the state's own and the scene's outfit or condition applied, the owner's correction included),
    # in English only (Question B, proposed), and its clip is sent the same lines. Read only from the Step 3 package
    # (K-3), through C-07's gated reader (rc3_step3_records_enabled with the foundation switch, the opt-in list, never
    # the frozen project). A character with no usable approved version keeps today's line; a hidden face gets no face
    # words. Off, nothing is read or written and every request is byte-identical.
    rc4_approved_look_text_enabled: bool = False
    # C-12 (S3-202, M2): a character sheet the RC3 sheets step draws is drawn from its script ID's approved Step 3 record
    # version (shared traits, then the ID's own state; the owner's correction included), in English only (Question B,
    # proposed), with C-06's words, through a new template function: no card line, no PD-edited prompt, no edit
    # instruction. A hidden face (the source's constraint, or an approved rule for every scene) gets no face words. The
    # page reads the looks from GET /rc4-sheet-looks, only through C-07's gated package reader (the Step 3 records switch
    # with the foundation switch, the opt-in list, never the frozen project). A character with no usable approved
    # version is drawn as today, and the draw records why. Off, the route answers 404, the page reads nothing and every
    # sheet request is byte-identical.
    rc4_sheet_from_record_enabled: bool = False
    # CC-5 (character consistency audit 2026-12-11, G-07; app/core/rc4_approved_look.py TRAIT_CLASSES): with C-06's
    # approved look text, each character's LOOK line for keyframes and clips is said in two lines: who the person is
    # (anchors: gender, hair colour, eyes, face, skin, build, marks; then this age's state anchors: apparent age,
    # hairstyle) and what they wear (outfit, accessories, what they carry). The same words, only ordered by class and
    # split. Needs rc4_approved_look_text_enabled to act. Off: every LOOK line byte-identical. In no profile.
    rc4_trait_classes_enabled: bool = False
    # CC-5 (G-16, G-17; owner decision D-CC-1, 2026-12-14): on the Step 3 character page the owner may add outfits to an
    # age (several per age; each an outfit state of its own, approved on its own like any version, never automatically),
    # and the server refuses to approve a version that still lacks a field a drawing needs (the required fields of
    # app/core/rc3_step3_required_fields.json, the page's list too; an outfit takes what it does not say from its age,
    # then from the shared traits). Acts only where the Step 3 records page does (rc3_step3_records_enabled with the
    # foundation switch). Off: the page offers no outfit, the change route refuses it, and approval is as before. In no
    # profile.
    rc4_step3_outfit_states_enabled: bool = False
    # CC-12 (character consistency audit 2026-12-11, G-12; owner decision D-CC-2, 2026-12-14): one person at two ages is
    # one identity, read from the approved Step 3 record (``app/core/rc4_age_variants.py``): the oldest approved age is
    # the base; a variant shares eye colour, skin, face shape, the shared marks and the hair colour unless its age says
    # otherwise. With it, the cast context's draw and qa people carry the base state and the shared anchors; a variant's
    # sheet on the character page is anchored on the base state's approved face crop instead of ``inheritsFrom``; the
    # identity findings compare colours by record; and a keyframe of a variant adds the base face, labelled, when the
    # budget allows (fact gate, pins and approved crops on). Off: everything as before. In no profile.
    rc4_age_variants_enabled: bool = False
    # CD-105 (audit cd105-2026-12-08, F-1/F-2/F-3/F-4a/F-5a/F-5b/F-8; owner: "make sure no information gets lost between
    # steps"): who stands on which side of a door reaches the keyframe and the clip, also for a place without a
    # Background Bible room. The clip's STAGING keeps the keyframe's split place; each in-frame line names its zone and
    # its side of the door; one line says STAGING wins over the text above it; what lies beyond an open or ajar door is
    # named and "ajar" glossed once; FRAMING says where the camera stands when the foreground gives it; a roomless shot
    # that shows or looks through the far side of a door is flagged (FAR_SIDE_HAS_NO_PICTURE); a roomless zone described
    # as outside counts as beyond the place, so a shot whose camera or zone is there gets the outside SET; the keyframe
    # check asks each person's side in a split shot and does not check a shot beyond the place against the interior.
    # Stamped (v2) scene graphs only. Code-built text: no model template moves. In no quality profile. Off, no new
    # argument reaches any reader and every request is byte-identical (tests/test_cd105_handoff_off_baseline.py).
    # CD-106 (the same switch; audit F-6, the 06 half, F-7, F-4b): the storyboard (05) and the video instructions (06)
    # get each shot's facts from the walked scene graph (`shot_facts`, with the `*_facts` template variants: eight
    # lock entries); a held prop that is a Step 3 item with a drawn sheet brings that sheet to the keyframe (a code-side
    # map, no staging prompt change); a keyframe close-up keeps its over-the-shoulder partner as a blurred shoulder at
    # the frame edge (STAGING, FRAMING, the check's head count). Off: byte-identical
    # (tests/test_cd106_shot_facts_off_baseline.py).
    rc3_handoff_carry_enabled: bool = False
    # CD-109 (Step 4/5 consistency initiative, 2026-12-09; owner: "Step 5 must not start with contradictory Step 4
    # data", "do not silently accept visually inconsistent outputs"). With rc3_handoff_carry_enabled and the scene graph
    # also on: (1) a deterministic Step 4 gate in the storyboard job (Direction vs STAGING before 05 is paid for; 05's
    # prose vs STAGING and shot_facts before any keyframe is queued); a contradiction is a checkError with the shot,
    # the fields, their sources and versions, so no keyframe is queued; (2) keyframe request fixes: the edge partner's
    # hair and outfit, the room's walls from the place record when there is no Bible room, a threshold SET and camera
    # for a split shot with no foreground person, the interior picture demoted when the camera stands outside; (3) a
    # keyframe acceptance gate: a frame with a hard visual-QA finding or a blocking reference warning cannot be
    # approved, so Step 6 cannot start. Off: byte-identical (tests/test_cd109_off_baseline.py).
    rc3_step45_consistency_enabled: bool = False
    # #1120: with the CD-109 gate on, only a fact blocks the video plan (no picture, a failed draw); every model
    # judgement becomes a review reason the director accepts by approving ("Approve anyway", through
    # POST /rc3-approvals/frames), a background that fails only on doubled items no longer counts as people, and the
    # refusal names shots and sentences. Acts only with the CD-109 gate on (rc3_step45_consistency_enabled,
    # rc3_handoff_carry_enabled, rc3_scene_graph_enabled). Off: byte-identical (tests/test_cd109_off_baseline.py).
    rc3_keyframe_gate_warn_enabled: bool = False
    # #1121: a background's English copy is a set-only rewrite (place, fixed objects, materials, light; no people,
    # names, actions or story) made by POST /api/rc3-background-set on the page, so the picture is not drawn from story
    # text. Read by the page through /rc3-approvals/config (backgroundSetText); no backend request reads it. Off: rows
    # with no mode are as before and a set copy is no longer drawn from.
    rc3_background_set_text_enabled: bool = False
    # S2-A (output-first step 2, slice A, 2026-12-09; docs/audit/s2a-request-fixes-2026-12-09): three keyframe request
    # fixes the $0 replay of the 12-09 demo still showed with CD-109 on, acting only with rc3_step45_consistency_enabled,
    # rc3_handoff_carry_enabled and the scene graph also on (rc3_step5_request_fixes.enabled): A1 a camera inside the
    # place at its door looking out gets the room picture demoted to the door's look (or left out) instead of the set;
    # A2 a blocked door is worded as blocking, never as held open; A3 a prop description carried over a scene boundary
    # drops its momentary state (ringing, vibrating, an alarm on screen). Off: byte-identical
    # (tests/test_s2a_off_baseline.py).
    rc3_step5_request_fixes_enabled: bool = False
    # Hands off the door (2026-12-14; docs/audit/hand-on-door-2026-12-14; app/core/rc3_door_hands_off.py): with S2-A on
    # (rc3_step5_request_fixes.enabled), a door someone blocks with a foot or their body, by staging's own words (the
    # block's detail and the blocker's performance in that shot; a hand word means nothing is added), is worded "foot in
    # the gap, hands off the door" on STAGING's door line (keyframe and clip), in the 05/06 facts (blocked_with, with a KO
    # rule) and asked in the keyframe check; the "STAGING wins" line then covers how a door is blocked. In no profile.
    # Off: byte-identical (tests/test_rc3_door_hands_off.py).
    rc3_door_hands_off_enabled: bool = False
    # Fact authority, Slice 1 (owner 2026-12-10: "Approved information is the source of truth"; app/core/rc4_fact_gate.py):
    # the fact status of what each shot shows and a pre-generation gate. The storyboard job stops before 05 is paid for
    # when a shot needs a fact that is missing, not approved by the owner, or contradicted by Direction, and adds 05's
    # own contradictions to checkErrors; the keyframe job holds a shot before any paid call. Each hold is a task for the
    # step that owns the fact, recorded as ``factGate``; no fact is ever written or assumed. Needs the Step 3 package
    # (the Step 3 records gate) and the scene graph's stamped readers; without them every shot is held. Off:
    # byte-identical (tests/test_rc4_fact_gate_off_baseline.py). In no quality profile.
    rc4_fact_gate_enabled: bool = False
    # G1a (Direction and storyboard audit 2026-12-19; app/core/rc4_cast_gate.py): the people part of the gate above, for a
    # project whose places and objects are not approved yet. Acts only while rc4_fact_gate_enabled is off. A shot is held,
    # before 05 and before any picture is paid for, while a person in it (not an extra) has no approved Step 3 card, no
    # sheet picture, or a sheet that shows another version of them than this episode uses (G2, rc4_sheet_version); the
    # hold is recorded as ``factGate`` with what to do. A project that does not use the Step 3 cards is not held. Off:
    # nothing is read or written (tests/test_rc4_cast_gate.py).
    rc4_cast_gate_enabled: bool = False

    # Owner, 2026-12-19 (the storyboard is made from what was approved in Step 3 and Step 4): with the people's check above
    # on, a shot is held too while a place or an object in it waits for the person's approval in Step 3. A place counts as
    # approved only as its card showed it; an object without a Step 3 card does not hold. Off: neither is asked for.
    rc4_source_approvals_enabled: bool = False

    # Direction and storyboard audit G5 (2026-12-19): 05 is sent ``shot_intent``, one line per shot from the reading
    # Direction already wrote (is this a moment that must land, its effect, the scene's tension, why this camera, what
    # not to show yet), with its block (app/prompts/rc4_shot_intent.py). No new call. Off, or a direction with no
    # reading: the 05 request is unchanged (tests/test_rc3_key_shots.py).
    rc4_shot_intent_enabled: bool = False

    # Fact authority, Slice 4 (owner brief 2026-12-13, "structured prompt compiler"): with the fact gate on and the
    # shot's approved layout planned, every keyframe and clip request is compiled as a render contract
    # (app/core/rc4_render_contract.py): approved facts (LOOK, WORLD/SCALE, story state) and shot instructions (first
    # moment, FRAMING, 05/06 prose, PERFORMANCE) in two sections; prose that contradicts the snapshot removed and
    # reported; each object in view sent its approved design picture; the contract stored on the keyframe and its clip
    # held unless compiled from the same facts and instructions; 05 recompiled from a corrected Direction. Needs
    # rc4_fact_gate_enabled to act. Off: byte-identical (tests/test_rc4_render_contract_off_baseline.py).
    rc4_render_contract_enabled: bool = False

    # Fact authority Slice 5 (2026-12-14, with CC-9's hair anchors): after a keyframe is drawn through the render
    # contract, one vision check asks hard multiple-choice questions computed from that contract alone (an open door's
    # swing and hinge side, the camera angle against the solved pitch, each person's approved hair colour and length,
    # invented doors/windows/archways, a leaf in an archway, an invented structural wall finish) and code judges the
    # answers (app/core/rc4_visual_facts.py). A failure of a calibrated kind is redrawn through the same contract (every
    # check asked again) up to rc4_visual_facts_max_redraws times; otherwise the frame waits for the owner (redraw, or
    # accept it explicitly with a reason). A clip whose keyframe did not pass holds. The solver also never looks down
    # more steeply than 40 degrees unless the Direction asks for overhead. Acts only with rc4_fact_gate_enabled and
    # rc4_render_contract_enabled. Off: byte-identical (tests/test_rc4_slice5_visual_facts_off_baseline.py).
    rc4_visual_facts_enabled: bool = False
    rc4_visual_facts_max_redraws: int = 2
    # Production overhaul (2026-12-18): story severity, apart from how good the picture looks. Each finding of the
    # keyframe/clip plan check (visualQa) and of the fact check (visualFacts) gets an ``impact`` (critical / major /
    # minor / acceptable) and a ``dimension`` (story or picture); the frame records ``storySeverity``, ``storyReview``,
    # ``storyUnverified`` and ``pictureNotes``. A critical story finding is shown hard, stands unless the escalation
    # answers that question as planned, and sends the frame to the owner (or to a redraw the calibrated kinds already
    # allow); a critical question answered unsure is unverified, never a pass. A critical or major finding gets a
    # ``likelySource`` (direction / storyboard / reference_delivery / prompt / image), and no automatic redraw is made
    # when it is upstream (the same instructions would fail again). Off: byte-identical (no new field, no new read).
    rc4_qa_story_severity_enabled: bool = False

    # Fact authority Slice 6 (2026-12-15, owner decision packet item 8): fact synchronisation. When an approved fact
    # changes (a character, gender, voice, outfit, object, place, facing or scale), every storyboard frame, keyframe,
    # clip and cut made from the older version is listed as stale with its reasons (app/core/rc4_fact_sync.py, read by
    # GET /rc4-fact-sync), the cut refuses a stale or unchecked take, a stale cut cannot be accepted as the final video,
    # and a 05 frame can be brought up to date at $0 (reset=resync) when its words still fit the new facts. Redraws are
    # only offered, never started. It reads what CC-3, Slice 4 and Slice 5 record, never a second fingerprint. Acts only
    # with rc4_fact_gate_enabled. Off: byte-identical (tests/test_rc4_slice6_fact_sync_off_baseline.py).
    rc4_fact_sync_enabled: bool = False

    # World model prototype (2026-12-10, owner brief "integrated spatial, scale & story continuity"; SC002-SC003 first):
    # a keyframe whose place has an approved ``rc4.world.v1`` record (projects/{p}/rc3WorldModels/{BG:...}; rooms,
    # doors, furniture and the cast's heights in metres, plus the approved pictures with their camera) is planned from
    # that one record (app/core/rc3_world_model.py): the camera is solved from staging, the WORLD and SCALE blocks
    # replace SET, the room picture is sent only when its camera looked the same way (else crops of what is in view;
    # never a room picture for a corridor shot), the previous frame is labelled when the view changes, the soft QA asks
    # layout and size, and a scene that goes on in the same place waits for the last frame of the scene before. A place
    # with no approved record, or a shot the record cannot place, is drawn exactly as before. Off by default and in
    # every profile; off, nothing is read and the request is byte-identical.
    rc3_world_model_enabled: bool = False
    # With the world model: a flat layout guide image rendered from the record for the shot's camera (MS and wider).
    rc3_world_guide_enabled: bool = False

    # --- Stream F1 · CEO Feature 1, adaptation fidelity (master plan 2026-11-27 §2, §3). Append-only; every switch off
    # by default, and off leaves the stored data byte-identical (snapshot in tests/test_rc3_adaptation_rules.py). ------
    # F1-02 (1b, the deterministic layer): with rc3_source_checks_enabled also on, the source checks add the coverage per
    # target length and knowledge-timeline findings of app/core/rc3_adaptation_rules.py and an `adaptation` record to
    # the run's `sourceChecks`. Warn-only (D12): never in checkErrors, never blocks approval or Direction, no model or
    # provider call, no prompt change. The Step 2 page has no wording for the new codes yet and lists none of them.
    rc4_adaptation_rules_enabled: bool = False
    # --- Stream B · environments (master plan 2026-11-27 §2, §3). Append-only; every switch off by default, and off
    # sends byte-identical requests (tests/test_rc3_bible_room_switch.py and the switch matrix). ---------------------
    # B-01 / B-02 (S3-301, S3-304): approved place profiles. With it on, the room-record store
    # (``app/services/rc3_bible_room_store.py``) creates, changes, approves and reads the new room records
    # (``rc4.room_record.v1``, ``{projects/p}/roomRecords``) and plans imports of existing rooms as a dry run. It changes
    # no request sent to a model and writes no existing Background Bible document. Default OFF; in no quality profile.
    rc4_room_records_enabled: bool = False
    # B-03 (S3-302): the projects whose room page reads and writes room records (Question C, the owner's opt-in), as
    # comma-separated project IDs, or ``*`` for every project, as for the Step 3 cards. Empty (the default): none. The
    # frozen evidence project is refused whatever it says.
    rc4_room_records_projects: str = ""

    # --- Stream A (M1 Store phases 3-5: A-06, A-07, A-08). Append-only block. ------------------------------------------
    # The approver allowlist (D6, approver rule (b)): the user IDs whose ``owner:<uid>`` requests may approve, discard and
    # confirm Step 3 canon, and the only people the store writes for at all (machine-write review (a), condition 3).
    # Comma-separated. Server configuration, never a browser-writable document. Empty (the default): nobody, so nothing
    # is approved. Before design A it holds only the owner's user ID. Read only through ``app.core.rc3_step3_approvers``.
    rc3_step3_approver_uids: str = ""
    # AR-b: the server secret of the non-secret session reference (a keyed hash of the session ID) that every approval,
    # discard and confirmation records, and its key ID, stored with each reference so a rotation keeps correlation.
    # Empty (the default): no reference can be made.
    rc3_step3_session_ref_key: str = ""
    rc3_step3_session_ref_key_id: str = "k1"

    # --- OpenAI migration, Stream C · shots, duration and story continuity (2026-12-17). Both read the run's narrative
    # plan (Stream B, rc4_narrative); a run without one is directed and planned exactly as before. ----------------------
    # Beat-weighted shot allocation (app/services/rc4_continuity/allocation.py): Direction (03) and its editor are sent
    # ``beat_plan`` (seconds, shot count and shot lengths per scene from the plan's beat importance; per shot what came
    # before, what happens, what comes next, why it is needed, and the climax), with a block replacing the flat
    # "target / 5" guidance; the direction records ``beatAllocation``. Step 6 then sizes shots from it and fills or trims
    # by importance (minor first; the climax and resolution never cut). Off: byte-identical requests and plans.
    rc4_beat_shot_allocation_enabled: bool = False
    # Story continuity (app/services/rc4_continuity/continuity.py): 03 and its editor are sent ``story_continuity``
    # (who learns what and where, the emotion per beat and its cause, why each scene follows the last, setups and their
    # pay-offs); the direction records ``continuity`` with warnings (a character knowing a fact before learning it, a
    # pay-off without its setup, an emotion jump with no cause, a scene with no link to the story). Warnings only, never
    # a check error. Off: nothing is read, sent or written.
    rc4_continuity_checks_enabled: bool = False

    # --- Stream E · planning and scenes (master plan 2026-11-27 §2, §3). Append-only; every switch off by default, and
    # off sends byte-identical Direction requests (snapshot in tests/test_rc4_direction_source_off.py). ---------------
    # E-02 (roadmap SC-1, decision D9, the 03 part): Direction (03) is also sent the source paragraphs its scenes cite
    # (scene and beat source_refs), once each, in story order, each with its ID, within a size budget
    # (app/core/rc3_direction_source.py), plus a system block saying the script stays the reference. The direction doc
    # records what was sent (`sourceParagraphs`). A scene that cites nothing gets nothing; with no known citation, or a
    # source that cannot be read or no longer matches the run, the request is the one sent with the switch off. The
    # editor pass and the video-instruction step (06) are not changed.
    rc4_direction_source_paragraphs_enabled: bool = False
    # E-04c (E04B-D1 b, E04B-D3), on the switch below, rc3_step3_planning_enabled: the storyboard compares its package
    # with the one its direction stored (step3Planning.directionPackage: current, changed or unknown; never a refusal),
    # the submit route copies what the gate said onto the direction (step3Gate), and the page config says the switch is
    # on (step3Planning), so the page marks a direction started past a stop and a storyboard whose characters changed
    # since its direction. Off: all three are as before (tests/test_rc4_e04c_off_baseline.py).
    # E-04 (S3-206; CD-61: Q3 and Q7 as the Step 3 proposal states them): Direction (03), staging (the v4 path) and the
    # storyboard (05) read the Step 3 package (K-3, A-19): approved facts only, English only (Question B, CD-47).
    # Direction is sent each scene's approved people's behaviour facts (personality, speech; never a role or a
    # relationship, Q7), v4 staging each person's outfit from their state in that scene, the storyboard each person's
    # approved look. Read only through the package's gate (rc3_step3_records_enabled with the foundation switch, the
    # opt-in list, never the frozen project): Direction reuses the package E-03 builds at direction time; the storyboard
    # builds one through the render's gated reader after the person check. Each step records what it sent
    # (``step3Planning``: IDs and codes only). A request with nothing approved to send is unchanged. OFF in every
    # environment and in no quality profile: it changes text-model requests and needs paid validation (PV-12). Off,
    # every Direction, staging and storyboard request is byte-identical (tests/test_rc4_e04_planning_off_baseline.py).
    # AC-E04-1: MUST NOT be turned on anywhere until E-04b (S3-110, the graded gate: warn or stop when main characters
    # are not approved, an override recorded with its reason) exists; CD-61 switches the two on together. Its other
    # activation conditions are in intent/rc3-step3-foundation/activation-register.md (section "E-04").
    # E-04b (S3-110): this switch also turns on the graded gate on the Direction submit route (manual and automatic
    # start): a main or supporting character, or one whose role is not known, that is not approved stops Direction (409
    # step3_not_ready) unless a person on rc3_step3_approver_uids starts it with a written reason, stored beside the
    # direction (directions/{d}/step3/gate); extras, groups and narrators only warn. Off: the route is today's.
    rc3_step3_planning_enabled: bool = False

    # --- Stream D · quality checks and measurement (master plan 2026-11-27 §2, §3). Append-only; every switch off by
    # default, in no quality profile, and off leaves every check byte-identical. ---------------------------------------
    # D-04 (S3-316, M10; CD-72: built warn-only, switch off): with rc3_visual_qa_enabled, rc3_scene_graph_enabled and
    # rc3_sheet_look_enabled on, the keyframe and clip checks also ask, per shot, about the approved Step 3 record of each
    # character in the frame: its hair, its outfit (where LOOK prints the costume), its marks (not for a hidden face), and
    # that a face the record hides is hidden; no face or expression question for a hidden face. Only approved values
    # (C-06's look, read through C-07's gated package reader: the Step 3 records switch with the foundation switch, the
    # opt-in list, never the frozen project), English only (Question B, proposed). Warn-only: every such question is
    # soft, so it never redraws, escalates or blocks; a kind acts only after D-07's calibration gate. The questions share
    # the check's one vision call with the card questions, so where a card kind can act (rc3_visual_qa_redraw_kinds set)
    # they can change a card answer and so an automatic redraw (quality-register AQ-7). The check records what it asked
    # from (``visualQa.recordQuestions``). Not in rc3_env_config.EXTRA_KEYS: it changes no generation request directly.
    # Off, nothing is read and every check is byte-identical (tests/test_rc4_d04_record_questions_off_baseline.py).
    rc4_record_check_questions_enabled: bool = False

    # --- OpenAI migration Stream B · story intelligence (2026-12-17, CONTRACTS §3, §7). Append-only; off by default, and
    # off sends byte-identical Step 2 requests and writes no new run field (tests/test_rc4_narrative_step2.py). --------
    # With it on, the RC3 script job reads the whole story once more after 01, before 02 (``narrative_analysis``,
    # app/services/rc4_narrative/analysis.py): characters, conflict, beats scored by narrative function, the climax and
    # how to tell it in brief.target_duration_sec (kept, compressed, dropped with what carries it, seconds per part,
    # trade-offs). The plan is checked (``validate_plan``), repaired once, and stored on the run
    # (rc3Runs/{run}/narrative/plan, a summary in ``narrativePlan``). 02 is then sent the plan and its block, and the
    # script is checked against it (``narrativeCheck``, warn-only). A plan that fails twice, or a failed call, leaves 02
    # exactly as with the switch off, with the reason recorded; it never stops the run. In no quality profile.
    rc4_narrative_plan_enabled: bool = False
    # Legacy pins of the narrative analysis (``analysis.resolve_route``). ``route_for("narrative_analysis")`` decides
    # (NARRATIVE_ANALYSIS_PROVIDER/_MODEL/_REASONING_EFFORT, else gpt-6.2-sol at medium on OpenAI under
    # AI_DEFAULT_PROVIDER). A provider set here explicitly, or other than "gemini", pins the call to it, as A treats
    # *_LLM_PROVIDER; the model is the one used whenever the call runs on Gemini (Step 2's writing model, not the
    # routing table's smaller story-reasoning helper).
    narrative_analysis_llm_provider: str = "gemini"
    narrative_analysis_llm_model: str = "gemini-3.8-flash"
    # Largest source sent whole to the narrative analysis, in characters: a ceiling over each model family's own limit
    # (``analysis.max_source_chars``: OpenAI 200K, Gemini 400K, Anthropic 120K, unknown 60K). Korean runs about one token per character on
    # OpenAI's tokenizer, so 200K characters plus the StoryPack stays under gpt-6.2-sol's 272K-token price step (input
    # price doubles above it) and far under its 922K-token input limit. A longer source is not cut (a cut story would
    # lose its ending): the analysis is skipped, the run goes on as with the switch off, and the reason is recorded.
    narrative_analysis_max_source_chars: int = 200_000

    # Shot contract (production overhaul, 2026-12-18; app/core/rc4_shot_contract.py): with the fact gate on, each shot's
    # instructions are checked against each other before any paid keyframe draw, as part of the gate (storyboard gate,
    # start route, keyframe worker): two moments for one person (asleep and looking), a door that must stay closed or
    # unmoved while the shot embraces through it or moves it, a start already out of date (against the walked start or
    # the Direction's own start), a door swung against the approved place record (KO and EN), and, on the exact request
    # text, a person in frame sent no picture. Contradictions hold (SC_* codes, each naming the two instructions and the
    # stage that wrote each); unclear wording is a note. Acts only with rc4_fact_gate_enabled. Off: nothing is read and
    # the gate's records are as before. In no quality profile.
    rc4_shot_contract_enabled: bool = False

    # --- Production overhaul · Story Reasoning review (2026-12-18). Append-only; off by default. -----------------------
    # With it on, the RC3 Direction job ends with one review call (stage rc3_story_reasoning, task story_reasoning, always
    # Gemini 4 Neon through FIXED_ROUTES, booked on the cost ledger like every RC3 call) after 03, its editor and staging
    # have succeeded: it reads the approved script, the StoryPack, the narrative plan when one exists, the approved facts,
    # the target length and the Direction's shots, and lists material story problems with the stage that caused them
    # (app/core/rc4_story_reasoning_review.py, prompt rc4_story_reasoning). Stored on the direction doc as
    # ``storyReasoning``; critical issues show as review warnings, never as blocking errors. It reviews only: no fact,
    # script line or shot is changed. Fail-open: a failed or timed-out review is recorded and never fails the Direction.
    # Off: no read, no call, no field.
    rc3_story_reasoning_enabled: bool = False

    # Direction and storyboard audit G6 (2026-12-19), with rc3_story_reasoning_enabled and the editor pass: the review runs
    # before staging instead of at the end, and its critical or major issues that Direction itself caused go to the
    # editor once more (stage rc3_direction_editor, recorded as ``storyRepair``); issues from the script stay notes. At
    # most one extra paid call. Off: the review runs at the end and changes nothing (tests/test_rc4_story_repair.py).
    rc3_story_repair_enabled: bool = False

    # RLM PoC (P1-8, 2026-12-22): which analyzer reads the source for Step 3 candidates. ``none``: no analyzer; nothing
    # reads this and the pipeline is as it was. ``rag`` and ``rlm`` are built in P2-3 and P1-9; until then they are
    # refused where the analyzer is asked to run (app/core/source_analyzer.py). Not part of any quality profile.
    source_analyzer: Literal["none", "rag", "rlm"] = "none"
    # RLM PoC (P1-9): the PoC venv's python that runs poc/rlm-analyzer/rlm_analyzer.py (pinned RLM, whose google-genai
    # clashes with ours, so it runs as its own process). Empty: ``rlm`` is refused as not built.
    rlm_analyzer_python: str = ""
    # --- The place plan (owner decision 2026-12-19). Append-only; off by default, for every project (no list). ----------
    # With it on, Step 3 can work out each place from the script in one text call the person says yes to
    # (POST /rc3-places/plan, stage rc3_place_plan): what stands on each wall, the doors, and the spaces behind them, each
    # value stated (with a checked quote) or worked out. Code turns it into the place's ``rc4.world.v1`` record, the one
    # rc3_world_model_enabled reads, so with that switch every shot of the place and of the place beyond its door is
    # planned from it. Directing and staging are sent the plan's fixed names of spots and doors (staging is checked against
    # them, one repair inside its own), keyframes keep the place's own picture as the look where the plan has none yet,
    # a shot that looks across a door the solver cannot place is sent the next place's picture and words (from the plan, or
    # from the places the person linked), and three layout checks (hinge side, landmark's side, an extra door or window) are
    # hard: they ask for the one automatic redraw where rc3_visual_qa_redraw_kinds lists "place_plan". Two exact pictures
    # per place are drawn only when the person asks (POST /rc3-places/plan/pictures). Only that next picture acts for a
    # place without a plan. In no quality profile. Off: nothing is read and every request is byte-identical.
    rc3_place_plan_enabled: bool = False
    # 2026-12-20, acts with the switch above: a picture of a place is looked at right after it is drawn (one Gemini 4 Neon
    # call, stage rc3_room_check, app/core/rc3_room_check.py), before a person approves it and every keyframe takes its look
    # from it. Asked from the place's own plan: each thing there and on its side, its front turned the right way, standing
    # square to its wall, nothing extra, nobody in it. A thing that matters drawn wrong asks for the one second picture there
    # already was, told what was wrong; what is left is shown on the place's card. It never blocks and never fails a picture.
    # The price shown and checked before drawing includes it. In no quality profile. Off: no call, no field, byte-identical
    # (tests/test_rc3_room_check.py).
    rc3_room_check_enabled: bool = False
    # --- Steps 6-7 audit · the video as one whole (2026-12-19). Append-only; every switch off by default, in no quality
    # profile, and off sends and writes what it did before. -------------------------------------------------------------
    # Who says each line is told to the video model: only the mouth of a person in the picture moves; a voice-over and
    # someone out of the picture are heard with no mouth moving; and the copy of the line that 06 already wrote into its
    # own text is taken out, so no line is asked for twice. With rc4_revoice_layers_enabled, a line the voice step lays
    # afterwards is not asked for at all (the render keeps its room sound without an invented voice).
    rc4_native_line_wording_enabled: bool = False
    # The voice step after the render (CC-13) also lays the lines no visible mouth says: voice-overs and people out of the
    # picture, alone or after the one lip-synced line, each in its approved voice (Audio V6's layering; needs
    # rc3_dialogue_director_enabled and what CC-13 needs). It also covers a clip drawn from its references in place of
    # its keyframe. Two people who both speak in the picture still keep "needs a listen". A line that does not fit in the
    # clip holds the clip; nothing ships with a line missing.
    rc4_revoice_layers_enabled: bool = False
    # The final cut's sound where two clips meet (app/core/rc4_cut_joins.py): a fade of 0.08 s at both sides, the picture
    # untouched; every speaking clip brought to one loudness (at most 6 dB); and, where a shared scene sound runs, each
    # clip's own background a step lower outside its lines. ffmpeg only, $0.
    rc4_cut_audio_joins_enabled: bool = False
    # How two scenes meet in the final cut, from where and when they play: the same place and time is a plain cut, another
    # place or time a 0.3 s dip through black, into or out of a dream 0.6 s; and one scene's background sound crosses over
    # into the next (0.5 s either side). Acts with rc3_transitions_enabled and rc3_scene_graph_enabled. $0.
    rc4_scene_joins_enabled: bool = False
    # A glance (a detail, a look, a step closer, with nobody speaking) is planned at about 2.5 s on screen: the clip is
    # still rendered at 4 s, the shortest there is, and the Final cut opens with it cut shorter. The planner counts the
    # seconds on screen. Acts with rc3_duration_planner_enabled and the scene graph's transitions. $0.
    rc4_on_screen_length_enabled: bool = False
    # A shot that goes straight on from the one before opens on that clip's last picture only while it still looks like
    # the picture approved for this shot (the same limit as the opening check, 0.5); else on the approved picture. Changes
    # the owner's decision of 2026-12-15 (CC-13 Q3), so it needs the owner's yes. ffmpeg only, $0.
    rc4_chain_match_enabled: bool = False
    # Step 6 story audit (2026-12-19), part 1 (app/core/rc4_clip_story.py): a clip is asked for in the approved Direction's
    # own words (how it opens, what each person does in order, how it ends, its camera, its sound, the effect of a moment
    # that must land); 06's text stays beside them as the English telling, and 06 is told to leave nothing out
    # (app/prompts/rc4_clip_story.py). Staging's notes about the opening are put right where the words say otherwise. A
    # clip whose approved picture already shows what only comes in during the shot is held before it is paid for, and
    # Step 5 leaves that out of a new picture. A door that moves in the clip is told the edge it hangs on and the side it
    # opens to, from its approved place, and whether it is ever shut. What the clip's check finds is asked once more on the
    # escalation model, and left out when that does not see it (one more call for a clip with a finding). Off:
    # byte-identical (tests/test_rc4_clip_story.py).
    rc4_story_in_clips_enabled: bool = False
    # ... and where somebody comes in during a shot, or a door is stopped in it, the picture the approved ending describes is
    # drawn first (app/core/rc4_end_picture.py: one image call and one Gemini 4 Neon check, at most two of each), and sent as
    # the clip's last frame. One that does not show the ending stops the clip before it is rendered. Needs the switch above
    # and rc3_first_frame_mode_enabled. Off: byte-identical (tests/test_rc4_end_picture.py).
    rc4_end_picture_enabled: bool = False
    # The close look (app/core/rc4_close_look.py): a drawn keyframe and a clip's last picture are looked at where hands are
    # and where solid things meet, enlarged (one small call and one Gemini 4 Neon call), and what is drawn wrong is put right
    # in that same picture, at most twice (one image call each, looked at again). A last picture still wrong stops its clip. Off:
    # byte-identical (tests/test_rc4_close_look.py).
    rc4_close_look_enabled: bool = False
    # One truth per shot (app/core/rc4_shot_agreement.py, rc4_frame_words.py, rc4_unseen_face.py), needs rc3_place_plan_enabled:
    # who is in the picture, on which side, and a door that stands open when the shot opens follow the approved Direction's
    # words in every later step; what still differs (and a thing carried through the shots, or clothes, without a Step 3 card)
    # keeps the Direction from being approved without a written reason. The storyboard's frames show those words, so what is
    # shown is what is sent. A face the words keep hidden is said, asked hard, and gets no face picture. A keyframe that still
    # fails a hard question stops the shots chained after it. No model call of its own. Off: byte-identical.
    rc4_shot_agreement_enabled: bool = False
    # Prompt optimization Slice 1 (app/core/rc4_shot_record.py, app/services/rc4_shot_record.py): once a Direction is written,
    # and again when it is approved if its words or scenes changed, one structured record per shot is kept on it
    # (``shotRecord``): camera, who is where at the first frame, doors, what happens, acting, lines, with what each value was
    # taken from, and every place where the Direction's words and staging differ. Shadow only: nothing reads it, no model call,
    # never fails or holds a Direction or its approval. Off: nothing is built or stored.
    rc4_shot_record_enabled: bool = False
    # Shot record v2 (app/core/rc4_shot_record_v2.py, app/services/rc4_shot_record_v2.py): the shot as the keyframe and clip
    # workers resolve it (a person's storyboard edits, the agreement, the camera stands, the first frame's cast, hidden faces,
    # the place plan's camera), in start / during / end phases, with each value's source and every remaining difference
    # classified. Kept apart from version 1 (``directions/{d}/shotRecords/{storyboard}``), refreshed after a Direction, its
    # approval, a storyboard and a card edit, and marked stale when any input changed. Shadow only: nothing reads it, no
    # prompt changes, no model call, never fails or holds anything. Off: nothing is read, built or stored.
    rc4_shot_record_v2_enabled: bool = False
    # Part 2 (app/core/rc4_clip_joins.py): a shot that plays on at the same place and time goes on from the one before,
    # whatever the scene number: 06 and (with part 1) the clip are told what has just ended, and after the render the two
    # pictures at the cut are compared (people, hands, sides, door, things, light) by one Gemini 4 Neon call per clip,
    # which only informs. A shot that comes back to the same people at the same spots, with another between, is planned
    # to look the same way where nothing asked for is lost, and its picture is sent the earlier one; a picture drawn
    # before the switch may then be of another camera than its plan. Needs the scene graph. Off: byte-identical
    # (tests/test_rc4_clip_joins.py, tests/test_rc4_same_view.py).
    rc4_clip_joins_enabled: bool = False
    # The music track's brief is told when each scene plays, so the music can turn where the story does, and keeps one
    # theme. The same two calls as before, made only when the user asks for a track.
    rc4_music_scene_times_enabled: bool = False
    # Step 6 story audit (2026-12-19), part 3 (app/core/rc4_story_music.py): the music is read from the approved Direction
    # (each scene's tension, each shot's sound note): one piece runs for as long as the story stays at one place and time
    # and changes where the story does, and it is silent where a note says the sound stops. Applies to the sound bed's
    # music (with rc3_sound_bed_enabled) and to a track made by hand, which then needs no Gemini call. A Direction without
    # tensions keeps the music it had. Off: byte-identical (tests/test_rc4_story_music.py).
    rc4_story_music_enabled: bool = False
    # Owner review of the first exported episode (2026-12-21): its music was flat. With rc4_story_music_enabled, every clip
    # is a part of the music of its own, read from that shot's sound note, beat and purpose with more words (building,
    # a sudden accent, hushed, shocked, angry, firm, menacing...), and the music is asked to follow the picture instead of
    # staying sparse and the same; "배경 음악이 전혀 없는" is read as a stop; under a line the track steps back to half
    # (-6 dB) instead of a quarter. Off: byte-identical (tests/test_rc4_music_per_clip.py).
    rc4_music_per_clip_enabled: bool = False
    # Owner, 2026-12-31 (app/core/rc4_music_sections.py): with rc4_story_music_enabled, in place of the music per clip. The
    # music is directed by sections of the story: only what a sound note says of the music sets its sound (laughter, a door
    # or a voice no longer does); the peak is where the Direction says a moment must land; all sections share a key, a tempo
    # and a leading instrument. It is silent where a note says so, at the line or the moment in the shot it says (read from
    # the finished clips' line times), going and coming back as the note tells. Where it stops at a sound (a door, a gasp) that
    # is when the finished clip sounds, and what the approved reading takes away before a moment that must land is silent too
    # (app/core/rc4_clip_sounds.py, must_land.withhold). No model call. Off: byte-identical
    # (tests/test_rc4_music_sections.py).
    rc4_music_sections_enabled: bool = False
    # Owner, 2026-12-31: the cut's own music (no track made by hand) is several pieces, not one: a new one where the place or
    # time changes or after a long silence, if another kind of music is wanted there, each with its own tempo, mode and
    # instrument. Needs rc4_music_sections_enabled. The same price per second. Off: byte-identical
    # (tests/test_rc4_music_sections.py).
    rc4_music_songs_enabled: bool = False
    # Owner, 2027-01-01 (app/core/rc4_music_feelings.py): the music follows what the viewer should feel. One Gemini 4 Neon text
    # call reads the approved story and names a feeling of a fixed list for every shot (a battle, a fear, a loss, being moved,
    # joy, anger ...), with the words it took it from; each feeling has its own tempo, mode, instruments and what it must never
    # sound like, and the scene's tension only says how much. Read once per approved story and kept. If it cannot be read the
    # music is made as without this switch. Needs rc4_music_songs_enabled. Off: byte-identical (tests/test_rc4_music_feelings.py).
    rc4_music_feelings_enabled: bool = False
    # Owner, 2026-12-31 (app/core/rc4_music_theme.py): one theme through the songs of a cut. The theme is written
    # first, 14 s of one instrument alone, and measured: with no melody it is written once more, and then the songs are made
    # without one. Every song is made with it to listen to (the provider's conditioning_ref) and is told what the theme does
    # there. A theme the provider no longer keeps is sent back to it once, at the price of making it. A song that cannot listen
    # is made as without this switch, and the cut says so. Needs rc4_music_songs_enabled. Off: byte-identical (tests/test_rc4_music_theme.py).
    rc4_music_theme_enabled: bool = False
    # Owner, 2026-12-31 (app/core/rc4_final_mix.py): the cut's last mix, in one pass. Each line is measured and brought to one
    # loudness (as loud as the approved Direction has it; where that says nothing, half of how loud or soft it was played stays), the music, the place and the effects lie a set distance under
    # the voices, the music steps back under a line (further under a soft one, and comes back slowly), a little of the place stays in a
    # silence, and the film ends at rc3_master_lufs / rc3_master_true_peak with one gain
    # and a limiter, whoever made its music (it was -14 with a track and -16 without). Takes the place of the volume matching
    # of rc4_cut_audio_joins_enabled and of the two older loudness passes; if it fails, those do it. ffmpeg only, no model
    # call. Off: byte-identical (tests/test_rc4_final_mix.py).
    rc4_final_mix_enabled: bool = False
    # Owner, 2026-12-31 (app/core/rc4_sound_plan.py): one plan of what is heard. The sounds a shot's approved note or action names
    # (a clap, a slammed door, a collision, footsteps, cloth) are found and timed in the finished clip: one the clip has is
    # made clear, one it does not have is made (ElevenLabs sound effect, 2 s each, at most 2 in a shot and 12 in a cut, cached),
    # a blow whose moment is not known is left out and reported. A place sounds as its notes say. Music steps back for a blow, and
    # comes back once in more than 15 s without any where no note asks for the silence. The check of a finished clip is asked, in
    # the call it already makes, when each blow happens. Needs rc4_final_mix_enabled, rc4_music_sections_enabled and
    # rc3_sound_bed_enabled. Off: byte-identical (tests/test_rc4_sound_plan.py).
    rc4_sound_plan_enabled: bool = False
    # Part 4 (app/core/rc4_first_viewer.py, POST /rc3-cut-jobs/{id}/first-viewer): a person may have a finished cut watched
    # by a first viewer. One Gemini 4 Neon call is sent the film alone and tells what it understood, a second compares that
    # with the approved story; the cut then says which scenes and moments came through and at which second the story
    # breaks. Only on a person's yes to the cost; nothing is made again. Off: the route answers 404 and a cut does not store
    # its timeline (tests/test_rc4_first_viewer.py).
    rc4_first_viewer_enabled: bool = False
    # Owner review 2026-12-20 (app/core/rc4_mouth_voice.py): every mouth in the picture speaks with its approved voice, on
    # its own mouth's timing. A re-voice chains the takes of a shot whose lines are all said by visible mouths (two
    # speakers kept the video model's voices before), a warp past the strict check is still laid within 0.5x-2.0x and
    # 120 ms early / 200 ms late (it was laid unwarped), and an unwarped line starts where its mouth says it and ends
    # inside the clip. Off: byte-identical (tests/test_rc4_mouth_voice.py).
    rc4_mouth_voice_enabled: bool = False
    # Owner review 2026-12-20 (app/core/clip_checks.py ``keep_span``): the final cut keeps one uncut part of a clip the video
    # model cut inside, when that part holds every line (or, with none, is most of the clip and its opening). A trim the
    # person set is never changed. Off: byte-identical (tests/test_rc4_inner_cut_trim.py).
    rc4_inner_cut_trim_enabled: bool = False
    # Owner review 2026-12-20: a young child or a pre-teen is never approved with a ready-made voice (all are adults');
    # the Voice Bible asks for a voice designed for that age first. Off: approved as before.
    rc4_child_voice_enabled: bool = False
    # Owner review of clips 3-3, 3-4, 3-5 2026-12-20 (app/core/rc4_clip_review_words.py): the long clip text says each door's
    # look and size, that it is the only door, that it swings once, that whoever pushes it shut from the side it is pulled
    # shut from pulls it, and that only the speaker's lips move. Off: byte-identical (tests/test_rc4_clip_review_words.py).
    rc4_clip_review_words_enabled: bool = False
    # Owner review of clip 1-2 2026-12-20 (app/core/clip_checks.py, light_jumps): the free clip checks also measure the
    # picture's brightness and flag a flicker (the light leaves its level and comes back within a moment). Warn-only.
    # Off: the checks are as before.
    rc4_light_check_enabled: bool = False
    # Owner review 2026-12-20 ("suara double", app/core/rc4_own_voice.py): under a re-voiced line the render's own track
    # is turned down from a little before the first word heard to a little after the last, and wherever it holds a voice
    # the word times missed (a gasp, a hum). Off: the bed is laid as before.
    rc4_own_voice_duck_enabled: bool = False
    # Owner review of clip 3-1 2026-12-20 (app/core/rc3_duration.py, action_before_lines): a dialogue shot's length also
    # holds what is done in it before its line, or between its lines (Narin opens the door and walks into Eunho, then
    # speaks): the 4 s clip ran out in the middle of her line. Off: a dialogue shot is timed from its speech alone.
    rc4_action_time_enabled: bool = False
    # Owner review of clips 3-3 and 3-4 2026-12-20 ("the camera may move, but the room has to stay the same";
    # app/core/rc4_clip_story.py, place_drawn): a clip that starts from its first picture is also told, word for word,
    # the PLACE list that picture was drawn from (what stands where), and that all of it stays while the camera moves.
    # Off: byte-identical.
    rc4_clip_place_drawn_enabled: bool = False
    # Research of the clip text 2026-12-30 (app/core/rc4_clip_review_words.py, nothing_new_in_view): in a shot with a door
    # where none is opened and the camera stays, or comes closer from within the doorway, a clip told the PLACE list of its
    # first picture is not told by name of what that picture does not show (furniture out of sight, the door in whose
    # doorway the camera is), which the video model drew into the room; it is told that only more of the same place comes
    # into view. Tested on 3-4 (2 of 2 much better, neither faultless), 3-5 and 3-3 (1 of 1 passed); 1-2, outdoors, is why a
    # shot without a door is left alone. Does nothing with the compact text (rc4_compact_prompt_enabled). Needs
    # rc4_clip_place_drawn_enabled. Off: byte-identical (tests/test_rc4_clip_out_of_picture.py).
    rc4_clip_out_of_picture_enabled: bool = False
    # Research of the clip text 2026-12-30 (app/core/rc4_clip_sleeves.py): a short sleeve worn under a garment with sleeves is
    # not named in the clip's clothes: told of it, the video model drew it over the cardigan as the arm went up (3-7: 3 of 3
    # with the word, 0 of 2 with only the word left out). Not where a garment comes off, a sleeve is rolled or clothes change.
    # Tested on 3-7 only. Does nothing with the compact text (rc4_compact_prompt_enabled). Off: byte-identical
    # (tests/test_rc4_clip_sleeves.py).
    rc4_clip_sleeve_words_enabled: bool = False
    # Owner, 2026-12-31 (app/core/rc4_line_acting.py): every line is voiced as its own approved acting note says (feeling,
    # loudness, pace), the second speaker's like the first's, and "out of breath" ends after two shots or when somebody
    # speaks calmly. A breath caught before a line is in its take; a line whose speaker is not in the picture waits for its moment
    # in the shot; a voice stretched onto a mouth keeps one pace, and one played too fast is reported (owner, 2027-01-01: 1-4, 3-1).
    # Before, one loudness and one feeling went out for all a person says in a shot (3-4: a mutter sent as
    # "very angry, loudly"). Needs rc3_voice_performance_enabled, as today's direction does. Off: byte-identical
    # (tests/test_rc4_line_acting.py).
    rc4_line_acting_enabled: bool = False
    # Owner review of 1-4, 2027-01-01 (app/core/rc4_voice_melody.py): "a loud voice is not a shrill one, and hers is flat". A line's
    # voice goes up and moves as its feeling asks: strong feelings are made at the voice model's freest setting, a frightened
    # shout is asked high, a shouted statement is not sent with a full stop, and the best of up to three takes is used (each is
    # paid for). Needs rc4_line_acting_enabled. Off: the same requests, one take (tests/test_rc4_voice_melody.py).
    rc4_voice_melody_enabled: bool = False
    # Owner review of clips 3-3, 3-4, 3-8 2026-12-20 (app/core/rc4_end_picture.py, LONG_SEC): the room held in every clip
    # sent a last picture and broke in the three longest, sent none. A clip of 10 s or more also gets a last picture drawn
    # from its first (one image call and one check, at most two of each). Needs rc4_end_picture_enabled. Off:
    # byte-identical.
    rc4_end_picture_long_enabled: bool = False
    # Owner review of clip 3-4 2026-12-20 (app/core/rc4_end_picture.py, closer): an edit of the first picture keeps its
    # framing, so where the approved camera moves closer (다가간다, push in) the last picture was refused for the missing
    # move every time. Each drawn last picture is then cut closer around what the camera moves to (one small call finds it)
    # before it is checked. Needs rc4_end_picture_enabled. Off: byte-identical.
    rc4_end_picture_closer_enabled: bool = False
    # Owner review of clip 1-2 2026-12-20 (app/core/rc4_clip_review_words.py, backlight): where the approved words name a
    # backlight (역광), the clip is told it is glare around the person that hides their face, and that only that glare
    # swells and fades; the whole picture's brightness never flickers. Off: byte-identical.
    rc4_backlight_words_enabled: bool = False
    # Owner decision 2026-12-20 (app/core/rc4_auto_remake.py): a finished clip that cuts to another view partway through,
    # or whose room changes (the frame measurement's IN_CLIP_CUT, or the AI check's cut / place_stays finding), is made
    # once more by the same job before the chain goes on; the second take is kept and the first stays in its history. A
    # remake that fails puts the first take back. Costs one more render for such a clip. Off: byte-identical.
    rc4_auto_remake_enabled: bool = False
    # Seedance research 2026-12-20: the clip is sent a short single-language text built from the same approved facts.
    rc4_compact_prompt_enabled: bool = False
    # P3 of the Seedance research (2026-12-20): a door that moves, is held, or has somebody on each side of it in a shot is in
    # that shot's first picture: a camera planned in its doorway is planned again where the door shows, the check asks for
    # it, and the hand of whoever moves it is on its handle where the picture reaches it. Off: plans and checks as before.
    rc4_door_in_picture_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
