"""The render episode the switch matrix (D-01) drives: the D11 QA-S1 slice in stored-document shape.

Material: **QA-S1 only** (``tests/fixtures/qa_s1``, synthetic, approved as interim test material under P6 and D11).
The three scenes are the D11 benchmark slice: E1 S01 (kitchen, morning), E1 S04 (silver forest, sunset to night, with
the scarred enemy Taeo) and E1 S05 (kitchen, night), four shots each. Dialogue lines are QA-S1's own (``oracle.json``
``lines``); everything else is a short English working summary written for this fixture, never a story fact the
benchmark scores against.

Why not a recorded render run: the only recorded keyframe and clip runs are of blocked material (P6) and stay
git-ignored. This episode has the stored shape (run, direction with scene graphs, storyboard, frames, video plan),
so every request builder runs on it exactly as on a stored run. Nothing here calls a provider or Firestore.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_direction

HAYUN, MIRA, DOGYEOM, TAEO = "C_HAYUN", "C_MIRA", "C_DOGYEOM", "C_TAEO"
KITCHEN, FOREST = "L_KITCHEN", "L_FOREST"
NAMES = {HAYUN: "하윤", MIRA: "미라", DOGYEOM: "도겸", TAEO: "태오"}
LOOKS = {
    HAYUN: "17, long black hair, dark brown eyes, school uniform",
    MIRA: "45, hair tied back neatly",
    DOGYEOM: "18, tall",
    TAEO: "about 30, black cloak, a long scar on the left cheek",
}
PLACES = {KITCHEN: "Hayun's kitchen (하윤의 집 부엌)", FOREST: "the silver forest (은빛 숲), a clearing with a stream"}
SCENES = ("E1_S01", "E1_S04", "E1_S05")
SHOTS = [f"SH{n:03d}" for n in range(1, 13)]


def _char(cid: str, zone: str | None, *, outfit: str = "", posture: str = "standing", facing: str = "",
          conditions: list[dict[str, Any]] | None = None, present: bool = True) -> dict[str, Any]:
    return {"entity_id": cid, "name": NAMES[cid], "present": present, "zone": zone, "posture": posture, "facing": facing,
            "outfit": outfit, "conditions": conditions or [], "interaction": None}


def _shot(shot_id: str, toward: str, events: list[dict[str, Any]] | None = None, *, kind: str = "cut_in",
          size: str = "MS", performances: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = {"shot_id": shot_id, "camera": {"size": size, "angle": "eye", "toward": toward},
           "transition_in": {"kind": kind}, "events": events or [], "in_frame": [
               {"entity_id": c, "screen": ("left", "right")[n % 2], "depth": "mid"}
               for n, c in enumerate(SHOT_CAST[shot_id])]}
    if performances:
        out["performances"] = performances
    return out


def _ev(verb: str, actor: str | None, *, target: Any = None, to: Any = None, refs: list[str], **extra: Any):
    return {"verb": verb, "actor": actor, "target": target, "to": to, "source_refs": refs, **extra}


def _perf(entity: str, nuance: str, role: str = "lead") -> dict[str, Any]:
    return {"entity_id": entity, "role": role, "nuance": nuance, "intensity": 2}


def _graph(scene_id: str, characters, shots, *, props=None, zones=None) -> dict[str, Any]:
    return {"scene": {
        "scene_id": scene_id,
        "geography": {"zones": [{"zone_id": z, "description": d} for z, d in (zones or {}).items()], "openings": []},
        "entry": {"characters": characters, "props": props or [], "openings": []},
        "shots": shots,
    }}


def scene_graphs() -> dict[str, dict[str, Any]]:
    kitchen = {"z_table": "at the kitchen table", "z_window": "by the kitchen window"}
    s01 = _graph("E1_S01", [
        _char(HAYUN, "z_table", outfit="school uniform", posture="sitting", facing=MIRA),
        _char(MIRA, "z_table", outfit="apron", facing=HAYUN),
    ], [
        _shot("SH001", KITCHEN, kind="scene_change", size="WS"),
        _shot("SH002", MIRA, [_ev("put_down", MIRA, target="p_bowls", refs=["P0002"])],
              performances=[_perf(MIRA, "warm")]),
        _shot("SH003", HAYUN, performances=[_perf(HAYUN, "cheerful")], size="CU"),
        _shot("SH004", HAYUN, [_ev("hand_over", MIRA, target="p_necklace", to=HAYUN, refs=["P0008"])],
              performances=[_perf(MIRA, "tender"), _perf(HAYUN, "surprised", "partner")]),
    ], props=[
        {"prop_id": "p_bowls", "description": "two bowls of doenjang soup", "zone": "z_table", "holder": None,
         "condition": ""},
        {"prop_id": "p_necklace", "description": "a silver necklace", "zone": None, "holder": MIRA, "condition": ""},
    ], zones=kitchen)
    s04 = _graph("E1_S04", [
        _char(HAYUN, "z_clearing", outfit="school uniform"),
        _char(DOGYEOM, "z_clearing", outfit="hiking jacket"),
        _char(TAEO, "z_trees", outfit="black cloak"),
    ], [
        _shot("SH005", TAEO, [_ev("enter", TAEO, to="z_clearing", refs=["P0024"])], kind="scene_change",
              size="WS", performances=[_perf(TAEO, "menacing")]),
        _shot("SH006", HAYUN, [_ev("use_ability", HAYUN, target=TAEO, refs=["P0028"])],
              performances=[_perf(HAYUN, "afraid")]),
        _shot("SH007", TAEO, [_ev("drop", TAEO, target="p_sword", refs=["P0029"]),
                              _ev("pick_up", DOGYEOM, target="p_sword", refs=["P0030"])],
              performances=[_perf(TAEO, "in pain"), _perf(DOGYEOM, "determined", "partner")]),
        _shot("SH008", HAYUN, [_ev("burn", None, target=FOREST, refs=["P0031"])], size="WS",
              performances=[_perf(HAYUN, "shocked")]),
    ], props=[
        {"prop_id": "p_sword", "description": "a silver sword", "zone": None, "holder": TAEO, "condition": ""},
    ], zones={"z_clearing": "the clearing by the stream", "z_trees": "between the trees"})
    s05 = _graph("E1_S05", [
        _char(MIRA, "z_table", outfit="apron", posture="sitting",
              conditions=[{"text": "bandages over both eyes", "kind": "lasting"}]),
        _char(HAYUN, "z_table", outfit="school uniform", facing=MIRA),
    ], [
        _shot("SH009", KITCHEN, kind="scene_change", size="WS"),
        _shot("SH010", MIRA, performances=[_perf(MIRA, "hiding fear")], size="CU"),
        _shot("SH011", HAYUN, performances=[_perf(HAYUN, "guilty")]),
        _shot("SH012", MIRA, performances=[_perf(MIRA, "gentle"), _perf(HAYUN, "tearful", "partner")]),
    ], zones=kitchen)
    return {"E1_S01": {"graph": s01}, "E1_S04": {"graph": s04}, "E1_S05": {"graph": s05}}


# QA-S1's own lines (oracle.json ``lines``), one per shot that speaks.
LINES = {
    "SH002": (MIRA, "“윤아, 오늘도 숲에 갈 거니?”", "P0003"),
    "SH005": (TAEO, "“그 불, 나에게 넘겨라.”", "P0025"),
    "SH006": (HAYUN, "“누구세요?”", "P0026"),
}
SCENE_SHOTS = {"E1_S01": SHOTS[0:4], "E1_S04": SHOTS[4:8], "E1_S05": SHOTS[8:12]}
SCENE_PLACE = {"E1_S01": KITCHEN, "E1_S04": FOREST, "E1_S05": KITCHEN}
SCENE_TIME = {"E1_S01": "아침", "E1_S04": "해질녘에서 밤", "E1_S05": "밤"}
SCENE_CAST = {"E1_S01": [HAYUN, MIRA], "E1_S04": [HAYUN, DOGYEOM, TAEO], "E1_S05": [MIRA, HAYUN]}
SHOT_CAST = {
    "SH001": [HAYUN, MIRA], "SH002": [MIRA], "SH003": [HAYUN], "SH004": [MIRA, HAYUN],
    "SH005": [TAEO], "SH006": [HAYUN], "SH007": [TAEO, DOGYEOM], "SH008": [HAYUN, DOGYEOM],
    "SH009": [MIRA, HAYUN], "SH010": [MIRA], "SH011": [HAYUN], "SH012": [MIRA, HAYUN],
}


def scene_of(shot_id: str) -> str:
    return next(s for s, shots in SCENE_SHOTS.items() if shot_id in shots)


def script() -> dict[str, Any]:
    scenes = []
    for scene_id, shots in SCENE_SHOTS.items():
        beats = []
        for shot_id in shots:
            if shot_id in LINES:
                speaker, text, ref = LINES[shot_id]
                beats.append({"beat_id": f"B{shot_id}", "kind": "dialogue", "actor_refs": [speaker], "text": text,
                              "delivery": "spoken", "speaker_ref": speaker, "source_refs": [ref], "event_refs": []})
            else:
                beats.append({"beat_id": f"B{shot_id}", "kind": "action", "actor_refs": SHOT_CAST[shot_id],
                              "text": f"{shot_id} 장면의 움직임.", "delivery": "visual", "source_refs": [],
                              "event_refs": []})
        scenes.append({"scene_id": scene_id, "location_ref": SCENE_PLACE[scene_id], "time_context": SCENE_TIME[scene_id],
                       "purpose": "QA-S1 slice", "estimated_duration_sec": 4 * len(shots), "beats": beats})
    return {"scenes": scenes, "adaptation_changes": []}


def direction() -> dict[str, Any]:
    shots = []
    for shot_id in SHOTS:
        scene_id = scene_of(shot_id)
        shots.append({
            "shot_id": shot_id, "scene_id": scene_id, "primary_beat_ids": [f"B{shot_id}"],
            "purpose": "QA-S1 slice", "entry_state": "", "exit_state": "", "camera_movement": "locked",
            "focus": NAMES[SHOT_CAST[shot_id][0]], "composition": "", "audio_intent": "",
            "acting": [{"actor_ref": c, "beat_id": f"B{shot_id}", "instruction": "plays the moment"}
                       for c in SHOT_CAST[shot_id]],
            "asset_ids": [f"CHAR:{c}" for c in SHOT_CAST[shot_id]] + [f"BG:{SCENE_PLACE[scene_id]}"],
        })
    return {"shots": shots}


def props_and_backgrounds() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    props = [
        {"id": f"d_{c}", "name": c, "category": "character", "description": LOOKS[c],
         "designSheetImageRef": f"https://example.invalid/sheets/{c}.png", "sheetDrawnAt": 1000 + n}
        for n, c in enumerate((HAYUN, MIRA, DOGYEOM, TAEO))
    ]
    backgrounds = [
        {"id": f"b_{loc}", "name": PLACES[loc], "description": PLACES[loc], "matchedLocationId": loc, "partIndex": 0,
         "angles": [{"angle": "medium", "imageRef": f"https://example.invalid/backgrounds/{loc}.png",
                     "sheetDrawnAt": 2000 + n}]}
        for n, loc in enumerate((KITCHEN, FOREST))
    ]
    return props, backgrounds


def direction_doc() -> dict[str, Any]:
    props, backgrounds = props_and_backgrounds()
    built = rc3_direction.build_assets(props, backgrounds)
    return {
        "direction": direction(),
        "sceneGraphs": scene_graphs(),
        "sceneGraphDigest": "dd",
        "directionDigest": "dd",
        "scriptDigest": "d0",
        **built,
    }


def brief() -> dict[str, Any]:
    """The RC3 contract's example brief (``app/prompts/rc3/data/brief.example.json``), as a run stores it."""
    import json

    from app.prompts.rc3 import contracts

    return json.loads((contracts.ROOT / "data" / "brief.example.json").read_text(encoding="utf-8"))


