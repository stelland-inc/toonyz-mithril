"""QA-S1 (master QA plan FX-1..FX-3, intent rc3-qa-has-no-known-answer): the synthetic fixture is
current and consistent, its mutations raise their codes at the graph level, and its oracle's
snapshots are what the resolver gives when the oracle's facts are approved. All free: no model call.
"""

import json
import pathlib

import pytest

from app.core import rc3_ledger, rc3_script, story_checks
from app.core import story_abilities as sa
from app.core import story_identity as si
from app.core import story_relations as sr
from app.core import story_state as ss
from tests.fixtures.qa_s1 import build
from tests.test_rc3_staging import staging_reply

HERE = pathlib.Path(build.__file__).resolve().parent
ORACLE = json.loads((HERE / "oracle.json").read_text(encoding="utf-8"))


def mutation(mut_id):
    return next(m for m in ORACLE["mutations"] if m["id"] == mut_id)


def line(label):
    return next(p["text"] for p in ORACLE["paragraphs"] if p["label"] == label)


# --- the fixture itself (FX-1, FX-2) -----------------------------------------------------------------


def test_the_files_on_disk_are_what_the_builder_writes():
    for name, content in build.files().items():
        assert (HERE / name).read_text(encoding="utf-8") == content, f"{name} is stale: run tests/fixtures/qa_s1/build.py"


@pytest.mark.parametrize("episode", [1, 2])
def test_both_paragraph_rules_number_the_text_as_the_oracle_does(episode):
    text = (HERE / f"e{episode}.txt").read_text(encoding="utf-8")
    want = [(p["paragraph"], p["text"]) for p in ORACLE["paragraphs"] if p["episode"] == episode]
    for mode in (rc3_script.PARAGRAPH_SPLIT_BLANK, rc3_script.PARAGRAPH_SPLIT_LINE):
        assert [(p["id"], p["text"]) for p in rc3_script.split_paragraphs(text, mode)] == want


def test_the_oracle_is_consistent():
    names = {c["name"] for c in ORACLE["characters"]}
    speakers = names | set(ORACLE["nonCharacterSpeakers"])
    assert {line_["speaker"] for line_ in ORACLE["lines"]} <= speakers
    things = names | {i["name"] for i in ORACLE["items"]} | {p["name"] for p in ORACLE["places"]}
    labels = {p["label"] for p in ORACLE["paragraphs"]}
    for event in ORACLE["events"]:
        assert event["label"] in labels
        assert event["actor"] is None or event["actor"] in names
    assert {s["place"] for s in ORACLE["scenes"]} <= things
    # every paragraph belongs to exactly one scene, and scenes run in order without gaps
    for episode in (1, 2):
        ids = [p["paragraph"] for p in ORACLE["paragraphs"] if p["episode"] == episode]
        spans = [(s["first"], s["last"]) for s in ORACLE["scenes"] if s["episode"] == episode]
        assert spans[0][0] == ids[0] and spans[-1][1] == ids[-1]
        for (_a, last), (first, _b) in zip(spans, spans[1:], strict=False):
            assert ids.index(first) == ids.index(last) + 1
    assert len([e for e in ORACLE["events"] if e["critical"]]) >= 12
    for rel in ORACLE["relationships"]:
        assert rel["type"] in sr.TYPES


def test_a_mutated_text_differs_from_its_episode_in_one_paragraph_only():
    for mut in ORACLE["mutations"]:
        if "text" not in mut["layers"]:
            continue
        clean = rc3_script.split_paragraphs((HERE / f"e{mut['episode']}.txt").read_text(encoding="utf-8"))
        name = f"e{mut['episode']}.{mut['id'].lower().replace('-', '')}.txt"
        changed = rc3_script.split_paragraphs((HERE / name).read_text(encoding="utf-8"))
        diff = [(a["id"], b["text"]) for a, b in zip(clean, changed, strict=True) if a["text"] != b["text"]]
        assert diff == [(mut["paragraph"], mut["text"])]


# --- the mutations at the graph level (FX-3) ------------------------------------------------------------

