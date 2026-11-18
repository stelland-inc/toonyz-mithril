"""RC4 P5, E1d run 3: the driver's opt-in ``--v4`` mode (``scripts/rc3_e1d_restage.py``), offline and $0.

Every read is a fake (a read-only run service; the Bible room, world state, abilities, relations and source paragraphs
are stubbed), every staging reply is a stand-in, and the provider path raises if reached. Owner decisions: R3-1 (the
dry run itself is not executed here), R3-2 (the four v4 prerequisites and v4 pinned in-process, readers registered with
no gap, all restored), R3-3 (enforcement read once, as the job reads it), R3-4 (the opening as the job decides it),
R3-10 (the environment and project guard). The v3 path is unchanged: ``--v4`` is opt-in."""

import argparse
import copy
import json
import sys

import pytest
from google.genai import models as gm

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.services import firestore as fs
from app.services import rc3_background_bible as bible
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from scripts import rc3_e1d_evaluation as evaluation
from scripts import rc3_e1d_restage as e1d
from tests import rc4_e1_support as s

ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
PINNED = ("rc3_workflow_contract_enabled", "rc3_scene_graph_enabled", "rc3_constrained_staging_enabled",
          "rc3_state_v2_readers_enabled", "rc3_constrained_staging_v4_enabled")
SANDBOX = "toonyz-mithril-sandbox"
PARAGRAPHS = [{"id": r, "text": f"text of {r}"} for sc in SCENES.values() for b in sc["beats"] for r in b["source_refs"]]


class FakeRuns:
    """A read-only run service: the reads the v4 run makes, recorded. Anything else (a write) fails the test."""

    def __init__(self, run, stored, enforcement=None):
        self._run, self._stored, self._enforcement = run, stored, enforcement
        self.reads = []

    async def get_run(self, project_id, run_id):
        self.reads.append(("run", project_id, run_id))
        return copy.deepcopy(self._run)

    async def get_direction(self, project_id, run_id, direction_id):
        self.reads.append(("direction", project_id, run_id, direction_id))
        return copy.deepcopy(self._stored)

    async def get_continuity_enforcement(self):
        self.reads.append(("enforcement",))
        return copy.deepcopy(self._enforcement)

    async def get_project(self, project_id):
        self.reads.append(("project", project_id))
        raise RuntimeError("project read failed")

    def __getattr__(self, name):
        raise AssertionError(f"the v4 run called {name} on the run service")


def _stored(graphs):
    shots = [{**x, "scene_id": sid} for sid, g in graphs.items() for x in sg._scene(g)["shots"]]
    return {"direction": {"shots": shots}, "assets": [],
            "sceneGraphs": {sid: {"graph": copy.deepcopy(g), "violations": []} for sid, g in graphs.items()}}


