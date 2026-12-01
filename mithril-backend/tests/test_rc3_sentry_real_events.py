"""SP-1 review H1: a real Sentry SDK event from the Step 3 records routes carries neither the session ID nor the internal
secret, anywhere.

The SDK sends the locals of every frame, the framework's included: Starlette's and FastAPI's ``scope``, ``request`` and
``conn`` hold the raw request headers. So these tests do not hand ``_before_send`` a made-up event. They initialise
sentry-sdk with the real ``_before_send`` and a transport that keeps every envelope in memory (nothing is sent), drive
the real records router behind the RC3 gate on the internal-secret path, and search the raw bytes of every envelope:
- approve, the Store answers ``busy``: 503 (the Starlette integration captures 5xx ``HTTPException``s);
- approve, the Store refuses for a reason in code: 500;
- answer, the glossary read fails: an unhandled error in ``project_run``.
"""

from __future__ import annotations

import pytest
import sentry_sdk
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from app import observability
from app.api import rc3_gate
from app.api.routes import rc3_step3_records as route
from app.config import get_settings
from app.services import rc3_step3_store as store_module

SECRET = "zq7Xk2-secret-for-sentry-tests"  # its first characters occur nowhere else in an event
SESSION = "fedcba9876543210" * 4  # the form of the app's session IDs
PROJECT = "projSentry1"
OWNER = "owner-sentry-1"
HEADERS = {"X-Internal-Secret": SECRET, "X-User-Id": OWNER, "X-Mithril-Session-Id": SESSION}
APPROVE = {"project_id": PROJECT, "record_key": "chr_1", "request_id": "page_sentry_1", "decisions": 1, "version": 1,
           "named": ["record"], "reason": ""}
ANSWER = {"project_id": PROJECT, "request_id": "page_sentry_2", "question_ids": ["C_TAEO"], "reply": {"answer": "new"}}


def forms(value: str) -> list[bytes]:
    """The value as it may sit in an envelope: itself, its bytes repr, and its first characters (a copy cut short)."""
    return [value.encode(), repr(value.encode()).encode(), value[:observability._CREDENTIAL_SHORTEST].encode()]


@pytest.fixture
def envelopes():
    kept: list[bytes] = []

    class Keep(Transport):
        def capture_envelope(self, envelope):
            for item in envelope.items:
                kept.append(item.payload.get_bytes())

    sentry_sdk.init(dsn="https://public@example.invalid/1", transport=Keep, send_default_pii=False,
                    max_request_body_size="never", before_send=observability._before_send, traces_sample_rate=0)
    try:
        yield kept
    finally:
        client = sentry_sdk.get_client()
        client.flush()
        client.close()
        sentry_sdk.get_global_scope().set_client(None)


@pytest.fixture
def records_app(monkeypatch):
    settings = get_settings()
    for name, value in {"internal_service_secret": SECRET, "rc3_step3_session_ref_key": "s" * 32,
                        "rc3_step3_session_ref_key_id": "k1", "rc3_enabled": True,
                        "rc3_step3_foundation_enabled": True, "rc3_step3_records_enabled": True,
                        "rc3_step3_records_projects_csv": PROJECT, "rc3_step3_records_writers_csv": OWNER}.items():
        monkeypatch.setattr(settings, name, value)

    async def the_owner(project_id, user):
        return None

    monkeypatch.setattr(route, "require_project_owner", the_owner)
    app = FastAPI()
    rc3_gate.include_rc3_routers(app)
    return TestClient(app, raise_server_exceptions=False)


class AStore:
    def __init__(self, result):
        self.result, self.seen = result, []

    async def submit(self, raw, *, root, by, session_ref=None):
        self.seen.append(session_ref)
        return self.result

    async def submit_links(self, request, *, root, by, session_ref=None):
        self.seen.append(session_ref)
        return self.result


def assert_clean(kept: list[bytes]) -> None:
    assert kept, "the route's failure was not captured: the test would prove nothing"
    blob = b"\n".join(kept)
    for value in (SESSION, SECRET):
        for form in forms(value):
            assert form not in blob


@pytest.mark.parametrize(("result", "status"), [
    (store_module.StoreResult(store_module.BUSY, code="COLLIDED"), 503),
    (store_module.StoreResult(store_module.REFUSED, code="SOMETHING_IN_CODE", defect=True), 500),
])
def test_a_captured_store_failure_of_approve_carries_neither_value(envelopes, records_app, monkeypatch, result, status):
    store = AStore(result)
    monkeypatch.setattr(route, "get_store", lambda: store)
    answer = records_app.post("/api/v1/rc3-step3-records/approve", json=APPROVE, headers=HEADERS)
    sentry_sdk.flush()
    assert answer.status_code == status
    assert store.seen and store.seen[0].startswith("k1:")  # the proxied session reached the Store as its reference
    assert_clean(envelopes)