HAYUN, MIRA, DOGYEOM, TAEO = "C_HAYUN", "C_MIRA", "C_DOGYEOM", "C_TAEO"
KEYS = {"하윤": [HAYUN], "미라": [MIRA], "도겸": [DOGYEOM], "태오": [TAEO]}
MOTHER = {"relationshipId": sr.relationship_id("미라", "하윤", "parent"), "fromName": "미라", "fromKey": "미라",
          "toName": "하윤", "toKey": "하윤", "type": "parent", "label": "엄마", "dynamics": "", "status": "approved"}


def _graphs(*scenes):
    return {s["scene"]["scene_id"]: {"graph": s, "violations": [], "error": None} for s in scenes}


def _address(text, speaker, addressee):
    graph = staging_reply("E2S03", ("SH1",))
    graph["scene"]["shots"][0]["performances"] = [{"entity_id": speaker, "line": {"addressee": addressee}}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "E2S03", "primary_beat_ids": ["B1"]}]}
    script = {"scenes": [{"scene_id": "E2S03", "beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": [speaker], "text": text}]}]}
    return [f["code"] for f in sr.address_checks(direction, _graphs(graph), script, [MOTHER], KEYS)]


def test_mut1_a_daughter_calling_her_mother_sister_is_flagged():
    assert _address(mutation("MUT-1")["text"], HAYUN, MIRA) == ["WRONG_ADDRESS"]
    assert _address(mutation("MUT-1")["original"], HAYUN, MIRA) == []
    assert _address(line("e2_mom"), HAYUN, MIRA) == []
    # REL-004: Mira speaking of herself is not an address
    assert _address(line("e1_self"), MIRA, HAYUN) == []


BLIND = [{"entityId": "C_MIRA_E1", "currentIds": [MIRA], "name": "미라",
          "facts": [{"attribute": "condition", "key": "vision", "value": "blind", "detail": "eyes burned"}]}]


def _market(text):
    graph = staging_reply("E2S03", ("SH1",))
    graph["scene"]["entry"]["characters"][0].update(entity_id=MIRA, name="미라", condition="blind, eyes bandaged")
    graph["scene"]["shots"][0]["in_frame"] = [{"entity_id": MIRA, "screen": "center", "depth": "mid"}]
    # The lasting state reaches a character through their sheet in the shot (W4), as in production.
    assets = [{"asset_id": f"CHAR:{MIRA}", "kind": "character", "entity_ref": MIRA, "description": "Mira"}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "E2S03", "primary_beat_ids": ["B1"],
                            "asset_ids": [f"CHAR:{MIRA}"]}]}
    script = {"scenes": [{"scene_id": "E2S03", "location_ref": "L_MARKET", "beats": [
        {"beat_id": "B1", "kind": "action", "actor_refs": [MIRA], "text": text}]}]}
    return [f["code"] for f in story_checks.world_checks(direction, _graphs(graph), script, BLIND,
                                                         {"E2S03": "L_MARKET"}, assets)]


def test_mut2_a_blind_mother_reading_is_flagged():
    assert "SCRIPT_SEES_WHILE_BLIND" in _market(mutation("MUT-2")["text"])
    assert _market(mutation("MUT-2")["original"]) == []


FIRE = {"abilityId": sa.ability_id("하윤", "불꽃"), "ownerName": "하윤", "ownerKey": "하윤", "name": "불꽃",
        "look": "orange-red flame rising from bare palms", "status": "approved", "initiallyAvailable": True}
OWNERS = sa.owners([{"type": "CHARACTER", "name": "하윤", "variants": [{"id": HAYUN}]}], [FIRE])
SEALED = [{"entityId": "C_HAYUN_E1", "currentIds": [HAYUN], "name": "하윤",
           "facts": [{"attribute": "ability", "key": FIRE["abilityId"], "value": "unavailable", "detail": ""}]}]


def _rain(events):
    graph = staging_reply("E2S04", ("SH1",), events={"SH1": events})
    graph["scene"]["entry"]["characters"][0].update(entity_id=HAYUN, name="하윤")
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "E2S04"}]}
    return [f["code"] for f in sa.checks(direction, _graphs(graph), OWNERS, SEALED)]


def test_mut3_fire_while_sealed_is_flagged_and_a_failed_attempt_is_not():
    use = {"verb": "use_ability", "actor": HAYUN, "target": None, "to": None, "outfit": None,
           "detail": FIRE["abilityId"], "source_refs": [mutation("MUT-3")["paragraph"]]}
    assert _rain([use]) == ["ABILITY_UNAVAILABLE"]
    assert _rain([]) == []  # the original paragraph: she tries and nothing comes


