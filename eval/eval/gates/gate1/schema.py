"""Gate 1 model-run Pydantic schema + flatten helper for the Mithril eval harness."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Source document models (mirror of TypeScript StoryAdaptationDocument)
# ---------------------------------------------------------------------------


class AdaptedClip(BaseModel):
    model_config = ConfigDict(frozen=True)

    clipIndex: int
    action: str
    dialogue: Optional[str] = None
    internalThought: Optional[str] = None
    emotionalBeat: str
    charactersFeatured: list[str] = Field(default_factory=list)
    characterEmotions: dict[str, str] = Field(default_factory=dict)
    focusCharacter: Optional[str] = None
    shotType: str
    cameraMovement: str
    transitionOut: str
    colorPalette: list[str] = Field(default_factory=list)
    lightingMood: str
    atmosphere: str
    estimatedDurationSeconds: float
    backgroundContext: Optional[str] = None
    propNotes: Optional[str] = None
    soundDesignHint: Optional[str] = None


class AdaptedScene(BaseModel):
    model_config = ConfigDict(frozen=True)

    sceneTitle: str
    narrativeBeat: str
    hookType: str
    adaptationAction: Optional[str] = None
    clips: list[AdaptedClip]
    charactersFeatured: list[str] = Field(default_factory=list)
    directionArchetype: Optional[str] = None
    directionStyleMood: Optional[str] = None
    cinematicApproach: Optional[str] = None
    followsReferenceIndex: Optional[int] = None
    scenePurpose: Optional[str] = None


class RagReference(BaseModel):
    model_config = ConfigDict(frozen=True)

    structureSlot: Optional[str] = None
    adaptationAction: Optional[str] = None
    hookStrength: Optional[float] = None
    keyLine: Optional[str] = None
    transitionNote: Optional[str] = None
    mgSceneType: Optional[str] = None
    mgDirection: Optional[str] = None
    hookTypeEn: Optional[str] = None
    hookDefinition: Optional[str] = None


class StoryAdaptationDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    projectId: Optional[str] = None
    partIndex: Optional[int] = None
    adaptedScenes: list[AdaptedScene]
    genre: str
    adaptationNotes: str
    estimatedTotalDuration: str
    characterSummary: list[str] = Field(default_factory=list)
    totalClipCount: Optional[int] = None
    ragReferences: Optional[list[RagReference]] = None
    ragSkipped: bool = False
    createdAt: Any = None
    updatedAt: Any = None
    jobId: Optional[str] = None


# ---------------------------------------------------------------------------
# Live-eval result models (mirror backend handler result dicts)
# ---------------------------------------------------------------------------


class StoryboardResultDoc(BaseModel):
    """Mirrors the storyboard handler result dict for live schema validation."""
    model_config = ConfigDict(extra="allow")

    scenes: list[Any]
    voicePrompts: list[Any] = Field(default_factory=list)
    characterIdSummary: list[Any] = Field(default_factory=list)
    genre: str
    adaptation_log: list[Any] = Field(default_factory=list)


class StorySplitterResultDoc(BaseModel):
    """Mirrors the story_splitter handler result dict for live schema validation."""
    model_config = ConfigDict(extra="allow")

    job_id: str
    status: str
    parts_count: Optional[int] = None


# ---------------------------------------------------------------------------
# Evaluation capture models
# ---------------------------------------------------------------------------


class ModelScene(BaseModel):
    model_config = ConfigDict(frozen=True)

    sceneIndex: int
    sceneTitle: str
    hookType: str
    adaptationAction: Optional[str] = None
    scenePurpose: Optional[str] = None
    flattened_text: str
    clipCount: int


class ModelRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    config: Literal["rag_on", "control"]
    model: str
    git_sha: str
    project_id: str
    part_index: Optional[int] = None
    genre: str
    rag_references: Optional[list[RagReference]] = None
    rag_skipped: bool
    captured_at: datetime
    scenes: list[ModelScene]


# ---------------------------------------------------------------------------
# Flatten helper
# ---------------------------------------------------------------------------

def _flatten_clip(clip: AdaptedClip) -> str:
    parts = [clip.action]
    if clip.dialogue:
        parts.append(clip.dialogue)
    if clip.internalThought:
        parts.append(clip.internalThought)
    parts.append(clip.emotionalBeat)
    return " | ".join(parts)


def flatten_adaptation(doc: StoryAdaptationDocument) -> list[str]:
    """Return one flattened string per AdaptedScene.

    Clips are joined by newline; the scene's narrativeBeat is appended as a
    final line so scene-level beat signals survive text similarity scoring.
    """
    result: list[str] = []
    for scene in doc.adaptedScenes:
        clip_texts = [_flatten_clip(c) for c in scene.clips]
        clips_joined = "\n".join(clip_texts)
        scene_text = clips_joined + "\n" + scene.narrativeBeat
        result.append(scene_text)
    return result


# ---------------------------------------------------------------------------
# ModelRun factory
# ---------------------------------------------------------------------------


def make_model_run(
    doc: StoryAdaptationDocument,
    *,
    run_id: str,
    config: Literal["rag_on", "control"],
    model: str,
    git_sha: str,
    captured_at: datetime | None = None,
) -> ModelRun:
    """Build a ModelRun from a StoryAdaptationDocument."""
    ts = captured_at if captured_at is not None else datetime.now(tz=timezone.utc)
    flat = flatten_adaptation(doc)
    scenes = [
        ModelScene(
            sceneIndex=i,
            sceneTitle=scene.sceneTitle,
            hookType=scene.hookType,
            adaptationAction=scene.adaptationAction,
            scenePurpose=scene.scenePurpose,
            flattened_text=flat[i],
            clipCount=len(scene.clips),
        )
        for i, scene in enumerate(doc.adaptedScenes)
    ]
    return ModelRun(
        run_id=run_id,
        config=config,
        model=model,
        git_sha=git_sha,
        project_id=doc.projectId,
        part_index=doc.partIndex,
        genre=doc.genre,
        rag_references=doc.ragReferences,
        rag_skipped=doc.ragSkipped,
        captured_at=ts,
        scenes=scenes,
    )