def test_an_unhandled_error_of_answer_carries_neither_value(envelopes, records_app, monkeypatch):
    from app.services import firestore

    class Failing:
        async def get_data(self, project_id):
            raise RuntimeError("the glossary could not be read")

    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: Failing())
    store = AStore(store_module.StoreResult(store_module.WRITTEN))
    monkeypatch.setattr(route, "get_store", lambda: store)
    answer = records_app.post("/api/v1/rc3-step3-records/answer", json=ANSWER, headers=HEADERS)
    sentry_sdk.flush()
    assert answer.status_code == 500 and store.seen == []
    assert_clean(envelopes)


def test_without_the_scrubber_the_values_would_be_there(records_app, monkeypatch):
    """The control: the same 503 with a ``before_send`` that changes nothing does carry both values, so the tests above
    look where they are."""
    kept: list[bytes] = []

    class Keep(Transport):
        def capture_envelope(self, envelope):
            for item in envelope.items:
                kept.append(item.payload.get_bytes())

    sentry_sdk.init(dsn="https://public@example.invalid/1", transport=Keep, send_default_pii=False,
                    max_request_body_size="never", before_send=lambda event, hint: event, traces_sample_rate=0)
    try:
        monkeypatch.setattr(route, "get_store", lambda: AStore(store_module.StoreResult(store_module.BUSY, code="COLLIDED")))
        assert records_app.post("/api/v1/rc3-step3-records/approve", json=APPROVE, headers=HEADERS).status_code == 503
        sentry_sdk.flush()
    finally:
        client = sentry_sdk.get_client()
        client.close()
        sentry_sdk.get_global_scope().set_client(None)
    blob = b"\n".join(kept)
    assert SESSION.encode() in blob and SECRET.encode() in blob


# --- the scrubber's own rules, on the shapes the SDK sends ------------------------------------------------------------


def test_asgi_header_pairs_and_nested_credential_keys_are_scrubbed_at_any_depth(monkeypatch):
    monkeypatch.setattr(observability.settings, "internal_service_secret", "")  # only what the event itself names
    event = {"exception": {"values": [{"stacktrace": {"frames": [{"vars": {
        "scope": {"type": "http", "headers": [["b'x-mithril-session-id'", f"b'{SESSION}'"], ["b'host'", "b'testserver'"]]},
        "conn": {"nested": {"x_internal_secret": SECRET}},
        "request": f"<Request headers={SESSION} secret={SECRET[:20]}...",
        "cut_bare": f"tail {SESSION[:30]}",
    }, "pre_context": ["    token = read()", "    other_line()"]}]}}]}}
    sent = observability._before_send(event, {})
    frame = sent["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert frame["vars"]["scope"]["headers"] == [["b'x-mithril-session-id'", "[scrubbed]"], ["b'host'", "b'testserver'"]]
    assert frame["vars"]["conn"] == {"nested": {"x_internal_secret": "[scrubbed]"}}
    assert frame["vars"]["request"] == "<Request headers=[scrubbed] secret=[scrubbed]..."  # a copy the SDK cut short too
    assert frame["vars"]["cut_bare"] == "tail [scrubbed]"
    assert frame["pre_context"] == ["    token = read()", "    other_line()"]  # two lines of source are no header pair


def test_the_servers_own_secret_is_scrubbed_even_where_no_name_points_at_it(monkeypatch):
    monkeypatch.setattr(observability.settings, "internal_service_secret", SECRET)
    event = {"breadcrumbs": {"values": [{"message": f"called with {SECRET}"}]}, "extra": {"note": (SECRET, 1, 2)},
             f"key {SECRET}": "x"}
    sent = observability._before_send(event, {})
    assert SECRET not in repr(sent)
    assert sent["breadcrumbs"]["values"][0]["message"] == "called with [scrubbed]"
    assert sent["extra"]["note"] == ("[scrubbed]", 1, 2) and "key [scrubbed]" in sent


def test_text_that_only_shares_a_secrets_first_characters_stays(monkeypatch):
    """Only a copy that ends the text (where the SDK cuts) is read as a cut copy; elsewhere the same first characters
    are ordinary text."""
    monkeypatch.setattr(observability.settings, "internal_service_secret", "secret-value-of-the-server-1")
    event = {"request": {"headers": {"x-internal-secret": "secret-value-of-the-server-1", "host": "h"}},
             "message": "the secret-value header, then secret-value-of",
             "extra": {"seen": "secret-value-of-the-server-1 again", "cut": "secret-value-of-th..."}}
    sent = observability._before_send(event, {})
    assert sent["request"]["headers"] == {"x-internal-secret": "[scrubbed]", "host": "h"}
    assert sent["message"] == "the secret-value header, then [scrubbed]"
    assert sent["extra"] == {"seen": "[scrubbed] again", "cut": "[scrubbed]..."}


def test_short_values_are_not_searched_for_and_ordinary_events_are_unchanged(monkeypatch):
    monkeypatch.setattr(observability.settings, "internal_service_secret", "")
    event = {"request": {"headers": {"X-Api-Token": "short", "Host": "testserver"}}, "message": "short and testserver",
             "tags": {"service": "api"}, "level": 40}
    sent = observability._before_send(event, {})
    assert sent["message"] == "short and testserver" and sent["tags"] == {"service": "api"} and sent["level"] == 40
    assert sent["request"]["headers"] == {"X-Api-Token": "[scrubbed]", "Host": "testserver"}
