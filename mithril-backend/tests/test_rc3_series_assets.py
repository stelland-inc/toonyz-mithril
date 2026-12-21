"""Audit P2.5: place IDs kept across reruns, series sheets reused, relationship facts with their source."""

from types import SimpleNamespace

import pytest

from app.core import rc3_place_remap as remap
from app.core import rc3_profiles, rc3_script_step, rc3_series_assets, story_relations
from app.core.rc3_switches import ScriptSwitches
from app.services import firestore
from app.services import rc3_series_assets as series_service
from app.workers.handlers import rc3_script_generation as script_handler

# --- place IDs across reruns ---------------------------------------------------------------


def pack(*locations, events=()):
    return {
        "entities": [],
        "locations": [{"location_id": i, "source_refs": list(refs), "facts": f"{i} facts"} for i, refs in locations],
        "events": [{"event_id": "E1", "location_ref": loc, "source_refs": ["P1"]} for loc in events],
    }


EARLIER = [
    {"runId": "r2", "storyPack": pack(("L_NEW_DREAMSCAPE", ["P4", "P5", "P6"]), ("L_NEW_ROOFTOP", ["P9"]))},
    {"runId": "r1", "storyPack": pack(("L_NEW_PARK", ["P2", "P3"]), ("L_NEW_PIER", ["P3", "P7"]))},
]


def test_only_earlier_places_with_a_sheet_are_known():
    known = remap.known_places(EARLIER, {"L_NEW_DREAMSCAPE", "L_NEW_PARK", "L_NEW_PIER"})
    assert [(k["id"], k["runId"]) for k in known] == [
        ("L_NEW_DREAMSCAPE", "r2"), ("L_NEW_PARK", "r1"), ("L_NEW_PIER", "r1")
    ]


def test_a_rerun_keeps_the_id_that_has_a_sheet():
    known = remap.known_places(EARLIER, {"L_NEW_DREAMSCAPE", "L_NEW_PARK", "L_NEW_PIER"})
    story = pack(
        ("L_NEW_DREAM_FIELD", ["P4", "P5"]),  # the same paragraphs as L_NEW_DREAMSCAPE
        ("L_NEW_HOME", ["P1"]),  # slug of the glossary's L_HOME
        ("L_NEW_HARBOUR", ["P3"]),  # shares P3 with two earlier places: the PD decides
        ("L_NEW_GARDEN", ["P8"]),  # nothing in common: a new place
        ("L_HOSPITAL", ["P10"]),  # a glossary ID is never touched
        events=["L_NEW_DREAM_FIELD"],
    )
    repairs, unsure = remap.plan(story, known, {"L_HOME", "L_HOSPITAL"})
    assert repairs == [
        {"from": "L_NEW_DREAM_FIELD", "to": "L_NEW_DREAMSCAPE", "by": "source", "overlap": 1.0},
        {"from": "L_NEW_HOME", "to": "L_HOME", "by": "slug"},
    ]
    assert unsure == [{"id": "L_NEW_HARBOUR", "candidates": [{"id": "L_NEW_PARK", "overlap": 1.0},
                                                             {"id": "L_NEW_PIER", "overlap": 1.0}]}]
    out = remap.apply(story, repairs)
    assert [loc["location_id"] for loc in out["locations"]] == [
        "L_NEW_DREAMSCAPE", "L_HOME", "L_NEW_HARBOUR", "L_NEW_GARDEN", "L_HOSPITAL"
    ]
    assert out["events"][0]["location_ref"] == "L_NEW_DREAMSCAPE"
    assert story["locations"][0]["location_id"] == "L_NEW_DREAM_FIELD"  # the input is not changed


def test_a_weak_overlap_is_queued_and_two_places_that_become_one_are_merged():
    known = [{"id": "L_NEW_PARK", "refs": {"P1", "P2", "P3", "P4"}, "runId": "r1"}]
    _, unsure = remap.plan(pack(("L_NEW_LAWN", ["P4", "P8", "P9"])), known, set())
    assert unsure == [{"id": "L_NEW_LAWN", "candidates": [{"id": "L_NEW_PARK", "overlap": 0.33}]}]
    story = pack(("L_HOME", ["P1"]), ("L_NEW_HOME", ["P2"]))
    out = remap.apply(story, [{"from": "L_NEW_HOME", "to": "L_HOME", "by": "slug"}])
    assert out["locations"] == [{"location_id": "L_HOME", "source_refs": ["P1", "P2"], "facts": "L_HOME facts L_NEW_HOME facts"}]


