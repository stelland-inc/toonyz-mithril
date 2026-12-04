"""#1078 F4/S8: replay today's RC3 script handler on recorded model replies and compare what it writes.

Each scenario starts from a fixture built from a real sandbox run (``scripts/rc3_replay_fixture.py``) and drives
``process_rc3_script`` with fakes: a fake run service that serves what the fixture says the handler read, a fake job
queue, a fake provider that returns the recorded 01 and 02 replies. Every ``update_run`` call, job status change,
progress mark and the 07 start is captured in order and compared with ``golden/<scenario>.json``.

The refactor of #1078 steps 5-7 must leave every golden unchanged. A golden changes only for a deliberate behaviour
change, and then it is fixed, not re-recorded. Write goldens with ``RC3_UPDATE_GOLDENS=1 pytest tests/test_rc3_script_replay.py``.

Timestamps, latency and generated IDs are normalised; field names, values and the order of writes are compared.
"""

import copy
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import rc3_fidelity
from app.models.job import JobStatus, JobType
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_script_generation as handler

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "rc3_replay"
GOLDEN = FIXTURES / "golden"
BASE = "narin_ep01"
STORY, SCRIPT = "rc3_story_understanding", "rc3_adaptation_script"
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


def load(name=BASE):
    return json.loads((FIXTURES / name / "fixture.json").read_text(encoding="utf-8"))


def _beats(script):
    return [b for s in script["scenes"] for b in s["beats"]]


# --- scenarios: each edits a copy of the base fixture ------------------------------------------------------------


def ready(fx):
    pass


def blocked_01(fx):
    fx["replies"][STORY]["response"] = {"status": "blocked", "payload": None, "issues": [ISSUE]}


def blocked_02(fx):
    fx["replies"][SCRIPT]["response"] = {"status": "blocked", "payload": None, "issues": [ISSUE]}


def cancelled_between(fx):
    fx["scenario"] = {"cancel_after_01": True}


def voiceover_repair(fx):
    # The brief asks for narration, the switch is off: the brief is overridden and a voice-over beat is repaired.
    fx["job"]["rc3_brief"] = {**fx["job"]["rc3_brief"], "allow_voiceover": True}
    fx["settings"]["rc3_voiceover_enabled"] = False
    script = fx["replies"][SCRIPT]["response"]["payload"]
    next(b for b in _beats(script) if b.get("kind") == "dialogue")["delivery"] = "voiceover"


def _contract(fx, **extra):
    """A stamped contract locking one line that the source quotes word for word."""
    from app.core import rc3_script

    mode = rc3_script.PARAGRAPH_SPLIT_LINE if fx["settings"].get("rc3_line_paragraphs_enabled")         else rc3_script.PARAGRAPH_SPLIT_BLANK
    quotes = {}
    for q in rc3_fidelity.quoted_spans(rc3_script.split_paragraphs(fx["text"], mode)):
        quotes.setdefault(q["sourceRef"], []).append(q["text"])
    script = fx["replies"][SCRIPT]["response"]["payload"]
    for beat in _beats(script):
        ref = next((r for r in beat.get("source_refs") or [] if len(quotes.get(r, [])) == 1), None)
        if beat.get("kind") == "dialogue" and ref and len(quotes[ref][0].split()) > 2:
            quote = quotes[ref][0]
            beat["text"] = quote.rsplit(" ", 1)[0]  # the model trimmed the line's last word
            line = {"lineId": "LL1", "text": quote, "sourceRef": ref}
            break
    else:
        raise AssertionError("no dialogue beat quotes a single source line")
    fx["fidelity_contract"] = {"version": 1, "digest": "d1", "sourceRevision": None,
                               "textDigest": rc3_fidelity.text_digest(fx["text"]), "lockedLines": [line],
                               "requiredMoments": [], "dialoguePolicy": None, **extra}
    fx["settings"]["rc3_fidelity_contract_enabled"] = True


def locked_line_repair(fx):
    _contract(fx)


def contract_skipped(fx):
    _contract(fx)
    del fx["fidelity_contract"]["textDigest"]  # made before stamping: never used


def canon(fx):
    entry = next(e for e in fx["glossary_doc"]["glossary"] if str(e.get("type")).upper() == "CHARACTER")
    fx["settings"]["rc3_series_canon_enabled"] = True
    fx["projects"]["proj-1"]["seriesId"] = "series-1"
    fx["series_masters"] = [{"id": "M1", "name": entry["name"], "role": "lead",
                             "fixedAttributes": [{"attribute": "hair", "value": "black"}]}]