class Arranged:
    def __init__(self, monkeypatch, tmp_path, graphs=None, *, carry_forward=False, registry_mode="off"):
        graphs = graphs or {"S02_MEETING": s.ref_s02(), "S03_WARNING": s.ref_s03()}
        self.script = {"scenes": [SCENES[sid] for sid in graphs]}
        self.runs = FakeRuns({"script": self.script, "model": {"provider": "gemini", "model": "gemini-2.5-pro"}},
                             _stored(graphs))
        self.tmp_path, self.during, self.guards, self.client_guards = tmp_path, [], [], []
        for name in PINNED:
            monkeypatch.setattr(handler.settings, name, False)
        monkeypatch.setattr(handler.settings, "rc3_carry_forward_enabled", carry_forward)
        monkeypatch.setattr(handler.settings, "rc3_entity_registry_mode", registry_mode)
        monkeypatch.setattr(sg, "_V2_READERS", {})
        self.registry = sg._V2_READERS

        async def bible_read(project_id):
            self.during.append({"flags": {n: getattr(handler.settings, n) for n in PINNED},
                                "gaps": v2.registry_gaps(), "upload": rc3_calls.upload_json_object})
            return copy.deepcopy(ROOMS), False

        async def none(*_a, **_k):
            return None

        async def paragraphs(run):
            return copy.deepcopy(PARAGRAPHS)

        def never(name):
            def refuse(*_a, **_k):
                raise AssertionError(f"the v4 run called {name}")
            return refuse

        real_bible_guard = bible.install_bible_guard

        def bible_guard(roots):
            remove = real_bible_guard(roots)
            entry = {"roots": list(roots), "removed": False}
            self.guards.append(entry)

            def removed():
                entry["removed"] = True
                remove()
            return removed

        real_attempt_guard = e1d.install_attempt_guard

        def attempt_guard(guard, dry):
            self.client_guards.append(dry)
            return real_attempt_guard(guard, dry)

        monkeypatch.setattr(handler, "_bible_room_read", bible_read)
        monkeypatch.setattr(handler, "_world_state", none)
        monkeypatch.setattr(handler, "_ability_inputs", none)
        monkeypatch.setattr(handler, "_relation_inputs", none)
        monkeypatch.setattr(handler, "_source_paragraphs", paragraphs)
        monkeypatch.setattr(handler, "_opening_state", never("the v1 episode summary (_opening_state)"))
        monkeypatch.setattr(handler, "_scene_state", never("the S0 monitor (_scene_state)"))
        monkeypatch.setattr(handler, "call_stage", never("the provider path (call_stage)"))
        monkeypatch.setattr(bible, "install_bible_guard", bible_guard)
        monkeypatch.setattr(e1d, "install_attempt_guard", attempt_guard)
        self.saved = {"call_stage": handler.call_stage, "upload": rc3_calls.upload_json_object,
                      "generate": gm.AsyncModels.generate_content}

    def args(self, out=None, *, dry=True):
        return argparse.Namespace(project="proj-1", run="run-1", direction="dir-1", out=str(out or self.tmp_path),
                                  max_usd=0.65, dry=dry, v4=True, env_file=None, confirm_project=None)

    def run(self, out=None, *, dry=True):
        import asyncio

        return asyncio.run(e1d.run_v4(self.args(out, dry=dry), service=self.runs))


@pytest.fixture
def arranged(monkeypatch, tmp_path):
    return Arranged(monkeypatch, tmp_path)


# --- the v4 run, dry -------------------------------------------------------------------------------------------------


def test_a_dry_v4_run_stages_on_the_v4_path_and_evaluates_with_no_provider_call_and_no_write(arranged):
    result = arranged.run()
    assert result["mode"] == "v4" and result["dry"] is True
    assert [p["file"] for p in result["payloads"]] == ["03s_staging_S02_MEETING_a1.json",
                                                       "03s_staging_S03_WARNING_a1.json"]
    assert all(t.endswith("_constrained_v4") for t, _v, _h in result["templates"])
    assert all(p["standIn"] and p["payload"]["room_context"]["adjacent"][0]["space_id"] == "ext_z_door"
               for p in result["payloads"])
    # No provider attempt: the attempt guard was installed in its dry mode and nothing was admitted or booked.
    assert arranged.client_guards == [True] and result["attempts"] == [] and result["refusals"] == []
    assert result["costUsd"] == 0
    # No Firestore write: the write guard was installed for no Bible root and removed; the service saw reads only.
    assert arranged.guards == [{"roots": [], "removed": True}]
    assert {r[0] for r in arranged.runs.reads} == {"run", "direction", "enforcement"}
    assert sum(r == ("enforcement",) for r in arranged.runs.reads) == 1  # R3-3: read once, before any scene
    # The job's records, read with rc3_state_review and effective_states, never the S0 monitor (which would raise).
    assert result["selfCheck"] == [] and result["codes"] == [] and result["summary"]["status"] == "accepted"
    assert [c["sceneId"] for c in result["chain"]] == ["S02_MEETING", "S03_WARNING"]
    assert all(v2.is_stamped(r["graph"]) for r in result["newGraphs"].values())
    # The evaluation, beside the result.
    out = json.loads((arranged.tmp_path / "evaluation.json").read_text(encoding="utf-8"))
    assert out["totals"]["matrix"]["missed"] == 0 and out["totals"]["matrix"]["ambiguous"] == 0
    assert out["totals"]["m72Pass"] is True
    assert (arranged.tmp_path / "evaluation.md").is_file() and (arranged.tmp_path / "e1d_result.json").is_file()
    assert result["digests"]["evaluation"] == evaluation.write(arranged.tmp_path / "check", out)
    d10 = out["checks"]["d10S3"]
    assert d10 and all(c["text"] == f"text of {c['id']}" for i in d10 for c in i["cited"])