class Recorder:
    def __init__(self):
        self.updates = []

    async def update(self, fields):
        self.updates.append(fields)


async def remap_places(job, glossary, story, recorder):
    """The place remap as the script handler runs it after #1078 (sandbox sync 2026-12-06): the handler's reads
    (``_place_inputs``; None when a read fails), then the step's ``understand`` with series assets on and 01 replying
    ``story``, then the handler's second write (``remap_fields``, only when the remap changed something). Returns the
    story pack 02 gets, as the handler's ``_remap_places`` did before the split."""
    place = await script_handler._place_inputs(job, glossary)
    inputs = rc3_script_step.ScriptInputs(
        text="", s3_key=None, brief={}, glossary=glossary, fidelity_contract=None, fidelity_skipped=None, canon=[],
        previous_state=None, place=place, story_template=None, script_template=None, provider_id="gemini",
        model="m", switches=ScriptSwitches(series_assets=True),
    )

    async def ask(template, stage, schema_name, file_name, payload):
        return {"status": "ok", "payload": story, "issues": []}

    understood = await rc3_script_step.understand(inputs, rc3_script_step.prepare(inputs), ask)
    assert understood.fields["storyPack"] is story  # the first write is 01's pack, before the remap
    if understood.remap_fields:
        await recorder.update(understood.remap_fields)
    return understood.story_pack


SAME_TEXT = {"textDigest": "part-text", "paragraphSplit": "line"}  # reruns of one part text (audit F3)


@pytest.mark.asyncio
async def test_the_script_handler_remaps_after_01_and_records_it(monkeypatch):
    class Runs:
        async def get_run(self, project_id, run_id):
            return {"runId": run_id, "source": SAME_TEXT}

        async def list_recent_runs(self, project_id, limit=5):
            return [{"runId": "job-1", "source": SAME_TEXT, "storyPack": pack(("L_NEW_X", ["P4"]))},
                    *[{**run, "source": SAME_TEXT} for run in EARLIER]]

        async def list_backgrounds(self, project_id):
            return [{"matchedLocationId": "L_NEW_DREAMSCAPE", "angles": [{"imageRef": "s3://bg"}]},
                    {"matchedLocationId": "L_NEW_PARK", "angles": []}]  # no image: no sheet

    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Runs())
    job = SimpleNamespace(id="job-1", project_id="p1", rc3_run_id=None)  # a script job has no rc3_run_id
    recorder = Recorder()
    story = pack(("L_NEW_DREAM_FIELD", ["P4", "P5"]), ("L_NEW_PATH", ["P2"]))
    out = await remap_places(job, [], story, recorder)
    assert [loc["location_id"] for loc in out["locations"]] == ["L_NEW_DREAMSCAPE", "L_NEW_PATH"]
    assert recorder.updates[0]["placeIdRepairs"][0]["to"] == "L_NEW_DREAMSCAPE"
    assert recorder.updates[0]["placeIdQueue"] == [] and recorder.updates[0]["storyPack"] == out

    class Broken:
        async def list_recent_runs(self, project_id, limit=5):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Broken())
    assert await script_handler._place_inputs(job, []) is None  # a failed read skips the remap (fail-open)
    broken = Recorder()
    assert await remap_places(job, [], story, broken) is story
    assert broken.updates == []


# --- Audit F3: paragraph numbers only mean the same paragraphs on the same text -------------------------


def text_run(run_id, digest, *locations, split="line"):
    return {"runId": run_id, "source": {"textDigest": digest, "paragraphSplit": split}, "storyPack": pack(*locations)}


def test_only_runs_of_the_same_part_text_cut_the_same_way_are_compared_by_paragraph():
    current = {"source": {"textDigest": "d1", "paragraphSplit": "line"}}
    runs = [
        text_run("a", "d1", ("L_NEW_CAFE", ["P1"])),
        text_run("b", "d2", ("L_SCHOOL", ["P1"])),  # another story or part
        text_run("c", "d1", ("L_NEW_X", ["P1"]), split="blank"),  # the same text, numbered differently
        {"runId": "old", "storyPack": pack(("L_OLD", ["P1"]))},  # no record of its text
    ]
    assert [r["runId"] for r in remap.same_text_runs(runs, current)] == ["a"]
    assert remap.same_text_runs(runs, {"source": {}}) == []


