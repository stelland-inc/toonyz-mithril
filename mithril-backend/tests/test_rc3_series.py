"""Batch 8, intent rc3-episodes-forget-the-episode-before: end state, carry-forward, series voices."""

import json

import pytest

from app.core import rc3_episode_state as es
from app.core.voice_assignment import (
    glossary_identities,
    load_voice_pool,
    pick_voice,
    pool_for_gender,
)
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers import rc3_script_generation as script_handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_script_handler import _run, env, script_reply, story_reply  # noqa: F401
from tests.test_rc3_staging import staging_reply

PUT_DOWN = {"verb": "put_down", "actor": "P1", "target": "bag", "to": "alley", "outfit": None, "source_refs": []}
EXIT = {"verb": "exit", "actor": "P2", "target": None, "to": None, "outfit": None, "source_refs": []}


def graphs():
    """SC1: Mira holds a bag, Eunho is there. SC2: Mira puts the bag down and Eunho leaves."""
    out = {}
    for scene_id, shots, events in (("SC1", ("SH1",), {}), ("SC2", ("SH2",), {"SH2": [PUT_DOWN, EXIT]})):
        g = staging_reply(scene_id, shots, events=events)
        g["scene"]["entry"]["characters"].append(
            {"entity_id": "P2", "name": "Eunho", "present": True, "zone": "alley", "posture": "standing",
             "facing": "", "holding": [], "outfit": "school uniform", "condition": "out of breath"}
        )
        g["scene"]["entry"]["props"] = [
            {"prop_id": "bag", "description": "a school bag", "holder": "P1", "zone": None, "condition": ""}
        ]
        out[scene_id] = {"graph": g, "violations": [], "error": None}
    return out


DIRECTION = {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}, {"shot_id": "SH2", "scene_id": "SC2"}]}


def doc(digest="dd"):
    return {"direction": DIRECTION, "directionDigest": "dd", "sceneGraphDigest": digest, "sceneGraphs": graphs()}


# --- end state -----------------------------------------------------------------------------


def test_the_end_state_keeps_where_each_character_and_prop_was_last_seen():
    state = es.episode_end_state(doc())
    assert state["lastScene"] == {"sceneId": "SC2", "place": "a narrow wet alley", "time": "night"}
    by_id = {c["entityId"]: c for c in state["characters"]}
    assert by_id["P1"] == {
        "entityId": "P1", "name": "Mira", "lastScene": "SC2", "place": "a narrow wet alley",
        "outfit": "grey hoodie, black jeans", "condition": "", "holding": [],
    }
    # Eunho left during SC2, so he was last seen at the end of SC1.
    assert (by_id["P2"]["lastScene"], by_id["P2"]["condition"]) == ("SC1", "out of breath")
    assert state["props"] == [
        {"propId": "bag", "description": "a school bag", "holder": None, "place": "a narrow wet alley", "lastScene": "SC2"}
    ]
    assert "last seen" in state["note"]
    assert es.episode_end_state(doc(digest="old")) is None
    failed = doc()
    failed["sceneGraphs"]["SC2"]["error"] = "schema"
    assert es.episode_end_state(failed)["lastScene"]["sceneId"] == "SC1"


# --- carry-forward -------------------------------------------------------------------------


class Projects:
    def __init__(self, docs, ledger=None):
        self.docs = docs
        self.ledger = ledger or {}

    async def list_ledger(self, project_id):
        return self.ledger.get(project_id, [])

    async def list_series_ledger(self, project_id):
        return []  # no series: the predecessor's ledger is used

    async def get_project(self, project_id):
        if project_id == "boom":
            raise RuntimeError("firestore down")
        return self.docs.get(project_id)


def _gates(monkeypatch, on=True):
    monkeypatch.setattr(script_handler.settings, "rc3_carry_forward_enabled", on)
    monkeypatch.setattr(script_handler.settings, "rc3_scene_graph_enabled", True)


@pytest.mark.asyncio
async def test_previous_state_comes_from_the_predecessor_episode(monkeypatch):
    _gates(monkeypatch)
    projects = Projects({
        "ep2": {"predecessorId": "ep1"}, "ep1": {"rc3EndState": {"version": 1}},
        "ep3": {"predecessorId": "ep9"}, "ep9": {}, "lone": {}, "broken": {"predecessorId": "boom"},
    })
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: projects)
    assert await script_handler._previous_state("ep2") == ({"version": 1}, "ep1")
    assert await script_handler._previous_state("ep3") == (None, None)
    assert await script_handler._previous_state("lone") == (None, None)
    assert await script_handler._previous_state("broken") == (None, None)
    _gates(monkeypatch, on=False)
    assert await script_handler._previous_state("ep2") == (None, None)


@pytest.mark.asyncio
async def test_story_understanding_receives_the_previous_state(env, monkeypatch):  # noqa: F811
    _gates(monkeypatch)
    ledger = {"ep1": [
        {"entityId": "P1", "name": "Mira", "attribute": "possession", "value": "a school bag", "scope": "series",
         "validFrom": {"sceneId": "SC2", "shotId": "SH2"}, "status": "approved"},
        {"entityId": "P1", "attribute": "outfit", "value": "uniform", "status": "retired"},
    ]}
    projects = Projects({"proj-1": {"predecessorId": "ep1"}, "ep1": {"rc3EndState": {"version": 1, "note": "n"}}}, ledger)
    env.runs.get_project = projects.get_project
    env.runs.list_ledger = projects.list_ledger
    env.runs.list_series_ledger = projects.list_series_ledger
    await _run(env, [story_reply(), script_reply()])
    assert json.loads(env.provider.calls[0]["prompt"])["previous_state"] == {
        "version": 1, "note": "n",
        "approvedFacts": [{"entityId": "P1", "name": "Mira", "attribute": "possession", "value": "a school bag",
                           "scope": "series", "validFrom": {"sceneId": "SC2", "shotId": "SH2"}}],
    }
    assert env.runs.doc["previousStateFrom"] == "ep1"