def test_the_run_pins_v4_and_registers_the_readers_inside_and_restores_everything_after(arranged):
    before = {n: getattr(handler.settings, n) for n in PINNED}
    arranged.run()
    assert arranged.during[0]["flags"] == dict.fromkeys(PINNED, True) and arranged.during[0]["gaps"] == []
    assert arranged.during[0]["upload"] is not arranged.saved["upload"]  # call records go to local files
    assert {n: getattr(handler.settings, n) for n in PINNED} == before == dict.fromkeys(PINNED, False)
    assert sg._V2_READERS == {} and sg._V2_READERS is arranged.registry
    assert handler.call_stage is arranged.saved["call_stage"]
    assert rc3_calls.upload_json_object is arranged.saved["upload"]
    assert gm.AsyncModels.generate_content is arranged.saved["generate"]


def test_everything_is_restored_when_the_run_fails(arranged, monkeypatch):
    async def broken(project_id):
        raise RuntimeError("bible read failed")

    monkeypatch.setattr(handler, "_bible_room_read", broken)
    with pytest.raises(RuntimeError, match="bible read failed"):
        arranged.run()
    assert {n: getattr(handler.settings, n) for n in PINNED} == dict.fromkeys(PINNED, False)
    assert sg._V2_READERS == {}
    assert handler.call_stage is arranged.saved["call_stage"]
    assert rc3_calls.upload_json_object is arranged.saved["upload"]
    assert gm.AsyncModels.generate_content is arranged.saved["generate"]
    assert arranged.guards == [{"roots": [], "removed": True}]


def test_a_reader_registry_gap_refuses_the_run_and_restores_it(arranged, monkeypatch):
    monkeypatch.setattr(v2, "registry_gaps", lambda: ["check: registered, but no v2 reader has this name"])
    with pytest.raises(e1d.RefusedError, match="registry is incomplete"):
        arranged.run()
    assert sg._V2_READERS == {} and {n: getattr(handler.settings, n) for n in PINNED} == dict.fromkeys(PINNED, False)
    assert arranged.during == []  # refused before the first read of the run's inputs


def test_two_dry_runs_give_the_same_evaluation(arranged):
    arranged.run(arranged.tmp_path / "a")
    arranged.run(arranged.tmp_path / "b")
    a = (arranged.tmp_path / "a" / "evaluation.json").read_bytes()
    assert a == (arranged.tmp_path / "b" / "evaluation.json").read_bytes()
    assert (arranged.tmp_path / "a" / "evaluation.md").read_bytes() == (arranged.tmp_path / "b" / "evaluation.md").read_bytes()


def test_a_dry_run_with_v1_stand_ins_asks_for_repairs_and_still_sends_nothing(monkeypatch, tmp_path):
    run2 = s.run("run2")
    arranged = Arranged(monkeypatch, tmp_path, {"S02_MEETING": run2["S02_MEETING"]["graph"],
                                                "S03_WARNING": run2["S03_WARNING"]["graph"]})
    result = arranged.run()
    files = [p["file"] for p in result["payloads"]]
    assert "03s_staging_S02_MEETING_a2.json" in files and result["attempts"] == [] and arranged.client_guards == [True]
    assert any(c.startswith("STATE_REVIEW:") for c in result["codes"])
    out = json.loads((tmp_path / "evaluation.json").read_text(encoding="utf-8"))
    assert out["matrix"]["M01"]["verdict"] == "caught" and out["matrix"]["M09"]["verdict"] == "caught"


def test_the_enforcement_snapshot_and_the_settings_are_recorded_and_hold_no_secret(arranged):
    result = arranged.run()
    assert result["enforcement"]["status"] == rs.staging_enforcement(None, "t")[0]["status"]
    assert result["digests"]["enforcementSnapshot"] == rs.snapshot_digest(result["enforcement"])
    assert result["settings"] and all(n.startswith("rc3_") for n in result["settings"])
    assert all(isinstance(v, bool) or n == "rc3_entity_registry_mode" for n, v in result["settings"].items())
    assert result["pins"]["pinned"] == list(PINNED) and result["pins"]["readers"] == sorted(v2._READERS)
    text = (arranged.tmp_path / "e1d_result.json").read_text(encoding="utf-8")
    assert "gemini_api_key" not in text and "service_account" not in text