def test_a_place_of_another_story_is_never_taken_by_paragraph_numbers():
    # The audit's reproduction: story 2's cafe cites P0001-P0002, as story 1's school did (overlap 1.0).
    story1 = text_run("s1", "story-1", ("L_SCHOOL", ["P0001", "P0002"]))
    sheets = {"L_SCHOOL"}
    known = remap.known_places([story1], sheets)
    current = {"source": {"textDigest": "story-2", "paragraphSplit": "line"}}
    same = remap.known_places(remap.same_text_runs([story1], current), sheets)
    assert remap.plan(pack(("L_NEW_CAFE", ["P0001", "P0002"])), known, set(), source_known=same) == ([], [])
    # A rerun of the same text still keeps the ID.
    rerun = {"source": {"textDigest": "story-1", "paragraphSplit": "line"}}
    same = remap.known_places(remap.same_text_runs([story1], rerun), sheets)
    repairs, _ = remap.plan(pack(("L_NEW_SCHOOLYARD", ["P0001", "P0002"])), known, set(), source_known=same)
    assert repairs == [{"from": "L_NEW_SCHOOLYARD", "to": "L_SCHOOL", "by": "source", "overlap": 1.0}]


def test_a_name_match_still_works_across_stories():
    known = remap.known_places([text_run("s1", "story-1", ("L_HOSPITAL", ["P0009"]))], {"L_HOSPITAL"})
    repairs, _ = remap.plan(pack(("L_NEW_HOSPITAL", ["P0001"])), known, set(), source_known=[])
    assert repairs == [{"from": "L_NEW_HOSPITAL", "to": "L_HOSPITAL", "by": "slug"}]


@pytest.mark.asyncio
async def test_the_handler_compares_paragraphs_only_with_runs_of_its_own_text(monkeypatch):
    class Runs:
        async def get_run(self, project_id, run_id):
            assert run_id == "job-1"  # the script job's own run, not rc3_run_id (a direction field)
            return {"source": {"textDigest": "story-2", "paragraphSplit": "line"}}

        async def list_recent_runs(self, project_id, limit=5):
            return [text_run("job-1", "story-2", ("L_NEW_CAFE", ["P0001", "P0002"])),
                    text_run("s1", "story-1", ("L_SCHOOL", ["P0001", "P0002"]))]

        async def list_backgrounds(self, project_id):
            return [{"matchedLocationId": "L_SCHOOL", "angles": [{"imageRef": "s3://bg"}]}]

    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Runs())
    job = SimpleNamespace(id="job-1", project_id="p1", rc3_run_id=None)
    story = pack(("L_NEW_CAFE", ["P0001", "P0002"]))
    recorder = Recorder()
    assert await remap_places(job, [], story, recorder) is story
    assert recorder.updates == []


# --- the series visual library -------------------------------------------------------------


INDEX = {
    "seriesId": "s1",
    "projects": ["ep1", "ep2", "ep3"],
    "keys": {
        "ep1": {"C_NARIN": "C:나린", "L_HOME": "L:집", "I_LOCKET": "I:목걸이"},
        "ep2": {"C_NARIN_ADULT": "C:나린", "L_HOUSE": "L:집", "C_EUNHO": "C:은호", "I_LOCKET": "I:목걸이"},
        "ep3": {"C_EUNHO": "C:은호"},
    },
}


def sheets(ep2_own=None):
    return {
        "ep1": {
            "characters": [{"id": "d1", "name": "C_NARIN", "designSheetImageRef": "s3://narin", "pushedToAssets": True}],
            "items": [{"id": "d2", "name": "I_LOCKET", "designSheetImageRef": ""}],  # never drawn
            "places": [{"id": "b1", "matchedLocationId": "L_OLD", "rc3Aliases": ["L_HOME"],
                        "angles": [{"imageRef": "s3://home"}]}],
        },
        "ep2": {"characters": ep2_own or [], "items": [], "places": []},
        "ep3": {"characters": [{"id": "d3", "name": "C_EUNHO", "designSheetImageRef": "s3://eunho"}],
                "items": [], "places": []},
    }