# --- the cut keeps the end state -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_completed_cut_stores_the_end_state_and_never_fails_on_it(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    stored = []

    async def get_direction(*ids):
        return doc()

    async def set_end_state(project_id, state):
        stored.append((project_id, state))

    cut_env.runs.get_direction = get_direction
    cut_env.runs.set_project_rc3_end_state = set_end_state
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_carry_forward_enabled", True)
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))

    await cut_handler.process_rc3_cut("cut-1234567890")
    (project_id, state), = stored
    assert project_id == cut_env.job.project_id and state["cutJobId"] == "cut-1234567890"
    assert state["lastScene"]["sceneId"] == "SC2" and state["runId"] and state["directionId"]

    async def broken(project_id, state):
        raise RuntimeError("firestore down")

    cut_env.runs.set_project_rc3_end_state = broken
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert cut_env.runs.cut()["status"] == "completed"

    monkeypatch.setattr(settings, "rc3_carry_forward_enabled", False)
    cut_env.runs.set_project_rc3_end_state = set_end_state
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert len(stored) == 1


# --- series voices -------------------------------------------------------------------------

GLOSSARY = [
    {"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_NARIN", "gender": "female"}, {"id": "C_NARIN_CHILD"}]},
    {"name": "은호", "type": "CHARACTER", "variants": [{"id": "C_EUNHO", "gender": "male"}]},
]


def test_variants_share_an_identity_and_a_new_identity_avoids_used_voices():
    assert glossary_identities(GLOSSARY) == {"C_NARIN": "나린", "C_NARIN_CHILD": "나린", "C_EUNHO": "은호"}
    male = [v["id"] for v in pool_for_gender(load_voice_pool(), "male")]
    first = pick_voice("은호", "male", set())
    assert first in male
    second = pick_voice("은호", "male", {first})
    assert second in male and second != first
    assert pick_voice("은호", "male", set(male)) == first  # every voice used: the hash position


class Cast:
    def __init__(self, cast=None, raises=False):
        self.cast = dict(cast or {})
        self.claims = []
        self.raises = raises

    async def list_cast_voices(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return dict(self.cast)

    async def claim_cast_voice(self, project_id, identity, voice_id, gender):
        self.claims.append((identity, voice_id, gender))
        return self.cast.setdefault(identity, voice_id)


class Converter:
    async def get_data(self, project_id):
        return {"glossary": GLOSSARY}


@pytest.mark.asyncio
async def test_a_cast_identity_keeps_its_voice_across_variants_and_errors_fall_back(monkeypatch):
    cast = Cast({"나린": "voice-narin"})
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: Converter())
    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: cast)
    assert await rc3_lipsync.cast_voice("p1", "C_NARIN_CHILD", None, "hashed") == "voice-narin"
    assert cast.claims == []

    eunho = await rc3_lipsync.cast_voice("p1", "C_EUNHO", "male", "hashed")
    assert cast.claims == [("은호", eunho, "male")] and eunho != "voice-narin"
    assert await rc3_lipsync.cast_voice("p1", "C_EUNHO", "male", "hashed") == eunho

    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: Cast(raises=True))
    assert await rc3_lipsync.cast_voice("p1", "C_EUNHO", "male", "hashed") == "hashed"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_prepare_uses_the_series_voice_only_with_the_gate(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run!", "speaker": "C_EUNHO", "beats": []})

    async def gender(project_id, speaker):
        return "male"

    async def cast(project_id, speaker, gender, hashed):
        return "voice-series"

    voices = []

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts, **_):
        voices.append(voice_id)
        raise RuntimeError("stop here")

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "cast_voice", cast)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    kwargs = dict(project_id="p1", plan_doc={}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]}, direction_doc={},
                  script={}, duration_sec=5, tmpdir="/tmp", media=None)
    monkeypatch.setattr(settings, "rc3_series_voices_enabled", True)
    await rc3_lipsync.prepare(**kwargs)
    monkeypatch.setattr(settings, "rc3_series_voices_enabled", False)
    await rc3_lipsync.prepare(**kwargs)
    assert voices[0] == "voice-series" and voices[1] != "voice-series"


@pytest.mark.asyncio
@pytest.mark.parametrize("stages,approved,age", [(["young_adult"], "elderly", "elderly"), (["young_adult"], None, "young_adult"),
                                                 (["young_child", "young_adult"], "young_child", "young_adult")])
async def test_a_series_voice_is_cast_for_the_approved_age(monkeypatch, stages, approved, age):
    # Review 2027-01-01: the approved Step 3 age before the glossary's; a character of several ages keeps the present day's.
    variants = [{"id": f"C_{i}", "gender": "male", "ageCategory": stage} for i, stage in enumerate(stages)]

    class Own:
        async def get_data(self, project_id):
            return {"glossary": [{"name": "덕수", "type": "CHARACTER", "variants": variants}]}

    seen = []
    monkeypatch.setattr(rc3_lipsync, "get_id_converter_service", lambda: Own())
    monkeypatch.setattr(rc3_lipsync, "get_rc3_run_service", lambda: Cast())
    monkeypatch.setattr(rc3_lipsync, "pick_voice", lambda *a, age=None: seen.append(age) or "v")
    facts = {"C_0": {"gender": "male", "ageCategory": approved}} if approved else None
    with rc3_lipsync.rc4_record_voice.use(facts):
        assert await rc3_lipsync.cast_voice("p", "C_0", "male", "hashed") == "v"
    assert seen == [age]
