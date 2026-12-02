"""Phase 0 P0-4f (SR-17, SR-18, SR-21): who may use the RC3 story-world, Voice Bible and Background Bible routes.

SR-17 and SR-18: every project route of ``rc3_world`` and ``rc3_voice_bible`` checks the project with
``require_project_access`` (the project's owner, or an admin by ``mithrilUsers``; never by the role the proxy forwards)
right after its switch, before it spends, reads, writes or calls a provider. A refusal is the shared 403 ``forbidden``
answer. Two routes keep the rule they already had: the series' episode order (the series' owner, D-3c-6) and the voice
acknowledgement (``require_project_decider``).

SR-21: the Background Bible's paid draw checks the scope's owner before the spend limit.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

import app.api.rc3_access as access
from app.api.routes import rc3_bible, rc3_voice_bible, rc3_world
from app.config import get_settings

PROJECTS = {"mine": {"ownerId": "u1"}, "theirs": {"ownerId": "u2"}, "legacy": {"ownerId": ""}, "noowner": {}}
ADMINS = {"a1"}
OWNER = SimpleNamespace(uid="u1", role=None, name=None, email=None)
STRANGER = SimpleNamespace(uid="u3", role="user", name=None, email=None)
ADMIN = SimpleNamespace(uid="a1", role=None, name=None, email=None)
FORGED = SimpleNamespace(uid="u9", role="admin", name=None, email=None)  # says admin, is not one
EMPTY = SimpleNamespace(uid="", role=None, name=None, email=None)
FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}

# Each stands for "the route went on" past the access check: a read or write of the project, the spend limit, a
# provider call, an upload, or a helper module that does any of these.
WORLD_DOWNSTREAM = ("get_rc3_run_service", "enforce_spend", "_draw_state_sheet", "_draw_effect")
VOICE_DOWNSTREAM = (
    "get_rc3_run_service", "enforce_spend", "rc3_voices", "rc3_lipsync", "voice_design", "pronunciation_dictionary",
    "synthesize_dialogue", "upload_video",
)

W, V = rc3_world, rc3_voice_bible
_STATE = {"run_id": "r", "direction_id": "d"}
_PROFILE = {"ownerName": "A", "name": "Fire", "look": "flames"}

# (name, module, endpoint, request model, fields besides project_id)
ROUTES = [
    ("world-episodes", W, "episodes", W.ProjectRequest, {}),
    ("world-timeline", W, "set_timeline", W.TimelineRequest, {"run_id": "r", "scene_id": "s1", "timeline": None}),
    ("world-entities", W, "entities", W.ProjectRequest, {}),
    ("world-entity-decision", W, "entity_decision", W.DecisionRequest,
     {"action": "link", "kind": "C", "name": "A", "canonical": "B"}),
    ("world-ledger-approve", W, "ledger", W.LedgerRequest, {"action": "approve", "entry_id": "e1"}),
    ("world-ledger-add", W, "ledger", W.LedgerRequest, {"action": "add", "value": "v"}),
    ("world-state-sheets-list", W, "state_sheets", W.StateSheetRequest, {"action": "list", **_STATE}),
    ("world-state-sheets-draw", W, "state_sheets", W.StateSheetRequest,
     {"action": "draw", **_STATE, "asset_id": "a", "state_key": "k"}),
    ("world-state-sheets-approve", W, "state_sheets", W.StateSheetRequest, {"action": "approve", "sheet_id": "s"}),
    ("world-state-sheets-reject", W, "state_sheets", W.StateSheetRequest, {"action": "reject", "sheet_id": "s"}),
    ("world-abilities-list", W, "abilities", W.AbilityRequest, {"action": "list"}),
    ("world-abilities-candidates", W, "abilities", W.AbilityRequest, {"action": "candidates"}),
    ("world-abilities-save", W, "abilities", W.AbilityRequest, {"action": "save", "profile": _PROFILE}),
    ("world-abilities-approve", W, "abilities", W.AbilityRequest, {"action": "approve", "ability_id": "x"}),
    ("world-abilities-draw-effect", W, "abilities", W.AbilityRequest, {"action": "draw_effect", "ability_id": "x"}),
    ("world-relationships-list", W, "relationships", W.RelationshipRequest, {"action": "list"}),
    ("world-relationships-save", W, "relationships", W.RelationshipRequest,
     {"action": "save", "profile": {"fromName": "A", "toName": "B", "type": "friend"}}),
    ("world-relationships-retire", W, "relationships", W.RelationshipRequest,
     {"action": "retire", "relationship_id": "x"}),
    ("world-identity-states-list", W, "identity_states", W.IdentityStateRequest, {"action": "list"}),
    ("world-identity-states-save", W, "identity_states", W.IdentityStateRequest,
     {"action": "save", "profile": {"ownerName": "A", "label": "Mask", "kind": "disguise"}}),
    ("world-identity-states-approve", W, "identity_states", W.IdentityStateRequest,
     {"action": "approve", "state_id": "x"}),
    ("world-background-views-list", W, "background_views", W.BackgroundViewRequest,
     {"action": "list", "background_id": "b"}),
    ("world-background-views-draw", W, "background_views", W.BackgroundViewRequest,
     {"action": "draw", "background_id": "b", "view_name": "hall", "description": "the hallway"}),
    ("world-background-views-remove", W, "background_views", W.BackgroundViewRequest,
     {"action": "remove", "background_id": "b", "view_name": "hall"}),
    ("voice-seed", V, "seed_profiles", V.ProjectRequest, {}),
    ("voice-voice-doc", V, "set_voice", V.VoiceRequest, {"doc_id": "c1", "voice_id": "v1"}),
    ("voice-voice-master", V, "set_voice", V.VoiceRequest, {"master_id": "m1", "voice_id": "v1"}),
    ("voice-traits", V, "set_traits", V.TraitsRequest, {"doc_id": "c1", "traits": {"pitch": "low"}}),
    ("voice-approve", V, "approve_profile", V.ProfileRequest, {"doc_id": "c1"}),
    ("voice-design", V, "design_voice", V.DesignRequest, {"doc_id": "c1"}),
    ("voice-design-pick", V, "pick_design", V.PickRequest, {"doc_id": "c1", "generated_voice_id": "g1"}),
    ("voice-reference", V, "make_reference", V.ReferenceRequest, {"doc_id": "c1", "lang": "ko", "text": "안녕하세요, 오늘은 날씨가 좋네요."}),
    ("voice-reference-approve", V, "approve_reference", V.ReferenceApproveRequest, {"doc_id": "c1", "asset_key": "k"}),
    ("voice-lexicon-seed", V, "seed_lexicon", V.ProjectRequest, {}),
    ("voice-lexicon-terms", V, "save_lexicon", V.LexiconTermsRequest, {"terms": []}),
    ("voice-lexicon-sync", V, "sync_lexicon", V.ProjectRequest, {}),
]
ROUTE_IDS = [r[0] for r in ROUTES]
PAID = [r for r in ROUTES if r[0] in (
    "world-state-sheets-draw", "world-abilities-draw-effect", "world-background-views-draw", "voice-design",
    "voice-reference",
)]
# Project routes of these two routers that keep the rule they already had (each still refuses a stranger; their own
# tests: test_rc3_world_order_route.py, the voice acknowledgement in test_rc3_voice_identity.py).
OWN_RULE = {"set_order": "the series' owner (D-3c-6)", "acknowledge_drafts": "require_project_decider"}


class Proceeded(Exception):
    """The route went past the access check (it called what comes next)."""


class _Recorder:
    """A stand-in module: any attribute, when called (or awaited for), is recorded and stops the route."""

    def __init__(self, name, state):
        self._name, self._state = name, state

    def __getattr__(self, attr):
        return _stop(f"{self._name}.{attr}", self._state)

    def __call__(self, *args, **kwargs):
        return _stop(self._name, self._state)(*args, **kwargs)


def _stop(name, state):
    def proceed(*args, **kwargs):
        state.proceeded.append(name)
        raise Proceeded(name)

    return proceed


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(project_reads=[], admin_reads=[], proceeded=[])

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    import app.services.firestore as firestore

    # The lexicon seed reads the glossary through a service it imports when called.
    monkeypatch.setattr(firestore, "get_id_converter_service", _Recorder("firestore.get_id_converter_service", state))
    for module, names in ((rc3_world, WORLD_DOWNSTREAM), (rc3_voice_bible, VOICE_DOWNSTREAM)):
        for name in names:
            assert hasattr(module, name), f"{module.__name__}.{name}"
            monkeypatch.setattr(module, name, _Recorder(f"{module.__name__.rsplit('.', 1)[1]}.{name}", state))
    settings = get_settings()
    for flag in ("rc3_story_timeline_enabled", "rc3_world_state_enabled", "rc3_state_refs_enabled",
                 "rc3_abilities_enabled", "rc3_relationships_enabled", "rc3_zone_views_enabled",
                 "rc3_voice_bible_enabled", "rc3_voice_design_enabled", "rc3_voice_language_enabled"):
        monkeypatch.setattr(settings, flag, True)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "on")
    monkeypatch.setattr(settings, "elevenlabs_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    return state


def _call(route, project_id, user):
    _, module, endpoint, model, fields = route
    return getattr(module, endpoint)(model(project_id=project_id, **fields), user)


# -------------------------------------------------------------------------------------------------- SR-17, SR-18


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize(
    "project_id, user",
    [
        ("mine", STRANGER),  # another user's project (SR-17, SR-18)
        ("mine", FORGED),  # the proxy's role is not trusted
        ("mine", EMPTY),  # no user ID
        ("legacy", STRANGER),  # a project with an empty owner is nobody's
        ("noowner", OWNER),  # a project with no owner field is nobody's
        ("missing", OWNER),  # no such project
        ("a/b", OWNER),  # not a project ID (never read)
    ],
    ids=["stranger", "forged-admin-role", "no-uid", "empty-owner", "no-owner", "missing", "malformed"],
)
async def test_refused_before_anything_else(world, route, project_id, user):
    with pytest.raises(HTTPException) as caught:
        await _call(route, project_id, user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert world.proceeded == []  # no read or write, no spend check, no provider call, no upload
    assert "a/b" not in world.project_reads


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize(
    "project_id, user", [("mine", OWNER), ("theirs", ADMIN), ("legacy", ADMIN)], ids=["owner", "admin", "admin-legacy"]
)
async def test_owner_or_admin_goes_on(world, route, project_id, user):
    with pytest.raises(Proceeded):
        await _call(route, project_id, user)

    assert world.project_reads == [project_id]
    assert len(world.proceeded) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
async def test_admin_is_read_from_mithril_users_not_the_session(world, route):
    with pytest.raises(HTTPException):
        await _call(route, "theirs", FORGED)

    assert world.admin_reads == ["u9"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", PAID, ids=[r[0] for r in PAID])
async def test_a_paid_route_checks_the_project_before_the_spend_limit(world, route, monkeypatch):
    """A refused caller learns nothing from the spend limit, and the provider is never reached."""
    _, module, *_ = route
    spent = []

    async def enforce_spend(*args, **kwargs):
        spent.append(args)

    monkeypatch.setattr(module, "enforce_spend", enforce_spend)

    with pytest.raises(HTTPException) as caught:
        await _call(route, "mine", STRANGER)
    assert caught.value.status_code == 403
    assert spent == []
    assert world.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("gate, route", [
    ("rc3_story_timeline_enabled", ROUTES[0]),
    ("rc3_voice_bible_enabled", ROUTES[ROUTE_IDS.index("voice-seed")]),
], ids=["world", "voice"])
async def test_a_route_that_is_switched_off_answers_as_before(world, gate, route, monkeypatch):
    """The switch is answered first, as before P0-4f: nothing about the project is read."""
    monkeypatch.setattr(get_settings(), gate, False)

    with pytest.raises(HTTPException) as caught:
        await _call(route, "mine", STRANGER)

    assert caught.value.status_code == 403
    assert caught.value.detail["code"] != "forbidden"
    assert world.project_reads == []


def test_every_project_route_of_the_world_and_voice_routers_is_covered():
    """A new route on these routers must be added here (and checked), or named with the rule it keeps."""
    covered = {r[2] for r in ROUTES}
    seen = set()
    for module in (rc3_world, rc3_voice_bible):
        for route in module.router.routes:
            if not isinstance(route, APIRoute):
                continue
            name = route.endpoint.__name__
            seen.add(name)
            assert name in covered or name in OWN_RULE, f"{module.__name__}.{name} has no P0-4f test"
    assert covered | set(OWN_RULE) == seen


# --------------------------------------------------------------------------------------------------------- SR-21


@pytest.fixture
def bible(monkeypatch):
    state = SimpleNamespace(calls=[])

    async def owner(db, root):
        state.calls.append(("owner", root))
        return "u1"

    async def enforce_spend(user_id, job_type, *args):
        state.calls.append(("spend", user_id, job_type))

    async def paid(body, user, action, args, estimate):
        state.calls.append(("paid", action))
        return {"ok": True}

    monkeypatch.setattr(rc3_bible, "_require_views", lambda: None)
    monkeypatch.setattr(rc3_bible, "_view_models", lambda: {"image": "m", "drawUsd": 0.1})
    monkeypatch.setattr(rc3_bible, "_db", lambda: object())
    monkeypatch.setattr(rc3_bible, "_owner", owner)
    monkeypatch.setattr(rc3_bible, "enforce_spend", enforce_spend)
    monkeypatch.setattr(rc3_bible, "_paid", paid)
    return state


def _draw(root="projects/p1"):
    return rc3_bible.ViewDrawRequest(root=root, env_id="e", room_id="r", wall="N", request_id="req-0001",
                                     confirm_cost_usd=0.1)


@pytest.mark.asyncio
async def test_the_bible_draw_refuses_a_non_owner_before_the_spend_limit(bible):
    with pytest.raises(HTTPException) as caught:
        await rc3_bible.post_view_draw(_draw(), STRANGER)

    assert caught.value.status_code == 403
    assert caught.value.detail["code"] == "not_owner"
    assert [c[0] for c in bible.calls] == ["owner"]


@pytest.mark.asyncio
async def test_the_bible_draw_checks_a_bad_root_before_the_spend_limit(bible):
    with pytest.raises(HTTPException) as caught:
        await rc3_bible.post_view_draw(_draw(root="projects/a/b"), OWNER)

    assert caught.value.status_code == 422
    assert bible.calls == []


@pytest.mark.asyncio
async def test_the_bible_draw_goes_on_for_the_owner(bible):
    assert await rc3_bible.post_view_draw(_draw(), OWNER) == {"ok": True}

    assert bible.calls[:2] == [("owner", "projects/p1"), ("spend", "u1", "rc3_image_draw")]
    assert bible.calls[-1] == ("paid", "draw_view")