SWORD_WITH_DOGYEOM = {"entryId": "e1-sword", "projectId": "qa-e1", "entityId": DOGYEOM, "name": "도겸",
                      "attribute": "possession", "value": "silver sword", "scope": "series",
                      "validFrom": {"sceneId": "S04", "shotId": "S04_SH090"}, "status": "approved"}


def _forest(holder):
    graph = staging_reply("E2S01", ("SH1",))
    graph["scene"]["entry"]["characters"] = [
        {"entity_id": who, "name": name, "present": True, "zone": "alley", "posture": "standing", "facing": "",
         "holding": [], "outfit": "", "condition": ""}
        for who, name in ((HAYUN, "하윤"), (DOGYEOM, "도겸"), (TAEO, "태오"))]
    graph["scene"]["entry"]["props"] = [{"prop_id": "sword", "description": "The silver sword.", "holder": holder,
                                         "zone": None, "condition": ""}]
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "E2S01"}]}
    return [c["code"] for c in rc3_ledger.contradictions([SWORD_WITH_DOGYEOM], direction, _graphs(graph))]


def test_mut4_the_sword_back_with_taeo_without_an_event_is_flagged():
    assert _forest(TAEO) == ["LEDGER_POSSESSION"]
    assert _forest(DOGYEOM) == []


def _break_then(keep_sword):
    destroy = {"verb": "destroy", "actor": TAEO, "target": "sword", "to": None, "outfit": None, "detail": None,
               "source_refs": [next(e["paragraph"] for e in ORACLE["events"] if e["id"] == "EV16")]}
    s05 = staging_reply("E2S05", ("SH1",), events={"SH1": [destroy]})
    s05["scene"]["entry"]["characters"][0].update(entity_id=TAEO, name="태오")
    s05["scene"]["entry"]["props"] = [{"prop_id": "sword", "description": "the silver sword", "holder": None,
                                       "zone": "alley", "condition": ""}]
    s06 = staging_reply("E2S06", ("SH2",))
    s06["scene"]["entry"]["characters"][0].update(entity_id=DOGYEOM, name="도겸")
    s06["scene"]["entry"]["props"] = (
        [{"prop_id": "sword", "description": "The silver sword.", "holder": DOGYEOM, "zone": None, "condition": ""}]
        if keep_sword else [])
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "E2S05", "asset_ids": []},
                           {"shot_id": "SH2", "scene_id": "E2S06", "asset_ids": []}]}
    script = {"scenes": [{"scene_id": "E2S05", "location_ref": "L_FOREST", "beats": []},
                         {"scene_id": "E2S06", "location_ref": "L_FOREST", "beats": []}]}
    found = story_checks.world_checks(direction, _graphs(s05, s06), script, [],
                                      {"E2S05": "L_FOREST", "E2S06": "L_FOREST"}, [])
    return [(f["code"], f["sceneId"]) for f in found]


def test_mut5_the_broken_sword_drawn_whole_is_flagged():
    assert ("ITEM_DESTROYED", "E2S06") in _break_then(keep_sword=True)
    assert _break_then(keep_sword=False) == []


# --- the oracle's snapshots through the resolver -----------------------------------------------------

RANK = {"qa-e1": 1, "qa-e2": 2, "qa-e3": 3}
REL_MOTHER = sr.relationship_id("미라", "하윤", "parent")
REL_FRIEND = sr.relationship_id("도겸", "하윤", "friend")
FOX = si.identity_id("태오", "possessed by the fox spirit")


def _fact(episode, scene, entity, attribute, key, value, **extra):
    return {"entryId": f"{episode}-{scene}-{entity}-{attribute}-{value}", "projectId": f"qa-e{episode}",
            "entityId": entity, "name": entity, "attribute": attribute, "key": key, "value": value,
            "validFrom": {"sceneId": scene, "shotId": f"{scene}_SH010"}, "status": "approved", **extra}


