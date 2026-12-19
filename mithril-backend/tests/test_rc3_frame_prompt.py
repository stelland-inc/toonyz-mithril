"""The keyframe request of a planned place, said once (owner, 2026-12-19: fix the prompt first)."""

from __future__ import annotations

import io

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_place_plan as core
from app.core import rc3_posed_view as posed
from app.core import rc3_world_model as wm
from tests.test_cd105_handoff_carry import registered  # noqa: F401 - a fixture

LOOK = ("LOOK (keep exactly, as on each character's sheet):\nNarin: female; hair colour dark brown; build slim; "
        "hairstyle straight hair with light wispy bangs\nwearing cream cardigan, light-blue jeans, and white sneakers.")
PERFORMANCE = ("PERFORMANCE (keep exactly):\nNarin: strongly eyes glaring; looking at Eunho. Over the shot: send him away; "
               "this frame is its start. Not a calm face.")


def _record(**door) -> dict:
    return {"schema": wm.SCHEMA, "madeBy": wm.PLANNED, "status": "approved", "placeKey": "BG:FLAT",
            "rooms": [{"roomId": "FLAT", "label": "Flat", "polygon": [[0, 0], [4, 0], [4, 5], [0, 5]], "height": 2.4,
                       "finishes": "Cream wallpaper."},
                      {"roomId": "X_HALL", "label": "Hall", "polygon": [[-2, -2], [4, -2], [4, 0], [-2, 0]], "height": 2.4}],
            "openings": [{"openingId": "front_door", "kind": "door", "label": "Front Door", "rooms": ["FLAT", "X_HALL"],
                          "span": [[1.5, 0], [2.4, 0]], "height": 2.1, "hinge": [1.5, 0], "swingInto": "X_HALL", "wall": "S",
                          "look": "Dark grey steel door", "sized": True, **door}],
            "objects": [{"objectId": "desk", "label": "Desk", "room": "FLAT", "box": [0.2, 4.2, 1.4, 4.8], "z": [0, 0.75],
                         "size": {"w": 1.2, "d": 0.6, "h": 0.75}, "look": "Oak desk", "category": "furniture"}],
            "zones": [{"zoneId": "mid", "room": "FLAT", "at": [2, 2.5], "label": "middle"},
                      {"zoneId": "hall", "room": "X_HALL", "at": [2, -1], "label": "hall"}],
            "cast": [], "props": [], "pictures": [], "missing": []}


def _spec(size="MCU", toward="Narin", **outfit) -> dict:
    return {"framing": {"size": size, "angle": "eye", "toward": toward}, "props": [],
            "visibleCast": [{"entityId": "C_NARIN", "name": "Narin", "side": "center", "depth": "mid",
                             "outfit": {"source": "sheet", **outfit}}]}


def _plan(record, room="FLAT", at=(2.0, 2.5), doors=None, camera=None, view=None) -> dict:
    cam = {"x": 2.0, "y": 0.6, "z": 1.6, "yaw": 0.0, "hfov": 50.0, "pitch": 0.0, "room": "FLAT", **(camera or {})}
    placed = {"C_NARIN": {"entityId": "C_NARIN", "name": "Narin", "room": room, "x": at[0], "y": at[1], "lying": False,
                          "top": 1.6, "height": 1.6}}
    doors = doors or {"front_door": "closed"}
    return {"ok": True, "camera": cam, "placed": placed, "doors": doors, "behind": [], "scale": [],
            "references": {"missing": []}, "view": view or wm.view(record, wm.pose_of(cam), placed, doors, 16 / 9)}


def _compile(prose="", **over) -> dict:
    record = over.pop("record", None) or _record()
    plan = over.pop("plan", None) or _plan(record)
    return fp.compile_frame(**{**dict(
        spec=_spec(), record=record, plan=plan, prose=prose, look=LOOK,
        staging="STAGING (keep exactly):\nPlace: middle; morning, soft light.\nFront Door is closed at the start.\n"
                "In frame: Narin in the center, in the middle ground, middle, standing, drowsy, facing Front Door.",
        performance=PERFORMANCE, angle=None, looks_at={"C_NARIN": (2.0, 0.0)}, feelings={"C_NARIN": "open anger"},
        references=[], guide_sent=False), **over})


