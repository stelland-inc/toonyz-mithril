"""Phase 0 P0-4i (SR-30): the series a route checked is the series its store reaches.

P0-4g (SR-26) made 21 series-scoped routes (and P4g-R-SW-1 the state-review answer) check the series the project points
at, from one read of the project. The store then read the project again and found the series from that second read, so
a project owner who changed ``seriesId`` between the two reads could reach another series once. Here the route's check
records the series it checked for that project, for the rest of the request (``app.core.series_link``); every store
read that finds a project's series compares the stored link with it, and a different link is refused
(``SeriesLinkChanged``) before any series record is read or written. A guarded ledger transaction compares on its own
read of the project, inside the transaction. The four routers answer the refusal with the series' shared 403. With no
check recorded (every other caller: jobs, scripts, other routes), nothing changes.

The race is simulated deterministically: the route's check runs for real, and right after it a concurrent write moves
the project to another series (or out of its series); then the route goes on against the real store, on an in-memory
Firestore that records every path it reads or writes. Offline and $0: no network, no provider, no emulator."""

from __future__ import annotations

import ast
import asyncio
import pathlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import app.api.rc3_access as access
from app.api import deps
from app.api.routes import rc3_approvals, rc3_series_assets, rc3_voice_bible, rc3_world
from app.config import get_settings
from app.core import story_state
from app.services import firestore as fs
from app.services import rc3_derived_inputs as inputs_
from app.workers.handlers import rc3_voices
from tests import rc4_ledger_firestore as fake

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
ADMINS: set[str] = set()
SERIES_FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}
try:
    from app.core.series_link import SeriesLinkChanged as LINK
except ImportError:  # before P0-4i: every refusal check below then fails
    LINK = None


class Stopped(Exception):  # noqa: N818 - "the route went on to a provider, a spend or an upload"
    """A stand-in for a provider call, the spend limit or an upload: the route got that far."""


class RecordingFirestore(fake.FakeLedgerFirestore):
    """The ledger fake, recording every document and query path read and every path written (with a query's filters,
    so a ``seriesId == s`` query names its series)."""

    def __init__(self):
        super().__init__()
        self.touched: list[tuple[str, str]] = []

    def _read_doc(self, parts, transaction):
        self.touched.append(("read", "/".join(parts)))
        return super()._read_doc(parts, transaction)

    def _read_query(self, query, transaction):
        values = "".join(f"?{f}={v}" for f, _, v in query.filters)
        self.touched.append(("read", "/".join(query.parts) + values))
        return super()._read_query(query, transaction)

    def _apply(self, ops):
        for kind, parts, _ in ops:
            self.touched.append((kind, "/".join(parts)))
        return super()._apply(ops)


# The projects, all u1's; three series.
SERIES = {"s-own": "u1", "s-own2": "u1", "s-theirs": "u2"}
PROJECT_IDS = ("p-own", "p-solo")
HEAL = {"attribute": "condition", "entityId": "C_A", "value": "healed", "key": story_state.UNRESOLVED_HEAL_KEY,
        "status": "proposed", "permanence": "lasting", "cause": {"verb": "heal"},
        "validFrom": {"sceneId": "S07", "shotId": "SH3"}}
PROPOSED = {"attribute": "outfit", "entityId": "C_A", "value": "a coat", "key": "outfit", "status": "proposed",
            "permanence": "scene", "validFrom": {"sceneId": "S01", "shotId": None}}
PROFILE = {"characterKey": "c1", "displayName": "A", "version": 1, "status": "draft",
           "voice": {"providerVoiceId": "v0"}, "traits": {}, "languages": ["ko"]}


def _scope_docs(root: str) -> dict[str, dict]:
    """What a series (or a project without one) keeps at its level."""
    return {
        f"{root}/voiceBible/c1": dict(PROFILE),
        f"{root}/abilities/x": {"ownerKey": "a", "name": "Fire", "look": "flames", "status": "draft"},
        f"{root}/relationships/x": {"fromName": "A", "toName": "B", "type": "friend", "status": "draft"},
        f"{root}/identityStates/x": {"ownerName": "A", "label": "Mask", "kind": "disguise", "status": "draft"},
        f"{root}/pronunciation/lexicon": {"terms": [{"term": "A", "alias": "Ay"}], "version": 1},
        f"{root}/rc3VoiceCast/c": {"identity": "A", "voiceId": "v0"},
    }


def _seed(db: RecordingFirestore) -> None:
    for series, owner in SERIES.items():
        db.put(f"series/{series}", {"ownerId": owner})
        for path, data in _scope_docs(f"series/{series}").items():
            db.put(path, data)
    db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-own"})
    db.put("projects/p-solo", {"ownerId": "u1"})
    db.put("projects/p-other", {"ownerId": "u2", "seriesId": "s-theirs"})  # the other series' own episode
    for project in PROJECT_IDS:
        for path, data in _scope_docs(f"projects/{project}").items():
            db.put(path, data)
        db.put(f"projects/{project}/rc3Ledger/e1", dict(PROPOSED))
        db.put(f"projects/{project}/rc3Ledger/heal", dict(HEAL))
        db.put(f"projects/{project}/rc3Runs/r", {"script": {"scenes": []}})
        db.put(f"projects/{project}/rc3Runs/r/directions/d", {"createdAt": None})
    db.touched.clear()


