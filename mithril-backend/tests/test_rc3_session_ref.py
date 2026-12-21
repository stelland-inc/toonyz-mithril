"""SP-1 (CD-29 option A, CD-34): the session reference a decision records (``app/api/rc3_session_ref.py``).

- the internal header is read only when ``X-Internal-Secret`` is the server's secret; any other caller gets no reference;
- the value is turned at once into ``configured_reference`` of it (SA-1): never a reference made another way;
- no key configured, or a value that is not one of the app's session IDs: no reference (the Store then refuses);
- the session ID is never in a response, a log line, an exception or a Sentry event;
- SA-2: no production code gives the Store ``approvers=``.
"""

from __future__ import annotations

import ast
import asyncio
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import observability
from app.api import rc3_session_ref as sref
from app.config import get_settings
from app.core import rc3_step3_approvers as approvers

APP = Path(__file__).resolve().parent.parent / "app"
SECRET = "internal-secret-for-tests"
KEY = "k" * 32
SESSION = "0123456789abcdef" * 4  # the form of the app's session IDs: 64 lowercase hex characters


@pytest.fixture
def configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "internal_service_secret", SECRET)
    monkeypatch.setattr(settings, "rc3_step3_session_ref_key", KEY)
    monkeypatch.setattr(settings, "rc3_step3_session_ref_key_id", "k1")
    return settings


def an_app() -> FastAPI:
    app = FastAPI()

    @app.get("/decide")
    async def decide(session_ref: sref.SessionReference) -> dict:
        return {"ref": session_ref}

    return app


def test_the_proxys_session_becomes_its_reference_made_by_configured_reference(configured):
    made = sref.reference_of(SECRET, SESSION)
    assert made == approvers.configured_reference(SESSION)
    assert made == approvers.session_reference(SESSION, key=KEY.encode(), key_id="k1")
    assert approvers.is_reference(made) and SESSION not in made
    assert made != f"k1:{SESSION}"  # SA-1: the session ID with a key ID in front is no reference made here


@pytest.mark.parametrize("given", [None, "", "wrong", SECRET + " ", SECRET.upper(), SECRET[:-1], 7])
def test_without_the_internal_secret_the_header_is_ignored(configured, given):
    assert sref.reference_of(given, SESSION) is None
    assert sref.internal_secret_holds(given) is False  # a bool, never a falsy stand-in
    assert sref.internal_secret_holds(SECRET) is True


@pytest.mark.parametrize("configured_secret", ["", None])
def test_with_no_internal_secret_configured_nothing_is_read(configured, monkeypatch, configured_secret):
    monkeypatch.setattr(configured, "internal_service_secret", configured_secret)
    assert sref.reference_of("", SESSION) is None
    assert sref.reference_of(None, SESSION) is None
    assert sref.reference_of(SECRET, SESSION) is None


@pytest.mark.parametrize("value", [None, "", SESSION.upper(), SESSION[:-1], SESSION + "0", f"k1:{SESSION}",
                                   " " + SESSION, SESSION + "\n", "g" * 64, 12345, ["x"]])
def test_a_value_that_is_not_one_of_the_apps_session_ids_gets_no_reference(configured, value):
    assert sref.reference_of(SECRET, value) is None


@pytest.mark.parametrize("key", ["", "short-key"])
def test_with_no_usable_key_nothing_is_referenced_and_the_default_fails_closed(configured, monkeypatch, key):
    monkeypatch.setattr(configured, "rc3_step3_session_ref_key", key)
    assert sref.reference_of(SECRET, SESSION) is None


def test_the_defaults_give_no_reference():
    from app.config import Settings

    defaults = Settings(_env_file=None)
    assert defaults.rc3_step3_session_ref_key == "" and defaults.internal_service_secret == ""


def test_the_dependency_reads_the_header_only_beside_the_secret_and_returns_only_the_reference(configured):
    client = TestClient(an_app())
    ok = client.get("/decide", headers={"X-Internal-Secret": SECRET, sref.SESSION_HEADER: SESSION})
    assert ok.status_code == 200 and ok.json() == {"ref": approvers.configured_reference(SESSION)}
    assert SESSION not in ok.text
    for headers in ({sref.SESSION_HEADER: SESSION},
                    {"X-Internal-Secret": "wrong", sref.SESSION_HEADER: SESSION},
                    {"Authorization": "Bearer a-firebase-token", sref.SESSION_HEADER: SESSION},
                    {"X-Internal-Secret": SECRET}):
        answer = client.get("/decide", headers=headers)
        assert answer.status_code == 200 and answer.json() == {"ref": None}


def test_a_malformed_value_is_never_echoed_by_a_validation_error(configured):
    client = TestClient(an_app())
    odd = "z" * 5000
    answer = client.get("/decide", headers={"X-Internal-Secret": SECRET, sref.SESSION_HEADER: odd})
    assert answer.status_code == 200 and answer.json() == {"ref": None} and odd not in answer.text


