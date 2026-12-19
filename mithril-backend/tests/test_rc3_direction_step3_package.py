"""E-03 (S3-107, M6, contract K-3): the package call site at direction time.

The direction (03) job builds the episode's Step 3 package (``rc3_step3_package.build_for_episode``, A-19) and stores it
beside the direction, at ``directions/{jobId}/step3/package``, so a later record change can mark the direction "not
current" through ``records_changed_since``. Behind ``rc3_step3_records_enabled`` (with ``rc3_step3_foundation_enabled``),
which is off by default and everywhere.

What these tests pin:

- **Off is the base, byte for byte.** Every 03 request equals E-02's base golden (written before either switch existed);
  every direction-doc write equals this file's golden, written on E-03's base commit ``2bb20bd6`` before the change
  (``runConfig`` is the settings record and holds the machine's paths: its presence is pinned, its content is the
  switch's own, see ``_writes``). Nothing new is read (no source text, no person check, no store) or written.
- **Refusals change nothing:** a project that is not opted in, the frozen evidence project, a person who may not use
  the project (or whose check cannot be read), and a refusal of the package's own gate: the same requests and writes as
  the switch off, nothing read past the refusal, nothing stored.
- **On:** the package the entry point builds from the run's script and source text is stored whole (as its canonical
  JSON), with its digest and record versions; the direction doc and the 03 request are unchanged; a later approved change
  of a record is seen by ``records_changed_since`` on the stored package.
- **Errors are a status, never a failed direction:** no source text, a store refusal, a raise, a package too large, a
  write that fails.
- **A-19's binding conditions (A19-D7, RR1-I1, RR1-I2):** the person is checked before the package is called; the
  handler calls only the package's entry point, never the store's read and ``build``; and passes no ``settings``.

Material (P6): QA-S1 only (the E-02 cases' run and the Step 3 store's QA-S1 episode). Offline and $0: the providers,
S3, Firestore and the person check are fakes or recorders.

Regenerate the off golden only on purpose, on a base commit:  ``python -m tests.test_rc3_direction_step3_package --write``
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app import config
from app.config import Settings
from app.core import rc3_script
from app.core import rc3_step3_package as K
from app.core import rc3_step3_store_plan as P
from app.models.job import JobStatus
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_direction_source_cases as cases
from tests.test_rc3_step3_package import TEXT, Episode, design
from tests.test_rc3_step3_store import run

try:  # E-03's own module; absent on the base commit, where the off golden was written
    from app.services import rc3_direction_step3
except ImportError:  # pragma: no cover - the base commit only
    rc3_direction_step3 = None

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "rc3_direction_step3_package" / "off_writes.json"
E02_GOLDEN_PATH = Path(__file__).parent / "fixtures" / "rc4_direction_source" / "off_requests.json"
HANDLER = Path(__file__).resolve().parents[1] / "app" / "workers" / "handlers" / "rc3_direction_generation.py"
FROZEN = "IvPqLgt2BOLTYtxQHMAu"
PROJECT_ID = "p1"  # the Step 3 store's test project (``projects/p1``)
USER = "u1"
# The Step 3 episode's own paragraphs, as the run's stored text: one paragraph per line (the QA-S1 run's split rule).
STEP3_TEXT = "\n".join(TEXT)
CASES = [(name, state) for name in cases.RUNS for state in cases.TEMPLATE_STATES]
# The 03 template state a job runs under by default. One framing and the shot budget are always on since #1080
# (intent/1080-rc3-switches-are-too-many-to-set), so the old "plain" state (both off) no longer exists; this is the
# state every direction is now built under unless marked with the reading.
BASE_STATE = "oneFraming+budget"
OFF = [(False, False), (False, True), (True, False)]  # (foundation, records): every pair that is not both on


# --- the harness ---------------------------------------------------------------------------------------------------


class Store:
    """The Step 3 store as the handler is given it: a recorder around the real store (or a refusal)."""

    def __init__(self, inner: Any = None, error: Exception | None = None) -> None:
        self.inner, self.error, self.calls = inner, error, []

    async def read_for_package(self, root):
        self.calls.append(root)
        if self.error is not None:
            raise self.error
        return await self.inner.read_for_package(root)


def switches(monkeypatch, foundation=True, records=True, projects=PROJECT_ID) -> None:
    """The server's own settings object (the one ``get_settings`` hands out, which the handler and the package read)."""
    settings = config.get_settings()
    assert handler.settings is settings
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(settings, "rc3_step3_records_enabled", records)
    monkeypatch.setattr(settings, "rc3_step3_records_projects_csv", projects)