@pytest.fixture
def env(monkeypatch):
    """The real store on the recording fake, every RC3 service lookup pointed at it; providers, the spend limit,
    uploads and the masters stopped or recorded; every gate these routes need on."""
    db = RecordingFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    _seed(db)
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    monkeypatch.setattr(fs, "_rc3_run_service", service)

    class Converter:
        async def get_data(self, project_id):
            db.touched.append(("read", f"projects/{project_id}/idConverter/data"))
            return {"glossary": []}

    monkeypatch.setattr(fs, "_id_converter_service", Converter())

    async def is_admin(uid):
        return uid in ADMINS

    async def record_credit(**kwargs):
        return None

    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service",
                        lambda: SimpleNamespace(is_admin=is_admin, record_credit=record_credit))

    async def load_masters(series_id):
        if series_id:
            db.touched.append(("read", f"series/{series_id}/masters"))
        return []

    monkeypatch.setattr(rc3_voices, "load_masters", load_masters)

    def stop(name):
        async def stopped(*args, **kwargs):
            raise Stopped(name)
        return stopped

    monkeypatch.setattr(rc3_world, "enforce_spend", stop("enforce_spend"))
    monkeypatch.setattr(rc3_world, "_draw_effect", stop("_draw_effect"))
    monkeypatch.setattr(rc3_voice_bible, "enforce_spend", stop("enforce_spend"))
    monkeypatch.setattr(rc3_voice_bible, "upload_video", stop("upload_video"))
    monkeypatch.setattr(rc3_voice_bible, "synthesize_dialogue", stop("synthesize_dialogue"))
    monkeypatch.setattr(rc3_voice_bible, "voice_design",
                        SimpleNamespace(design_previews=stop("design_previews"), create_voice=stop("create_voice")))
    monkeypatch.setattr(rc3_voice_bible, "pronunciation_dictionary",
                        SimpleNamespace(create=stop("dictionary.create"), set_rules=stop("dictionary.set_rules")))
    settings = get_settings()
    for flag in ("rc3_story_timeline_enabled", "rc3_world_state_enabled", "rc3_abilities_enabled",
                 "rc3_relationships_enabled", "rc3_voice_bible_enabled", "rc3_voice_design_enabled",
                 "rc3_voice_language_enabled", "rc3_series_assets_enabled", "rc3_constrained_staging_v4_enabled"):
        monkeypatch.setattr(settings, flag, True)
    for flag in ("rc3_series_canon_enabled", "rc3_state_v2_readers_enabled", "rc3_voice_stages_enabled"):
        monkeypatch.setattr(settings, flag, False, raising=False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "on")
    monkeypatch.setattr(settings, "elevenlabs_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    return SimpleNamespace(db=db, service=service)


def _flip_after_check(monkeypatch, db, project_id, new_series):
    """Right after the route's own series check (P0-4g's ``_require_stored_series_access``, whatever its arguments),
    a concurrent write moves the project to ``new_series`` (None: out of its series)."""
    real = access._require_stored_series_access

    async def checked_then_moved(*args, **kwargs):
        await real(*args, **kwargs)
        project = db.get(f"projects/{project_id}")
        project.pop("seriesId", None)
        if new_series:
            project["seriesId"] = new_series
        db.put(f"projects/{project_id}", project)
        db.touched.clear()  # from here on: only what the route does after its check

    monkeypatch.setattr(access, "_require_stored_series_access", checked_then_moved)


W, V, A = rc3_world, rc3_voice_bible, rc3_series_assets
_FACT = {"entity_id": "C_A", "attribute": "outfit", "value": "a coat", "scene_id": "S01", "name": "A"}

# (id, call(project_id) -> awaitable). Every route P0-4g made series-checked (SR-26), each action that reaches the
# series, the two routes that keep their own project rule and add the series check, and the state-review answer
# (P4g-R-SW-1) on its guarded ledger path.
ROUTES = [
    ("world-episodes", lambda p: W.episodes(W.ProjectRequest(project_id=p), OWNER)),
    ("world-entities", lambda p: W.entities(W.ProjectRequest(project_id=p), OWNER)),
    ("world-entity-decision", lambda p: W.entity_decision(
        W.DecisionRequest(project_id=p, action="link", kind="C", name="A", canonical="B"), OWNER)),
    ("world-ledger-approve", lambda p: W.ledger(W.LedgerRequest(project_id=p, action="approve", entry_id="e1"), OWNER)),
    ("world-ledger-approve-heal", lambda p: W.ledger(
        W.LedgerRequest(project_id=p, action="approve", entry_id="heal"), OWNER)),
    ("world-ledger-retire", lambda p: W.ledger(W.LedgerRequest(project_id=p, action="retire", entry_id="e1"), OWNER)),
    ("world-ledger-add", lambda p: W.ledger(W.LedgerRequest(project_id=p, action="add", **_FACT), OWNER)),
    ("world-abilities-list", lambda p: W.abilities(W.AbilityRequest(project_id=p, action="list"), OWNER)),
    ("world-abilities-candidates", lambda p: W.abilities(W.AbilityRequest(project_id=p, action="candidates"), OWNER)),
    ("world-abilities-save", lambda p: W.abilities(
        W.AbilityRequest(project_id=p, action="save", profile={"ownerName": "A", "name": "Fire", "look": "f"}), OWNER)),
    ("world-abilities-approve", lambda p: W.abilities(
        W.AbilityRequest(project_id=p, action="approve", ability_id="x"), OWNER)),
    ("world-abilities-draw-effect", lambda p: W.abilities(
        W.AbilityRequest(project_id=p, action="draw_effect", ability_id="x"), OWNER)),
    ("world-relationships-list", lambda p: W.relationships(W.RelationshipRequest(project_id=p, action="list"), OWNER)),
    ("world-relationships-candidates", lambda p: W.relationships(
        W.RelationshipRequest(project_id=p, action="candidates"), OWNER)),
    ("world-relationships-save", lambda p: W.relationships(W.RelationshipRequest(
        project_id=p, action="save", profile={"fromName": "A", "toName": "B", "type": "friend"}), OWNER)),
    ("world-relationships-retire", lambda p: W.relationships(
        W.RelationshipRequest(project_id=p, action="retire", relationship_id="x"), OWNER)),
    ("world-identity-states-list", lambda p: W.identity_states(
        W.IdentityStateRequest(project_id=p, action="list"), OWNER)),
    ("world-identity-states-save", lambda p: W.identity_states(W.IdentityStateRequest(
        project_id=p, action="save", profile={"ownerName": "A", "label": "Mask", "kind": "disguise"}), OWNER)),
    ("world-identity-states-approve", lambda p: W.identity_states(
        W.IdentityStateRequest(project_id=p, action="approve", state_id="x"), OWNER)),
    ("voice-seed", lambda p: V.seed_profiles(V.ProjectRequest(project_id=p), OWNER)),
    ("voice-voice-doc", lambda p: V.set_voice(V.VoiceRequest(project_id=p, doc_id="c1", voice_id="v1"), OWNER)),
    ("voice-voice-master", lambda p: V.set_voice(V.VoiceRequest(project_id=p, master_id="m1", voice_id="v1"), OWNER)),
    ("voice-traits", lambda p: V.set_traits(V.TraitsRequest(project_id=p, doc_id="c1", traits={"pitch": "low"}), OWNER)),
    ("voice-acknowledge", lambda p: V.acknowledge_drafts(
        V.AcknowledgeRequest(project_id=p, run_id="r", profiles=[{"docId": "c1", "version": 1}]), OWNER)),
    ("voice-approve", lambda p: V.approve_profile(V.ProfileRequest(project_id=p, doc_id="c1"), OWNER)),
    ("voice-design", lambda p: V.design_voice(V.DesignRequest(project_id=p, doc_id="c1"), OWNER)),
    ("voice-design-pick", lambda p: V.pick_design(V.PickRequest(project_id=p, doc_id="c1", generated_voice_id="g1"),
                                                  OWNER)),
    ("voice-reference", lambda p: V.make_reference(
        V.ReferenceRequest(project_id=p, doc_id="c1", lang="ko", text="안녕하세요, 오늘은 날씨가 좋네요."), OWNER)),
    ("voice-reference-approve", lambda p: V.approve_reference(
        V.ReferenceApproveRequest(project_id=p, doc_id="c1", asset_key="k"), OWNER)),
    ("voice-lexicon-seed", lambda p: V.seed_lexicon(V.ProjectRequest(project_id=p), OWNER)),
    ("voice-lexicon-terms", lambda p: V.save_lexicon(V.LexiconTermsRequest(project_id=p, terms=[]), OWNER)),
    ("voice-lexicon-sync", lambda p: V.sync_lexicon(V.ProjectRequest(project_id=p), OWNER)),
    ("series-assets-get", lambda p: A.get_series_assets(p, OWNER)),
    ("series-assets-use", lambda p: A.use_series_sheet(
        A.Rc3SeriesSheetUseRequest(project_id=p, entity_id="C_A", from_project_id="p-other", doc_id="d1"), OWNER)),
    ("approvals-state-review-ledger", lambda p: rc3_approvals.answer_rc3_state_review(
        rc3_approvals.Rc3StateReviewAnswerRequest(project_id=p, run_id="r", direction_id="d", direction_digest="dd",
                                                  scene_id="S01", item_id="i1", answer="accept_staged"), OWNER)),
]
ROUTE_IDS = [r[0] for r in ROUTES]


@pytest.fixture
def guarded_answer(monkeypatch):
    """The state-review answer takes its guarded ledger path (P4g-R-SW-1): the choice made before the transaction."""
    async def guarded(request, service):
        return True

    monkeypatch.setattr(rc3_approvals, "_ledger_path", guarded)


async def _attempt(call, project_id):
    """Run the route in its own task (as a request is), so what it records does not outlive it; its outcome."""
    try:
        return await asyncio.create_task(call(project_id))
    except Exception as exc:  # noqa: BLE001 - the outcome is examined by the test
        return exc


def _reached(db, scope: str) -> list[tuple[str, str]]:
    """Every recorded read or write of ``scope`` (``series/<id>``, or a project's own level), including a
    ``seriesId == <id>`` query."""
    series = scope.split("/", 1)[1] if scope.startswith("series/") else None
    return [(op, path) for op, path in db.touched
            if path == scope or path.startswith(scope + "/") or (series and path.endswith(f"seriesId={series}"))]


def _writes(db) -> list[tuple[str, str]]:
    return [(op, path) for op, path in db.touched if op != "read"]


# The project's own level, used instead of a series when the project has none.
_OWN_LEVEL = ("voiceBible", "abilities", "relationships", "identityStates", "pronunciation", "rc3VoiceCast",
              "rc3LedgerGuards")

MOVES = [
    ("p-own", "s-theirs", "series/s-theirs"),  # from the owner's series to another user's
    ("p-solo", "s-theirs", "series/s-theirs"),  # from no series to another user's
    ("p-own", "s-own2", "series/s-own2"),  # to another series of the owner's own: still not the one checked
    ("p-own", None, "projects/p-own"),  # out of its series: the project's own level is not the one checked
]
MOVE_IDS = ["own-to-theirs", "solo-to-theirs", "own-to-own2", "own-to-none"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("project_id, new_series, target", MOVES, ids=MOVE_IDS)
async def test_a_series_link_changed_after_the_check_is_refused_before_the_new_target_is_reached(
        env, monkeypatch, guarded_answer, route, project_id, new_series, target):
    _flip_after_check(monkeypatch, env.db, project_id, new_series)
    outcome = await _attempt(route[1], project_id)

    reached = _reached(env.db, target)
    if target.startswith("projects/"):
        reached = [t for t in reached if t[1].split("/")[2:3] and t[1].split("/")[2] in _OWN_LEVEL]
    assert reached == [], f"after the move the route reached {target}: {reached}"
    assert _writes(env.db) == []  # nothing written anywhere
    assert LINK is not None and isinstance(outcome, LINK), f"not refused: {outcome!r}"
    assert outcome.project_id == project_id


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("project_id, scope", [("p-own", "series/s-own"), ("p-solo", "projects/p-solo")],
                         ids=["in-a-series", "no-series"])
async def test_an_unchanged_link_goes_on_as_before(env, guarded_answer, route, project_id, scope):
    outcome = await _attempt(route[1], project_id)

    assert not (LINK is not None and isinstance(outcome, LINK)), outcome
    assert not (isinstance(outcome, HTTPException) and outcome.status_code == 403), outcome.detail
    reached = _reached(env.db, scope)
    if scope.startswith("projects/"):
        reached = [t for t in reached if t[1].split("/")[2:3] and t[1].split("/")[2] in _OWN_LEVEL]
    if not (scope.startswith("projects/") and route[0] in SERIES_ONLY):
        assert reached, f"{route[0]} never reached {scope}"
    assert _reached(env.db, "series/s-theirs") == [] and _reached(env.db, "series/s-own2") == []


# Actions that exist only for a project in a series: without one they answer "no series" (or nothing to offer) and
# read no level of records at all.
SERIES_ONLY = {"world-episodes", "world-entities", "world-entity-decision", "world-abilities-candidates",
               "world-relationships-candidates", "voice-voice-master", "series-assets-get", "series-assets-use"}


# --- the four routers answer the refusal with the series' shared 403 -------------------------------------------------


def _client(env):
    application = FastAPI()
    for module in (rc3_world, rc3_voice_bible, rc3_series_assets, rc3_approvals):
        application.include_router(module.router)
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1", role=None)
    return TestClient(application, raise_server_exceptions=False)


HTTP = [
    ("world", "post", "/rc3-world/entities", {"json": {"project_id": "p-own"}}),
    ("world-ledger", "post", "/rc3-world/ledger", {"json": {"project_id": "p-own", "action": "approve",
                                                            "entry_id": "e1"}}),
    ("voice", "post", "/rc3-voice-bible/traits", {"json": {"project_id": "p-own", "doc_id": "c1", "traits": {}}}),
    ("series-assets", "get", "/rc3-series-assets", {"params": {"project_id": "p-own"}}),
    ("approvals", "post", "/rc3-approvals/direction/state-review", {"json": {
        "project_id": "p-own", "run_id": "r", "direction_id": "d", "direction_digest": "dd", "scene_id": "S01",
        "item_id": "i1", "answer": "accept_staged"}}),
]


@pytest.mark.parametrize("name, method, path, kwargs", HTTP, ids=[h[0] for h in HTTP])
def test_each_router_answers_the_refusal_with_the_series_shared_403(env, monkeypatch, guarded_answer, name, method,
                                                                    path, kwargs):
    _flip_after_check(monkeypatch, env.db, "p-own", "s-theirs")
    response = getattr(_client(env), method)(path, **kwargs)

    assert (response.status_code, response.json().get("detail")) == (403, SERIES_FORBIDDEN)
    assert _reached(env.db, "series/s-theirs") == [] and _writes(env.db) == []


def test_the_refusal_is_logged_with_the_route_and_the_project(env, monkeypatch, caplog):
    _flip_after_check(monkeypatch, env.db, "p-own", "s-theirs")
    with caplog.at_level("WARNING", logger="app.api.rc3_access"):
        response = _client(env).post("/rc3-world/entities", json={"project_id": "p-own"})
    assert response.status_code == 403
    assert [r.getMessage() for r in caplog.records if r.name == "app.api.rc3_access"] == [
        "[RC3-ACCESS] POST /rc3-world/entities refused: the series link of project p-own changed after its check"]


def test_every_route_of_the_four_routers_maps_the_refusal():
    route_class = getattr(access, "SeriesCheckedRoute", None)
    assert route_class is not None
    for module in (rc3_world, rc3_voice_bible, rc3_series_assets, rc3_approvals):
        assert module.router.route_class is route_class, module.__name__
        assert module.router.routes and all(isinstance(r, route_class) for r in module.router.routes)


def test_an_unchanged_link_over_http_is_not_refused(env):
    response = _client(env).post("/rc3-world/entities", json={"project_id": "p-own"})
    assert response.status_code == 200 and response.json()["seriesId"] == "s-own"


# --- inside the guarded ledger transactions ---------------------------------------------------------------------------


ACTOR = {"uid": "u1", "name": "u1"}

LEDGER_CALLS = [
    ("decide", lambda s: s.decide_ledger_entry("p-own", "e1", ACTOR, lambda entry: {"status": "retired"})),
    ("create", lambda s: s.create_ledger_fact("p-own", dict(_FACT), ACTOR)),
    ("heal", lambda s: s.approve_ledger_heal("p-own", "heal", "cond:left arm cut", ACTOR)),
]


@pytest.fixture
def ledger_env(env, monkeypatch):
    """The heal has a condition to end: an earlier episode of the owner's series with an injured arm."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    env.db.put("projects/p-prev", {"ownerId": "u1", "seriesId": "s-own"})
    env.db.put("projects/p-prev/rc3Ledger/arm", {
        "attribute": "condition", "entityId": "C_A", "value": "injured", "status": "approved",
        "validFrom": {"sceneId": "S01", "shotId": None}, "key": "cond:left arm cut", "detail": "left arm cut"})
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-own", "predecessorId": "p-prev"})
    env.db.touched.clear()
    return env


def _bound(project_id, series_id):
    from app.core import series_link

    series_link.bind_checked_series(project_id, series_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, call", LEDGER_CALLS, ids=[c[0] for c in LEDGER_CALLS])
async def test_a_move_between_the_transaction_s_reads_and_its_commit_is_refused_on_the_retry(ledger_env, name,
                                                                                            call):
    """The comparison is on the transaction's own read: a move that lands after the first attempt read the project
    aborts that attempt (the project changed), and the retry reads the new link and refuses. Nothing is written."""
    env = ledger_env
    env.db.once(lambda attempt: env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-theirs"}))

    async def run():
        _bound("p-own", "s-own")
        return await call(env.service)

    before = fake._copy(env.db.docs)
    with pytest.raises(Exception) as raised:
        await asyncio.create_task(run())
    assert LINK is not None and isinstance(raised.value, LINK)
    after = fake._copy(env.db.docs)
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    assert changed == {("projects", "p-own")}  # only the concurrent move itself was written
    assert [p for op, p in _writes(env.db) if p != "projects/p-own"] == []
    assert env.db.attempts >= 2  # the first attempt was aborted by the move and retried


@pytest.mark.asyncio
@pytest.mark.parametrize("name, call", LEDGER_CALLS, ids=[c[0] for c in LEDGER_CALLS])
async def test_the_ledger_transactions_with_the_checked_link_go_on_as_before(ledger_env, name, call):
    env = ledger_env

    async def run():
        _bound("p-own", "s-own")
        return await call(env.service)

    result = await asyncio.create_task(run())
    assert result["changed"] is True
    assert ("create", "series/s-own/rc3LedgerGuards/conditions") in _writes(env.db)


@pytest.mark.asyncio
async def test_the_state_review_answer_transaction_compares_inside_it(env):
    """P4g-R-SW-1: the answer's guarded transaction reads the project and compares its link before the guard."""
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-theirs"})
    env.db.touched.clear()

    def decide(*args):
        raise AssertionError("decided on another series' guard")

    async def run():
        _bound("p-own", "s-own")
        return await env.service.answer_state_review_with_ledger("p-own", "r", "d", decide, ACTOR)

    with pytest.raises(Exception) as raised:
        await asyncio.create_task(run())
    assert LINK is not None and isinstance(raised.value, LINK)
    assert _reached(env.db, "series/s-theirs") == [] and _writes(env.db) == []


# --- the state-review answer route on its full v4 job (P4g-R-SW-1) ----------------------------------------------------


from tests.test_rc3_state_review_answers import app_env  # noqa: E402, F401 - app_env is a fixture
from tests.test_rc3_state_review_ledger import m94  # noqa: E402, F401 - m94 is a fixture


def test_the_state_review_route_refuses_a_link_its_check_never_saw_and_writes_nothing(m94):  # noqa: F811
    """The route's check read the project with no series (``rc3_access``'s reader); the store's transaction reads it
    in another user's series. Before P0-4i the accept wrote that series' condition guard."""
    from tests import test_rc3_derived_golden as golden
    from tests import test_rc3_state_review_route_accept as ra

    m94.db.docs[("projects", golden.PROJECT)] = {"ownerId": "owner-1", "seriesId": "s-theirs"}
    before = {p: d for p, d in m94.db.docs.items()}
    try:
        outcome = ra._answer(m94, item=m94.pwe)
    except Exception as exc:  # noqa: BLE001 - the outcome is examined below
        outcome = exc
    written = [p for p in m94.db.docs if p[:2] == ("series", "s-theirs")]
    assert written == [], f"the answer wrote another user's series: {written}"
    assert m94.db.docs == before
    assert LINK is not None and isinstance(outcome, LINK), outcome


# --- the readers the state-review answer reads before its transaction -------------------------------------------------


FLAGS = {"rc3_world_state_enabled": True, "rc3_entity_registry_mode": "on", "rc3_story_timeline_enabled": True,
         "rc3_abilities_enabled": True, "rc3_relationships_enabled": True, "rc3_continuity_fixes_enabled": True}

READERS = [
    ("world_state", lambda r: inputs_.world_state(r, "p", FLAGS)),
    ("world_states_as_of", lambda r: inputs_.world_states_as_of(r, "p", {"S01": {"start": True}}, FLAGS)),
    ("abilities", lambda r: inputs_.abilities(r, r, "p", FLAGS)),
    ("relations", lambda r: inputs_.relations(r, r, "p", FLAGS)),
    ("ledger_facts", lambda r: inputs_.ledger_facts(r, "p", FLAGS, by_entity=True)),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name, read", READERS, ids=[r[0] for r in READERS])
async def test_a_reader_passes_the_refusal_on_and_never_reports_it_as_a_failed_read(name, read):
    """A failed read is a status the answer may live with; a changed link is a refusal of the whole request."""
    assert LINK is not None

    class Runs:
        def __getattr__(self, attr):
            async def refused(*args, **kwargs):
                raise LINK("p")
            return refused

    runs = Runs()
    with pytest.raises(LINK):
        await read(lambda: runs)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, read", READERS, ids=[r[0] for r in READERS])
async def test_a_reader_still_reports_any_other_failure_as_a_failed_read(name, read):
    class Runs:
        def __getattr__(self, attr):
            async def failed(*args, **kwargs):
                raise RuntimeError("boom")
            return failed

    runs = Runs()
    assert (await read(lambda: runs)).status == inputs_.FAILED


# --- every other caller: nothing recorded, nothing changes -------------------------------------------------------------


STORE_READS = [
    ("episode_order", lambda s: s.episode_order("p-own"), "series/s-theirs"),
    ("entity_index", lambda s: s.entity_index("p-own"), "series/s-theirs"),
    ("list_abilities", lambda s: s.list_abilities("p-own"), "series/s-theirs/abilities"),
    ("list_profiles", lambda s: s.list_profiles("p-own", "relationships", "relationshipId"),
     "series/s-theirs/relationships"),
    ("list_voice_profiles", lambda s: s.list_voice_profiles("p-own"), "series/s-theirs/voiceBible"),
    ("get_lexicon", lambda s: s.get_lexicon("p-own"), "series/s-theirs/pronunciation/lexicon"),
    ("list_cast_voices", lambda s: s.list_cast_voices("p-own"), "series/s-theirs/rc3VoiceCast"),
    ("list_series_ledger", lambda s: s.list_series_ledger("p-own"), "series/s-theirs"),
    ("earlier_projects", lambda s: s.earlier_projects("p-own"), "series/s-theirs"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name, call, scope", STORE_READS, ids=[r[0] for r in STORE_READS])
async def test_with_no_check_recorded_the_store_follows_the_stored_link_as_before(env, name, call, scope):
    """A job, a script or any other route records no check: the store resolves the series from its own read, as it
    always did (here the link moved and nothing is refused)."""
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-theirs"})
    env.db.touched.clear()

    await asyncio.create_task(call(env.service))
    assert _reached(env.db, scope), f"{name} did not follow the stored link"


@pytest.mark.asyncio
@pytest.mark.parametrize("name, call, scope", STORE_READS, ids=[r[0] for r in STORE_READS])
@pytest.mark.parametrize("checked", ["s-own", None], ids=["checked-s-own", "checked-no-series"])
async def test_with_a_check_recorded_every_store_reader_refuses_a_moved_link(env, name, call, scope, checked):
    """Each store function that finds a project's series compares it on its own, whoever calls it."""
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-theirs"})
    env.db.touched.clear()

    async def run():
        _bound("p-own", checked)
        return await call(env.service)

    with pytest.raises(Exception) as raised:
        await asyncio.create_task(run())
    assert LINK is not None and isinstance(raised.value, LINK)
    assert _reached(env.db, "series/s-theirs") == [] and _writes(env.db) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("bound", [True, False], ids=["checked", "nothing-recorded"])
async def test_the_predecessor_chain_follows_only_the_checked_series(env, monkeypatch, bound):
    """Without the episode order (W1 off) the earlier episodes are the predecessor chain inside the project's series:
    a link moved to another series would read that series' episodes' ledgers. Checked: refused before the chain."""
    monkeypatch.setattr(get_settings(), "rc3_story_timeline_enabled", False)
    env.db.put("projects/p-other/rc3Ledger/fact", dict(PROPOSED, status="approved"))
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-theirs", "predecessorId": "p-other"})
    env.db.touched.clear()

    async def run():
        if bound:
            _bound("p-own", "s-own")
        return await env.service.list_earlier_ledger("p-own")

    outcome = await _attempt(lambda _: run(), "p-own")
    other = [t for t in env.db.touched if t[1].startswith("projects/p-other")]
    if bound:
        assert LINK is not None and isinstance(outcome, LINK) and other == []
    else:
        assert [e["projectId"] for e in outcome] == ["p-other"] and other  # as before: nothing recorded


@pytest.mark.asyncio
async def test_a_check_recorded_for_one_project_leaves_every_other_project_alone(env):
    env.db.put("projects/p-solo", {"ownerId": "u1", "seriesId": "s-theirs"})

    async def run():
        _bound("p-own", "s-own")
        return await env.service.list_abilities("p-solo")

    await asyncio.create_task(run())
    assert _reached(env.db, "series/s-theirs/abilities")


@pytest.mark.asyncio
async def test_a_recorded_check_lasts_for_its_request_only(env):
    """A request runs in its own task: what one records is never seen by the next one, nor by the caller."""
    from app.core import series_link

    async def first():
        _bound("p-own", "s-own")
        return await env.service.list_abilities("p-own")

    await asyncio.create_task(first())
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-own2"})  # moved between two requests: legitimate

    async def second():
        _bound("p-own", "s-own2")
        return await env.service.list_abilities("p-own")

    await asyncio.create_task(second())
    assert series_link._CHECKED_SERIES.get() is None
    assert _reached(env.db, "series/s-own2/abilities")


def test_two_checks_of_one_project_that_disagree_are_refused():
    from app.core import series_link

    async def same_none():  # an empty link is no series, the same check as None
        series_link.bind_checked_series("p", None)
        series_link.bind_checked_series("p", "")
        return series_link._CHECKED_SERIES.get()

    async def disagree():
        series_link.bind_checked_series("p", "s1")
        series_link.bind_checked_series("p", "s2")

    assert asyncio.run(same_none()) == {"p": None}
    with pytest.raises(series_link.SeriesLinkChanged) as raised:
        asyncio.run(disagree())
    assert raised.value.project_id == "p"
    assert str(raised.value) == "the series link of project p is not the one its series check recorded"


def test_the_same_check_twice_is_one_record():
    from app.core import series_link

    async def run():
        series_link.bind_checked_series("p", "s1")
        series_link.bind_checked_series("p", "s1")
        series_link.bind_checked_series("q", None)
        return series_link._CHECKED_SERIES.get()

    assert asyncio.run(run()) == {"p": "s1", "q": None}


def test_a_check_recorded_in_a_child_task_never_reaches_its_parent_or_its_siblings():
    """Phase 0 close-out (the P0-4i reviewer's mutant M20, under P4i-R-L2): each record is a new dict. A task started
    from a context that already holds a record (a ``gather`` child, a background task) adds its own checks to a copy;
    the dict its parent and its siblings still hold never changes, so no check leaks out of the task that made it."""
    from app.core import series_link

    async def child(project_id, series_id):
        series_link.bind_checked_series(project_id, series_id)
        await asyncio.sleep(0)  # the siblings run in between
        return dict(series_link._CHECKED_SERIES.get())

    async def run():
        series_link.bind_checked_series("p", "s1")
        before = series_link._CHECKED_SERIES.get()
        seen = await asyncio.gather(child("q", "s2"), child("r", None))
        after = series_link._CHECKED_SERIES.get()
        series_link.match_checked_series("q", "s-other")  # the child's check is not the parent's: nothing compared
        series_link.match_checked_series("r", "s-any")
        return before, after, seen

    before, after, seen = asyncio.run(run())
    assert after is before and after == {"p": "s1"}
    assert seen == [{"p": "s1", "q": "s2"}, {"p": "s1", "r": None}]


@pytest.mark.parametrize("stored, refused", [("s1", False), ("s2", True), (None, True), ("", True), (7, True),
                                             (" s1", True)])
def test_the_comparison_is_exact_with_none_for_no_series(stored, refused):
    from app.core import series_link

    async def run():
        series_link.bind_checked_series("p", "s1")
        series_link.match_checked_series("p", stored)

    if refused:
        with pytest.raises(series_link.SeriesLinkChanged):
            asyncio.run(run())
    else:
        asyncio.run(run())


@pytest.mark.parametrize("stored, refused", [(None, False), ("", False), ({}, False), ("s1", True)])
def test_a_project_checked_with_no_series_refuses_any_series(stored, refused):
    from app.core import series_link

    async def run():
        series_link.bind_checked_series("p", None)
        series_link.match_checked_series("p", stored)

    if refused:
        with pytest.raises(series_link.SeriesLinkChanged):
            asyncio.run(run())
    else:
        asyncio.run(run())


def test_only_the_route_s_series_check_records_a_checked_series():
    """The record is made in one place: right after P0-4g's series check passes (both helpers go through it)."""
    callers = []
    for path in APP.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name == "bind_checked_series":
                    callers.append(str(path.relative_to(APP)))
    assert callers == ["api/rc3_access.py"]


# Phase 0 close-out (P4i-R-L3): the guard above counts calls by their plain name only. These also catch an aliased
# import, a call through a module alias or ``getattr``, and a write of the context variable itself.
RECORD_NAMES = {"bind_checked_series", "_CHECKED_SERIES"}


def _record_writes(source: str, module: str) -> list[str]:
    """Every way ``module``'s source can make or touch the series record outside its one allowed place: an import of
    the recorder or the variable (any alias), a call of the recorder, any use of the variable (``.set`` included), the
    two names as strings (``getattr``), and a context variable of the record's name. Each as ``what@function``."""
    tree = ast.parse(source)
    found: list[str] = []

    def visit(node, where):
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = f"{where}.{child.name}" if where else child.name
            if isinstance(child, ast.ImportFrom) and child.module == "app.core.series_link":
                found.extend(f"import {a.name}@{where or '<module>'}" for a in child.names if a.name in RECORD_NAMES
                             or a.name == "*")
            elif isinstance(child, ast.Call):
                func = child.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name == "bind_checked_series":
                    found.append(f"call bind_checked_series@{where or '<module>'}")
                if name == "ContextVar" and child.args and isinstance(child.args[0], ast.Constant) \
                        and child.args[0].value == "rc3_checked_series":
                    found.append(f"ContextVar rc3_checked_series@{where or '<module>'}")
            elif isinstance(child, ast.Attribute) and child.attr == "_CHECKED_SERIES":
                found.append(f"use _CHECKED_SERIES@{where or '<module>'}")
            elif isinstance(child, ast.Name) and child.id == "_CHECKED_SERIES":
                found.append(f"use _CHECKED_SERIES@{where or '<module>'}")
            elif isinstance(child, ast.Constant) and child.value in RECORD_NAMES:
                found.append(f"string {child.value}@{where or '<module>'}")
            visit(child, inner)

    visit(tree, "")
    if module == "core/series_link.py":  # its own variable: read anywhere in it, set only by the recorder
        sets = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "set" and isinstance(n.func.value, ast.Name) and n.func.value.id == "_CHECKED_SERIES"]
        recorder = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "bind_checked_series")
        inside = {id(n) for n in ast.walk(recorder)}
        return [f"set _CHECKED_SERIES@{'bind_checked_series' if id(n) in inside else 'elsewhere'}" for n in sets]
    return found


def test_the_series_record_is_made_and_touched_in_its_one_place_only_whatever_the_spelling():
    found = {}
    for path in sorted(APP.rglob("*.py")):
        module = str(path.relative_to(APP))
        writes = _record_writes(path.read_text(encoding="utf-8"), module)
        if writes:
            found[module] = writes
    assert found == {
        "api/rc3_access.py": ["import bind_checked_series@<module>", "call bind_checked_series@_require_stored_series_access"],
        "core/series_link.py": ["set _CHECKED_SERIES@bind_checked_series"],
    }


@pytest.mark.parametrize("source, caught", [
    ("from app.core.series_link import bind_checked_series as remember\ndef f():\n    remember('p', 's')\n",
     "import bind_checked_series@<module>"),
    ("import app.core.series_link as sl\ndef f():\n    sl.bind_checked_series('p', 's')\n",
     "call bind_checked_series@f"),
    ("from app.core import series_link\ndef f():\n    series_link._CHECKED_SERIES.set({'p': 's'})\n",
     "use _CHECKED_SERIES@f"),
    ("from app.core.series_link import _CHECKED_SERIES as v\ndef f():\n    v.set({'p': 's'})\n",
     "import _CHECKED_SERIES@<module>"),
    ("from app.core import series_link\ndef f():\n    getattr(series_link, 'bind_checked_series')('p', 's')\n",
     "string bind_checked_series@f"),
    ("from contextvars import ContextVar\nX = ContextVar('rc3_checked_series')\n",
     "ContextVar rc3_checked_series@<module>"),
])
def test_the_record_guard_catches_every_spelling(source, caught):
    """P4i-R-L3, on synthetic modules: each way around the plain-name guard is caught."""
    assert caught in _record_writes(source, "api/somewhere.py")


def test_the_record_s_variable_carries_the_name_the_guard_looks_for():
    """The guard above refuses any other context variable named ``rc3_checked_series``; that only means something while
    the record's own variable has that name (close-out: tool survivor L33 of ``series_link.py``)."""
    from app.core import series_link

    assert series_link._CHECKED_SERIES.name == "rc3_checked_series"


def test_the_record_guard_catches_a_second_writer_inside_series_link():
    source = pathlib.Path(APP / "core/series_link.py").read_text(encoding="utf-8")
    source += "\n\ndef forget(project_id):\n    _CHECKED_SERIES.set({})\n"
    assert "set _CHECKED_SERIES@elsewhere" in _record_writes(source, "core/series_link.py")


# --- every place a route's store path finds a project's series compares it ---------------------------------------------

# Functions that read a project's ``seriesId`` to reach series-level records, and must compare it; and those that read
# it for something else, with why they need not.
MUST_COMPARE = {
    "services/firestore.py": {
        "_profiles_col", "_abilities_col", "list_series_ledger", "earlier_projects", "episode_order", "entity_index",
        "_read_condition_snapshot", "_voice_cast_ref", "voice_bible_scope", "lexicon_ref",
    },
    "api/routes/rc3_world.py": {"abilities", "relationships"},
    "workers/handlers/rc3_voices.py": {"seed_all", "master_profile", "lookup", "resolve"},
    # P0C-SW-1 (registered at the Phase 0 close-out, fixed after it): the blocking route checks the project's series and
    # its Bible room read compares the link it reads.
    "services/rc3_blocking.py": {"bible_rooms"},
    # P0C-SW-2 (registered at the Phase 0 close-out, fixed after it): the job-time readers. Each RC3 job's check
    # (``rc3_job_access.may_run``) checks the series its project names for the job's user and records it for the job's
    # task, as a route's check does; the readers compare the link they read with it.
    "services/rc3_camera_shadow.py": {"shadow_for_frame"},
    "workers/handlers/rc3_direction_generation.py": {"_bible_room_read"},
    "workers/handlers/rc3_script_generation.py": {"_series_canon"},
    "workers/rc3_job_access.py": set(),
    # The rest of the checked routes' path: no read of a project's link of their own, or one classified below.
    "api/rc3_access.py": set(),
    "api/routes/rc3_voice_bible.py": set(),
    "api/routes/rc3_series_assets.py": set(),
    "api/routes/rc3_approvals.py": set(),
    "api/routes/rc3_blocking.py": set(),
    "services/rc3_series_assets.py": set(),
    "services/rc3_derived_inputs.py": set(),
    "workers/handlers/rc3_lipsync.py": set(),
}
NEED_NOT = {
    ("services/firestore.py", "create_id_converter_glossary_job"): "a job submit that stores the project's series "
                                                                   "on the job, behind the registry switches; covered "
                                                                   "by P0C-SW-2: its route checks that series with a "
                                                                   "registry on, and the job uses it only while its "
                                                                   "user may use it (_usable_series)",
    ("services/firestore.py", "set_episode_order_guarded.fn"): "the episode order's own rule (D-3c-6), on no "
                                                               "series-checked route: compares the series its route "
                                                               "read inside the transaction and refuses another (409)",
    ("services/firestore.py", "_earlier_projects_in"): "membership of other projects in the compared series",
    ("api/rc3_access.py", "_require_stored_series_access"): "the route's series check itself, which records it",
    ("services/rc3_series_assets.py", "view"): "the series of the identity index, which entity_index compared",
}


def _own_nodes(fn):
    """The nodes of ``fn``'s own body, not those of the functions defined inside it."""
    stack = [n for n in fn.body if not isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for child in ast.iter_child_nodes(node)
                     if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda))


def _reads_series(node) -> bool:
    """``x.get("seriesId")`` or ``x["seriesId"]`` (a read, not a write)."""
    if isinstance(node, ast.Call):
        func = node.func
        return (isinstance(func, ast.Attribute) and func.attr == "get" and bool(node.args)
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == "seriesId")
    return (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
            and isinstance(node.slice, ast.Constant) and node.slice.value == "seriesId")


def _series_readers(path: pathlib.Path | str) -> dict[str, bool]:
    """``{qualified function name: compares}`` for every function whose own body reads ``.get("seriesId")`` or
    ``["seriesId"]``. ``path``: a file, or a module's source."""
    source = path if isinstance(path, str) else path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    out: dict[str, bool] = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                reads = compares = False
                for inner in _own_nodes(child):
                    reads |= _reads_series(inner)  # P4i-R-L3: ``x["seriesId"]`` too
                    if not isinstance(inner, ast.Call):
                        continue
                    func = inner.func
                    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                    compares |= called == "match_checked_series"
                if reads:
                    out[name] = compares
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, "")
            else:
                visit(child, prefix)

    visit(tree, "")
    return out


@pytest.mark.parametrize("module", sorted(MUST_COMPARE))
def test_every_store_read_of_a_project_s_series_on_a_checked_route_compares_it(module):
    found = _series_readers(APP / module)
    missing = sorted(f for f in MUST_COMPARE[module] if not found.get(f))
    assert missing == [], f"{module}: these find a project's series without comparing it: {missing}"
    unclassified = sorted(f for f, compares in found.items()
                          if not compares and f not in MUST_COMPARE[module] and (module, f) not in NEED_NOT
                          and (module, f) not in ELSEWHERE)
    assert unclassified == [], f"{module}: classify these series readers: {unclassified}"


# Phase 0 close-out (P4i-R-L3): "compares" above is any call anywhere in the function. For the functions that must
# compare, the comparison must take the very value just read, for the project it was read for, before that value is
# used for anything.
PROJECT_ID_SPELLINGS = {"project_id", "request.project_id", "job.project_id"}  # job: P0C-SW-2 (a job's own project)


def _functions(tree):
    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = f"{prefix}{child.name}"
                yield name, child
                yield from visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                yield from visit(child, "")
            else:
                yield from visit(child, prefix)

    yield from visit(tree, "")


def _pos(node):
    return node.lineno, node.col_offset


def _comparison_problems(fn) -> list[str]:
    """Why ``fn`` does not compare each series link it reads before using it (empty: it does). Each read must be held in
    one name by its own statement, and the first ``match_checked_series`` of that name, for the project the link was
    read for, must come before any other use of it."""
    own = list(_own_nodes(fn))
    parent = {id(child): node for node in own for child in ast.iter_child_nodes(node)}
    calls = [n for n in own if isinstance(n, ast.Call)
             and (n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
             == "match_checked_series"]
    asked = {ast.unparse(n.args[0]) for n in own if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "get_project" and n.args}
    statements, against = [], {}  # against: a read compared, as it is read, with a name (another project's link)
    for read in (n for n in own if _reads_series(n)):
        node = parent[id(read)]
        if isinstance(node, ast.Compare) and len(node.comparators) == 1 and isinstance(node.ops[0], ast.Eq | ast.NotEq):
            other = node.comparators[0] if node.left is read else node.left
            if isinstance(other, ast.Name):
                against[id(read)] = other.id
        node = read
        while not isinstance(node, ast.stmt):
            node = parent[id(node)]
        statements.append((node, read))
    if not statements:
        return ["reads no series link"]
    problems, compared = [], set()
    for statement, read in sorted(statements, key=lambda pair: _pos(pair[1])):
        if against.get(id(read)) in compared:
            continue  # membership of another project in the series just compared (as ``_earlier_projects_in``)
        targets = (statement.targets if isinstance(statement, ast.Assign)
                   else [statement.target] if isinstance(statement, ast.AnnAssign) else [])
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            problems.append(f"line {statement.lineno}: the link is not held in one name before its use")
            continue
        held = targets[0].id
        mine = [c for c in calls if len(c.args) == 2 and isinstance(c.args[1], ast.Name) and c.args[1].id == held
                and _pos(c) > _pos(statement)]
        if not mine:
            problems.append(f"line {statement.lineno}: {held} is never compared")
            continue
        first = min(mine, key=_pos)
        project = ast.unparse(first.args[0])
        if project not in PROJECT_ID_SPELLINGS or (asked and project not in asked):
            problems.append(f"line {first.lineno}: compared for {project}, read for {sorted(asked) or 'its project'}")
        inside = {id(n) for n in ast.walk(first)}
        used = [n for n in own if isinstance(n, ast.Name) and n.id == held and isinstance(n.ctx, ast.Load)
                and id(n) not in inside and _pos(statement) < _pos(n) < _pos(first)]
        if used:
            problems.append(f"line {used[0].lineno}: {held} is used before it is compared")
        compared.add(held)
    return problems


@pytest.mark.parametrize("module", sorted(m for m, names in MUST_COMPARE.items() if names))
def test_each_comparison_takes_the_value_just_read_for_its_project_before_any_use(module):
    tree = ast.parse((APP / module).read_text(encoding="utf-8"))
    functions = dict(_functions(tree))
    problems = {name: _comparison_problems(functions[name]) for name in sorted(MUST_COMPARE[module])}
    assert {k: v for k, v in problems.items() if v} == {}


# Every other function in ``app`` that reads a ``seriesId`` (P4i-R-L3: the guard covered 11 modules), and why it need
# not compare: it is on no series-checked route, so nothing is recorded where it runs, or it reads a value the store
# compared already, or it is a check of its own on the same read.
ELSEWHERE = {
    ("api/routes/rc3_bible.py", "get_project_rooms"): "one read, on no series-checked route; lists only bindings made "
                                                      "for this project (projectId filter), behind the Bible switch "
                                                      "(noted with P0C-SW-1)",
    ("api/routes/rc3_world.py", "_view"): "the seriesId of the episode-order view, which episode_order compared",
    ("api/routes/rc3_world.py", "set_order"): "the seriesId of the episode-order view, which episode_order compared",
    ("api/routes/rc3_world.py", "_entity_view"): "the seriesId of the identity index, which entity_index compared",
    ("api/routes/rc3_world.py", "entity_decision"): "the seriesId of the identity index, which entity_index compared",
    ("core/rc3_background_inventory.py", "places"): "a row's own seriesId, in memory; reads no project",
    ("core/rc3_bible_drafts.py", "scope_of"): "a draft row's own seriesId, in memory; reads no project",
    ("services/rc3_step3_carry.py", "episodes"): "finds the earlier episodes by their own seriesId; each is read only when "
                                                 "its ownerId is the very person who asks (earlier_of), never by the "
                                                 "series' word, and nothing under the series is read",
    ("services/rc3_bible_room_store.py", "scope_check"): "refuses any series (SERIES_GATE_CLOSED, until design A)",
}


def test_every_series_reader_in_the_app_compares_or_is_classified():
    found = {}
    for path in sorted(APP.rglob("*.py")):
        module = str(path.relative_to(APP))
        for name, compares in _series_readers(path).items():
            found[(module, name)] = compares
    must = {(m, n) for m, names in MUST_COMPARE.items() for n in names}
    unclassified = sorted(k for k, compares in found.items()
                          if k not in must and k not in NEED_NOT and k not in ELSEWHERE and not compares)
    assert unclassified == [], f"classify these series readers: {unclassified}"
    assert sorted(k for k in must if not found.get(k)) == []
    stale = sorted(k for k in [*NEED_NOT, *ELSEWHERE] if k not in found)
    assert stale == [], f"these classified readers no longer read a series link: {stale}"


@pytest.mark.parametrize("body, caught", [
    ("    project = await self.get_project(project_id) or {}\n    series_id = project['seriesId']\n"
     "    return self.db.collection('series').document(series_id)\n", "never compared"),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    root = self.db.collection('series').document(series_id)\n"
     "    match_checked_series(project_id, series_id)\n    return root\n", "used before it is compared"),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    match_checked_series(project_id, other)\n    return self.db.collection('series').document(series_id)\n",
     "never compared"),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    match_checked_series(other_project, series_id)\n    return series_id\n", "compared for other_project"),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    match_checked_series(source_id, series_id)\n    return series_id\n", "compared for source_id"),
    ("    return self.db.collection('series').document((await self.get_project(project_id))['seriesId'])\n",
     "not held in one name"),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    match_checked_series(project_id, series_id)\n    return self.db.collection('series').document(series_id)\n",
     None),
    ("    series_id = (await self.get_project(project_id) or {}).get('seriesId')\n"
     "    doc = await self.get_project(other)\n    if doc.get('seriesId') != series_id:\n        return None\n"
     "    match_checked_series(project_id, series_id)\n    return series_id\n", "used before it is compared"),
])
def test_the_comparison_guard_catches_late_wrong_and_subscript_reads(body, caught):
    """P4i-R-L3, on synthetic functions: a subscript read never compared, a comparison after the first use, a
    comparison of another value, one for another project, and a link used inline are each caught; the store's own
    pattern is not."""
    tree = ast.parse("async def f(self, project_id, other, other_project, source_id):\n" + body)
    problems = _comparison_problems(tree.body[0])
    if caught is None:  # the pattern the store uses: nothing to report
        assert problems == []
    else:
        assert any(caught in p for p in problems), problems


