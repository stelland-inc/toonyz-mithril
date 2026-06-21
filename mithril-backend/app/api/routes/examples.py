"""Examples API endpoint for storing curated storyboard examples."""

import functools
import logging
import uuid

import anyio
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import require_internal_secret
from app.config import get_settings
from app.services.examples import add_example, classify_shot

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/examples", tags=["examples"])
settings = get_settings()


class ExampleRequest(BaseModel):
    genre: str
    structure_slot: str
    adaptation_action: str
    scene_summary: str
    key_line: str
    transition_note: str
    hook_strength: int = Field(default=5, ge=1, le=5)
    custom_api_key: str | None = None
    # D1Shot camera/visual fields
    shot_type: str = ""
    angle: str = ""
    movement: str = ""
    technique: str = ""   # comma-separated list
    key_pose: str = ""
    sound: str = ""
    color_hex: str = ""


@router.post("")
async def store_example(req: ExampleRequest, _: None = Depends(require_internal_secret)):
    api_key = req.custom_api_key or settings.gemini_api_key
    if not api_key:
        raise HTTPException(status_code=400, detail="No Gemini API key configured")
    try:
        labels = await anyio.to_thread.run_sync(
            functools.partial(
                classify_shot,
                scene_summary=req.scene_summary,
                key_line=req.key_line,
                transition_note=req.transition_note,
                structure_slot=req.structure_slot,
                api_key=api_key,
            )
        )
        labels_for_add = {
            k: v
            for k, v in labels.items()
            if k not in ("mg_id", "hook_id", "hook_strength")
        }
        await anyio.to_thread.run_sync(
            functools.partial(
                add_example,
                example_id=str(uuid.uuid4()),
                genre=req.genre,
                structure_slot=req.structure_slot,
                adaptation_action=req.adaptation_action,
                scene_summary=req.scene_summary,
                key_line=req.key_line,
                transition_note=req.transition_note,
                hook_strength=req.hook_strength,
                approved_by="pd",
                api_key=api_key,
                shot_type=req.shot_type,
                angle=req.angle,
                movement=req.movement,
                technique=req.technique,
                key_pose=req.key_pose,
                sound=req.sound,
                color_hex=req.color_hex,
                **labels_for_add,
            )
        )
    except Exception as exc:
        logger.error(f"[EXAMPLES] Failed to store example: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))
    return {"status": "stored"}
