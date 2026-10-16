"""Sandbox startup guard: refuses any config that could write to prod."""

import base64
import json

import pytest

from sandbox import guard


def _sa(project_id: str) -> str:
    return base64.b64encode(json.dumps({"project_id": project_id}).encode()).decode()


def _env(**overrides) -> dict[str, str]:
    env = {
        "FIREBASE_PROJECT_ID": "toonyz-mithril-sandbox",
        "FIREBASE_SERVICE_ACCOUNT_JSON": _sa("toonyz-mithril-sandbox"),
        "VIDEOS_BUCKET": "toonyz-mithril-sandbox-media",
        "PICTURES_BUCKET": "toonyz-mithril-sandbox-media",
        "CLOUDFRONT_DOMAIN": "dob1slbr9kv4w.cloudfront.net",
        "INTERNAL_SERVICE_SECRET": "a" * 64,
        "SENTRY_DSN": "",
        "SENTRY_ENVIRONMENT": "sandbox",
    }
    env.update(overrides)
    return env


def test_sandbox_config_passes():
    assert guard.config_problems(_env()) == []


def test_raw_json_service_account_accepted():
    env = _env(FIREBASE_SERVICE_ACCOUNT_JSON='{"project_id": "toonyz-mithril-sandbox"}')
    assert guard.config_problems(env) == []


@pytest.mark.parametrize(
    "overrides, fragment",
    [
        ({"FIREBASE_PROJECT_ID": "toonyz-mithril"}, "FIREBASE_PROJECT_ID is prod"),
        ({"FIREBASE_PROJECT_ID": ""}, "FIREBASE_PROJECT_ID is empty"),
        ({"FIREBASE_SERVICE_ACCOUNT_JSON": _sa("toonyz-mithril")}, "service account belongs to"),
        ({"FIREBASE_SERVICE_ACCOUNT_JSON": ""}, "empty or unparseable"),
        ({"FIREBASE_SERVICE_ACCOUNT_JSON": "not-json"}, "empty or unparseable"),
        ({"VIDEOS_BUCKET": "toonyzvideosbucket"}, "VIDEOS_BUCKET is a prod bucket"),
        ({"PICTURES_BUCKET": "toonyzbucket"}, "PICTURES_BUCKET is a prod bucket"),
        ({"VIDEOS_BUCKET": ""}, "VIDEOS_BUCKET is empty"),
        ({"CLOUDFRONT_DOMAIN": "D3UVBUN1KV4J3G.cloudfront.net"}, "CLOUDFRONT_DOMAIN is prod"),
        ({"CLOUDFRONT_DOMAIN": ""}, "CLOUDFRONT_DOMAIN is empty"),
        ({"INTERNAL_SERVICE_SECRET": "short"}, "INTERNAL_SERVICE_SECRET"),
        ({"SENTRY_DSN": "https://x@sentry.io/1", "SENTRY_ENVIRONMENT": "production"}, "SENTRY"),
    ],
)
def test_prod_looking_config_refused(overrides, fragment):
    problems = guard.config_problems(_env(**overrides))
    assert any(fragment in p for p in problems), problems


class _Sts:
    def __init__(self, arn=None, exc=None):
        self._arn, self._exc = arn, exc

    def get_caller_identity(self):
        if self._exc:
            raise self._exc
        return {"Arn": self._arn}


def test_iam_sandbox_user_passes():
    sts = _Sts(arn="arn:aws:iam::123456789012:user/mithril-sandbox")
    assert guard.iam_problem(lambda: sts) is None


@pytest.mark.parametrize(
    "arn",
    [
        "arn:aws:iam::123456789012:user/mithril-prod",
        "arn:aws:iam::123456789012:user/not-mithril-sandbox-x",
        "arn:aws:sts::123456789012:assumed-role/ec2-prod/i-0abc",
    ],
)
def test_iam_other_identity_refused(arn):
    assert "expected IAM user mithril-sandbox" in guard.iam_problem(lambda: _Sts(arn=arn))


def test_iam_unreachable_fails_closed():
    problem = guard.iam_problem(lambda: _Sts(exc=RuntimeError("no network")))
    assert problem and "could not verify" in problem


def test_enforce_exits_before_sts_on_bad_config(monkeypatch):
    called = []
    monkeypatch.setattr(guard, "iam_problem", lambda *a: called.append(1))
    with pytest.raises(SystemExit, match="FIREBASE_PROJECT_ID is prod"):
        guard.enforce(_env(FIREBASE_PROJECT_ID="toonyz-mithril"))
    assert called == []


def test_enforce_exits_on_iam_problem(monkeypatch):
    monkeypatch.setattr(guard, "iam_problem", lambda *a: "AWS credentials resolve to prod")
    with pytest.raises(SystemExit, match="resolve to prod"):
        guard.enforce(_env())


def test_enforce_passes(monkeypatch):
    monkeypatch.setattr(guard, "iam_problem", lambda *a: None)
    guard.enforce(_env())