def test_the_shared_403_is_the_series_check_s_own():
    with pytest.raises(HTTPException) as raised:
        asyncio.run(access.require_series_access(None, OWNER))  # nobody's series
    assert raised.value.detail == SERIES_FORBIDDEN


# --- the touched store readers' own behaviour (Phase 0 close-out: survivors of the touched-function campaign) -------


@pytest.mark.asyncio
async def test_the_series_ledger_lists_only_the_other_episodes_of_the_series_and_nothing_without_one(env):
    env.db.put("projects/p-sib", {"ownerId": "u1", "seriesId": "s-own"})
    env.db.put("projects/p-sib/rc3Ledger/x", dict(PROPOSED))
    for project in ("p-empty", "p-empty2"):  # an empty link is no series: never "the series named ''"
        env.db.put(f"projects/{project}", {"ownerId": "u1", "seriesId": ""})
        env.db.put(f"projects/{project}/rc3Ledger/y", dict(PROPOSED))

    got = await env.service.list_series_ledger("p-own")
    assert sorted((e["projectId"], e["entryId"]) for e in got) == [("p-sib", "x")]  # never its own entries
    assert all(e["attribute"] == "outfit" for e in got)
    assert await env.service.list_series_ledger("p-empty") == []
    assert await env.service.list_series_ledger("p-solo") == []