def test_a_recurring_entity_is_offered_the_sheet_another_episode_drew():
    found = rc3_series_assets.offers("ep2", INDEX, sheets())
    assert [(o["entityId"], o["fromProjectId"], o["fromEpisode"], o["docId"], o["kind"], o["approved"])
            for o in found["offers"]] == [
        ("C_EUNHO", "ep3", 3, "d3", "character", False),
        ("C_NARIN_ADULT", "ep1", 1, "d1", "character", True),
        ("L_HOUSE", "ep1", 1, "b1", "place", False),
    ]
    assert found["join"] == {"ids": 4, "recurring": 4, "recurringWithSheet": 3}
    own = rc3_series_assets.offers("ep2", INDEX, sheets([{"id": "x", "name": "C_NARIN_ADULT", "designSheetImageRef": "s3://own"}]))
    assert "C_NARIN_ADULT" not in [o["entityId"] for o in own["offers"]]


def test_using_a_sheet_copies_it_linked_to_this_episodes_id():
    offer = rc3_series_assets.offers("ep2", INDEX, sheets())["offers"][1]
    data = rc3_series_assets.copy_fields(offer, {**sheets()["ep1"]["characters"][0], "rc3Aliases": ["C_OLD"]}, "uid", "now")
    assert data["name"] == "C_NARIN_ADULT" and data["rc3Aliases"] == [] and "id" not in data
    assert data["designSheetImageRef"] == "s3://narin"
    assert data["seriesSource"] == {"projectId": "ep1", "docId": "d1", "episode": 1, "imageRef": "s3://narin",
                                    "by": "uid", "at": "now"}


class SeriesRuns:
    def __init__(self):
        self.copies = []

    async def entity_index(self, project_id):
        return INDEX

    async def list_character_props(self, project_id):
        return sheets()[project_id]["characters"]

    async def list_object_props(self, project_id):
        return sheets()[project_id]["items"]

    async def list_backgrounds(self, project_id):
        return sheets()[project_id]["places"]

    async def create_sheet_copy(self, project_id, kind, data, doc_id=None):
        self.copies.append((project_id, kind, data, doc_id))
        return doc_id or "new-doc"


@pytest.mark.asyncio
async def test_the_service_recomputes_the_offer_before_copying(monkeypatch):
    runs = SeriesRuns()
    monkeypatch.setattr(series_service, "get_rc3_run_service", lambda: runs)
    used = await series_service.use("ep2", "L_HOUSE", "ep1", "b1", "uid")
    assert used["newDocId"] == "new-doc"
    project_id, kind, data, entry = runs.copies[0]
    assert entry is None
    assert (project_id, kind, data["matchedLocationId"], data["angles"]) == ("ep2", "place", "L_HOUSE", [{"imageRef": "s3://home"}])
    assert await series_service.use("ep2", "L_HOUSE", "ep1", "forged-doc", "uid") is None
    assert await series_service.use("ep2", "C_NOBODY", "ep1", "d1", "uid") is None and len(runs.copies) == 1


# --- facts with their source (STY-10) ------------------------------------------------------


def test_relationships_reach_staging_with_where_they_come_from():
    scene = {"beats": [{"actor_refs": ["C_A", "C_B", "C_C"]}]}
    keys = {"C:a": ["C_A"], "C:b": ["C_B"], "C:c": ["C_C"]}
    profiles = [
        {"relationshipId": "r1", "fromKey": "C:a", "toKey": "C:b", "type": "parent", "status": "approved",
         "sourceRefs": ["P3"], "evidenceStatus": "source"},
        {"relationshipId": "r2", "fromKey": "C:b", "toKey": "C:c", "type": "sibling", "status": "approved",
         "sourceRefs": [], "evidenceStatus": "pd"},
        {"relationshipId": "r3", "fromKey": "C:a", "toKey": "C:c", "type": "friend", "status": "approved", "sourceRefs": []},
    ]
    plain = story_relations.scene_relationships(scene, profiles, keys, None)
    assert "evidence" not in plain["relationships"][0] and plain["note"] == story_relations.NOTE
    sourced = story_relations.scene_relationships(scene, profiles, keys, None, with_source=True)
    assert [(r["relationship_id"], r["evidence"], r["source_refs"]) for r in sourced["relationships"]] == [
        ("r1", "source", ["P3"]), ("r2", "pd", []), ("r3", "inferred", [])
    ]
    assert sourced["note"] == story_relations.SOURCED_NOTE


