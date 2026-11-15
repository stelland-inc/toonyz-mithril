"""RC4 E0b: draft Bible records for one place, from the E0a rows. 나린의 자취방 has two pictures: both stay."""

from app.core import rc3_bible_drafts as drafts

RECORD = {"elements": [{"element": "door", "wall": "far"}, {"element": "bed", "wall": "left"},
                       {"element": "desk", "wall": "right"}], "zones": {"by the bed": "left"}, "light": "morning"}
KEY = "L:나린자취방"


def img(angle, ref, faces=None, plate=False):
    return {"angle": angle, "imageRef": ref, "faces": faces, "rc3View": plate}


def row(project, bg, images, scenes=0, shots=0, record=None, key=KEY, series="S1", source=None, name="나린의 자취방"):
    return {"projectId": project, "projectName": project, "projectType": "text-to-video-rc3", "pipeline": "rc3",
            "seriesId": series, "backgroundId": bg, "name": name, "description": "a small studio flat",
            "placeIds": ["L_NARIN_STUDIO_APARTMENT"], "locationNumber": None, "placeKey": key, "partIndex": None,
            "images": images, "referenceAnalysis": None, "record": record, "seriesSource": source,
            "scenes": scenes, "shots": shots, "openings": []}


def narin():
    return [
        row("Jxe", "APl", [img("medium", "https://cdn.one/a/medium.png"), img("view:hallway", "https://cdn.one/a/hall.png", plate=True),
                           img("view:bed-wall", "https://cdn.one/a/bed.png", "left", True)], 2, 13, RECORD),
        row("j9o", "APl", [img("medium", "https://cdn.two/a/medium.png?v=3")], 2, 21),   # a copy: same file
        row("YDZ", "KNA", [img("medium", "https://cdn.one/b/medium.png")], 3, 12),        # another picture
    ]


RANKED = {"placeKey": KEY, "rank": 1, "score": 14.25, "recurring": True, "pipeline": ["rc3"]}


def test_two_pictures_stay_two_evidence_groups_and_no_master_is_chosen():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    assert d["root"] == "series/S1"
    assert {g: x["backgrounds"] for g, x in d["evidenceGroups"].items()} == {"A": ["Jxe/APl", "j9o/APl"], "B": ["YDZ/KNA"]}
    room = d["room"]
    assert room["masterSelection"] == {"state": "pending", "group": None, "viewId": None, "candidates": ["A", "B"],
                                       "note": room["masterSelection"]["note"]}
    assert room["approval"]["state"] == "draft" and d["environment"]["approval"]["state"] == "draft"
    assert d["version"]["layoutBasis"] == "pending master selection"
    made = [x["binding"] for x in d["bindings"]]
    assert [(m["projectId"], m["evidenceGroup"], m["role"], m["state"], m["verified"]) for m in made] == [
        ("Jxe", "A", "candidate", "draft", False), ("YDZ", "B", "candidate", "draft", False),
        ("j9o", "A", "candidate", "draft", False)]
    assert all({x["kind"] for x in m["basis"]} == {"same_place_key", "same_place_id"} for m in made)


def test_a_copied_picture_is_one_view_listing_both_sheets_and_poses_follow_the_convention():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    views = {(v["evidenceGroup"], v["kind"], v["faces"]): v for v in d["views"]}
    assert len(d["views"]) == 4
    shared = views[("A", "sheet_master", "N")]
    assert [f"{s['projectId']}/{s['backgroundId']}" for s in shared["sources"]] == ["Jxe/APl", "j9o/APl"]
    assert shared["cameraPose"]["standsAt"] == "S" and shared["checkStatus"] == "unchecked"
    plate = views[("A", "plate", "W")]  # "left" → W, seen from the east wall
    assert (plate["cameraPose"]["standsAt"], plate["cameraPose"]["yaw"]) == ("E", 270)
    assert views[("A", "plate", None)]["checkStatus"] == "unregistered"  # a plate with no facing
    assert ("B", "sheet_master", "N") in views
    assert d["version"]["coverage"] == {"A": {"N": "drafted", "E": "uncovered", "S": "uncovered", "W": "drafted"},
                                        "B": {"N": "drafted", "E": "uncovered", "S": "uncovered", "W": "uncovered"}}


def test_objects_keep_the_interpretation_they_were_read_from():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    objects = d["version"]["objects"]
    assert [(o["name"], o["against"], o["evidenceGroup"], o["source"]) for o in objects] == [
        ("door", "N", "A", "rc3Places:Jxe/APl"), ("bed", "W", "A", "rc3Places:Jxe/APl"), ("desk", "E", "A", "rc3Places:Jxe/APl")]
    assert d["room"]["evidenceGroups"]["B"]["hasRecord"] is False
    assert d["version"]["look"]["light"] == {"A": "morning"}


def test_drafts_are_deterministic_so_a_rerun_targets_the_same_docs():
    one, two = (drafts.draft_place(RANKED, narin(), "script:e0b", at) for at in ("t1", "t2"))
    assert (one["environment"]["envId"], one["room"]["roomId"]) == (two["environment"]["envId"], two["room"]["roomId"])
    assert one["environment"]["envId"].startswith("env_l_narin_studio_apartment_")
    assert [x["binding"]["bindingId"] for x in one["bindings"]] == [x["binding"]["bindingId"] for x in two["bindings"]]
    assert drafts.comparable(one["room"]) == drafts.comparable(two["room"])


