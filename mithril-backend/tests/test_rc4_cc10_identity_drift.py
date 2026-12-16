"""CC-10 (``rc4_identity_drift_enabled``, G-20): the shadow identity drift metric.

The pure part (who is scored, the record, the episode report), the service with a fake crop call, a fake embedder and a
fake download (scores stored, one reference embedding per crop picture, every failure an ``unscored`` reason), the
keyframe handler end to end with the fact gate's offline harness (CC-2's approved crops), and the report script.
With the switch off nothing is called: the call counts are asserted.

Invented data only. Offline and $0: no real crop, embedding or download call is made by any test here.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_identity
from app.core import rc4_identity_drift as drift
from app.services import rc4_identity_drift as service

FACE_A, FACE_B = "https://cdn/a/c1/face.png", "https://cdn/b/c1/face.png"
GOOD_BOX = [100, 100, 400, 400]  # a square face box on the 0-1000 scale (on a square picture)
WIDE_FACE = [100, 100, 400, 300]  # a face-shaped box on the harness's 16:9 keyframe


def ref(entity, kind, url):
    return {"assetId": f"CHAR:{entity}", "role": "sheet", "crop": kind, "imageRef": url}


def picture(width=200, height=200):
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


# --- the pure part --------------------------------------------------------------------------------------------------------


def test_enabled_needs_the_identity_crops():
    class S:
        rc4_identity_drift_enabled = True
        rc3_identity_assets_enabled = True

    assert drift.enabled(S())
    S.rc3_identity_assets_enabled = False
    assert not drift.enabled(S())
    S.rc3_identity_assets_enabled, S.rc4_identity_drift_enabled = True, False
    assert not drift.enabled(S())


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings

    assert Settings.model_fields["rc4_identity_drift_enabled"].default is False
    from app.core import rc3_profiles

    assert "rc4_identity_drift_enabled" not in rc3_profiles.PROFILE_KEYS


def test_people_takes_the_face_crop_sent_and_says_why_others_are_not_scored():
    references = [ref("B", "face", FACE_B), ref("B", "body", "https://cdn/b/body.png"), ref("A", "face", FACE_A),
                  ref("A", "face", "https://cdn/a/other.png"), ref("C", "body", "https://cdn/c/body.png"),
                  {"assetId": "BG:L1", "role": "background", "crop": "face", "imageRef": "https://cdn/bg.png"},
                  {"assetId": "CHAR:E", "role": "sheet", "imageRef": "https://cdn/e/sheet.png"}]
    chosen = {"B": {}, "A": {}, "C": {}, "D": {}, "E": {}}
    out = drift.people(references, chosen, {"D"}, {"A": "Ana", "B": "Bo"})
    assert [p["entityId"] for p in out] == ["A", "B", "C", "D", "E"]
    assert out[0] == {"entityId": "A", "assetId": "CHAR:A", "name": "Ana", "faceRef": FACE_A}  # the first face crop
    assert out[1]["faceRef"] == FACE_B and out[1]["name"] == "Bo"
    assert out[2] == {"entityId": "C", "assetId": "CHAR:C", "name": "C", "reason": drift.NO_FACE_CROP}
    assert out[3]["reason"] == drift.FACE_HIDDEN and "faceRef" not in out[3]
    assert out[4]["reason"] == drift.NO_FACE_CROP  # a whole sheet is not a face crop


def test_a_hidden_face_is_never_scored_even_with_a_face_crop():
    out = drift.people([ref("A", "face", FACE_A)], {"A": {}}, {"A"}, None)
    assert out == [{"entityId": "A", "assetId": "CHAR:A", "name": "A", "reason": drift.FACE_HIDDEN}]


def test_people_of_nothing():
    assert drift.people([], None, set(), None) == []
    assert drift.people(None, {}, set(), None) == []


def test_score_is_the_clipped_rounded_cosine():
    assert drift.score([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert drift.score([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert drift.score([1.0, 0.0], [-1.0, 0.0]) == 0.0  # clipped at 0
    assert drift.score([1.0, 1.0], [1.0, 0.0]) == 0.7071
    assert drift.score([1.0], [1.0, 0.0]) == 0.0  # mismatched sizes


def test_the_embedding_key_is_per_picture_and_model():
    k = drift.embedding_key(FACE_A, "m1")
    assert len(k) == 32 and k == drift.embedding_key(FACE_A, "m1")
    assert k != drift.embedding_key(FACE_B, "m1") and k != drift.embedding_key(FACE_A, "m2")


def test_scored_and_unscored_rows():
    person = {"entityId": "A", "name": "A", "faceRef": FACE_A, "reason": "stale"}
    assert drift.scored(person, 0.9, GOOD_BOX) == {"entityId": "A", "name": "A", "faceRef": FACE_A,
                                                   "status": drift.SCORED, "score": 0.9, "box": GOOD_BOX}
    assert "box" not in drift.scored(person, 0.9)
    assert drift.unscored({"entityId": "A"}, drift.CROP_FAILED) == {"entityId": "A", "status": drift.UNSCORED,
                                                                     "reason": drift.CROP_FAILED}


def test_the_record_is_tied_to_its_picture_and_lists_its_people():
    rows = [{"entityId": "A", "status": drift.SCORED, "score": 0.5}, {"entityId": "B", "status": drift.UNSCORED}]
    rec = drift.record("k1", rows, model="m", crop_model="cm", crop_prompt="v1", crop_calls=2, embed_calls=3,
                       cache_hits=1, scored_at="t")
    assert rec == {"schema": drift.SCHEMA, "imageKey": "k1", "people": rows, "castSize": 2, "model": "m",
                   "cropModel": "cm", "cropPromptVersion": "v1", "cropCalls": 2, "embedCalls": 3, "cacheHits": 1,
                   "scoredAt": "t"}
    assert isinstance(rec["people"], list)  # a merge write replaces a list whole


@pytest.mark.parametrize("frame,expected", [
    ({"imageKey": "k1", "identityScore": {"imageKey": "k1"}}, {"imageKey": "k1"}),
    ({"imageKey": "k2", "identityScore": {"imageKey": "k1"}}, None),
    ({"imageKey": "k1", "identityScore": None}, None),
    ({"imageKey": None, "identityScore": {"imageKey": None}}, None),
    ({"identityScore": {"imageKey": ""}}, None),
    ({"imageKey": "k1", "identityScore": "x"}, None),
    (None, None),
])
def test_current_is_the_score_of_the_picture_shown(frame, expected):
    assert drift.current(frame) == expected


def _frame(key, rows, size=None):
    return {"imageKey": key, "identityScore": {"imageKey": key, "people": rows,
                                               "castSize": len(rows) if size is None else size}}


def _row(entity, value=None, reason=None, name=None):
    row = {"entityId": entity, "name": name or entity}
    if value is not None:
        row.update(status=drift.SCORED, score=value)
    else:
        row.update(status=drift.UNSCORED, reason=reason)
    return row


def test_the_episode_report_numbers():
    frames = [
        ("S1", _frame("k1", [_row("A", 0.9, name="Ana")])),
        ("S2", _frame("k2", [_row("A", 0.6), _row("B", 0.8)])),
        ("S3", {"imageKey": "k3"}),  # never scored
        ("S4", {"imageKey": "k4b", "identityScore": {"imageKey": "k4", "people": [_row("A", 0.1)]}}),  # older picture
        ("S5", _frame("k5", [_row("A", 0.7), _row("B", reason=drift.NO_FACE_FOUND)])),
        ("S6", _frame("k6", [_row("B", reason=drift.CROP_FAILED), _row("C", reason=None)])),
        ("S7", None),
    ]
    frames[5][1]["identityScore"]["people"][1].pop("reason")  # a row without a reason counts as an error
    r = drift.episode_report(frames)
    assert r["frames"] == 7 and r["scoredFrames"] == 4
    assert r["noScore"] == ["S3", "S7"] and r["notCurrent"] == ["S4"]
    dist = r["distribution"]
    assert dist["count"] == 4 and dist["min"] == 0.6 and dist["max"] == 0.9
    assert dist["mean"] == 0.75 and dist["median"] == 0.75
    assert dist["p10"] == 0.6 and dist["p90"] == 0.9
    assert dist["histogram"] == [0, 0, 0, 0, 0, 0, 1, 1, 1, 1]
    assert r["solo"]["count"] == 1 and r["solo"]["min"] == 0.9
    assert r["shared"]["count"] == 3 and r["shared"]["max"] == 0.8
    assert r["unscored"] == {drift.CROP_FAILED: 1, drift.ERROR: 1, drift.NO_FACE_FOUND: 1}
    a, b, c = r["people"]
    assert a["name"] == "Ana" and [s["shotId"] for s in a["shots"]] == ["S1", "S2", "S5"]
    assert [s["castSize"] for s in a["shots"]] == [1, 2, 2]
    assert a["drift"]["firstToLast"] == -0.2
    assert a["drift"]["largestDrop"] == {"by": 0.3, "from": "S1", "to": "S2"}
    assert a["drift"]["stdev"] == 0.1247
    assert a["drift"]["summary"]["count"] == 3
    assert b["shots"] == [{"shotId": "S2", "score": 0.8, "castSize": 2}]
    assert "firstToLast" not in b["drift"] and b["unscored"] == [{"shotId": "S5", "reason": drift.NO_FACE_FOUND},
                                                                 {"shotId": "S6", "reason": drift.CROP_FAILED}]
    assert c["drift"] == {"summary": {"count": 0}} and c["shots"] == []


def test_the_report_of_nothing_and_the_histogram_edges():
    r = drift.episode_report([])
    assert r["distribution"] == {"count": 0, "histogram": [0] * 10} and r["people"] == []
    r = drift.episode_report([("S1", _frame("k", [_row("A", 1.0), _row("B", 0.0), _row("C", 0.1)], size=1))])
    assert r["distribution"]["histogram"] == [1, 1, 0, 0, 0, 0, 0, 0, 0, 1]
    assert r["solo"]["count"] == 3 and r["shared"] == {"count": 0}


def test_the_largest_drop_is_the_biggest_fall_not_the_first():
    frames = [(f"S{i}", _frame(f"k{i}", [_row("A", v)])) for i, v in enumerate([0.9, 0.85, 0.95, 0.5, 0.6])]
    d = drift.episode_report(frames)["people"][0]["drift"]
    assert d["largestDrop"] == {"by": 0.45, "from": "S2", "to": "S3"} and d["firstToLast"] == -0.3


def test_the_percentiles_of_ten_scores():
    values = [i / 10 for i in range(10)]
    summary = drift.episode_report([("S", _frame("k", [_row(str(i), v) for i, v in enumerate(values)]))])["distribution"]
    assert summary["p10"] == 0.1 and summary["p90"] == 0.8 and summary["median"] == 0.45


# --- the service, with fakes ----------------------------------------------------------------------------------------------


class Fakes:
    """A fake crop call, embedder, download and embedding cache, counting every call."""

    def __init__(self, monkeypatch, *, box=GOOD_BOX, vectors=None):
        self.crops: list[dict] = []
        self.embeds: list[bytes] = []
        self.downloads: list[str] = []
        self.cache: dict[str, dict] = {}
        self.cache_sets: list[str] = []
        self.box = box
        self.reply: dict | None = None
        self.crop_error: Exception | None = None
        self.embed_none: set[bytes] = set()
        self.download_error: set[str] = set()
        self.vectors = vectors or {}
        self.reads_fail = False
        self.sets_fail = False
        monkeypatch.setattr(service, "crop_reply", self.crop_reply)
        monkeypatch.setattr(service, "embed", self.embed)
        monkeypatch.setattr(service, "download", self.download)

    async def crop_reply(self, job, s3_prefix, name, file_name, image, api_key, stage="x"):
        self.crops.append({"prefix": s3_prefix, "name": name, "file": file_name, "stage": stage, "key": api_key,
                           "image": image})
        if self.crop_error is not None:
            raise self.crop_error
        if self.reply is not None:
            return self.reply
        return {"face": self.box, "body": [0, 0, 1000, 300], "torso": []}

    async def embed(self, image, api_key):
        self.embeds.append(image)
        if image in self.embed_none:
            return None
        return self.vectors.get(image, [1.0, 0.0, 0.0])

    async def download(self, url):
        self.downloads.append(url)
        if url in self.download_error:
            raise OSError("offline")
        return url.encode()

    def runs(self):
        fakes = self

        class Runs:
            async def get_identity_embedding(self, project_id, key):
                if fakes.reads_fail:
                    raise RuntimeError("store down")
                return copy.deepcopy(fakes.cache.get(key))

            async def set_identity_embedding(self, project_id, key, fields):
                if fakes.sets_fail:
                    raise RuntimeError("store down")
                fakes.cache_sets.append(key)
                fakes.cache[key] = copy.deepcopy(fields)

        return Runs()


@pytest.fixture
def key(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", "test-key")
    return "test-key"


async def _score(fakes, *, image=None, references=None, chosen=None, hidden=frozenset(), runs=None, image_key="k1"):
    return await service.score_frame(
        runs or fakes.runs(), object(), "p1", image_key=image_key, image_bytes=image or picture(),
        references=references if references is not None else [ref("A", "face", FACE_A), ref("B", "face", FACE_B)],
        chosen=chosen if chosen is not None else {"A": {}, "B": {}}, face_hidden=set(hidden),
        names={"A": "Ana", "B": "Bo"})


@pytest.mark.asyncio
async def test_each_person_is_scored_and_the_reference_is_embedded_once_per_picture(monkeypatch, key):
    fakes = Fakes(monkeypatch, vectors={FACE_A.encode(): [1.0, 0.0, 0.0], FACE_B.encode(): [0.0, 1.0, 0.0]})
    runs = fakes.runs()
    rec = await _score(fakes, runs=runs)
    assert [p["status"] for p in rec["people"]] == [drift.SCORED, drift.SCORED]
    assert [p["score"] for p in rec["people"]] == [1.0, 0.0]  # the drawn face embeds as A's
    assert rec["people"][0]["box"] == GOOD_BOX and rec["people"][0]["faceRef"] == FACE_A
    assert rec["imageKey"] == "k1" and rec["castSize"] == 2
    assert (rec["cropCalls"], rec["embedCalls"], rec["cacheHits"]) == (2, 4, 0)
    assert len(fakes.crops) == 2 and len(fakes.embeds) == 4 and fakes.downloads == [FACE_A, FACE_B]
    assert [c["name"] for c in fakes.crops] == ["Ana", "Bo"]
    assert {c["stage"] for c in fakes.crops} == {service.CROP_STAGE} and {c["key"] for c in fakes.crops} == {key}
    assert [c["file"] for c in fakes.crops] == ["A.json", "B.json"]
    assert fakes.crops[0]["prefix"].startswith("rc3/p1/identity-drift/")
    assert rec["model"] == "gemini-embedding-2" and rec["cropPromptVersion"] == "v1"
    assert len(fakes.cache_sets) == 2
    cached = fakes.cache[drift.embedding_key(FACE_A, "gemini-embedding-2")]
    assert cached["faceRef"] == FACE_A and cached["dims"] == 3 and cached["vector"] == [1.0, 0.0, 0.0]
    assert len(cached["sha256"]) == 64

    # The next frame with the same crops: a cache hit per picture, no download, one embedding per drawn face.
    rec2 = await _score(fakes, runs=runs, image_key="k2")
    assert (rec2["cropCalls"], rec2["embedCalls"], rec2["cacheHits"]) == (2, 2, 2)
    assert len(fakes.embeds) == 6 and fakes.downloads == [FACE_A, FACE_B] and len(fakes.cache_sets) == 2
    assert [p["score"] for p in rec2["people"]] == [1.0, 0.0]


@pytest.mark.asyncio
async def test_the_drawn_face_is_cut_from_the_box(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    image = picture(400, 300)
    await _score(fakes, image=image, references=[ref("A", "face", FACE_A)], chosen={"A": {}})
    assert fakes.crops[0]["image"] == image
    assert fakes.embeds[0] == rc3_identity.cut(image, GOOD_BOX)


@pytest.mark.asyncio
async def test_two_people_sent_the_same_crop_picture_embed_it_once(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    rec = await _score(fakes, references=[ref("A", "face", FACE_A), ref("B", "face", FACE_A)])
    assert (rec["embedCalls"], rec["cacheHits"]) == (3, 1) and fakes.downloads == [FACE_A]


@pytest.mark.asyncio
async def test_a_cached_entry_for_another_picture_is_not_used(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    fakes.cache[drift.embedding_key(FACE_A, "gemini-embedding-2")] = {"faceRef": "other", "vector": [0.0, 1.0, 0.0]}
    rec = await _score(fakes, references=[ref("A", "face", FACE_A)], chosen={"A": {}})
    assert rec["people"][0]["score"] == 1.0 and rec["cacheHits"] == 0 and fakes.downloads == [FACE_A]


@pytest.mark.asyncio
async def test_an_empty_cached_vector_is_a_miss(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    fakes.cache[drift.embedding_key(FACE_A, "gemini-embedding-2")] = {"faceRef": FACE_A, "vector": []}
    rec = await _score(fakes, references=[ref("A", "face", FACE_A)], chosen={"A": {}})
    assert rec["cacheHits"] == 0 and fakes.downloads == [FACE_A]


@pytest.mark.asyncio
async def test_a_cache_that_cannot_be_read_or_written_still_scores(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    fakes.reads_fail = fakes.sets_fail = True
    rec = await _score(fakes)
    assert [p["status"] for p in rec["people"]] == [drift.SCORED, drift.SCORED] and fakes.cache == {}


@pytest.mark.asyncio
async def test_no_key_scores_nobody_and_calls_nothing(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    fakes = Fakes(monkeypatch)
    rec = await _score(fakes, chosen={"A": {}, "B": {}, "H": {}}, hidden={"H"})
    assert [(p["entityId"], p["reason"]) for p in rec["people"]] == [
        ("A", drift.NO_API_KEY), ("B", drift.NO_API_KEY), ("H", drift.FACE_HIDDEN)]
    assert fakes.crops == fakes.embeds == fakes.downloads == []
    assert (rec["cropCalls"], rec["embedCalls"]) == (0, 0)


@pytest.mark.asyncio
async def test_nobody_to_score_reads_nothing(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    rec = await _score(fakes, image=b"not a picture", references=[], chosen={"A": {}})
    assert rec["people"] == [{"entityId": "A", "assetId": "CHAR:A", "name": "Ana", "status": drift.UNSCORED,
                              "reason": drift.NO_FACE_CROP}]
    assert fakes.crops == fakes.embeds == []


@pytest.mark.asyncio
async def test_a_failed_crop_call_is_unscored(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    monkeypatch.setattr(service, "crop_reply", _none)
    rec = await _score(fakes)
    assert {p["reason"] for p in rec["people"]} == {drift.CROP_FAILED} and fakes.embeds == []
    assert rec["cropCalls"] == 2


async def _none(*a, **k):
    return None


@pytest.mark.asyncio
@pytest.mark.parametrize("box", [None, [], [0, 0, 10, 10], [100, 100, 400, 900], [500, 100, 400, 400], "x"])
async def test_no_face_in_the_frame_is_unscored_and_nothing_is_embedded(monkeypatch, key, box):
    fakes = Fakes(monkeypatch, box=box)
    rec = await _score(fakes)
    assert {p["reason"] for p in rec["people"]} == {drift.NO_FACE_FOUND}
    assert fakes.embeds == [] and fakes.downloads == []


@pytest.mark.asyncio
async def test_a_drawn_face_that_cannot_be_embedded_is_unscored(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    image = picture()
    fakes.embed_none.add(rc3_identity.cut(image, GOOD_BOX))
    rec = await _score(fakes, image=image)
    assert {p["reason"] for p in rec["people"]} == {drift.EMBED_FAILED} and fakes.downloads == []


@pytest.mark.asyncio
async def test_an_unreadable_reference_is_unscored(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    fakes.download_error.add(FACE_A)
    rec = await _score(fakes)
    assert [p.get("reason") for p in rec["people"]] == [drift.REFERENCE_UNREADABLE, None]
    assert rec["people"][1]["status"] == drift.SCORED


@pytest.mark.asyncio
async def test_a_reference_that_cannot_be_embedded_is_unscored_and_not_cached(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    fakes.embed_none.add(FACE_A.encode())
    rec = await _score(fakes, references=[ref("A", "face", FACE_A)], chosen={"A": {}})
    assert rec["people"][0]["reason"] == drift.REFERENCE_EMBED_FAILED and fakes.cache == {}
    assert rec["embedCalls"] == 2


@pytest.mark.asyncio
async def test_one_persons_fault_is_that_persons_record(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    calls = []

    async def crop(job, prefix, name, file_name, image, api_key, stage="x"):
        calls.append(name)
        if name == "Ana":
            raise RuntimeError("boom")
        return {"face": GOOD_BOX}

    monkeypatch.setattr(service, "crop_reply", crop)
    rec = await _score(fakes)
    assert [(p["entityId"], p["status"], p.get("reason")) for p in rec["people"]] == [
        ("A", drift.UNSCORED, drift.ERROR), ("B", drift.SCORED, None)]
    assert calls == ["Ana", "Bo"]


@pytest.mark.asyncio
async def test_a_fault_before_anyone_is_scored_records_everyone_as_error(monkeypatch, key):
    fakes = Fakes(monkeypatch)

    def broken(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(service.drift, "people", broken)
    rec = await _score(fakes)
    assert [(p["entityId"], p["name"], p["reason"]) for p in rec["people"]] == [
        ("A", "Ana", drift.ERROR), ("B", "Bo", drift.ERROR)]
    assert rec["people"][0]["assetId"] == "CHAR:A" and fakes.crops == []


@pytest.mark.asyncio
async def test_an_unreadable_picture_records_everyone_as_error(monkeypatch, key):
    fakes = Fakes(monkeypatch)
    rec = await _score(fakes, image=b"not a picture")
    assert {p["reason"] for p in rec["people"]} == {drift.ERROR} and fakes.crops == []


@pytest.mark.asyncio
async def test_the_shared_crop_call_is_the_sheet_crops_own(monkeypatch):
    """``crop_reply`` asks the identity crop prompt, recorded and booked through ``call_stage`` (faked here)."""
    from app.services import rc3_identity_assets as assets
    from app.workers.handlers import rc3_calls

    seen = []

    async def call_stage(recorder, **kw):
        seen.append((recorder.s3_prefix, recorder.job, kw))
        if len(seen) == 1:
            raise RuntimeError("malformed box")
        return {"face": GOOD_BOX}

    monkeypatch.setattr(rc3_calls, "call_stage", call_stage)
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda name: f"provider:{name}")
    job = object()
    reply = await assets.crop_reply(job, "rc3/p/x", "Ana", "A.json", b"img", "k", stage=service.CROP_STAGE)
    assert reply == {"face": GOOD_BOX} and len(seen) == assets.CROP_ATTEMPTS
    prefix, booked_job, kw = seen[0]
    assert prefix == "rc3/p/x" and booked_job is job
    assert kw["template"].id == "rc3_identity_crop" and kw["stage"] == service.CROP_STAGE
    assert kw["payload"] == {"name": "Ana"} and kw["file_name"] == "A.json" and kw["api_key"] == "k"
    assert kw["schema_name"] == "identity_crop" and kw["provider"] == "provider:gemini"
    assert kw["media"][0][0] == b"img"


@pytest.mark.asyncio
async def test_the_shared_crop_call_gives_none_when_every_attempt_fails(monkeypatch):
    from app.services import rc3_identity_assets as assets
    from app.workers.handlers import rc3_calls

    attempts = []

    async def call_stage(recorder, **kw):
        attempts.append(kw["stage"])
        raise RuntimeError("down")

    monkeypatch.setattr(rc3_calls, "call_stage", call_stage)
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda name: name)
    assert await assets.crop_reply(object(), "p", "n", "f.json", b"i", "k") is None
    assert attempts == ["rc3_identity_crop"] * assets.CROP_ATTEMPTS  # the sheet crops' stage by default


# --- the keyframe handler, end to end (the fact gate's offline harness, CC-2's approved crops) ------------------------------


from tests import test_rc4_fact_gate_step6 as _step6  # noqa: E402

registered = _step6.registered  # the shared fixture (bound by name, so pytest finds it here)


async def _keyframe(monkeypatch, fakes_box: dict, *, drift_on=True, identity_on=True, prepare=None):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests import test_rc4_cc2_handlers as cc2

    def extra(state, box):
        monkeypatch.setattr(handler.settings, "rc4_identity_drift_enabled", drift_on)
        if not identity_on:
            monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", False)
        fakes = Fakes(monkeypatch, box=WIDE_FACE)
        state.runs.get_identity_embedding = fakes.runs().get_identity_embedding
        state.runs.set_identity_embedding = fakes.runs().set_identity_embedding
        fakes_box["fakes"] = fakes
        if prepare:
            prepare(state)

    state, result, _paid, cut_calls, _box = await cc2.keyframe(monkeypatch, cc2.a_pin, extra=extra)
    return state, result, fakes_box["fakes"], cut_calls


@pytest.mark.asyncio
async def test_the_keyframe_records_each_persons_identity_score(monkeypatch, registered, key):
    from tests import test_rc4_cc2_handlers as cc2

    box: dict = {}
    state, result, fakes, cut_calls = await _keyframe(monkeypatch, box)
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    rec = frame[drift.FIELD]
    assert rec["schema"] == drift.SCHEMA and rec["imageKey"] == frame["imageKey"] and drift.current(frame) is rec
    scored = [p for p in rec["people"] if p["status"] == drift.SCORED]
    assert scored and {p["faceRef"] for p in scored} == {cc2.FACE}
    assert all(p["score"] == 1.0 for p in scored)
    assert rec["cropCalls"] == len(scored) == len(fakes.crops)
    assert fakes.downloads == [cc2.FACE]  # the approved face crop, embedded once (cached for the others)
    assert len(fakes.embeds) == len(scored) + 1 and rec["cacheHits"] == len(scored) - 1
    assert len(state.provider.requests) == 1 and cut_calls == []  # nothing else is drawn or cut
    # the done write cleared the previous score first, the score write came after it
    writes = [w for w in state.runs.writes if drift.FIELD in w]
    assert [w[drift.FIELD] is None for w in writes] == [True, False]
    assert writes[0].get("status") == "done"
    assert state.queue.failures == []


@pytest.mark.asyncio
async def test_off_the_keyframe_calls_nothing_and_writes_no_score(monkeypatch, registered, key):
    box: dict = {}
    state, result, fakes, _cut = await _keyframe(monkeypatch, box, drift_on=False)
    assert result["status"] == "completed", state.queue.failures
    assert fakes.crops == fakes.embeds == fakes.downloads == fakes.cache_sets == []
    assert all(drift.FIELD not in w for w in state.runs.writes)
    assert drift.FIELD not in state.runs.frame


@pytest.mark.asyncio
async def test_without_the_identity_crops_the_switch_does_nothing(monkeypatch, registered, key):
    box: dict = {}
    state, result, fakes, _cut = await _keyframe(monkeypatch, box, identity_on=False)
    assert result["status"] == "completed", state.queue.failures
    assert fakes.crops == fakes.embeds == fakes.downloads == []
    assert all(drift.FIELD not in w for w in state.runs.writes)


@pytest.mark.asyncio
async def test_a_scoring_fault_never_fails_the_keyframe(monkeypatch, registered, key):
    from app.services import rc4_identity_drift as drift_service

    async def broken(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(drift_service, "score_frame", broken)
    box: dict = {}
    state, result, _fakes, _cut = await _keyframe(monkeypatch, box)
    assert result["status"] == "completed" and state.queue.failures == []
    assert state.runs.frame["status"] == "done" and state.runs.frame[drift.FIELD] is None


@pytest.mark.asyncio
async def test_a_crop_call_that_fails_records_unscored_and_the_keyframe_completes(monkeypatch, registered, key):
    box: dict = {}

    def prepare(state):
        box["fakes"].crop_error = RuntimeError("provider down")

    state, result, fakes, _cut = await _keyframe(monkeypatch, box, prepare=prepare)
    assert result["status"] == "completed" and state.queue.failures == []
    rec = state.runs.frame[drift.FIELD]
    assert rec["people"] and {p["status"] for p in rec["people"]} == {drift.UNSCORED}
    assert {p["reason"] for p in rec["people"] if p.get("faceRef")} == {drift.ERROR}
    assert fakes.embeds == []


@pytest.mark.asyncio
async def test_a_frame_sent_back_for_a_redraw_is_not_scored(monkeypatch, registered, key):
    from app.workers.handlers import rc3_frame_generation as handler

    async def redraw(*a, **k):
        return True

    box: dict = {}

    def prepare(state):
        monkeypatch.setattr(handler, "_check_frame", redraw)
        monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", True)
        monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", True)
        state.runs.frame[drift.FIELD] = {"imageKey": "older", "people": []}

    state, result, fakes, _cut = await _keyframe(monkeypatch, box, prepare=prepare)
    assert result["status"] == "completed"
    assert fakes.crops == fakes.embeds == []
    assert state.runs.frame[drift.FIELD] is None  # the older picture's score is not left on the frame


@pytest.mark.asyncio
async def test_a_redraw_replaces_the_older_pictures_score(monkeypatch, registered, key):
    box: dict = {}

    def prepare(state):
        state.runs.frame[drift.FIELD] = {"imageKey": "older", "people": [{"entityId": "GONE"}], "extra": 1}

    state, result, _fakes, _cut = await _keyframe(monkeypatch, box, prepare=prepare)
    rec = state.runs.frame[drift.FIELD]
    assert rec["imageKey"] == state.runs.frame["imageKey"] and "extra" not in rec
    assert "GONE" not in {p["entityId"] for p in rec["people"]}


# --- the report script ---------------------------------------------------------------------------------------------------


def test_the_report_script_reads_frames_from_a_file_and_writes_json(tmp_path, capsys):
    from scripts import rc3_identity_drift_report as script

    frames = [{"shotId": "S1", **_frame("k1", [_row("A", 0.9, name="Ana")])},
              {"shotId": "S2", **_frame("k2", [_row("A", 0.6), _row("B", 0.8)])},
              {"shotId": "S3", **_frame("k3", [_row("A", reason=drift.NO_FACE_FOUND)])},
              {"shotId": "S4", "imageKey": "k4"}]
    source, out = tmp_path / "frames.json", tmp_path / "report.json"
    source.write_text(json.dumps(frames))
    assert script.main(["--frames", str(source), "--json", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report == drift.episode_report([(f["shotId"], f) for f in frames])
    text = capsys.readouterr().out
    assert "shadow: it records and never gates" in text
    assert "Frames: 4, scored 3, no score 1, score of an older picture 0" in text
    assert "Ana (A)" in text and "S2: 0.600 (shared)" in text and "S1: 0.900\n" in text
    assert "first to last -0.300; largest drop +0.300 from S1 to S2; spread (stdev) 0.150" in text
    assert "S3: not scored (no_face_in_frame)" in text and "Not scored: no_face_in_frame 1" in text
    assert "Shared frames (the face may be another person's): 2 scores" in text


def test_the_report_text_of_an_empty_episode():
    from scripts import rc3_identity_drift_report as script

    text = script.text_of(drift.episode_report([]))
    assert "All: no scores" in text and "Not scored" not in text


def test_the_report_script_needs_frames_or_the_ids(capsys):
    from scripts import rc3_identity_drift_report as script

    with pytest.raises(SystemExit):
        script.main(["--project", "p"])
    assert "give --frames" in capsys.readouterr().err


def test_the_report_script_refuses_a_file_that_is_not_a_list(tmp_path):
    from scripts import rc3_identity_drift_report as script

    source = tmp_path / "frames.json"
    source.write_text("{}")
    with pytest.raises(SystemExit):
        script.main(["--frames", str(source)])


def test_the_report_script_reads_the_storyboard_read_only(monkeypatch, capsys):
    from app.services import firestore
    from scripts import rc3_identity_drift_report as script

    asked = []

    class Runs:
        async def list_frames(self, *ids):
            asked.append(ids)
            return [{"shotId": "S1", **_frame("k1", [_row("A", 0.5)])}]

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Runs())
    assert script.main(["--project", "p", "--run", "r", "--direction", "d", "--storyboard", "s"]) == 0
    assert asked == [("p", "r", "d", "s")] and "A (A)" in capsys.readouterr().out
