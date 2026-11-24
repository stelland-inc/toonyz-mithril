"""QA Q2 overhaul (intent rc3-keyframes-drift-from-their-sheets).

In the in-order redraw of 사방신 ep.1, SH010 (the first shot of S03, with no shot to follow) drew
Narin with brown hair and a tan jacket, Baek Eunho with black hair, and another room; earlier, SH009
dressed him in a bathrobe. The image model was told only "Reference image 1 — C_NARIN_PRESENT"; the
text named hair alone (partly in Korean) and neither costume nor room. With
RC3_KEYFRAME_CONSISTENCY_ENABLED: references are named by role and character; each sheet and
background image gets a card that leads the prompt and is checked; a scene going on in the same
place follows the last shot of the scene before; ids leave the storyboard text; and a hair, costume
or place mismatch is hard, so it can redraw the frame once, the chain waiting for the redraw.
"""

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_sheet_cards as cards
from app.core import rc3_storyboard as sb
from app.core import rc3_visual_qa as qa
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import role_references
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_visual_qa import doc

EUNHO = {"hair": "short silver-grey hair with a side fringe", "eyes": "jet-black", "face": "narrow, sharp jaw",
         "build": "tall, broad shoulders",
         "costume": "navy hanbok-style long coat with silver embroidery over black sleeves, black belt, black boots",
         "accessories": "none"}
ROOM = {"door": "grey front door with a large clear glass upper panel and a silver lever handle, back wall right of centre",
        "windows": "one white-framed window on the back wall left of the door", "furniture": "single bed, left wall",
        "walls_floor": "white walls, light wood floor", "layout": "bed left, desk right, door ahead"}


def test_the_storyboard_text_loses_its_ids():
    names = {"C_NARIN_PRESENT": "Narin", "C_BAEK_EUNHO_PRESENT": "Baek Eunho", "C_NARIN_CHILD": "Narin (Child)"}
    text = ("Narin (C_NARIN_PRESENT) stands in her studio apartment (L_NARIN_STUDIO_APARTMENT). A strikingly "
            "handsome man (C_BAEK_EUNHO_PRESENT) looks at her phone (ITEM:I_NARIN_PHONE). A girl "
            "(C_NARIN_CHILD, partially visible) waves.")
    assert sb.strip_ids(text, names) == (
        "Narin stands in her studio apartment. A strikingly handsome man (Baek Eunho) looks at her phone. "
        "A girl (Narin (Child), partially visible) waves.")
    assert sb.strip_ids("Medium shot, 2D Korean webtoon style.", names) == "Medium shot, 2D Korean webtoon style."


def test_a_scene_going_on_in_the_same_place_follows_the_scene_before():
    direction = {"shots": [
        {"shot_id": "SH003", "scene_id": "S01", "asset_ids": ["BG:L_DREAM"]},
        {"shot_id": "SH004", "scene_id": "S02", "asset_ids": ["CHAR:C_NARIN", "BG:L_FLAT"]},
        {"shot_id": "SH009", "scene_id": "S02", "asset_ids": ["BG:L_FLAT"]},
        {"shot_id": "SH010", "scene_id": "S03", "asset_ids": ["CHAR:C_NARIN", "BG:L_FLAT"]},
    ]}
    assert sb.continuing_shot(direction, "SH010") == "SH009"
    assert sb.continuing_shot(direction, "SH004") is None  # the dream is another place
    assert sb.continuing_shot(direction, "SH009") is None  # not a scene start
    assert sb.continuing_shot(direction, "SH003") is None


def test_cards_are_kept_by_the_image_they_were_read_from():
    assert cards.card_key("character", "https://cdn/a.png") == cards.card_key("character", "https://cdn/a.png")
    assert cards.card_key("character", "https://cdn/a.png") != cards.card_key("character", "https://cdn/b.png")
    assert cards.look_line("Baek Eunho", EUNHO) == (
        "Baek Eunho: hair short silver-grey hair with a side fringe; eyes jet-black; face narrow, sharp jaw; "
        "build tall, broad shoulders; wearing " + EUNHO["costume"] + ".")
    assert "wearing" not in cards.look_line("Baek Eunho", EUNHO, costume=False)
    block = cards.place_block(ROOM)
    assert block.startswith("PLACE (keep exactly") and "Door: grey front door" in block
    assert cards.place_block(None) is None
    assert cards.clean({"hair": " long black hair. ", "eyes": "brown"}, "character")["hair"] == "long black hair"


def look_doc(change=False):
    """Eunho (P1) in frame; with ``change``, a sourced outfit change later in the scene."""
    events = {"SH2": [{"verb": "change_outfit", "actor": "P1", "target": None, "to": None, "outfit": "pyjamas",
                       "source_refs": ["P0001"]}]} if change else None
    g = staging_reply("SC1", ("SH1", "SH2"), events=events)
    g["scene"]["entry"]["characters"][0]["name"] = "Baek Eunho"
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "assets": [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "은발"}],
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