def place_remap(fx):
    pack = fx["replies"][STORY]["response"]["payload"]
    place = pack["locations"][0]
    place["location_id"] = "L_NEW_PLACE"
    digest = rc3_fidelity.text_digest(fx["text"])
    fx["settings"]["rc3_series_assets_enabled"] = True
    fx["run_doc_seed"] = {"source": {"textDigest": digest}}
    fx["earlier_runs"] = [{"runId": "run-0", "source": {"textDigest": digest, "paragraphSplit": "blank"},
                           "storyPack": {"locations": [{"location_id": "L_OLD_PLACE",
                                                        "source_refs": place.get("source_refs") or []}]}}]
    fx["backgrounds"] = [{"matchedLocationId": "L_OLD_PLACE", "angles": [{"imageRef": "bg.png"}]}]


def switches_on(fx):
    # The narin sandbox run had these off; step 6 moves each of them into prepare or adapt, so one scenario turns
    # them all on: the line split, span tagging, source binding, speech load and source checks with adaptation rules.
    fx["settings"].update({
        "rc3_line_paragraphs_enabled": True,
        "rc3_span_tagging_enabled": True,
        "rc3_source_binding_enabled": True,
        "rc3_duration_planner_enabled": True,
        "rc3_source_checks_enabled": True,
        "rc4_adaptation_rules_enabled": True,
    })
    # Span tagging writes fewer IDs into the text: one mention of the phone is its glossary name, not its ID, so the
    # item refs differ with span tagging off.
    fx["text"] = fx["text"].replace("I_NARIN_CELLPHONE을 들어", "나린의 핸드폰을 들어", 1)
    assert "나린의 핸드폰을 들어" in fx["text"], "the fixture text changed: pick another mention"


def previous_state(fx):
    # Episode 2 of a series: the predecessor's end state, the approved facts of earlier episodes (W0: lasting only)
    # and the world state resolved from them. The story timeline (W1) names the predecessor.
    fx["settings"].update({
        "rc3_carry_forward_enabled": True,
        "rc3_scene_graph_enabled": True,
        "rc3_story_timeline_enabled": True,
        "rc3_continuity_fixes_enabled": True,
        "rc3_world_state_enabled": True,
    })
    from app.core import rc3_script

    entity = next(e["id"] for e in rc3_script.glossary_entries(fx["glossary_doc"]["glossary"])
                  if str(e.get("type")).upper() == "CHARACTER")
    fx["previous_episode"] = "proj-0"
    fx["projects"]["proj-0"] = {"rc3EndState": {"summary": "the end of episode 1", "open_threads": ["the promise"]}}
    fx["earlier_ledger"] = [
        {"entryId": "E1", "projectId": "proj-0", "entityId": entity, "name": "x", "attribute": "appearance",
         "value": "short hair", "scope": "episode", "status": "approved"},  # lasting: carried, and in the world state
        {"entryId": "E2", "projectId": "proj-0", "entityId": entity, "name": "x", "attribute": "outfit",
         "value": "wedding dress", "scope": "scene", "status": "approved"},  # scene-scoped: not carried
        {"entryId": "E3", "projectId": "proj-0", "entityId": entity, "name": "x", "attribute": "injury",
         "value": "cut hand", "scope": "episode", "status": "proposed"},  # not approved: not carried
    ]


SCENARIOS = {f.__name__: f for f in (
    ready, blocked_01, blocked_02, cancelled_between, voiceover_repair, locked_line_repair, contract_skipped, canon,
    place_remap, switches_on, previous_state)}


# --- the fakes ---------------------------------------------------------------------------------------------------


class FakeProvider:
    def __init__(self, fixture):
        self.replies = [copy.deepcopy(fixture["replies"][s]["response"]) for s in (STORY, SCRIPT)
                        if s in fixture["replies"]]
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt})
        return self.replies.pop(0), Usage(10, 20, 30)


class Queue:
    def __init__(self, job, cancel_after_01=False):
        self.job, self.cancel_after_01, self.reads = job, cancel_after_01, 0
        self.events = []

    async def get_job(self, job_id):
        self.reads += 1
        if self.cancel_after_01 and self.reads > 1:
            return SimpleNamespace(**{**vars(self.job), "cancellation_requested": True})
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.events.append({"job_status": status.value})

    async def update_job(self, job_id, **kwargs):
        self.events.append({"job_update": sorted(kwargs)})

    async def fail_job(self, job_id, code, message, retryable=False):
        self.events.append({"job_failed": [code, message]})