def test_rc3_v3_turns_on_series_assets_with_the_identity_report_in_shadow():
    v3 = rc3_profiles.PROFILES["rc3.v3"]
    assert v3["rc3_series_assets_enabled"] is True and v3["rc3_entity_registry_mode"] == "shadow"
    assert hasattr(firestore.Rc3RunService, "create_sheet_copy")


def test_an_undrawn_entry_for_the_id_is_filled_in_place():
    offer = {"entityId": "C_NARIN_ADULT", "kind": "character"}
    own = {"characters": [{"id": "e1", "name": "C_NARIN_ADULT", "designSheetImageRef": ""}], "items": [], "places": []}
    assert rc3_series_assets.own_entry(own, offer) == "e1"
    assert rc3_series_assets.own_entry(own, {"entityId": "L_HOUSE", "kind": "place"}) is None


# --- offers match the age (rc3 draw-all) ---------------------------------------------------

AGED = {
    "seriesId": "s1",
    "projects": ["ep1", "ep2"],
    "keys": {
        "ep1": {"C_LEON_PAST_YOUNG": "C:레온", "C_LEON_PRESENT": "C:레온", "C_ELISA_PAST_ADULT": "C:엘리사",
                "C_ELISA_PAST_YOUNG": "C:엘리사"},
        "ep2": {"C_LEON_PRESENT": "C:레온", "C_ELISA_PRESENT": "C:엘리사", "C_ELISA_X": "C:엘리사"},
    },
    "ages": {
        "ep1": {"C_LEON_PAST_YOUNG": "young_child", "C_LEON_PRESENT": "young_adult",
                "C_ELISA_PAST_ADULT": "middle_aged", "C_ELISA_PAST_YOUNG": "young_adult"},
        "ep2": {"C_LEON_PRESENT": "young_adult", "C_ELISA_PRESENT": "young_adult", "C_ELISA_X": "middle_aged"},
    },
}


def aged_sheets(*drawn):
    docs = [{"id": f"d-{i}", "name": i, "designSheetImageRef": f"s3://{i}"} for i in drawn]
    return {"ep1": {"characters": docs, "items": [], "places": []}, "ep2": {"characters": [], "items": [], "places": []}}


def test_the_same_id_is_offered_even_when_another_variant_comes_first():
    found = rc3_series_assets.offers("ep2", AGED, aged_sheets("C_LEON_PAST_YOUNG", "C_LEON_PRESENT"))
    assert [(o["entityId"], o["docId"]) for o in found["offers"]] == [("C_LEON_PRESENT", "d-C_LEON_PRESENT")]


def test_a_variant_of_the_same_age_is_offered_when_the_same_id_is_not_drawn():
    found = rc3_series_assets.offers("ep2", AGED, aged_sheets("C_ELISA_PAST_YOUNG"))
    assert [(o["entityId"], o["docId"]) for o in found["offers"]] == [("C_ELISA_PRESENT", "d-C_ELISA_PAST_YOUNG")]
    assert [r["entityId"] for r in found["references"]] == ["C_ELISA_X"]  # middle_aged: only a face reference


def test_only_another_age_is_a_reference_not_an_offer():
    found = rc3_series_assets.offers("ep2", AGED, aged_sheets("C_LEON_PAST_YOUNG", "C_ELISA_PAST_ADULT"))
    assert [o["entityId"] for o in found["offers"]] == ["C_ELISA_X"]  # middle_aged matches middle_aged
    assert [(r["entityId"], r["fromId"], r["docId"], r["fromEpisode"]) for r in found["references"]] == [
        ("C_ELISA_PRESENT", "C_ELISA_PAST_ADULT", "d-C_ELISA_PAST_ADULT", 1),
        ("C_LEON_PRESENT", "C_LEON_PAST_YOUNG", "d-C_LEON_PAST_YOUNG", 1),
    ]


def test_an_unknown_age_never_matches_by_age():
    index = {**AGED, "ages": {"ep1": {"C_ELISA_PAST_YOUNG": "young_adult"}, "ep2": {}}}
    found = rc3_series_assets.offers("ep2", index, aged_sheets("C_ELISA_PAST_YOUNG"))
    assert found["offers"] == []
    assert "C_ELISA_PRESENT" in [r["entityId"] for r in found["references"]]