def test_a_door_outside_the_frame_is_in_no_sentence() -> None:
    """2-2 and 5-1: "draw no door" beside "the front door remains closed" and one was drawn."""
    made = _compile("Narin holds her phone up high. The front door remains closed. Narin walks toward the front door.")
    assert "holds her phone up high" in made["text"]
    assert "front door" not in made["text"].lower().replace("no door", "")
    assert [r["why"] for r in made["removed"]] == ["not_in_frame", "not_in_frame"]
    assert not fp.conflicts(spec=_spec(), record=_record(), plan=_plan(_record()), text=made["text"])


def test_one_expression_the_directions() -> None:
    made = _compile("Narin raises her phone defensively, her face full of gentle calm. A calm smile on her lips.")
    assert "eyes glaring" in made["text"] and "open anger" in made["text"]
    assert "gentle calm" not in made["text"] and "smile" not in made["text"]
    assert "raises her phone defensively" in made["text"]
    assert "Over the shot" not in made["text"] and "Not a calm face" not in made["text"]


def test_clothes_below_the_cut_are_not_told_and_the_hair_comes_first() -> None:
    close, wide = _compile()["text"], _compile(spec=_spec("LS"))["text"]
    assert "jeans" not in close and "sneakers" not in close and "cream cardigan" in close
    assert "light-blue jeans" in wide and "white sneakers" in wide
    assert close.index("wispy bangs") < close.index("female")


def test_who_is_turned_where_is_told_for_this_camera() -> None:
    """The door she faces is behind the camera: naming it had it drawn."""
    assert "standing, drowsy, facing the camera" in _compile()["text"]
    person = {"x": 0.0, "y": 0.0}
    camera = {"x": 0.0, "y": -2.0, "yaw": 0.0}
    assert fp.turned(person, (5.0, 0.0), camera) == "in profile, facing the right of the frame"
    assert fp.turned(person, (0.0, 5.0), camera) == "seen from behind"
    assert "face still clearly visible" in fp.turned(person, (0.5, 5.0), camera, True)
    assert fp.turned(person, None, camera) is None


def test_the_state_staging_adds_is_kept() -> None:
    assert "drowsy" in _compile()["text"]


def test_words_in_another_language_are_kept() -> None:
    made = _compile("나린이 휴대폰을 높이 들고 있다.")
    assert "나린이 휴대폰을 높이 들고 있다" in made["text"]


def test_the_storyboards_camera_and_style_are_not_said_again() -> None:
    made = _compile("Capture an eye level wide shot of the flat in 2D Korean webtoon style. Render with strong shadows.")
    assert "wide shot" not in made["text"] and "webtoon" not in made["text"] and "With strong shadows" in made["text"]


def test_two_people_doing_one_thing_stay_two() -> None:
    made = _compile("Narin and Eunho, both standing in the middle of the meadow under bright sunlight.")["text"]
    assert "Narin, both" not in made


def test_a_pictured_thing_is_not_described_in_words_too() -> None:
    record = _record()
    assert "Oak desk" in _compile(record=record)["text"]
    refs = [{"assetId": "WORLD:BG:FLAT:desk", "role": "background"}]
    made = _compile(record=record, references=refs)["text"]
    assert "Oak desk" not in made and "- Desk," in made


def test_a_detail_has_no_face() -> None:
    """4-3: the shoe in the door was asked for with a smile and "only part of the face"."""
    spec = _spec("ECU", toward="front_door")
    assert fp.on_a_detail(spec) and not fp.on_a_detail(_spec("ECU")) and not fp.on_a_detail(_spec("CU", toward="front_door"))
    made = _compile("Narin's white sneakers stand on the floor.", spec=spec)["text"]
    assert "With sharp" not in _compile("Narin waits, with sharp contrast.", spec=spec)["text"]
    assert "Expression" not in made and "no face" in made and "white sneakers" in made
    refs = [{"assetId": "CHAR:C_NARIN", "crop": c} for c in ("face", "body")]
    assert [r["crop"] for r in fp.for_cut(refs, spec)] == ["body"]
    assert [r["crop"] for r in fp.for_cut(refs, _spec("CU"))] == ["face"]
    assert fp.for_cut(refs, _spec("MCU")) == refs and fp.for_cut(refs[1:], _spec("CU")) == refs[1:]