class Runs:
    def __init__(self, fixture):
        self.fx = fixture
        self.doc = copy.deepcopy(fixture.get("run_doc_seed") or {})
        self.writes = []

    async def update_run(self, project_id, run_id, fields):
        self.writes.append(copy.deepcopy(fields))
        for key, value in fields.items():
            if "." in key:
                outer, inner = key.split(".", 1)
                self.doc.setdefault(outer, {})[inner] = value
            else:
                self.doc[key] = value

    async def get_run(self, project_id, run_id):
        return self.doc

    async def get_project(self, project_id):
        return self.fx["projects"].get(project_id) or {}

    async def get_fidelity_contract(self, project_id, part_index):
        return copy.deepcopy(self.fx.get("fidelity_contract"))

    async def list_recent_runs(self, project_id):
        return copy.deepcopy(self.fx["earlier_runs"])

    async def list_backgrounds(self, project_id):
        return copy.deepcopy(self.fx["backgrounds"])

    # Previous-state reads. The handler's previous-state read is fail-open, so a read this fake lacked would be
    # swallowed and look like "no predecessor"; the previous_state scenario's branch check catches that.
    async def previous_episode(self, project_id):
        return self.fx.get("previous_episode")

    async def list_earlier_ledger(self, project_id):
        return copy.deepcopy(self.fx.get("earlier_ledger") or [])

    async def list_series_ledger(self, project_id):
        return copy.deepcopy(self.fx.get("earlier_ledger") or [])

    async def list_ledger(self, project_id):
        return copy.deepcopy(self.fx.get("earlier_ledger") or [])


def normalise(value):
    if isinstance(value, dict):
        return {k: (0 if k == "latencyMs" else normalise(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [normalise(v) for v in value]
    if isinstance(value, str) and ISO.match(value):
        return "<time>"
    return value


async def replay(name, monkeypatch):
    fx = load()
    # The fixture keys projects by their sandbox ID; the job's project is "proj-1".
    fx["projects"]["proj-1"] = fx["projects"].pop(fx["source_run"]["projectId"], {})
    SCENARIOS[name](fx)
    job = SimpleNamespace(
        type=JobType.RC3_SCRIPT, status=JobStatus.PENDING, cancellation_requested=False, **fx["job"])
    queue = Queue(job, (fx.get("scenario") or {}).get("cancel_after_01", False))
    runs = Runs(fx)
    provider = FakeProvider(fx)
    uploads, calls_booked, semantic = {}, [], []

    class Credits:
        async def record_credit(self, **kwargs):
            calls_booked.append({k: kwargs.get(k) for k in ("job_type", "provider_id", "cost_usd")})

    async def upload(key, payload, **_):
        uploads[key] = payload

    async def masters(series_id):
        return copy.deepcopy(fx["series_masters"]) if series_id else []

    async def start_review(j, digest):
        semantic.append(digest)

    async def no_median(_job_type):
        return None

    async def bind_run(j, **kwargs):
        runs.writes.append({"<source binding>": sorted(kwargs)})

    from app.runtime import progress
    from app.services import firestore, rc3_source_binding
    from app.workers.handlers import rc3_voices

    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: Credits())
    monkeypatch.setattr(rc3_calls, "upload_json_object", upload)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(firestore, "get_job_queue_service", lambda: queue)  # progress.mark reads it here
    monkeypatch.setattr(progress, "median_seconds", no_median)
    monkeypatch.setattr(handler, "download_text_object", _async(fx["text"]))
    monkeypatch.setattr(handler, "load_id_converter_doc", _async(fx["glossary_doc"]))
    monkeypatch.setattr(handler, "bind_job_context", lambda j: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: provider)
    monkeypatch.setattr(handler, "_start_semantic_review", start_review)
    monkeypatch.setattr(rc3_voices, "load_masters", masters)
    monkeypatch.setattr(rc3_source_binding, "bind_run", bind_run)
    for key, value in fx["settings"].items():
        if hasattr(handler.settings, key):
            monkeypatch.setattr(handler.settings, key, value)
    # Stated by hand: absent from runs recorded before #1078 step 1.
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", fx["settings"].get(
        "rc4_adaptation_rules_enabled", False))
    monkeypatch.setattr(handler.settings, "story_adaptation_llm_provider", fx["model"]["provider"])
    monkeypatch.setattr(handler.settings, "story_adaptation_llm_model", fx["model"]["model"])
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")

    result = await handler.process_rc3_script("job-1")
    return normalise({
        "result": result,
        "run_writes": runs.writes,
        "job_events": queue.events,
        "credit_rows": calls_booked,
        "uploads": sorted(uploads),
        "semantic_review_started": semantic,
        "provider_calls": len(provider.calls),
        # What each model call was sent: step 6 builds these payloads, so they are pinned too.
        "requests": [json.loads(c["prompt"]) for c in provider.calls],
    }), runs.doc