@pytest.mark.asyncio
async def test_use_refuses_a_reference(monkeypatch):
    class Runs(SeriesRuns):
        async def entity_index(self, project_id):
            return AGED

        async def list_character_props(self, project_id):
            return aged_sheets("C_LEON_PAST_YOUNG")[project_id]["characters"]

        async def list_object_props(self, project_id):
            return []

        async def list_backgrounds(self, project_id):
            return []

    runs = Runs()
    monkeypatch.setattr(series_service, "get_rc3_run_service", lambda: runs)
    assert await series_service.use("ep2", "C_LEON_PRESENT", "ep1", "d-C_LEON_PAST_YOUNG", "uid") is None
    assert runs.copies == []


def test_the_same_id_naming_another_person_there_is_not_offered():
    index = {
        "projects": ["ep1", "ep2"],
        "keys": {"ep1": {"C_MAID_PRESENT": "C:하녀B", "C_ANNA_PRESENT": "C:하녀A"}, "ep2": {"C_MAID_PRESENT": "C:하녀A"}},
        "ages": {"ep1": {"C_MAID_PRESENT": "young_adult", "C_ANNA_PRESENT": "middle_aged"},
                 "ep2": {"C_MAID_PRESENT": "middle_aged"}},
    }
    sheets = aged_sheets("C_MAID_PRESENT", "C_ANNA_PRESENT")
    found = rc3_series_assets.offers("ep2", index, sheets)
    assert [(o["entityId"], o["docId"]) for o in found["offers"]] == [("C_MAID_PRESENT", "d-C_ANNA_PRESENT")]


def test_the_series_index_keeps_each_characters_known_age():
    from app.core import story_entities

    glossaries = {"ep1": [
        {"type": "CHARACTER", "name": "레온", "variants": [
            {"id": "C_LEON_PAST_CHILD", "ageCategory": "pre_teen"},
            {"id": "C_LEON_PRESENT", "ageCategory": "young_child"},
            {"id": "C_LEON_FUTURE", "ageCategory": "unknown"},
        ]},
        {"type": "LOCATION", "name": "2황비궁", "variants": [{"id": "L_PALACE", "ageCategory": "young_adult"}]},
    ]}
    ages = story_entities.series_index(glossaries)["ages"]
    assert ages == {"ep1": {"C_LEON_PAST_CHILD": "pre_teen", "C_LEON_PRESENT": "young_child"}}


@pytest.mark.asyncio
async def test_a_character_with_a_reference_gets_no_master_sheet(monkeypatch):
    from app.core import rc3_canon
    from app.workers.handlers import rc3_voices

    class Runs(SeriesRuns):
        async def entity_index(self, project_id):
            return {"seriesId": "s1", **AGED}

        async def list_character_props(self, project_id):
            return aged_sheets("C_LEON_PAST_YOUNG")[project_id]["characters"]

        async def list_object_props(self, project_id):
            return []

        async def list_backgrounds(self, project_id):
            return []

    class Glossary:
        async def get_data(self, project_id):
            return {"glossary": []}

    async def masters(series_id):
        return [{"id": "m-leon", "name": "레온", "identitySheetRef": "https://cdn/leon.png"},
                {"id": "m-elisa", "name": "엘리사", "identitySheetRef": "https://cdn/elisa.png"}]

    monkeypatch.setattr(series_service, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: Glossary())
    monkeypatch.setattr(rc3_voices, "load_masters", masters)
    monkeypatch.setattr(series_service.get_settings(), "rc3_series_canon_enabled", True)
    monkeypatch.setattr(rc3_canon, "match_ids", lambda m, e: ["C_LEON_PRESENT"] if m["id"] == "m-leon" else ["C_ELISA_PRESENT"])
    view, _ = await series_service.view("ep2")
    assert [r["entityId"] for r in view["references"]] == ["C_LEON_PRESENT"]
    # 레온 has an episode sheet at another age: no master. 엘리사 has none at all: the master is still offered.
    assert [(o["entityId"], o.get("source")) for o in view["offers"]] == [("C_ELISA_PRESENT", "canon")]