def approved_ledger():
    """The facts a correct QA-S1 run proposes and the PD approves (oracle events with a lasting fact)."""
    return [
        _fact(1, "S00", "C:태오", "possession", "owner", "은검"),  # series start
        _fact(1, "S01", "C:하윤", "possession", "owner", "목걸이"),  # EV01
        _fact(1, "S04", "C:도겸", "possession", "owner", "은검"),  # EV07
        _fact(1, "S04", "C:미라", "condition", "vision", "blind", permanence="permanent"),  # EV10
        _fact(1, "S04", "C:하윤", "ability", FIRE["abilityId"], "unavailable"),  # EV11
        _fact(1, "S04", "L:은빛 숲", "place_condition", "whole", "burning", permanence="scene"),  # EV08
        _fact(1, "S04", "L:은빛 숲", "place_condition", "whole", "burned", permanence="permanent",
              detail="charred trunks, ash ground"),  # EV12
        _fact(2, "S03", REL_MOTHER, "relationship", "status", "estranged",
              validUntil={"projectId": "qa-e2", "sceneId": "S06", "shotId": "S06_SH070"}),  # EV13, EV19
        _fact(2, "S04", REL_FRIEND, "relationship", "status", "partner"),  # EV14
        _fact(2, "S05", "C:태오", "identity_state", "identity", FOX),  # EV15
        _fact(2, "S05", "prop:은검", "item_condition", "condition", "destroyed", permanence="permanent"),  # EV16
        _fact(2, "S06", "C:하윤", "ability", FIRE["abilityId"], "available", detail="level 2, blue flame"),  # EV17
        _fact(2, "S06", "C:태오", "identity_state", "identity", "none"),  # EV18
    ]


def state(snapshots):
    out = {}
    for row in snapshots:
        for f in row["facts"]:
            if f["attribute"] == "possession":
                out[f"{f['value']}.holder"] = row["entityId"][2:]
            elif f["attribute"] == "condition":
                out[f"{row['entityId'][2:]}.{f['key']}"] = f["value"]
            elif f["attribute"] == "place_condition":
                out[row["entityId"][2:]] = f["value"]
            elif f["attribute"] == "ability":
                out[f"{row['entityId'][2:]}.불꽃"] = f["value"]
            elif f["attribute"] == "identity_state":
                out[f"{row['entityId'][2:]}.identity"] = f["value"]
            elif f["attribute"] == "item_condition":
                out[row["entityId"][5:]] = f["value"]
            elif row["entityId"] == REL_MOTHER:
                out["미라→하윤"] = f["value"]
            elif row["entityId"] == REL_FRIEND:
                out["도겸→하윤"] = f["value"]
    return out


def test_the_resolver_gives_the_oracle_s_snapshots():
    ledger = approved_ledger()

    def at(episode, scene):
        return state(ss.resolve_as_of(ledger, RANK, {"projectId": f"qa-e{episode}", "sceneId": scene}, "qa-e3"))

    e1s03 = at(1, "S03")
    assert e1s03 == {"은검.holder": "태오", "목걸이.holder": "하윤"}  # sighted, healthy, fire available: no fact
    e1s05 = at(1, "S05")
    assert (e1s05["미라.vision"], e1s05["은빛 숲"], e1s05["은검.holder"], e1s05["하윤.불꽃"]) == (
        "blind", "burned", "도겸", "unavailable")
    # What episode 2 starts from: the handler passes only earlier episodes' facts (list_earlier_ledger).
    e2 = state(ss.resolve([f for f in ledger if f["projectId"] == "qa-e1"], RANK, "qa-e2"))
    assert e2 == {"은검.holder": "도겸", "목걸이.holder": "하윤", "미라.vision": "blind", "하윤.불꽃": "unavailable",
                  "은빛 숲": "burned"}
    assert at(1, "S03") == e1s03  # E2 S02a is anchored at E1 S03: the forest healthy, Mira sighted
    e2s04 = at(2, "S04")
    assert (e2s04["미라→하윤"], e2s04["하윤.불꽃"], e2s04["미라.vision"]) == ("estranged", "unavailable", "blind")
    e2s06 = at(2, "S06")
    assert (e2s06["태오.identity"], e2s06["은검"], e2s06["도겸→하윤"]) == (FOX, "destroyed", "partner")
    end = state(ss.resolve(ledger, RANK, "qa-e3"))  # after E2 S06: the spirit gone, fire back, reconciled
    assert "태오.identity" not in end and end["하윤.불꽃"] == "available" and "미라→하윤" not in end
    assert end["미라.vision"] == "blind" and end["은빛 숲"] == "burned"
