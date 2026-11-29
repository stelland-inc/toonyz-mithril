"""E-02 (D9, the 03 part): the Direction requests the snapshot tests build, and how they are captured.

Material: **QA-S1** (``tests/fixtures/qa_s1``, synthetic, approved under P6), the RC3 package's own test fixture, and
the S3-008 recorded run 2 (``tests/fixtures/rc3_step3_regression``), which is already a committed recorded fixture.
Nothing here calls a provider, Firestore or S3: the handler runs on fakes and the provider is a recorder.

``capture`` runs ``process_rc3_direction`` once and returns every provider call exactly as it was sent (user text,
system text, schema and every keyword), plus the source reads the handler made.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.core import rc3_direction as core
from app.core import rc3_script
from app.models.job import JobStatus
from app.prompts.rc3 import contracts
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from tests.contracts.switch_matrix import episode

FIXTURES = Path(__file__).parent / "fixtures"
QA_S1_TEXT = (FIXTURES / "qa_s1" / "e1.txt").read_text(encoding="utf-8")
QA_S1_KEY = "rc3/qa-s1/source/e1.txt"
RECORDED = json.loads((FIXTURES / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8"))
RUN2_KEY = "rc3/recorded/source/run2.txt"
PACKAGE = contracts.ROOT / "tests"
BLOCKED = {"status": "blocked", "payload": None,
           "issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "o"}]}
EMPTY_PACK = {"entities": [], "locations": [], "events": [], "unknowns": []}

# QA-S1 E1: which paragraphs each beat (and scene) of the test script cites. Deliberately out of story order, with a
# repeat inside a scene, one paragraph cited by two scenes, an ID the source does not have, and E1_S05 citing nothing.
QA_S1_SCENE_REFS = {"E1_S01": ["P0001"], "E1_S04": [], "E1_S05": []}
QA_S1_BEAT_REFS = {
    "BSH001": ["P0002", "P0001"],
    "BSH002": ["P0003"],
    "BSH003": [],
    "BSH004": ["P0008", "P0002"],
    "BSH005": ["P0025", "P0024"],
    "BSH006": ["P0026", "P0028"],
    "BSH007": ["P0030", "P0029", "P0008"],
    "BSH008": ["P0031", "P0999"],
}


def qa_s1_script() -> dict[str, Any]:
    script = episode.script()
    for scene in script["scenes"]:
        scene["source_refs"] = list(QA_S1_SCENE_REFS[scene["scene_id"]])
        for beat in scene["beats"]:
            beat["source_refs"] = list(QA_S1_BEAT_REFS.get(beat["beat_id"], []))
    return script


def qa_s1_run() -> dict[str, Any]:
    script = qa_s1_script()
    paragraphs = rc3_script.split_paragraphs(QA_S1_TEXT, rc3_script.PARAGRAPH_SPLIT_LINE)
    return {
        "brief": episode.brief(),
        "storyPack": EMPTY_PACK,
        "script": script,
        "views": {**rc3_script.render_views(script, EMPTY_PACK), "scriptDigest": "qa-s1"},
        "model": {"provider": "gemini", "model": "gemini-test-flash"},
        "approval": {"scriptDigest": "qa-s1"},
        "source": {"s3Key": QA_S1_KEY, "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE,
                   "paragraphCount": len(paragraphs)},
    }


def run2_text() -> str:
    """Run 2's recorded paragraphs as one stored text (blank-line split gives the same IDs back)."""
    return "\n\n".join(p["text"] for p in RECORDED["run2"]["paragraphs"])


def run2_run() -> dict[str, Any]:
    r = RECORDED["run2"]
    return {
        "brief": r["brief"],
        "storyPack": r["storyPack"],
        "script": r["scriptAsStored"],
        "views": {"story": r["storyView"], "scriptDigest": "run2"},
        "model": {"provider": "gemini", "model": "gemini-test-flash"},
        "approval": {"scriptDigest": "run2"},
        "source": {"s3Key": RUN2_KEY, "paragraphCount": len(r["paragraphs"])},
    }