def test_an_angle_against_the_directions_is_not_said() -> None:
    spec = {**_spec(), "framing": {"size": "MCU", "angle": "low", "toward": "Narin"}}
    high = "CAMERA ANGLE: a high angle, looking down about 50°."
    made = _compile(spec=spec, angle=high)["text"]
    assert "low angle" in made and "high angle" not in made
    found = fp.conflicts(spec=spec, record=_record(), plan=_plan(_record()), text=made, angle=high)
    assert [c["code"] for c in found] == ["camera_angle"] and fp.hold_message(found) is None


def test_the_main_expression_where_nothing_changes_it_on_the_way() -> None:
    def doc(path):
        p = {"entity_id": "C", "nuance": "anger.open", "start_nuance": "fear.startle", "nuance_path": path}
        return {"sceneGraphs": {"S1": {"graph": {"shots": [{"shot_id": "A", "performances": [p]}]}}, "S2": {"error": "x"}}}

    plain, stepped = doc([]), doc([{"nuance": "fear.startle", "at": 0}])
    drawn = fp.as_drawn(plain)["sceneGraphs"]["S1"]["graph"]["shots"][0]["performances"][0]
    assert drawn["start_nuance"] == "anger.open"
    assert plain["sceneGraphs"]["S1"]["graph"]["shots"][0]["performances"][0]["start_nuance"] == "fear.startle"
    assert fp.as_drawn(stepped) == stepped
    assert fp.feelings_of(fp.as_drawn(plain), "A") == {"C": "open anger"}
    assert fp.as_drawn(None) is None


def test_someone_behind_a_closed_door_holds_before_it_is_paid() -> None:
    record = _record()
    for state, held in (("closed", True), ("open", False)):
        plan = _plan(record, room="X_HALL", at=(2.0, -1.0), doors={"front_door": state})
        found = fp.conflicts(spec=_spec(), record=record, plan=plan, text="")
        assert (fp.BEHIND_DOOR in [c["code"] for c in found]) is held
        assert bool(fp.hold_message(found)) is held


@pytest.mark.parametrize("label,approved,same", [
    ("cream cardigan over a white t-shirt, light-blue jeans", "Cream cardigan over white t-shirt, light-blue jeans", True),
    ("black evening dress", "cream cardigan over a white t-shirt", False),
    ("cream cardigan", "cream cardigan, light-blue jeans and white canvas sneakers", False),
    ("", "cream cardigan", False)])
def test_the_outfit_their_picture_shows(label, approved, same) -> None:
    assert fp.outfit_shown(label, approved) is same


# --- the door in the plan and in its picture -----------------------------------------------------------------------


def _door_picture(side: str) -> tuple[bytes, list[int]]:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (400, 400), (235, 230, 220))
    draw = ImageDraw.Draw(image)
    box = [150, 50, 290, 380]
    draw.rectangle(box, fill=(196, 188, 178), outline=(60, 60, 60), width=3)
    x = 172 if side == "left" else 250
    draw.rectangle([x, 214, x + 20, 222], fill=(90, 90, 90))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue(), box


def test_a_drawn_doors_handle_and_colour_are_read() -> None:
    for side in ("left", "right"):
        image, box = _door_picture(side)
        assert posed.handle_side(image, box, 2.1) == side
        assert posed.door_colour(image, box) == "light warm grey"


def _plan_of_a_door(basis: str) -> dict:
    plan = {"rooms": [{"key": "FLAT", "label": {"en": "Flat", "ko": "방"}, "kind": "indoor", "size": {"w": 4, "d": 5, "h": 2.4},
                       "light": "", "finishes": "", "basis": "guess", "quote": "", "paragraph": "", "things": [], "spots": []},
                      {"key": "X_HALL", "label": {"en": "Hall", "ko": "복도"}, "kind": "indoor", "size": {"w": 6, "d": 2, "h": 2.4},
                       "light": "", "finishes": "", "basis": "guess", "quote": "", "paragraph": "", "things": [], "spots": []}],
            "openings": [{"id": "front_door", "kind": "door", "label": {"en": "Front Door", "ko": "현관문"},
                          "between": ["FLAT", "X_HALL"], "wall": "S", "along": 0.5, "w": 0.9, "h": 2.1, "hinge": "left",
                          "opens_into": "X_HALL", "look": "Dark grey steel door", "basis": basis, "quote": "", "paragraph": ""}]}
    record, _ = core.to_world(plan)
    return {**record, "plan": plan}