def test_the_look_block_reads_the_card_and_leaves_a_changing_outfit_out():
    look = sg.look_for_shot(look_doc(), "SH1", first_frame=True, cards={"P1": EUNHO})
    assert "Baek Eunho: hair short silver-grey" in look and "wearing navy hanbok-style" in look
    changing = sg.look_for_shot(look_doc(change=True), "SH1", first_frame=True, cards={"P1": EUNHO})
    assert "hair short silver-grey" in changing and "wearing" not in changing
    assert sg.look_for_shot(look_doc(), "SH1", first_frame=True) == (
        "LOOK (keep exactly, as on each character's sheet):\nBaek Eunho: 은발.")  # no card: as before


def test_the_check_asks_hair_costume_and_door_from_the_cards_as_hard_questions():
    items = qa.keyframe_checklist(look_doc(), "SH1", sheet_look=True, sheet_ids={"P1"}, cards={"P1": EUNHO},
                                  place_card=ROOM)
    identity = [i for i in items if i["kind"] == "identity"]
    assert [i["severity"] for i in identity] == ["hard", "hard"]
    assert identity[0]["hair"] == EUNHO["hair"]
    assert identity[1]["question"].startswith("Is Baek Eunho wearing the costume from Baek Eunho's sheet (navy")
    door = [i for i in items if i["kind"] == "place"]
    assert len(door) == 1 and door[0]["severity"] == "hard" and "grey front door" in door[0]["question"]
    plain = qa.keyframe_checklist(look_doc(), "SH1", sheet_look=True, sheet_ids={"P1"})
    assert [i["severity"] for i in plain if i["kind"] == "identity"] == ["soft"]  # without the gate, as before


def test_references_are_named_by_role_with_the_flag_whatever_the_global_gate():
    request = ImageGenerateRequest(prompt="p", reference_images=[b"a"], reference_labels=["Mira's character sheet"],
                                   reference_roles=["sheet"], reference_roles_always=True)
    assert role_references(request)
    assert not role_references(request.model_copy(update={"reference_roles_always": False}))


@pytest.mark.asyncio
async def test_a_keyframe_leads_with_the_cards_and_names_its_sheets(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    read = []

    async def card_for(runs, job, project_id, kind, name, notes, image_ref, image):
        read.append((kind, name))
        return {"hair": "long black hair", "eyes": "brown", "face": "", "build": "", "costume": "grey hoodie",
                "accessories": "none"} if kind == "character" else ROOM

    monkeypatch.setattr(frame_handler.rc3_sheet_cards_service, "card_for", card_for)
    for gate in ("rc3_scene_graph_enabled", "rc3_sheet_look_enabled", "rc3_keyframe_consistency_enabled"):
        monkeypatch.setattr(frame_handler.settings, gate, True)

    await frame_handler.process_rc3_frame("frame-1")

    request = env.provider.requests[-1][0]
    assert read == [("character", "Mira"), ("background", read[1][1])]
    assert request.prompt.startswith("LOOK (keep exactly, as on each character's sheet):\nMira: hair long black hair")
    assert "PLACE (keep exactly" in request.prompt.split("Start.")[0]  # both before the storyboard text
    assert request.reference_labels[0] == "Mira's character sheet" and request.reference_roles_always is True
    assert env.runs.frame["prompt"] == "Start.\n\nDraw it."  # the stored text is unchanged

    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_consistency_enabled", False)
    await frame_handler.process_rc3_frame("frame-1")
    request = env.provider.requests[-1][0]
    assert request.prompt.startswith("Start.") and request.reference_roles_always is False


@pytest.mark.asyncio
async def test_a_chained_frame_sent_back_by_its_check_hands_the_chain_to_the_redraw(env, monkeypatch):  # noqa: F811
    from tests.test_rc3_sequential_keyframes import _chain_env

    others, created, enqueued = _chain_env(env, monkeypatch)
    env.runs.direction.update({k: v for k, v in doc().items() if k != "direction"})
    monkeypatch.setattr(frame_handler, "get_rc3_run_service", lambda: env.runs)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_redraw_kinds", "identity")
    env.job.rc3_chain_redraw = True

    async def run_check(**kwargs):
        return {"level": "hard", "findings": [{"kind": "identity", "severity": "hard", "correction": "fix the hair"}]}

    monkeypatch.setattr(check, "run_check", run_check)
    await frame_handler.process_rc3_frame("frame-1")

    # the redraw of this shot carries the chain; the next shot is not started yet
    assert [(r.shot_id, r.chain, r.redraw_following) for r in created] == [("SH1", True, True)]
    assert env.runs.frame["autoRedraws"] == 1

    created.clear()
    await frame_handler.process_rc3_frame("frame-1")  # the redraw: no second redraw, the chain goes on
    assert [r.shot_id for r in created] == ["SH2"]
