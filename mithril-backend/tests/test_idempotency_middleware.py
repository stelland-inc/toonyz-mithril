"""UI/UX handoff P0-2: a repeated paid submit (same Idempotency-Key) is refused before any route runs."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.idempotency import DUPLICATE_CODE, IdempotencyMiddleware, claim_id, is_paid_path


def _app(claims: dict, fail: bool = False):
    calls = {"n": 0}

    async def claimer(doc_id, data):
        if fail:
            raise RuntimeError("firestore down")
        if doc_id in claims:
            return False
        claims[doc_id] = data
        return True

    app = FastAPI()
    app.add_middleware(IdempotencyMiddleware, claimer=claimer)

    @app.post("/api/v1/rc3-script-jobs/submit")
    async def submit():
        calls["n"] += 1
        return {"jobId": f"j{calls['n']}"}

    @app.post("/api/v1/rc3-script-jobs/abc/cancel")
    async def cancel():
        calls["n"] += 1
        return {"ok": True}

    return TestClient(app), calls


def test_same_key_twice_runs_once():
    client, calls = _app({})
    first = client.post("/api/v1/rc3-script-jobs/submit", headers={"Idempotency-Key": "k1"})
    second = client.post("/api/v1/rc3-script-jobs/submit", headers={"Idempotency-Key": "k1"})
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == DUPLICATE_CODE
    assert second.headers["X-Rc3-Refusal"] == DUPLICATE_CODE
    assert calls["n"] == 1


def test_new_key_and_no_key_both_pass():
    client, calls = _app({})
    assert client.post("/api/v1/rc3-script-jobs/submit", headers={"Idempotency-Key": "k1"}).status_code == 200
    assert client.post("/api/v1/rc3-script-jobs/submit", headers={"Idempotency-Key": "k2"}).status_code == 200
    assert client.post("/api/v1/rc3-script-jobs/submit").status_code == 200
    assert client.post("/api/v1/rc3-script-jobs/submit").status_code == 200
    assert calls["n"] == 4


def test_free_routes_are_never_claimed():
    claims: dict = {}
    client, calls = _app(claims)
    client.post("/api/v1/rc3-script-jobs/abc/cancel", headers={"Idempotency-Key": "k1"})
    client.post("/api/v1/rc3-script-jobs/abc/cancel", headers={"Idempotency-Key": "k1"})
    assert calls["n"] == 2
    assert claims == {}


def test_a_failing_claim_never_blocks_the_submit():
    client, calls = _app({}, fail=True)
    assert client.post("/api/v1/rc3-script-jobs/submit", headers={"Idempotency-Key": "k1"}).status_code == 200
    assert calls["n"] == 1


def test_paid_path_list():
    assert is_paid_path("POST", "/api/v1/rc3-frame-jobs/start")
    assert is_paid_path("POST", "/api/v1/rc3-music-jobs/submit")
    assert is_paid_path("POST", "/api/v1/rc3-world/background-views")
    assert not is_paid_path("GET", "/api/v1/rc3-script-jobs/submit")
    for path in (
        "rc3-cut-jobs/submit",
        "prop-design-jobs/submit",
        "prop-design-jobs/submit-batch",
        "rc4-picture-pins/crops",
        "audio-tts/preview",
        "series-video-guide/regenerate",
    ):
        assert is_paid_path("POST", f"/api/v1/{path}"), path
    assert not is_paid_path("POST", "/api/v1/rc3-cut-jobs/abc/accept")
    assert not is_paid_path("POST", "/api/v1/rc4-picture-pins/crops/decision")
    assert not is_paid_path("PUT", "/api/v1/rc3-cut-jobs/timeline")
    assert not is_paid_path("POST", "/api/v1/rc3-frame-jobs/readiness")
    assert claim_id("/a", "k") != claim_id("/b", "k")