def test_staging_runs_under_the_stages_of_the_one_enforcement_read(arranged, monkeypatch):
    from app.core import rc3_continuity_calibration as cal

    stages = {sorted(cal.DEMOTABLE)[0]: cal.S1}
    real_read, real_stage, seen = handler._staging_enforcement, handler._stage, {}

    async def read(job_id, runs):
        snapshot, _stages = await real_read(job_id, runs)
        seen["read"] = job_id
        return snapshot, dict(stages)

    async def stage(recorder, **kwargs):
        seen["stage"] = kwargs
        return await real_stage(recorder, **kwargs)

    monkeypatch.setattr(handler, "_staging_enforcement", read)
    monkeypatch.setattr(handler, "_stage", stage)
    result = arranged.run()
    assert seen["read"] == e1d.V4_JOB and seen["stage"]["enforcement"] == stages
    assert seen["stage"]["opening_state"] is None and seen["stage"]["rooms_unavailable"] == frozenset()
    assert seen["stage"]["rooms"] == ROOMS and result["selfCheck"] == []


# --- the opening (R3-4) -------------------------------------------------------------------------------------------


def test_with_carry_forward_the_opening_is_decided_as_the_job_decides_it(monkeypatch, tmp_path):
    arranged = Arranged(monkeypatch, tmp_path, carry_forward=True, registry_mode="off")
    result = arranged.run()
    assert result["opening"] == rs.released_opening("identity_registry_off") and result["openingCarried"] is False
    assert result["summary"]["opening"] == result["opening"]


def test_an_unavailable_opening_refuses_the_run_before_staging(monkeypatch, tmp_path):
    arranged = Arranged(monkeypatch, tmp_path, carry_forward=True, registry_mode="on")
    monkeypatch.setattr(handler.settings, "rc3_story_timeline_enabled", False)
    with pytest.raises(e1d.RefusedError, match="read_failed"):
        arranged.run()
    assert ("project", "proj-1") in arranged.runs.reads and arranged.during == []
    assert {n: getattr(handler.settings, n) for n in PINNED} == dict.fromkeys(PINNED, False)


# --- the environment and project guard (R3-10) ----------------------------------------------------------------------


def _env(tmp_path, body):
    path = tmp_path / "sandbox.env"
    path.write_text(body, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("path,confirm,body,message", [
    (None, SANDBOX, None, "needs --env-file and --confirm-project"),
    ("x", None, None, "needs --env-file and --confirm-project"),
    ("x", "toonyz-mithril-prod", None, "is not the sandbox project"),
    ("missing.env", SANDBOX, None, "not found"),
    ("sandbox.env", SANDBOX, "OTHER=1\n", "names no FIREBASE_PROJECT_ID"),
    ("sandbox.env", SANDBOX, "FIREBASE_PROJECT_ID=toonyz-mithril-prod\n", "is not the env file's project"),
])
def test_load_env_refusals(tmp_path, monkeypatch, path, confirm, body, message):
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "untouched")
    if body is not None:
        path = _env(tmp_path, body)
    elif path == "missing.env":
        path = str(tmp_path / path)
    with pytest.raises(e1d.RefusedError, match=message):
        e1d.load_env(path, confirm)
    import os

    assert os.environ["FIREBASE_PROJECT_ID"] == "untouched"