async def capture(monkeypatch, *, name="qa_s1", state=BASE_STATE, project_id=PROJECT_ID, store: Store | None = None,
                  access: bool | Exception = True, texts: dict[str, str] | None = None, put_error: Exception | None = None,
                  run_doc: dict[str, Any] | None = None, user_id: str | None = USER) -> SimpleNamespace:
    """Run the 03 job once on fakes; return the provider calls, the source reads, the direction-doc writes, the person
    checks, the store reads and the Step 3 documents stored. Patches that only E-03's code has are set without
    ``raising``, so the same harness runs on the base commit (where nothing calls them)."""
    _one_framing, _budget, reading = cases.TEMPLATE_STATES[state]  # both always on since #1080
    job = SimpleNamespace(id="dir-1", project_id=project_id, rc3_run_id="run-1", status=JobStatus.PENDING,
                          cancellation_requested=False, user_id=user_id)
    runs = cases._Runs(run_doc if run_doc is not None else cases.RUNS[name](), cases.direction_doc(reading))
    provider = cases._Provider()
    reads: list[str] = []
    stored_texts = {cases.QA_S1_KEY: STEP3_TEXT} if texts is None else texts
    store = store if store is not None else Store(error=AssertionError("the store was read"))
    checks: list[tuple[str, str]] = []
    puts: list[tuple[str, str, str, dict[str, Any]]] = []

    async def download(key: str) -> str:
        reads.append(key)
        if key not in stored_texts:
            raise FileNotFoundError(key)
        return stored_texts[key]

    async def upload(key, payload, **_):
        return None

    async def book(*_args, **_kwargs):
        return None

    async def has_project_access(project_id, user):
        checks.append((project_id, user.uid))
        if isinstance(access, Exception):
            raise access
        return access

    async def put_package(project_id, run_id, direction_id, doc):
        if put_error is not None:
            raise put_error
        puts.append((project_id, run_id, direction_id, copy.deepcopy(doc)))

    if rc3_direction_step3 is not None:
        monkeypatch.setattr(rc3_direction_step3, "put_package", put_package)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: cases._Queue(job))
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: provider)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "download_text_object", download)
    monkeypatch.setattr(handler, "has_project_access", has_project_access, raising=False)
    monkeypatch.setattr(handler, "_step3_store", lambda: store, raising=False)
    monkeypatch.setattr(rc3_calls, "upload_json_object", upload)
    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
    monkeypatch.setattr(handler.settings, "rc3_constrained_staging_v4_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_direction_source_paragraphs_enabled", False)
    result = await handler.process_rc3_direction("dir-1")
    assert result["status"] == "completed", result
    return SimpleNamespace(calls=provider.calls, reads=reads, writes=runs.writes, checks=checks, store=store.calls,
                           puts=puts, run=runs.run)


def requests(got: SimpleNamespace) -> list[str]:
    return [cases.digest(cases.sent(c)) for c in got.calls]


def golden_requests(name: str, state: str) -> list[str]:
    golden = json.loads(E02_GOLDEN_PATH.read_text(encoding="utf-8"))["requests"]
    return [v for k, v in sorted(golden.items()) if k.startswith(f"{name}.{state}.")]