@pytest.mark.asyncio
async def test_the_predecessor_chain_needs_a_series_and_stops_at_a_cycle(env, monkeypatch):
    monkeypatch.setattr(get_settings(), "rc3_story_timeline_enabled", False)
    env.db.put("projects/p-e0", {"ownerId": "u1", "seriesId": ""})
    env.db.put("projects/p-e1", {"ownerId": "u1", "seriesId": "", "predecessorId": "p-e0"})
    assert await env.service.earlier_projects("p-e1") == []  # no series, no chain

    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-own", "predecessorId": "p-c1"})
    env.db.put("projects/p-c1", {"ownerId": "u1", "seriesId": "s-own", "predecessorId": "p-c2"})
    env.db.put("projects/p-c2", {"ownerId": "u1", "seriesId": "s-own", "predecessorId": "p-c1"})
    assert await env.service.earlier_projects("p-own") == ["p-c1", "p-c2"]  # the loop back to p-c1 ends the chain


@pytest.mark.asyncio
async def test_the_voice_cast_of_a_project_with_no_series_is_its_own(env):
    assert await env.service.list_cast_voices("p-solo") == {"A": "v0"}
    assert ("read", "projects/p-solo/rc3VoiceCast") in env.db.touched
    assert not any(path.startswith("series/") for _, path in env.db.touched)