def test_the_session_id_is_never_logged_or_put_in_an_exception(configured, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    client = TestClient(an_app())
    client.get("/decide", headers={"X-Internal-Secret": SECRET, sref.SESSION_HEADER: SESSION})
    monkeypatch.setattr(configured, "rc3_step3_session_ref_key", "")
    assert sref.reference_of(SECRET, SESSION) is None
    monkeypatch.setattr(configured, "rc3_step3_session_ref_key", "short")
    assert sref.reference_of(SECRET, SESSION) is None
    assert SESSION not in caplog.text
    # the errors configured_reference raises name no session
    for key in ("", "short"):
        monkeypatch.setattr(configured, "rc3_step3_session_ref_key", key)
        with pytest.raises(ValueError) as caught:
            approvers.configured_reference(SESSION)
        assert SESSION not in str(caught.value) and SESSION not in repr(caught.value.args)


@pytest.mark.parametrize(("key", "can"), [("k" * 32, True), ("k" * 31, False), ("", False)])
def test_references_can_be_made_exactly_when_configured_reference_takes_the_key(configured, monkeypatch, key, can):
    monkeypatch.setattr(configured, "rc3_step3_session_ref_key", key)
    assert sref.references_can_be_made() is can


def test_the_dependency_is_the_one_thing_a_route_needs():
    assert asyncio.run(sref.session_reference(None, SESSION)) is None
    assert sref.SESSION_HEADER == "X-Mithril-Session-Id"


# --- Sentry: request headers and frame locals ------------------------------------------------------------------------


def test_sentry_events_carry_neither_the_session_id_nor_the_internal_secret():
    event = {
        "request": {"headers": {"X-Internal-Secret": SECRET, "X-Mithril-Session-Id": SESSION, "x-mithril-session-id": SESSION,
                                "X-Correlation-ID": "corr-1", "Content-Type": "application/json"}},
        "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"x_mithril_session_id": SESSION, "session_id": SESSION,
                                                                    "project_id": "p1"}}]}}]},
    }
    sent = observability._before_send(event, {})
    headers = sent["request"]["headers"]
    assert headers["X-Internal-Secret"] == headers["X-Mithril-Session-Id"] == headers["x-mithril-session-id"] == "[scrubbed]"
    assert headers["X-Correlation-ID"] == "corr-1" and headers["Content-Type"] == "application/json"
    frame = sent["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]
    assert frame["x_mithril_session_id"] == frame["session_id"] == "[scrubbed]" and frame["project_id"] == "p1"
    assert SESSION not in repr(sent) and SECRET not in repr(sent)


def test_headers_are_scrubbed_for_credentials_only_never_for_content_words(monkeypatch):
    """A header carries no story text, so a header name is matched against the credential words alone, even while frame
    locals and request data are scrubbed of content words (``sentry_scrub_content``)."""
    monkeypatch.setattr(observability.settings, "sentry_scrub_content", True)
    event = {"request": {"headers": {"X-Prompt-Version": "v3", "X-Caption-Lang": "ko", "X-Internal-Secret": SECRET}},
             "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"prompt": "a story", "caption": "a line"}}]}}]}}
    sent = observability._before_send(event, {})
    assert sent["request"]["headers"] == {"X-Prompt-Version": "v3", "X-Caption-Lang": "ko", "X-Internal-Secret": "[scrubbed]"}
    assert sent["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"] == {"prompt": "[scrubbed]", "caption": "[scrubbed]"}


def test_a_request_without_headers_is_left_as_it_is():
    assert observability._before_send({"request": {"url": "u"}}, {}) == {"request": {"url": "u"}}
    assert observability._before_send({"request": {"headers": "not a mapping"}}, {})["request"]["headers"] == "not a mapping"


# --- SA-1 and SA-2: how production code reaches the Store -----------------------------------------------------------


def _calls(source: str):
    return [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]


def test_sa2_no_production_code_gives_the_store_approvers():
    given = []
    for path in sorted(APP.rglob("*.py")):
        for call in _calls(path.read_text(encoding="utf-8")):
            name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
            if name == "Rc3Step3Store" and any(k.arg == "approvers" for k in call.keywords):
                given.append(f"{path.relative_to(APP)}:{call.lineno}")
    assert given == []


def test_sa1_a_session_reference_reaches_the_store_only_from_this_dependency():
    """Every route module of app/ that passes ``session_ref=`` to a call takes it from ``SessionReference``; outside the
    routes only the stores pass on what they were given; no module but the approvers' own and SP-1's makes a reference."""
    passing, making = [], []
    for path in sorted(APP.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        relative = str(path.relative_to(APP))
        if any(k.arg == "session_ref" for call in _calls(source) for k in call.keywords):
            passing.append(relative)
        if "configured_reference(" in source or "session_reference(" in source:
            making.append(relative)
    routes = [relative for relative in passing if relative.startswith("api/")]
    assert "api/routes/rc3_step3_records.py" in routes and "api/routes/rc4_room_records.py" in routes
    for relative in routes:
        assert "from app.api.rc3_session_ref import SessionReference" in (APP / relative).read_text(encoding="utf-8")
    assert set(passing) - set(routes) <= {
        "services/rc3_step3_store.py", "services/rc3_bible_room_store.py",
        "services/rc3_step3_carry.py"}  # the version an earlier episode used, chosen with the owner's own press
    assert set(making) <= {"core/rc3_step3_approvers.py", "api/rc3_session_ref.py"}