def _pictures(record, *agrees) -> list[dict]:
    return [{"pictureId": f"p{n}", "room": "FLAT", "view": "back", "layoutDigest": core.layout_digest(record), "crops": {"x": []},
             "doors": {"front_door": {"handle": "left", "colour": "light warm grey", "agrees": a}}} for n, a in enumerate(agrees)]


def test_the_plan_follows_the_side_every_picture_shows() -> None:
    record = _plan_of_a_door("stated")
    record["pictures"] = _pictures(record, False, False)
    turned = core.as_pictured(record)
    assert turned["openings"][0]["hinge"] != record["openings"][0]["hinge"]
    assert turned["plan"]["openings"][0]["hinge"] == "right" and record["plan"]["openings"][0]["hinge"] == "left"
    assert all(p["layoutDigest"] == core.layout_digest(turned) and p["doors"]["front_door"]["agrees"] for p in turned["pictures"])
    assert core.as_pictured(turned) is turned


def test_the_persons_side_and_pictures_that_differ_stay() -> None:
    mine, mixed = _plan_of_a_door("user"), _plan_of_a_door("guess")
    mine["pictures"], mixed["pictures"] = _pictures(mine, False), _pictures(mixed, False, True)
    assert core.as_pictured(mine) is mine and core.as_pictured(mixed) is mixed


def test_a_door_whose_picture_opens_the_other_way_holds() -> None:
    record = _record()
    record["pictures"] = [{"pictureId": "p", "doors": {"front_door": {"agrees": False, "handle": "left", "colour": "light grey"}}}]
    plan = _plan(record, at=(2.0, 1.0), camera={"y": 4.0, "yaw": 180.0})
    assert [c["code"] for c in fp.conflicts(spec=_spec(), record=record, plan=plan, text="")] == [fp.DOOR_PICTURE]
    assert "light grey door and frame" in "\n".join(fp.place_lines(record, plan, set(), set()))
    record["pictures"][0]["lookOnly"] = True
    assert not fp.conflicts(spec=_spec(), record=record, plan=plan, text="")


def test_the_persons_own_sentences_are_never_screened_away() -> None:
    frame = {"shot_id": "A", "start_state": "Narin raises her phone. She smiles sadly at the closed door.", "visual_instruction": "x"}
    doc = {"edits": [{"kind": "edit", "shotId": "A", "field": "start_state", "before": "Narin raises her phone.",
                      "after": frame["start_state"]},
                     {"kind": "edit", "shotId": "B", "field": "start_state", "before": "", "after": "Other."},
                     {"kind": "edit", "shotId": "A", "field": "start_state", "before": "", "after": "Taken back."}]}
    own = fp.own_words(doc, frame)
    assert own == ["She smiles sadly at the closed door."]
    made = _compile(frame["start_state"], own=own)
    assert "win over any line above): She smiles sadly at the closed door." in made["text"] and not made["removed"][1:]
    assert fp.own_words(None, frame) == []


# --- the keyframe job ------------------------------------------------------------------------------------------------


async def _job(monkeypatch, door: str, at=(2.0, -1.0), room="X_HALL", own=None):
    from app.services import rc3_world_model as service
    from app.workers.handlers import rc3_frame_generation as frames
    from tests.test_cd105_handoff_carry import _on
    from tests.test_cd105_handoff_off_baseline import keyframe_env

    state, _ = keyframe_env(monkeypatch, "S03_SH07")
    _on(monkeypatch, frames.settings)
    for switch in ("rc3_place_plan_enabled", "rc3_world_model_enabled"):
        monkeypatch.setattr(frames.settings, switch, True)
    record = _record()
    plan = _plan(record, room=room, at=at, doors={"front_door": door})
    people = [c for c in frames.rc3_shot_spec.build(state.runs.direction, "S03_SH07")["visibleCast"]]
    plan["placed"] = {c["entityId"]: {**plan["placed"]["C_NARIN"], "entityId": c["entityId"], "name": c["name"]} for c in people}

    async def prepare(*args, **kwargs):
        return {"ok": True, "plan": plan, "refs": [], "bytes": {}, "text": "WORLD (keep exactly): the old text", "questions": [],
                "previousLabel": None, "trace": {"ok": True}, "planned": True, "planRecord": record, "looksAt": {}}

    monkeypatch.setattr(service, "prepare", prepare)
    if own:
        frame = next(f for f in state.runs.storyboard["storyboard"]["frames"] if f["shot_id"] == "S03_SH07")
        state.runs.storyboard["edits"] = [{"kind": "edit", "shotId": "S03_SH07", "field": "start_state", "before": frame["start_state"],
                                           "after": f"{frame['start_state']} {own}"}]
        frame["start_state"] += f" {own}"
    return await frames.process_rc3_frame("frame-1"), state