@pytest.mark.asyncio
async def test_the_identity_index_goes_on_without_an_episode_order(env, monkeypatch):
    async def no_order(project_id):
        return None

    monkeypatch.setattr(env.service, "episode_order", no_order)
    index = await env.service.entity_index("p-own")
    assert index is not None and index["seriesId"] == "s-own"


@pytest.mark.asyncio
async def test_with_no_episode_order_the_earlier_episodes_follow_the_predecessor_chain(env, monkeypatch):
    async def no_order(project_id):
        return None

    monkeypatch.setattr(env.service, "episode_order", no_order)
    env.db.put("projects/p-own", {"ownerId": "u1", "seriesId": "s-own", "predecessorId": "p-c1"})
    env.db.put("projects/p-c1", {"ownerId": "u1", "seriesId": "s-own"})
    assert await env.service.earlier_projects("p-own") == ["p-c1"]


@pytest.mark.asyncio
async def test_the_voice_bible_of_a_project_with_no_series_names_no_series(env):
    _, series_id = await env.service.voice_bible_scope("p-solo")
    assert series_id is None
    _, series_id = await env.service.voice_bible_scope("p-own")
    assert series_id == "s-own"


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, actor, message", [
    ("p/own", "u1", "project_id must be a project ID"),
    ("p-own", "", "actor_uid is the authenticated, server-derived UID"),
    ("p-own", None, "actor_uid is the authenticated, server-derived UID"),
])
async def test_a_guarded_condition_read_refuses_a_malformed_caller_before_any_read(env, project_id, actor, message):
    with pytest.raises(TypeError) as raised:
        await env.service._read_condition_snapshot(None, project_id, actor)
    assert str(raised.value) == message
    assert env.db.touched == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, stored, actor, refusal", [
    ("p-gone", None, "u1", ("not_found", "No such project", 404)),
    ("p-own", None, "u2", ("forbidden", "Only the project's owner can change its ledger", 403)),
    ("p-bad", {"ownerId": "u1", "seriesId": "s/x"}, "u1", ("heal_context_invalid", "The project's series is malformed", 409)),
])
async def test_a_guarded_condition_read_refuses_with_its_fixed_texts(env, project_id, stored, actor, refusal):
    from app.core.rc3_ledger import LedgerFactRefused

    if stored is not None:
        env.db.put(f"projects/{project_id}", stored)
    with pytest.raises(LedgerFactRefused) as raised:
        await env.service._read_condition_snapshot(None, project_id, actor)
    got = raised.value
    assert (got.code, got.message, got.status) == refusal
