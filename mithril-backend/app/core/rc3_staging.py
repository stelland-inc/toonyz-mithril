"""The staging pass over a direction's scenes (batch 3, intent rc3-shots-have-no-scene-state; spec S1).

One call per scene, in script order. The reply is checked by the scene graph engine; if it has
error-level violations, the pass is asked once to repair them. The scene's end state becomes the
next scene's ``previous_state``, so outfits, props and positions carry across scenes. A failed call
records its error for that scene and never fails the direction.

W0 (intent rc3-continuity-leaks-between-episodes): the first scene can start from the previous
episode (``opening_state``), and each scene can carry the script's ``time_context``.

The provider call is injected (``call_pass``), so this module has no I/O of its own.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import story_state

CallPass = Callable[[dict[str, Any], str, int], Awaitable[dict[str, Any]]]

_SHOT_FIELDS = (
    "shot_id", "primary_beat_ids", "composition", "camera_movement", "focus",
    "entry_state", "exit_state", "acting", "asset_ids",
)


def _shots_by_scene(direction: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for shot in direction.get("shots") or []:
        out.setdefault(shot.get("scene_id"), []).append(shot)
    return out


def _entity(asset_id: str) -> str:
    return asset_id.split(":", 1)[1] if ":" in asset_id else asset_id


def staging_payload(
    scene: dict[str, Any],
    shots: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    paragraphs: list[dict[str, str]],
    previous_state: dict[str, Any] | None,
    with_time: bool = False,
    world_state: list[dict[str, Any]] | None = None,
    timeline: dict[str, Any] | None = None,
    abilities: dict[str, Any] | None = None,
    extras: dict[str, Any] | None = None,
    constrained: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The user JSON for one scene's staging call. ``with_time`` (W0) adds the script's
    ``time_context``, so ``look`` follows the script instead of a guess. ``constrained`` (RC4 D6) is
    ``{room_context, initial_state}``: it replaces ``previous_state``."""
    beats = scene.get("beats") or []
    used = {scene.get("location_ref")}
    for beat in beats:
        used.update(beat.get("actor_refs") or [])
    for shot in shots:
        used.update(_entity(a) for a in shot.get("asset_ids") or [])
    refs = {r for beat in beats for r in beat.get("source_refs") or []}
    staged_scene: dict[str, Any] = {
        "scene_id": scene.get("scene_id"),
        "location_ref": scene.get("location_ref"),
    }
    if with_time:
        staged_scene["time_context"] = scene.get("time_context")
    if timeline is not None:
        # W6: which timeline the scene is on, and what that means for the state it starts from.
        staged_scene["timeline"] = timeline
    staged_scene["beats"] = [
        {k: beat.get(k) for k in ("beat_id", "kind", "actor_refs", "text", "source_refs")}
        for beat in beats
    ]
    payload: dict[str, Any] = {
        "scene": staged_scene,
        "shots": [{k: shot.get(k) for k in _SHOT_FIELDS} for shot in shots],
        "assets": [
            {k: a.get(k) for k in ("asset_id", "kind", "entity_ref", "description")}
            for a in assets
            if a.get("entity_ref") in used
        ],
        "source": [p for p in paragraphs if p.get("id") in refs],
        "previous_state": previous_state,
    }
    if world_state is not None:
        # W3: what earlier episodes established about this scene's characters, place and objects.
        payload["world_state"] = story_state.for_scene(world_state, used)
    if abilities:
        # W7: this scene's characters' abilities and how to use, lose or gain them.
        payload["abilities"] = abilities
    # W8: relationships and identity states, each with its own note.
    payload.update({k: v for k, v in (extras or {}).items() if v})
    if constrained is not None:
        # RC4 D6 (design §6.5.1): the room's zones and objects, and the inherited state with how firm it is.
        payload.pop("previous_state", None)
        payload["room_context"] = constrained.get("room_context")
        payload["initial_state"] = constrained.get("initial_state")
    return payload