def test_load_env_loads_the_sandbox_file(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("FIREBASE_PROJECT_ID", "before")
    e1d.load_env(_env(tmp_path, f"FIREBASE_PROJECT_ID={SANDBOX}\n"), SANDBOX)
    assert os.environ["FIREBASE_PROJECT_ID"] == SANDBOX


def test_check_client_refusals_and_pass(monkeypatch):
    monkeypatch.setattr(fs.settings, "firebase_project_id", "toonyz-mithril-prod")
    monkeypatch.setattr(fs.settings, "firebase_service_account_json", "")
    with pytest.raises(e1d.RefusedError, match="configured for toonyz-mithril-prod"):
        e1d.check_client(SANDBOX)
    monkeypatch.setattr(fs.settings, "firebase_project_id", SANDBOX)
    e1d.check_client(SANDBOX)  # no service account configured: the project check alone
    monkeypatch.setattr(fs.settings, "firebase_service_account_json", "{secret}")
    monkeypatch.setattr(fs, "_parse_service_account", lambda raw: {"project_id": "toonyz-mithril-prod"})
    with pytest.raises(e1d.RefusedError, match="service account is not for project") as refused:
        e1d.check_client(SANDBOX)
    assert "secret" not in str(refused.value)

    def unreadable(raw):
        raise ValueError(f"bad {raw}")

    monkeypatch.setattr(fs, "_parse_service_account", unreadable)
    with pytest.raises(e1d.RefusedError, match="cannot be read") as refused:
        e1d.check_client(SANDBOX)
    assert "secret" not in str(refused.value) and refused.value.__cause__ is None
    monkeypatch.setattr(fs, "_parse_service_account", lambda raw: {"project_id": SANDBOX})
    e1d.check_client(SANDBOX)


def test_main_v4_refuses_before_any_read(monkeypatch, tmp_path, capsys):
    async def never(*_a, **_k):
        raise AssertionError("run_v4 ran after a refusal")

    monkeypatch.setattr(e1d, "run_v4", never)
    monkeypatch.setattr(sys, "argv", ["rc3_e1d_restage.py", "--v4", "--dry", "--project", "p", "--run", "r",
                                      "--direction", "d", "--out", str(tmp_path), "--env-file", str(tmp_path / "x"),
                                      "--confirm-project", "toonyz-mithril-prod"])
    assert e1d.main() == 1
    assert "refused: --confirm-project toonyz-mithril-prod is not the sandbox project" in capsys.readouterr().err


# --- H-1 B (owner decision 2026-11-18): --attempt-ceiling, --v4 only ---------------------------------------------------


def _v4_argv(tmp_path, *extra):
    return ["rc3_e1d_restage.py", "--v4", "--dry", "--project", "p", "--run", "r", "--direction", "d",
            "--out", str(tmp_path), "--env-file", str(tmp_path / "env"), "--confirm-project", SANDBOX, *extra]


def test_a_v4_run_sends_and_reserves_the_attempt_ceiling_it_is_given(arranged):
    import asyncio

    from app.services.credits import get_text_cost

    default = arranged.run()
    assert default["attemptOutputCeiling"] == e1d.ATTEMPT_OUTPUT_CEILING == 24576
    args = arranged.args(arranged.tmp_path / "wide")
    args.attempt_ceiling = 32768
    wide = asyncio.run(e1d.run_v4(args, service=arranged.runs))
    assert wide["attemptOutputCeiling"] == 32768
    assert [p["inputBound"] for p in wide["payloads"]] == [p["inputBound"] for p in default["payloads"]]
    for before, now in zip(default["payloads"], wide["payloads"]):
        assert now["worstCaseUsd"] == round(get_text_cost("gemini-2.5-pro", now["inputBound"], 32768), 6)
        assert now["worstCaseUsd"] > before["worstCaseUsd"]


@pytest.mark.parametrize("value", [24575, 65537, 0, -1, True, "32768", 32768.0, None])
def test_run_v4_refuses_an_attempt_ceiling_out_of_range_before_any_read(arranged, value):
    import asyncio

    args = arranged.args()
    args.attempt_ceiling = value
    with pytest.raises(ValueError, match="attempt_ceiling"):
        asyncio.run(e1d.run_v4(args, service=arranged.runs))
    assert arranged.runs.reads == [] and arranged.guards == [] and arranged.client_guards == []


@pytest.mark.parametrize("value", ["24575", "65537", "0", "abc", "32768.5", ""])
def test_main_refuses_an_attempt_ceiling_out_of_range_before_anything(monkeypatch, tmp_path, capsys, value):
    def refuse(*_a, **_k):
        raise AssertionError("ran after a refused --attempt-ceiling")

    for name in ("main_v4", "run", "run_v4", "load_env", "check_client"):
        monkeypatch.setattr(e1d, name, refuse)
    monkeypatch.setattr(sys, "argv", _v4_argv(tmp_path, "--attempt-ceiling", value))
    with pytest.raises(SystemExit) as stopped:
        e1d.main()
    assert stopped.value.code == 2 and "--attempt-ceiling" in capsys.readouterr().err


@pytest.mark.parametrize("extra,expected", [((), 24576), (("--attempt-ceiling", "32768"), 32768),
                                            (("--attempt-ceiling", "65536"), 65536)])
def test_main_passes_the_attempt_ceiling_to_the_v4_run_and_names_it(monkeypatch, tmp_path, capsys, extra, expected):
    seen = {}

    async def fake_run_v4(args):
        seen["ceiling"] = e1d._ceiling_of(args)
        return {"dry": True, "model": "m", "maxUsd": 0.5, "attemptOutputCeiling": seen["ceiling"], "costUsd": 0,
                "guardStopped": None, "templates": [], "errors": {}, "selfCheck": [], "codes": [],
                "evaluationTotals": {}, "payloads": [], "attempts": []}

    monkeypatch.setattr(e1d, "load_env", lambda *_a: None)
    monkeypatch.setattr(e1d, "check_client", lambda *_a: None)
    monkeypatch.setattr(e1d, "run_v4", fake_run_v4)
    monkeypatch.setattr(sys, "argv", _v4_argv(tmp_path, *extra))
    assert e1d.main() == 0 and seen["ceiling"] == expected
    out = capsys.readouterr().out
    assert f"attempt limit {expected}" in out and f'"attemptOutputCeiling": {expected}' in out


def test_the_attempt_ceiling_is_v4_only(monkeypatch, tmp_path, capsys):
    ran = []

    async def v3_run(args):
        ran.append(vars(args))
        return {"dry": True, "model": "m", "maxUsd": 0.5, "attemptOutputCeiling": 24576, "costUsd": 0,
                "guardStopped": None, "templates": [], "errors": {}, "walkErrors": {}, "payloads": [], "attempts": [],
                "comparison": {"findings": {}, "transitions": {}}}

    monkeypatch.setattr(e1d, "run", v3_run)
    v3 = ["rc3_e1d_restage.py", "--dry", "--project", "p", "--run", "r", "--direction", "d", "--out", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", [*v3, "--attempt-ceiling", "32768"])
    with pytest.raises(SystemExit) as stopped:
        e1d.main()
    assert stopped.value.code == 2 and "--attempt-ceiling is --v4 only" in capsys.readouterr().err and ran == []
    monkeypatch.setattr(sys, "argv", [*v3, "--attempt-ceiling", "24576"])  # the default: the v3 path as before
    assert e1d.main() == 0 and len(ran) == 1


def test_the_v3_run_still_builds_its_guard_as_before():
    import inspect

    source = inspect.getsource(e1d.run)
    assert "guard = CostGuard(model, args.max_usd)\n" in source and "attempt_ceiling" not in source


# --- v3 unchanged ------------------------------------------------------------------------------------------------


def test_without_v4_main_runs_the_v3_path_untouched(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(handler.settings, "rc3_constrained_staging_v4_enabled", False)
    monkeypatch.setattr(sg, "_V2_READERS", {})

    async def v3_run(args):
        seen.update(v4=handler.settings.rc3_constrained_staging_v4_enabled, readers=dict(sg._V2_READERS),
                    args=vars(args))
        return {"dry": True, "model": "m", "maxUsd": 0.5, "attemptOutputCeiling": 1, "costUsd": 0,
                "guardStopped": None, "templates": [], "errors": {}, "walkErrors": {}, "payloads": [], "attempts": [],
                "comparison": {"findings": {}, "transitions": {}}}

    def refuse(*_a, **_k):
        raise AssertionError("the v3 path reached a v4-only step")

    monkeypatch.setattr(e1d, "run", v3_run)
    monkeypatch.setattr(e1d, "main_v4", refuse)
    monkeypatch.setattr(e1d, "load_env", refuse)
    monkeypatch.setattr(e1d, "v4_process", refuse)
    monkeypatch.setattr(sys, "argv", ["rc3_e1d_restage.py", "--dry", "--project", "p", "--run", "r", "--direction", "d",
                                      "--out", str(tmp_path)])
    assert e1d.main() == 0
    assert seen["v4"] is False and seen["readers"] == {} and seen["args"]["v4"] is False


def test_the_v3_run_never_reads_the_v4_only_inputs():
    import inspect

    source = inspect.getsource(e1d.run)
    for v4_only in ("v4_process", "_bible_room_read", "_staging_enforcement", "_opening_inputs", "effective_states",
                    "rc3_e1d_evaluation", "load_env"):
        assert v4_only not in source, v4_only
    assert "settings.rc3_constrained_staging_enabled = True" in source
    assert "handler._scene_state(" in source  # run 2's S0 comparison stays as it was