def test_places_without_stored_identity_a_picture_or_one_scope_are_not_drafted():
    unlinked = [row("p1", "b1", [img("medium", "u")], key="unlinked:p1/b1")]
    assert drafts.draft_place({**RANKED, "placeKey": "unlinked:p1/b1"}, unlinked, "s", "t")["skipped"].startswith("no stored")
    blank = [row("p1", "b1", [])]
    assert drafts.draft_place(RANKED, blank, "s", "t")["skipped"] == "no drawn background"
    split = [row("p1", "b1", [img("medium", "u")], series="S1"), row("p2", "b2", [img("medium", "v")], series=None)]
    assert drafts.draft_place(RANKED, split, "s", "t")["skipped"].startswith("members span")


def test_a_project_without_a_series_drafts_into_its_project_scope():
    d = drafts.draft_place({**RANKED, "placeKey": "L_LEONS_ANNEX_PRESENT"},
                           [row("mJA", "Jx", [img("medium", "u")], 3, 12, key="L_LEONS_ANNEX_PRESENT", series=None)],
                           "script:e0b", "now")
    assert d["root"] == "projects/mJA" and d["scope"] == {"kind": "project", "id": "mJA"}


def test_selection_takes_recurring_rc3_places_with_a_stored_identity_only():
    ranking = [
        {"placeKey": KEY, "pipeline": ["rc3"], "recurring": True},
        {"placeKey": "A:p:3", "pipeline": ["A"], "recurring": True},
        {"placeKey": "unlinked:p/b", "pipeline": ["rc3"], "recurring": True},
        {"placeKey": "L_ONCE", "pipeline": ["rc3"], "recurring": False},
    ]
    rows = [{"placeKey": r["placeKey"]} for r in ranking]
    assert [r["placeKey"] for r, _ in drafts.select(ranking, rows, 10)] == [KEY]
    assert [r["placeKey"] for r, _ in drafts.select(ranking, rows, 10, ["L_ONCE"])] == ["L_ONCE"]
    assert drafts.select(ranking, rows, 0) == []


# --- evidence and decision fields (design §4.12) ---------------------------------------------------

def test_group_evidence_counts_what_each_interpretation_has():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    ev = drafts.group_evidence(d["room"], d["version"], d["views"])
    assert ev["A"] == {"sheets": ["Jxe/APl", "j9o/APl"], "scenes": 4, "shots": 34, "placeRecord": True, "objects": 3,
                       "objectWalls": ["E", "N", "W"], "plates": 2, "platesWithFacing": 1, "pictures": 1}
    assert ev["B"] == {"sheets": ["YDZ/KNA"], "scenes": 3, "shots": 12, "placeRecord": False, "objects": 0,
                       "objectWalls": [], "plates": 0, "platesWithFacing": 0, "pictures": 1}


def test_a_rerun_keeps_every_decision_field_and_only_refreshes_the_note_and_candidates():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    stored = {**d["room"], "currentVersion": 2, "decisionVersion": 3, "pendingVersion": None,
              "approval": {"state": "draft", "by": None, "at": None},
              "masterSelection": {**d["room"]["masterSelection"], "note": "an old note",
                                  "recommendation": {"group": "A", "status": "provisional"}}}
    rerun = {**d["room"], "masterSelection": {**d["room"]["masterSelection"], "candidates": ["A", "B", "C"]}}
    kept = drafts.carry_decisions(stored, rerun)
    assert (kept["currentVersion"], kept["decisionVersion"]) == (2, 3)
    assert kept["masterSelection"]["recommendation"]["group"] == "A"
    assert kept["masterSelection"]["candidates"] == ["A", "B", "C"]
    assert kept["masterSelection"]["note"] == drafts.NOTE and "owner" in drafts.NOTE and "PD" not in drafts.NOTE
    assert drafts.carry_decisions(None, d["room"]) is d["room"]


def test_zones_are_proposed_only_from_recorded_objects_and_the_rest_is_asked():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    version = {**d["version"], "objects": [o for o in d["version"]["objects"] if o["evidenceGroup"] == "A"]}
    proposal = drafts.zone_proposal(version)
    zones = {z["zoneId"]: z for z in proposal["zones"]}
    assert sorted(zones) == ["z_bed", "z_desk", "z_door"]
    assert zones["z_door"]["boundary"] is True and zones["z_door"]["connection"] is None
    assert all(z["polygon"] is None and z["confidence"] == "inferred" and z["anchors"] for z in zones.values())
    assert (zones["z_bed"]["wall"], zones["z_bed"]["label"]) == ("W", "by the bed")
    asked = {q["id"] for q in proposal["questions"]}
    assert {"dimensions", "wall_S", "z_door_leads_to", "whole_room"} <= asked
    fixture = {"objects": [{"objectId": "obj_ac", "name": "air conditioner", "category": "fixture", "against": "W"}],
               "shape": {"type": "rect"}}
    assert drafts.zone_proposal(fixture)["zones"] == [] and drafts.zone_proposal(fixture)["skipped"][0]["objectId"] == "obj_ac"


def test_migration_leaves_a_room_alone_once_the_owner_has_decided():
    d = drafts.draft_place(RANKED, narin(), "script:e0b", "now")
    assert drafts.owner_decided(None) is False and drafts.owner_decided(d["room"]) is False
    selected = {**d["room"], "masterSelection": {**d["room"]["masterSelection"], "state": "selected", "group": "A"}}
    approved = {**d["room"], "approval": {"state": "approved"}}
    assert drafts.owner_decided(selected) and drafts.owner_decided(approved)