def _writes(writes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The direction-doc writes with ``runConfig`` named, not compared: it records the settings the job ran with (so a
    switch turned on is in it, by design of R0.1) and holds the machine's own paths."""
    return [{k: ("<runConfig>" if k == "runConfig" else v) for k, v in w.items()} for w in writes]


def writes_digest(writes: list[dict[str, Any]]) -> str:
    body = json.dumps(_writes(writes), sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def off_run(monkeypatch, **kw) -> SimpleNamespace:
    """The same job with the switch off: what the direction is "as today"."""
    with monkeypatch.context() as m:
        switches(m, foundation=False, records=False, projects="")
        return run(capture(m, **kw))


def the_same_as_off(got: SimpleNamespace, off: SimpleNamespace) -> None:
    assert requests(got) == requests(off)
    assert _writes(got.writes) == _writes(off.writes)


@pytest.fixture
def ep():
    """The Step 3 store's QA-S1 episode (project ``p1``), with 하윤 designed and approved through the store."""
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"))
    e.approve("C_HAYUN")
    return e


def built(ep, run_doc) -> dict[str, Any]:
    paragraphs = rc3_script.split_paragraphs(STEP3_TEXT, rc3_script.paragraph_split_mode(run_doc))
    return K.build(ep.read(), episode=PROJECT_ID, script=run_doc["script"], paragraphs=paragraphs)


# --- off: the base, byte for byte -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "state"), CASES)
def test_off_is_the_base_requests_and_writes_and_reads_nothing(monkeypatch, name, state):
    switches(monkeypatch, foundation=False, records=False, projects=PROJECT_ID)
    got = run(capture(monkeypatch, name=name, state=state))

    assert requests(got) and requests(got) == golden_requests(name, state)
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["writes"]
    assert writes_digest(got.writes) == golden[f"{name}.{state}"]
    assert got.reads == [] and got.checks == [] and got.store == [] and got.puts == []


@pytest.mark.parametrize(("foundation", "records"), OFF)
@pytest.mark.parametrize("projects", ["", PROJECT_ID, f"{PROJECT_ID},{FROZEN}"])
def test_every_off_pair_reads_nothing_whatever_is_opted_in(monkeypatch, foundation, records, projects):
    switches(monkeypatch, foundation=foundation, records=records, projects=projects)
    got = run(capture(monkeypatch))

    assert requests(got) == golden_requests("qa_s1", BASE_STATE)
    assert writes_digest(got.writes) == json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["writes"][f"qa_s1.{BASE_STATE}"]
    assert got.reads == [] and got.checks == [] and got.store == [] and got.puts == []


def test_by_default_the_switch_is_off_and_nothing_is_read(monkeypatch):
    defaults = Settings(_env_file=None)
    assert defaults.rc3_step3_records_enabled is False and defaults.rc3_step3_foundation_enabled is False
    assert defaults.rc3_step3_records_projects == {"*"}  # every project (owner, 2026-12-19), once the switches are on
    for field in ("rc3_step3_foundation_enabled", "rc3_step3_records_enabled", "rc3_step3_records_projects_csv"):
        monkeypatch.setattr(config.get_settings(), field, getattr(defaults, field))
    got = run(capture(monkeypatch))
    assert got.reads == [] and got.checks == [] and got.store == [] and got.puts == []


# --- refusals: the direction as today, nothing read past the refusal --------------------------------------------------


@pytest.mark.parametrize(("project_id", "projects"), [
    (PROJECT_ID, ""), (PROJECT_ID, "p2"), (PROJECT_ID, " p11 , p "), (FROZEN, FROZEN), (FROZEN, f"{PROJECT_ID},{FROZEN}")])
def test_a_project_not_opted_in_or_the_frozen_one_is_never_read(monkeypatch, project_id, projects):
    off = off_run(monkeypatch, project_id=project_id)
    switches(monkeypatch, projects=projects)
    got = run(capture(monkeypatch, project_id=project_id))

    the_same_as_off(got, off)
    assert got.reads == [] and got.checks == [] and got.store == [] and got.puts == []


@pytest.mark.parametrize("access", [False, RuntimeError("the project could not be read")])
def test_a_person_who_may_not_use_the_project_gets_no_package(monkeypatch, ep, access):
    off = off_run(monkeypatch)
    switches(monkeypatch)
    store = Store(ep.store)
    got = run(capture(monkeypatch, store=store, access=access))

    the_same_as_off(got, off)
    assert got.checks == [(PROJECT_ID, USER)]  # the job's user, as the server set it from the verified session
    assert got.reads == [] and got.store == [] and got.puts == []


@pytest.mark.parametrize("code", [K.OFF, K.NOT_OPTED_IN])
def test_a_refusal_of_the_packages_own_gate_stores_nothing(monkeypatch, ep, code):
    off = off_run(monkeypatch)
    switches(monkeypatch)
    entered = []

    async def refuse(*args, **kwargs):
        entered.append((args, kwargs))
        raise K.PackageError(code, "refused")

    monkeypatch.setattr(K, "build_for_episode", refuse)
    got = run(capture(monkeypatch, store=Store(ep.store)))

    the_same_as_off(got, off)
    assert len(entered) == 1 and got.puts == []


# --- on: the package, stored beside the direction ------------------------------------------------------------------


@pytest.mark.parametrize("state", list(cases.TEMPLATE_STATES))
def test_on_the_package_is_stored_whole_beside_the_direction(monkeypatch, ep, state):
    off = off_run(monkeypatch, state=state)
    switches(monkeypatch)
    store = Store(ep.store)
    got = run(capture(monkeypatch, state=state, store=store))

    the_same_as_off(got, off)  # the 03 request and the direction doc are unchanged
    assert requests(got) == golden_requests("qa_s1", state)
    assert got.checks == [(PROJECT_ID, USER)]
    assert got.reads == [cases.QA_S1_KEY] and got.store == [f"projects/{PROJECT_ID}"]
    assert [p[:3] for p in got.puts] == [(PROJECT_ID, "run-1", "dir-1")]
    doc = got.puts[0][3]
    expected = built(ep, got.run)
    assert set(doc) == {"schema", "status", "digest", "versions", "inputs", "packageJson"}
    assert doc["schema"] == K.SCHEMA and doc["status"] == handler.STEP3_STORED
    assert json.loads(doc["packageJson"]) == expected
    assert doc["packageJson"] == json.dumps(expected, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert doc["digest"] == expected["digest"] == K.digest(json.loads(doc["packageJson"]))
    assert doc["versions"] == {ep.key("C_HAYUN"): ep.history(ep.key("C_HAYUN"))["head"]["approvedVersion"]} != {}
    assert doc["inputs"] == {"scriptDigest": "qa-s1", "sourceKey": cases.QA_S1_KEY,
                             "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE}
    # the package is the approved records' and names the scenes' cast
    assert set(expected["entries"]) == {ep.key("C_HAYUN")}
    assert any(m["recordKey"] == ep.key("C_HAYUN") and m["approved"]
               for scene in expected["scenes"].values() for m in scene["cast"])


def test_a_later_record_change_marks_the_stored_package_not_current(monkeypatch, ep):
    switches(monkeypatch)
    got = run(capture(monkeypatch, store=Store(ep.store)))
    stored = json.loads(got.puts[0][3]["packageJson"])
    paragraphs = rc3_script.split_paragraphs(STEP3_TEXT, rc3_script.paragraph_split_mode(got.run))
    root = f"projects/{PROJECT_ID}"

    again = lambda: run(K.records_changed_since(ep.store, root, stored, script=got.run["script"], paragraphs=paragraphs))  # noqa: E731
    assert again() == []
    ep.change("C_HAYUN", design("shared.build", "작은 키"))
    assert again() == []  # a change that is not approved changes nothing the package carries
    ep.approve("C_HAYUN")
    assert again() == [ep.key("C_HAYUN")]
    ep.change("C_MIRA", design("shared.build", "보통 키"))
    ep.approve("C_MIRA")
    assert again() == sorted([ep.key("C_HAYUN"), ep.key("C_MIRA")])


def test_no_approved_record_still_stores_a_package(monkeypatch):
    switches(monkeypatch)
    e = Episode()  # links, nothing approved
    got = run(capture(monkeypatch, store=Store(e.store)))
    doc = got.puts[0][3]
    assert doc["status"] == handler.STEP3_STORED and doc["versions"] == {}
    assert json.loads(doc["packageJson"]) == built(e, got.run) and json.loads(doc["packageJson"])["entries"] == {}


# --- errors: a status, never a failed direction ------------------------------------------------------------------------


def _only_status(monkeypatch, **kw) -> tuple[SimpleNamespace, dict[str, Any]]:
    off = off_run(monkeypatch, **{k: v for k, v in kw.items() if k in ("name", "texts", "run_doc")})
    switches(monkeypatch)
    got = run(capture(monkeypatch, **kw))
    the_same_as_off(got, off)
    assert len(got.puts) == 1 and got.puts[0][:3] == (PROJECT_ID, "run-1", "dir-1")
    return got, got.puts[0][3]


def test_a_run_with_no_stored_source_text_gets_a_status_and_no_read(monkeypatch, ep):
    got, doc = _only_status(monkeypatch, name="package", store=Store(ep.store))
    assert doc == {"schema": K.SCHEMA, "status": handler.STEP3_SOURCE_UNAVAILABLE}
    assert got.reads == [] and got.store == []


def test_a_source_text_that_cannot_be_read_gets_a_status(monkeypatch, ep):
    got, doc = _only_status(monkeypatch, texts={}, store=Store(ep.store))
    assert doc == {"schema": K.SCHEMA, "status": handler.STEP3_SOURCE_UNAVAILABLE}
    assert got.reads == [cases.QA_S1_KEY] and got.store == []


@pytest.mark.parametrize(("error", "code"), [
    (P.PlanError("SCOPE", "the records moved"), "SCOPE"),
    (RuntimeError("deadline"), "RuntimeError"),
    (P.PlanError("not a code", "odd"), "PlanError"),
])
def test_a_store_that_refuses_or_raises_gets_a_status(monkeypatch, error, code):
    got, doc = _only_status(monkeypatch, store=Store(error=error))
    assert doc == {"schema": K.SCHEMA, "status": handler.STEP3_FAILED, "code": code}
    assert got.store == [f"projects/{PROJECT_ID}"]


@pytest.mark.parametrize("code", [K.SCRIPT, K.PARAGRAPHS])
def test_a_package_that_cannot_be_built_gets_its_code(monkeypatch, code):
    async def refuse(*args, **kwargs):
        raise K.PackageError(code, "cannot be built")

    monkeypatch.setattr(K, "build_for_episode", refuse)
    _, doc = _only_status(monkeypatch, store=Store(error=AssertionError("read")))
    assert doc == {"schema": K.SCHEMA, "status": handler.STEP3_FAILED, "code": code}


def test_a_package_too_large_to_store_keeps_its_digest_and_versions(monkeypatch, ep):
    monkeypatch.setattr(handler, "STEP3_MOST_BYTES", 100, raising=False)
    got, doc = _only_status(monkeypatch, store=Store(ep.store))
    expected = built(ep, got.run)
    assert doc == {"schema": K.SCHEMA, "status": handler.STEP3_TOO_LARGE, "digest": expected["digest"],
                   "versions": {ep.key("C_HAYUN"): expected["pins"]["records"][ep.key("C_HAYUN")]["version"]},
                   "inputs": {"scriptDigest": "qa-s1", "sourceKey": cases.QA_S1_KEY,
                              "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE}}


def test_the_size_limit_is_the_packages_utf8_bytes(monkeypatch, ep):
    switches(monkeypatch)
    size = len(json.dumps(built(ep, cases.qa_s1_run()), sort_keys=True, ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8"))
    assert size > len(json.dumps(built(ep, cases.qa_s1_run()), sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    for limit, status in ((size, handler.STEP3_STORED), (size - 1, handler.STEP3_TOO_LARGE)):
        monkeypatch.setattr(handler, "STEP3_MOST_BYTES", limit)
        got = run(capture(monkeypatch, store=Store(ep.store)))
        assert got.puts[-1][3]["status"] == status


def test_the_size_limit_leaves_room_under_firestores_one_mib_document():
    assert handler.STEP3_MOST_BYTES == 900_000 < 1_048_576


def test_a_store_write_that_fails_never_fails_the_direction(monkeypatch, ep):
    off = off_run(monkeypatch)
    switches(monkeypatch)
    got = run(capture(monkeypatch, store=Store(ep.store), put_error=RuntimeError("too big")))
    the_same_as_off(got, off)
    assert got.store == [f"projects/{PROJECT_ID}"]


@pytest.mark.parametrize(("source", "status", "code"), [
    ("s3://not-a-map", handler.STEP3_FAILED, "AttributeError"),  # a string
    (["s3Key", cases.QA_S1_KEY], handler.STEP3_FAILED, "AttributeError"),  # a list
    (7, handler.STEP3_FAILED, "AttributeError"),  # a number
    (None, handler.STEP3_SOURCE_UNAVAILABLE, None),  # no source: the status it always had
    ([], handler.STEP3_SOURCE_UNAVAILABLE, None),  # an empty value is no source
])
def test_a_run_whose_source_is_not_a_map_gets_a_status_never_a_failed_direction(monkeypatch, ep, caplog, source, status,
                                                                                code):
    """E03-R-L1: the run's ``source`` is server-written, but a malformed one must not fail the direction with the switch
    on where it completes with the switch off; it is stored as a status, logged once, and nothing else is read."""
    caplog.set_level("DEBUG", logger=handler.logger.name)
    run_doc = cases.qa_s1_run()
    run_doc["source"] = source
    got, doc = _only_status(monkeypatch, run_doc=run_doc, store=Store(ep.store))
    assert doc == {"schema": K.SCHEMA, "status": status, **({"code": code} if code else {})}
    assert got.reads == [] and got.store == []
    assert step3_logs(caplog) == ([("WARNING", True)] if code else [])


# --- what is said, and to whom: the status words and the log ---------------------------------------------------------


def test_the_status_words_are_the_documents_contract():
    """E-04 reads them from Firestore: the words themselves, not only the handler's names for them."""
    assert (handler.STEP3_STORED, handler.STEP3_TOO_LARGE, handler.STEP3_SOURCE_UNAVAILABLE, handler.STEP3_FAILED) == (
        "STORED", "TOO_LARGE", "SOURCE_UNAVAILABLE", "FAILED")


def step3_logs(caplog) -> list[tuple[str, bool]]:
    """The handler's own log lines about the package: (level, with a traceback)."""
    return [(r.levelname, bool(r.exc_info)) for r in caplog.records
            if r.name == handler.logger.name and ("Step 3" in r.getMessage() or "person" in r.getMessage())]


def test_a_refusal_logs_nothing_and_on_logs_nothing(monkeypatch, ep, caplog):
    caplog.set_level("DEBUG", logger=handler.logger.name)
    switches(monkeypatch, projects="p2")
    run(capture(monkeypatch, store=Store(ep.store)))
    switches(monkeypatch)
    run(capture(monkeypatch, store=Store(ep.store)))

    async def refuse(*args, **kwargs):
        raise K.PackageError(K.OFF, "refused")

    monkeypatch.setattr(K, "build_for_episode", refuse)
    got = run(capture(monkeypatch, store=Store(ep.store)))
    assert got.puts == [] and step3_logs(caplog) == []


@pytest.mark.parametrize(("kw", "logged"), [
    ({"access": False}, [("WARNING", False)]),  # the person may not use the project: said, no traceback
    ({"access": RuntimeError("unreadable")}, [("WARNING", True)]),
    ({"texts": {}}, [("WARNING", True)]),  # the source text cannot be read
    ({"store": "raises"}, [("WARNING", True)]),
    ({"put_error": RuntimeError("too big")}, [("WARNING", True)]),
])
def test_what_goes_wrong_is_logged_once_with_its_traceback(monkeypatch, ep, caplog, kw, logged):
    caplog.set_level("DEBUG", logger=handler.logger.name)
    switches(monkeypatch)
    if kw.get("store") == "raises":
        kw = {**kw, "store": Store(error=RuntimeError("deadline"))}
    run(capture(monkeypatch, **{"store": Store(ep.store), **kw}))
    assert step3_logs(caplog) == logged


def test_a_job_with_no_user_is_checked_as_nobody(monkeypatch, ep):
    switches(monkeypatch)
    got = run(capture(monkeypatch, store=Store(ep.store), access=False, user_id=None))
    assert got.checks == [(PROJECT_ID, "")] and got.store == [] and got.puts == []


# --- A-19's binding conditions (A19-D7, RR1-I1, RR1-I2), read from the handler's source ---------------------------------


def _tree() -> ast.Module:
    return ast.parse(HANDLER.read_text(encoding="utf-8"))


def test_the_handler_calls_only_the_packages_entry_point_and_passes_no_settings():
    tree = _tree()
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    attrs = [(n.func.value.id if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) else None,
              n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None)) for n in calls]
    # RR1-I1: never the store's read followed by build; the entry point carries the switch and the opt-in.
    assert not {a for _, a in attrs} & {"read_for_package", "package_read_of", "PackageRead"}
    assert not {a for mod, a in attrs if mod == "rc3_step3_package"} - {"build_for_episode"}
    assert "read_for_package" not in HANDLER.read_text(encoding="utf-8")
    entry = [n for n, (mod, a) in zip(calls, attrs) if (mod, a) == ("rc3_step3_package", "build_for_episode")]
    assert len(entry) == 1
    # RR1-I2: no settings of the handler's own; the entry point reads the server's.
    assert [k.arg for k in entry[0].keywords] == ["script", "paragraphs"]
    assert len(entry[0].args) == 2


def test_the_person_check_is_the_shared_project_access_rule():
    from app.api import video_key_access

    assert handler.has_project_access is video_key_access.has_project_access
    source = HANDLER.read_text(encoding="utf-8")
    assert "from app.api.video_key_access import has_project_access" in source


def test_the_store_is_made_on_the_servers_client_only_when_called(monkeypatch):
    from app.services import firestore
    from app.services import rc3_step3_store

    made = []
    monkeypatch.setattr(firestore, "get_db", lambda: made.append("db") or "client")
    store = handler._step3_store()
    assert isinstance(store, rc3_step3_store.Rc3Step3Store) and made == ["db"]


def test_the_package_is_stored_beside_the_direction_on_the_servers_client(monkeypatch):
    from app.services import firestore

    log: list = []

    class Doc:
        def __init__(self, path):
            self.path = path

        async def set(self, data):
            log.append((self.path, data))

    monkeypatch.setattr(firestore, "get_db", lambda: SimpleNamespace(document=Doc))
    doc = {"schema": K.SCHEMA, "status": "STORED"}
    run(rc3_direction_step3.put_package("p1", "run-1", "dir-1", doc))
    assert log == [("projects/p1/rc3Runs/run-1/directions/dir-1/step3/package", doc)]
    assert rc3_direction_step3.package_path("p1", "run-1", "dir-1") == log[0][0]


def test_no_new_code_in_the_frozen_firestore_service():
    """Master plan section 3: ``app/services/firestore.py`` is frozen for new code; E-03 adds none there."""
    source = (HANDLER.parents[2] / "services" / "firestore.py").read_text(encoding="utf-8")
    assert "put_step3" not in source and "\"step3\"" not in source and "step3/package" not in source


# --- the off golden's writer -----------------------------------------------------------------------------------------


def _write() -> None:
    out: dict[str, str] = {}

    class _Patch:
        def __init__(self) -> None:
            self.undo: list[tuple[object, str, object, bool]] = []

        def setattr(self, target, attr, value, raising=True):
            had = hasattr(target, attr)
            self.undo.append((target, attr, getattr(target, attr, None), had))
            setattr(target, attr, value)

        def close(self):
            for target, attr, value, had in reversed(self.undo):
                if had:
                    setattr(target, attr, value)
                else:
                    delattr(target, attr)

    import asyncio

    for name, state in CASES:
        patch = _Patch()
        try:
            switches(patch, foundation=False, records=False, projects=PROJECT_ID)
            got = asyncio.run(capture(patch, name=name, state=state))
        finally:
            patch.close()
        out[f"{name}.{state}"] = writes_digest(got.writes)
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(json.dumps({
        "_comment": "E-03 off: SHA-256 of the direction-doc writes of each 03 job (runConfig named, not compared), written "
                    "on the base commit 2bb20bd6 before E-03 existed, by tests/test_rc3_direction_step3_package.py "
                    "--write; never edit by hand. Re-recorded 2026-12-18 by the same writer after the doc's model became the one "
                    "the calls ran on (Gemini 4 Neon, fixed route), the only change in the writes.",
        "writes": dict(sorted(out.items())),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        _write()
    else:
        raise SystemExit("usage: python -m tests.test_rc3_direction_step3_package --write")