def package_run() -> dict[str, Any]:
    """The RC3 package's own fixture: it cites ``SRC1``, which is no paragraph ID, and has no stored source."""
    return {
        "brief": {"package_version": "RC3"},
        "storyPack": EMPTY_PACK,
        "script": json.loads((PACKAGE / "script_fixture.json").read_text(encoding="utf-8")),
        "views": {"story": "story text", "screenplay": "s", "scriptDigest": "sd"},
        "model": {"provider": "gemini", "model": "gemini-test-pro"},
        "approval": {"scriptDigest": "sd"},
    }


RUNS = {"qa_s1": qa_s1_run, "run2": run2_run, "package": package_run}
TEXTS = {QA_S1_KEY: QA_S1_TEXT, RUN2_KEY: run2_text()}
# The 03 template states a direction can be built under: (one framing, shot budget, marked with the reading).
TEMPLATE_STATES = {
    "plain": (False, False, False),
    "oneFraming+budget": (True, True, False),
    "reading": (True, True, True),
}


class _Provider:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        return copy.deepcopy(BLOCKED), Usage(10, 20, 30)


class _Queue:
    def __init__(self, job: Any) -> None:
        self.job = job

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        return None

    async def fail_job(self, job_id, code, message, retryable=False):
        raise AssertionError(f"the direction job failed: {code} {message}")


class _Runs:
    def __init__(self, run: dict[str, Any], doc: dict[str, Any]) -> None:
        self.run, self.doc, self.writes = run, doc, []

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.doc

    async def get_continuity_enforcement(self):
        return None

    async def update_direction(self, project_id, run_id, direction_id, fields):
        self.writes.append(copy.deepcopy(fields))
        self.doc.update(fields)


def direction_doc(reading: bool) -> dict[str, Any]:
    props, backgrounds = episode.props_and_backgrounds()
    doc: dict[str, Any] = {"assets": core.build_assets(props, backgrounds)["assets"], "status": "running"}
    if reading:
        doc["directionReading"] = 1
    return doc


async def capture(monkeypatch, name: str, state: str, *, source_on: bool, texts: dict[str, str] | None = None,
                  run: dict[str, Any] | None = None) -> SimpleNamespace:
    """Run the 03 job once on fakes; return the provider calls, the source reads and the direction doc writes."""
    one_framing, budget, reading = TEMPLATE_STATES[state]
    job = SimpleNamespace(id="dir-1", project_id="proj-1", rc3_run_id="run-1", status=JobStatus.PENDING,
                          cancellation_requested=False)
    runs = _Runs(run if run is not None else RUNS[name](), direction_doc(reading))
    provider = _Provider()
    reads: list[str] = []
    stored = TEXTS if texts is None else texts

    async def download(key: str) -> str:
        reads.append(key)
        if key not in stored:
            raise FileNotFoundError(key)
        return stored[key]

    async def upload(key, payload, **_):
        return None

    async def book(*_args, **_kwargs):
        return None  # no credit service, no Firestore client, no credential probe

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: _Queue(job))
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: provider)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "download_text_object", download)
    monkeypatch.setattr(rc3_calls, "upload_json_object", upload)
    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    monkeypatch.setattr(handler.settings, "rc3_one_framing_enabled", one_framing)
    monkeypatch.setattr(handler.settings, "rc3_shot_budget_enabled", budget)
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
    monkeypatch.setattr(handler.settings, "rc3_constrained_staging_v4_enabled", False)
    if hasattr(handler.settings, "rc4_direction_source_paragraphs_enabled"):
        monkeypatch.setattr(handler.settings, "rc4_direction_source_paragraphs_enabled", source_on)
    elif source_on:
        raise AssertionError("this code line has no rc4_direction_source_paragraphs_enabled switch")
    result = await handler.process_rc3_direction("dir-1")
    assert result["status"] == "completed", result
    return SimpleNamespace(calls=provider.calls, reads=reads, writes=runs.writes, doc=runs.doc)


def sent(call: dict[str, Any]) -> str:
    """One provider call as the exact text compared: every argument, keys sorted, non-ASCII kept."""
    return json.dumps(call, ensure_ascii=False, sort_keys=True, default=repr)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