@pytest.mark.asyncio
async def test_the_keyframe_is_sent_the_short_request_and_says_what_it_left_out(monkeypatch, registered) -> None:  # noqa: F811
    done, state = await _job(monkeypatch, "open", own="She smiles at the moon.")
    assert done["status"] == "completed"
    request = state.provider.requests[0][0]
    assert request.prompt.startswith("SHOT: ") or "\n\nSHOT: " in request.prompt
    assert "WORLD (keep exactly)" not in request.prompt and "STAGING (keep exactly)" not in request.prompt
    assert request.prompt.count("PLACE: ") == 1 and "She smiles at the moon." in request.prompt
    assert not any("WORLD" in label for label in request.reference_labels)
    check = state.runs.frame["promptCheck"]
    assert check["version"] == fp.VERSION and check["words"] == fp.word_count(request.prompt) or check["words"] > 50
    assert not any(c["hold"] for c in check["conflicts"])


@pytest.mark.asyncio
async def test_a_person_behind_a_closed_door_stops_the_job_before_it_is_paid(monkeypatch, registered) -> None:  # noqa: F811
    done, state = await _job(monkeypatch, "closed")
    assert done["status"] == "failed" and done["error"].startswith(f"{fp.BEHIND_DOOR}: ")
    assert state.provider.requests == [] and state.runs.frame["status"] == "failed"
    assert "Nothing was drawn or charged" in state.runs.frame["error"]


@pytest.mark.asyncio
async def test_an_outfit_in_the_cards_own_words_is_no_change(monkeypatch) -> None:
    from app.services import rc4_approved_look as service

    async def looks(*args, **kwargs):
        return {"C_A": {"parts": {"outfit": "cream cardigan over white t-shirt"}},
                "C_B": {"parts": {"outfit": "charcoal trench coat"}}}, {}

    monkeypatch.setattr(service, "looks_for_shot", looks)
    cast = [{"entityId": "C_A", "outfit": {"source": "event", "label": "cream cardigan over a white t-shirt"}},
            {"entityId": "C_B", "outfit": {"source": "event", "label": "a blue school uniform"}},
            {"entityId": "C_C", "outfit": {"source": "sheet"}}]
    for on, changed in ((True, {"C_B"}), (False, {"C_A", "C_B"})):
        monkeypatch.setattr(service.get_settings(), "rc3_place_plan_enabled", on)
        assert await service.outfit_changes(None, "p", "r", {}, "S", cast, job_id="j") == changed


def test_no_camera_stands_in_the_leaf_of_an_ajar_door() -> None:
    """With its hinge right, 4-4's camera stood between the leaf and the wall and saw the doorway as if wide open."""
    record, doors = _record(), {"front_door": "ajar"}
    (hx, hy), (tx, ty) = wm.door_leaf(record["openings"][0], record, "ajar")
    assert wm._in_the_wedge(record, {"x": (hx + tx) / 2, "y": (hy + ty) / 2 + 0.05}, doors)
    for x, y in (((hx + tx) / 2, (hy + ty) / 2 - 0.6), (2.0, 1.5), (3.4, -0.3)):
        assert not wm._in_the_wedge(record, {"x": x, "y": y}, doors)
    assert not wm._in_the_wedge(record, {"x": 2.0, "y": -0.1}, {"front_door": "open"})


def test_only_a_sent_rooms_own_things_are_said_to_be_out_of_sight() -> None:
    """The place's name is in every picture's id: the hall's picture had the flat's bed called out of sight (S04_SH03)."""
    record = _record()
    record["pictures"] = [{"pictureId": "X_HALL:back", "room": "X_HALL"}, {"pictureId": "FLAT:in", "room": "FLAT"}]
    plan = {**_plan(record), "behind": ["Bed"]}
    said = {a: "so not drawn: Bed" in _compile(record=record, plan=plan, references=[{"assetId": a}])["text"]
            for a in ("WORLD:BG:FLAT:X_HALL:back", "WORLD:BG:FLAT:FLAT:in", "BG:FLAT")}
    assert list(said.values()) == [False, True, True]
