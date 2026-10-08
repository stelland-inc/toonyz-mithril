"""Pure parts of the sandbox seed copy: URL rewrite, doc transform, prod guard."""

import base64
import json

import pytest

from sandbox.seed_copy import Side, Stats, UrlRewriter, check_sides, transform

PROD = Side(
    firebase_project_id="toonyz-mithril",
    service_account_json="",
    aws_access_key_id="AKIAPROD",
    aws_secret_access_key="x",
    aws_region="ap-northeast-2",
    videos_bucket="toonyzvideosbucket",
    pictures_bucket="toonyzbucket",
    cloudfront_domain="d3uvbun1kv4j3g.cloudfront.net",
)
SANDBOX_CDN = "dob1slbr9kv4w.cloudfront.net"


def _sandbox(**overrides) -> Side:
    sa = base64.b64encode(json.dumps({"project_id": "toonyz-mithril-sandbox"}).encode()).decode()
    base = dict(
        firebase_project_id="toonyz-mithril-sandbox",
        service_account_json=sa,
        aws_access_key_id="AKIASANDBOX",
        aws_secret_access_key="y",
        aws_region="ap-northeast-2",
        videos_bucket="toonyz-mithril-sandbox-media",
        pictures_bucket="toonyz-mithril-sandbox-media",
        cloudfront_domain=SANDBOX_CDN,
    )
    base.update(overrides)
    return Side(**base)


@pytest.fixture
def rw() -> UrlRewriter:
    return UrlRewriter(PROD, SANDBOX_CDN)


def test_cloudfront_url_rewritten_to_videos_bucket(rw):
    out = rw.rewrite("https://d3uvbun1kv4j3g.cloudfront.net/mithril/p1/props/a.png")
    assert out == f"https://{SANDBOX_CDN}/mithril/p1/props/a.png"
    assert rw.objects == {("toonyzvideosbucket", "mithril/p1/props/a.png")}


def test_virtual_hosted_s3_url_maps_to_its_bucket(rw):
    out = rw.rewrite("https://toonyzbucket.s3.ap-northeast-2.amazonaws.com/mithril/p1/x.png")
    assert out == f"https://{SANDBOX_CDN}/mithril/p1/x.png"
    assert rw.objects == {("toonyzbucket", "mithril/p1/x.png")}


def test_path_style_s3_url(rw):
    out = rw.rewrite("https://s3.ap-northeast-2.amazonaws.com/toonyzwebtoonsbucket/w/1.jpg")
    assert out == f"https://{SANDBOX_CDN}/w/1.jpg"
    assert rw.objects == {("toonyzwebtoonsbucket", "w/1.jpg")}


def test_query_dropped_and_key_unquoted_for_s3(rw):
    out = rw.rewrite(
        "https://d3uvbun1kv4j3g.cloudfront.net/a/my%20file.png?X-Amz-Signature=abc&v=2"
    )
    assert out == f"https://{SANDBOX_CDN}/a/my%20file.png"
    assert rw.objects == {("toonyzvideosbucket", "a/my file.png")}


def test_url_embedded_in_text_rewritten_in_place(rw):
    text = 'see "https://d3uvbun1kv4j3g.cloudfront.net/a.png" and https://example.com/b.png'
    out = rw.rewrite(text)
    assert out == f'see "https://{SANDBOX_CDN}/a.png" and https://example.com/b.png'
    assert rw.urls_rewritten == 1


def test_foreign_urls_untouched(rw):
    for s in ("https://example.com/a.png", "https://otherbucket.s3.amazonaws.com/a.png", "plain"):
        assert rw.rewrite(s) == s
    assert rw.objects == set()


def test_transform_drops_secrets_and_recurses(rw):
    stats = Stats()
    data = {
        "customApiKey": "AIza-secret",
        "videoApiKey": "sk-secret",
        "api_key_hash": "keep-me",  # a hash, not a key
        "promptTokens": 12,
        "props": [{"designSheetImageRef": "https://d3uvbun1kv4j3g.cloudfront.net/s.png"}],
    }
    out = transform(data, rewriter=rw, dst_db=None, stats=stats, path="projects/p1")
    assert "customApiKey" not in out and "videoApiKey" not in out
    assert out["api_key_hash"] == "keep-me"
    assert out["promptTokens"] == 12
    assert out["props"][0]["designSheetImageRef"] == f"https://{SANDBOX_CDN}/s.png"
    assert sorted(stats.secret_fields_dropped) == [
        "projects/p1.customApiKey",
        "projects/p1.videoApiKey",
    ]


def test_check_sides_accepts_sandbox():
    check_sides(PROD, _sandbox())


@pytest.mark.parametrize(
    "overrides",
    [
        {"firebase_project_id": "toonyz-mithril"},
        {"service_account_json": base64.b64encode(b'{"project_id": "toonyz-mithril"}').decode()},
        {"videos_bucket": "toonyzvideosbucket"},
        {"videos_bucket": "toonyzbucket"},
        {"cloudfront_domain": "d3uvbun1kv4j3g.cloudfront.net"},
        {"aws_access_key_id": "AKIAPROD"},
    ],
)
def test_check_sides_refuses_anything_pointing_at_prod(overrides):
    with pytest.raises(SystemExit):
        check_sides(PROD, _sandbox(**overrides))