async def stage_scenes(
    *,
    script: dict[str, Any],
    direction: dict[str, Any],
    assets: list[dict[str, Any]],
    paragraphs: list[dict[str, str]],
    call_pass: CallPass,
    model: dict[str, Any] | None = None,
    opening_state: dict[str, Any] | None = None,
    with_time: bool = False,
    world_state: list[dict[str, Any]] | None = None,
    timelines: dict[str, dict[str, Any]] | None = None,
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
    abilities_for: Callable[[dict[str, Any], list[dict[str, Any]] | None], dict[str, Any] | None] | None = None,
    extras_for: Callable[[dict[str, Any], list[dict[str, Any]] | None], dict[str, Any]] | None = None,
    constrained_for: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{scene_id: {graph, violations, repaired, error, model}}`` for every scene with shots.

    ``opening_state`` (W0) is the first scene's ``previous_state``: the previous episode's end
    state with its approved facts, as RC3 01 receives it. ``None`` keeps the empty start.

    ``timelines`` (W6): main scenes chain on the last main scene, skipping dreams and flashbacks;
    a block of scenes on another timeline starts empty and chains within itself. ``scene_world``
    gives a scene its own world state (a flashback's, as of its anchor).

    ``abilities_for(scene, its world state)`` (W7) gives the scene payload its ``abilities``;
    ``extras_for`` (W8) its ``relationships`` and ``identity_states``.

    ``constrained_for(scene, previous_state, previous_scene, timeline)`` (RC4 D6, constrained staging) gives
    ``{room_context, initial_state}``, which replace ``previous_state``. ``previous_scene`` is the chain's last
    staged scene (None at the start of the episode or of a block).
    """
    shots_by_scene = _shots_by_scene(direction)
    graphs: dict[str, dict[str, Any]] = {}
    previous: dict[str, Any] | None = opening_state
    main_previous: dict[str, Any] | None = opening_state
    block: tuple[str, dict[str, Any] | None] | None = None  # (timeline, its last end state)
    last_scene: dict[str, Any] | None = None  # the chain's last staged scene (constrained staging only)
    main_last: dict[str, Any] | None = None
    block_last: tuple[str, dict[str, Any] | None] | None = None
    for scene in script.get("scenes") or []:
        scene_id = scene.get("scene_id")
        shots = shots_by_scene.get(scene_id) or []
        if not shots:
            continue
        shot_ids = [s.get("shot_id") for s in shots]
        info = None
        if timelines is not None:
            info = _timeline_info(timelines.get(scene_id))
            if info["timeline"] == "main":
                previous, block = main_previous, None
                last_scene = main_last
            else:
                previous = block[1] if block and block[0] == info["timeline"] else None
                last_scene = block_last[1] if block_last and block_last[0] == info["timeline"] else None
        scene_state = (scene_world or {}).get(scene_id, world_state) if scene_world is not None else world_state
        payload = staging_payload(
            scene, shots, assets, paragraphs, previous, with_time=with_time, world_state=scene_state, timeline=info,
            abilities=abilities_for(scene, scene_state) if abilities_for else None,
            extras=extras_for(scene, scene_state) if extras_for else None,
            constrained=(constrained_for(scene, previous, last_scene, (info or {}).get("timeline") or "main")
                         if constrained_for else None),
        )
        entry: dict[str, Any] = {
            "graph": None, "violations": [], "repaired": False, "error": None, "model": model,
        }
        try:
            reply = await call_pass(payload, scene_id, 1)
        except Exception as exc:  # noqa: BLE001 - one scene's failure never fails the direction
            entry["error"] = f"{type(exc).__name__}: {exc}"
            graphs[scene_id] = entry
            previous = None
            last_scene = None
            if info is not None:
                # W6: a failure clears only its own chain.
                if info["timeline"] == "main":
                    main_previous = None
                    main_last = None
                else:
                    block = (info["timeline"], None)
                    block_last = (info["timeline"], None)
            continue
        violations = sg.check(reply, shot_ids, assets)
        if sg.errors(violations):
            retry = {**payload, "previous_reply": reply, "violations": sg.errors(violations)}
            entry["repaired"] = True
            try:
                repaired = await call_pass(retry, scene_id, 2)
                reply, violations = repaired, sg.check(repaired, shot_ids, assets)
            except Exception as exc:  # noqa: BLE001 - keep the first reply and its violations
                entry["repairError"] = f"{type(exc).__name__}: {exc}"
        entry["graph"] = reply
        entry["violations"] = violations
        graphs[scene_id] = entry
        previous = sg.end_state(reply)
        last_scene = scene
        if info is not None:
            if info["timeline"] == "main":
                main_previous = previous
                main_last = scene
            else:
                block = (info["timeline"], previous)
                block_last = (info["timeline"], scene)
    return graphs


_TIMELINE_NOTES = {
    "main": None,
    "flashback": (
        "Earlier than the present. world_state holds what was true then (as of {as_of}); when the "
        "'as of' is unknown it is empty: follow the source and carry no later change into this scene."
    ),
    "dream": "A dream: the dreamer is who they are now, but nothing that happens here lasts outside it.",
    "imagined": "Imagined: the characters are who they are now, but nothing that happens here lasts outside it.",
    "alternate": "An alternate reality: world_state does not apply, and nothing here lasts in the story.",
}


def _timeline_info(entry: dict[str, Any] | None) -> dict[str, Any]:
    """W6: ``{timeline, asOf, note}`` for the scene payload."""
    from app.core.story_position import anchor_text

    timeline = (entry or {}).get("timeline") or "main"
    as_of = anchor_text((entry or {}).get("asOf")) if timeline == "flashback" else None
    note = _TIMELINE_NOTES.get(timeline)
    return {"timeline": timeline, "asOf": as_of, "note": note.format(as_of=as_of) if note else None}