def _async(value):
    async def read(*args, **kwargs):
        return copy.deepcopy(value)

    return read


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(SCENARIOS))
async def test_handler_matches_golden(name, monkeypatch):
    got, _ = await replay(name, monkeypatch)
    path = GOLDEN / f"{name}.json"
    text = json.dumps(got, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    if os.environ.get("RC3_UPDATE_GOLDENS"):
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no golden for {name}: run with RC3_UPDATE_GOLDENS=1 on today's handler"
    want = json.loads(path.read_text(encoding="utf-8"))
    # Compare write by write so a failure names the field.
    assert len(got["run_writes"]) == len(want["run_writes"]), "number of run doc writes"
    for i, (g, w) in enumerate(zip(got["run_writes"], want["run_writes"], strict=True)):
        assert list(g) == list(w), f"write {i}: field names or order, differing: {sorted(set(g) ^ set(w))}"
        for key in w:
            assert g[key] == w[key], f"write {i}: {key}"
    assert got == want


# Each scenario must reach the branch it is named for, or its golden pins nothing.


@pytest.mark.asyncio
@pytest.mark.parametrize("name,check", [
    ("ready", lambda r, d: r["run_status"] == "ready" and d["status"] == "ready"),
    ("blocked_01", lambda r, d: d["status"] == "blocked" and "storyIssues" in d and "script" not in d),
    ("blocked_02", lambda r, d: d["status"] == "blocked" and "scriptIssues" in d and "script" not in d),
    ("cancelled_between", lambda r, d: r["status"] == "cancelled"),
    ("voiceover_repair", lambda r, d: d.get("voiceoverRepairs") and d["briefOverrides"]),
    ("locked_line_repair", lambda r, d: d.get("lockedLineRepairs") and d["fidelity"]),
    ("contract_skipped", lambda r, d: d["fidelity"].get("skipped") == "unverified"),
    ("canon", lambda r, d: d["seriesCanon"]["characters"] == 1),
    ("place_remap", lambda r, d: d.get("placeIdRepairs")),
    ("switches_on", lambda r, d: d["source"]["paragraphSplit"] == "line" and d.get("speechLoad")
     and "adaptation" in d["sourceChecks"]),
    ("previous_state", lambda r, d: d.get("previousStateFrom") == "proj-0"),
])
async def test_scenario_reaches_its_branch(name, check, monkeypatch):
    got, doc = await replay(name, monkeypatch)
    assert check(got["result"], doc), name


@pytest.mark.asyncio
async def test_switches_on_binds_the_source(monkeypatch):
    got, _ = await replay("switches_on", monkeypatch)
    assert any("<source binding>" in w for w in got["run_writes"])


@pytest.mark.asyncio
async def test_previous_state_reaches_01(monkeypatch):
    got, _ = await replay("previous_state", monkeypatch)
    state = got["requests"][0]["previous_state"]
    assert state["summary"] == "the end of episode 1"
    assert [f["entryId"] for f in state["approvedFacts"]] == ["E1"]  # lasting and approved only
    assert state["worldState"], "world state resolved from the earlier episodes"


@pytest.mark.asyncio
async def test_fixture_reproduces_the_recorded_requests(monkeypatch):
    """The fixture is faithful: replayed on the settings it recorded, the handler sends 01 and 02 exactly what the
    sandbox run sent. If this fails, the fixture or the fakes no longer describe the real run."""
    got, _ = await replay("ready", monkeypatch)
    recorded = load()["replies"]
    for sent, stage in zip(got["requests"], (STORY, SCRIPT), strict=True):
        user = recorded[stage]["request"]["user"]
        assert sent == (json.loads(user) if isinstance(user, str) else user), stage
