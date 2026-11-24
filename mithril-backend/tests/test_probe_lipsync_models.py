"""Audio V4: the lip-sync model probe (no network; fake clients)."""

from types import SimpleNamespace

import pytest

from scripts import probe_lipsync_models as probe

MANIFEST = [
    {"label": "S03_SH130", "video_url": "https://cdn/silent1.mp4", "audio_url": "https://cdn/line1.mp3",
     "duration_sec": 4.2, "current_url": "https://cdn/shipped1.mp4"},
    {"label": "S04_SH020", "video_url": "https://cdn/silent2.mp4", "audio_url": "https://cdn/line2.mp3",
     "duration_sec": 7.5},
]


def response(status, payload=None, text=""):
    return SimpleNamespace(status_code=status, json=lambda: payload or {}, text=text)


class Client:
    def __init__(self, post, gets):
        self.posted = []
        self.got = []
        self._post = post
        self._gets = list(gets)

    async def post(self, url, headers, json):
        self.posted.append((url, headers, json))
        return self._post

    async def get(self, url, headers):
        self.got.append(url)
        return self._gets.pop(0)


async def no_sleep(seconds):
    return None


def test_the_manifest_is_checked_and_the_cost_estimated():
    items = probe.load_manifest(MANIFEST)
    assert [i.label for i in items] == ["S03_SH130", "S04_SH020"] and items[0].current_url
    for bad in ([], [{"label": "x", "video_url": "http://a", "audio_url": "https://b"}], [MANIFEST[0], MANIFEST[0]]):
        with pytest.raises(ValueError):
            probe.load_manifest(bad)
    # sync: 11.7 s × $0.13; kling: (5 + 8) s × $0.014.
    assert probe.estimate_usd(items) == {"sync": 1.52, "kling": 0.18, "total": 1.7}
    assert probe.estimate_usd(items, ("kling",)) == {"kling": 0.18, "total": 0.18}


def test_request_bodies_follow_each_api():
    item = probe.load_manifest(MANIFEST)[0]
    assert probe.sync_body(item) == {
        "model": "lipsync-2",
        "input": [{"type": "video", "url": "https://cdn/silent1.mp4"}, {"type": "audio", "url": "https://cdn/line1.mp3"}],
        "options": {"sync_mode": "cut_off"},
    }
    assert probe.kling_body(item) == {"video_url": "https://cdn/silent1.mp4", "audio_url": "https://cdn/line1.mp3"}


@pytest.mark.asyncio
async def test_sync_polls_until_done_or_failed():
    item = probe.load_manifest(MANIFEST)[0]
    client = Client(response(201, {"id": "g1", "status": "PENDING"}),
                    [response(200, {"status": "PROCESSING"}),
                     response(200, {"status": "COMPLETED", "outputUrl": "https://out/g1.mp4", "outputDuration": 4.2})])
    out = await probe.run_sync(client, "k", item, sleep=no_sleep)
    assert out.url == "https://out/g1.mp4" and out.error is None and out.job_id == "g1"
    assert client.posted[0][1]["x-api-key"] == "k" and client.got == [f"{probe.SYNC_URL}/g1"] * 2

    rejected = Client(response(201, {"id": "g2"}), [response(200, {"status": "REJECTED", "error": "no face found"})])
    assert (await probe.run_sync(rejected, "k", item, sleep=no_sleep)).error == "REJECTED: no face found"
    refused = Client(response(401, text="bad key"), [])
    assert (await probe.run_sync(refused, "k", item, sleep=no_sleep)).error == "submit 401: bad key"
    slow = Client(response(201, {"id": "g3"}), [response(200, {"status": "PROCESSING"})] * 3)
    assert (await probe.run_sync(slow, "k", item, sleep=no_sleep, poll_sec=1, timeout_sec=1)).error == "timeout"


@pytest.mark.asyncio
async def test_kling_uses_the_fal_queue():
    item = probe.load_manifest(MANIFEST)[0]
    queued = {"request_id": "r1", "status_url": "https://q/status", "response_url": "https://q/result"}
    client = Client(response(200, queued),
                    [response(200, {"status": "IN_QUEUE"}), response(200, {"status": "COMPLETED"}),
                     response(200, {"video": {"url": "https://out/r1.mp4"}})])
    out = await probe.run_kling(client, "fk", item, sleep=no_sleep)
    assert out.url == "https://out/r1.mp4" and out.job_id == "r1"
    assert client.posted[0][0] == probe.FAL_URL and client.posted[0][1]["Authorization"] == "Key fk"
    assert client.got == ["https://q/status", "https://q/status", "https://q/result"]
    failed = Client(response(200, queued), [response(200, {"status": "COMPLETED", "error": "video too short"})])
    assert (await probe.run_kling(failed, "fk", item, sleep=no_sleep)).error == "video too short"


def test_the_report_hides_the_arms_and_the_decision_follows_the_criteria():
    items = probe.load_manifest(MANIFEST)
    outputs = [probe.Output("S03_SH130", "sync", url="https://out/a.mp4"),
               probe.Output("S03_SH130", "kling", url="https://out/b.mp4"),
               probe.Output("S04_SH020", "sync", url="https://out/c.mp4"),
               probe.Output("S04_SH020", "kling", error="video too long")]
    page, key = probe.report_html(items, outputs)
    table = page.split("<table>", 1)[1]
    assert all(arm not in table for arm in ("sync", "kling", "current"))
    assert sorted(k["arm"] for k in key if k["label"] == "S03_SH130") == ["current", "kling", "sync"]
    assert [k["arm"] for k in key if k["label"] == "S04_SH020"] == ["sync"]
    assert probe.ratings_rows(key)[0] == {"label": key[0]["label"], "letter": "A", "mouth": "", "face": "", "clean": ""}

    letter = {(k["label"], k["arm"]): k["letter"] for k in key}

    def rate(label, arm, mouth, face):
        return {"label": label, "letter": letter[(label, arm)], "mouth": mouth, "face": face, "clean": "4"}

    ratings = [rate("S03_SH130", "current", "3", "5"), rate("S03_SH130", "sync", "5", "4"),
               rate("S03_SH130", "kling", "4", "2"), rate("S04_SH020", "sync", "4", "4")]
    verdict = probe.decide(ratings, key)
    assert verdict["sync"] == {"mouth": 4.5, "face": 4.0, "clean": 4.0, "optionB": True}
    assert verdict["kling"]["optionB"] is False  # a face rated 2 rules it out
    assert verdict["current"]["optionB"] is False