def run_doc() -> dict[str, Any]:
    return {
        "views": {"scriptDigest": "d0"},
        "script": script(),
        "brief": brief(),
        "model": {"provider": "gemini", "model": "gemini-3.8-flash"},
    }


def storyboard_doc() -> dict[str, Any]:
    frames = []
    for shot_id in SHOTS:
        scene_id = scene_of(shot_id)
        cast = ", ".join(NAMES[c] for c in SHOT_CAST[shot_id])
        frames.append({
            "shot_id": shot_id,
            "asset_ids": [f"CHAR:{c}" for c in SHOT_CAST[shot_id]] + [f"BG:{SCENE_PLACE[scene_id]}"],
            "start_state": f"{cast} in {PLACES[SCENE_PLACE[scene_id]]}.",
            "visual_instruction": f"Draw {shot_id}: {cast}.",
        })
    return {"status": "ready", "storyboardDigest": "sd", "directionDigest": "dd",
            "storyboard": {"frames": frames},
            "imageSettings": {"stylePrompt": "soft webtoon colour", "aspectRatio": "16:9"}}


def frame_doc(shot_id: str, *, drawn: bool) -> dict[str, Any]:
    """A frame as stored. ``drawn`` = it already has an image, so the next draw is a redraw."""
    doc: dict[str, Any] = {"shotId": shot_id, "order": SHOTS.index(shot_id), "status": "queued", "missing": []}
    if drawn:
        from app.core import rc3_keyframe_acceptance as ka
        from app.core import rc3_video

        source = next(f for f in storyboard_doc()["storyboard"]["frames"] if f["shot_id"] == shot_id)
        text = rc3_video.frame_prompt(source)
        doc.update({"status": "done", "imageKey": f"k-{shot_id}", "imageUrl": f"https://example.invalid/frames/{shot_id}.png",
                    "prompt": text, "imagePrompt": text,
                    # #1120: the director accepted the frame's review reasons, so the warn gate admits it and the
                    # combined runs still reach the clips. No request reads the list.
                    "approval": {"imageKey": f"k-{shot_id}", "storyboardDigest": "sd",
                                 "acknowledgedReasons": list(ka.JUDGEMENT_CODES + ka.REVIEW_CODES)}})
    return doc


def video_plan_doc(audio_mode: str = "silent_draft") -> dict[str, Any]:
    jobs = [{"job_id": f"VJ-{s}", "shot_ids": [s], "request_duration_sec": 5,
             "reference_ids": [f"CHAR:{c}" for c in SHOT_CAST[s]] + [f"BG:{SCENE_PLACE[scene_of(s)]}"]}
            for s in SHOTS]
    generation = {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s], "provider_prompt": f"{s}: the moment plays."}
                           for s in SHOTS]}
    return {"status": "ready", "plan": {"jobs": jobs}, "generation": generation, "budgetUsd": 20.0,
            "aspectRatio": "16:9", "storyboardDigest": "sd", "audioMode": audio_mode}


def deep(x: Any) -> Any:
    return copy.deepcopy(x)
