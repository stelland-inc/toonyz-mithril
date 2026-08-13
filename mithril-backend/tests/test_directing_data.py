"""Directing-data schema + service (#779, epic #778).

Covers the four rules that make this data usable as a measurement baseline, since
none of them are visible from the field list alone:

- `ai_drafts` is write-once
- `NO_PATTERN` is a real row id; `pattern_id = None` means unlabeled
- holdout rows are excluded from listing by default
- `reference_log` never stores source video/frames or links to them
"""

import pytest
from google.api_core import exceptions as google_exceptions
from pydantic import ValidationError

from app.models.directing_data import (
    NO_PATTERN_ID,
    REASON_CODE_PAIR_CODES,
    AdaptationLog,
    DirectingLog,
    DirectingPattern,
    Emotion,
    PatternStatus,
    ReasonCode,
    ReferenceLog,
    make_no_pattern_record,
)
from app.services.directing_data import DirectingDataService, DraftAlreadyExistsError

# ---------------------------------------------------------------------------
# Fake Firestore
# ---------------------------------------------------------------------------


class _FakeSnapshot:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return self._data


class _FakeDocRef:
    def __init__(self, store: dict, key: tuple[str, str]):
        self.store = store
        self.key = key

    async def set(self, data, merge=False):  # noqa: ARG002 - mirrors the real signature
        if merge and self.key in self.store:
            self.store[self.key] = {**self.store[self.key], **data}
        else:
            self.store[self.key] = dict(data)

    async def create(self, data):
        if self.key in self.store:
            raise google_exceptions.AlreadyExists(f"{self.key} exists")
        self.store[self.key] = dict(data)

    async def update(self, data):
        if self.key not in self.store:
            raise google_exceptions.NotFound(f"{self.key} missing")
        self.store[self.key].update(data)

    async def get(self):
        return _FakeSnapshot(self.store.get(self.key))


class _FakeQuery:
    def __init__(self, store: dict, collection: str):
        self.store = store
        self.collection = collection
        self.filters: list[tuple[str, str, object]] = []

    def where(self, field, op, value):
        clone = _FakeQuery(self.store, self.collection)
        clone.filters = [*self.filters, (field, op, value)]
        return clone

    def order_by(self, field, direction=None):  # noqa: ARG002 - ordering isn't asserted
        return self

    def limit(self, count):  # noqa: ARG002
        return self

    async def get(self):
        rows = [
            data
            for (coll, _doc_id), data in self.store.items()
            if coll == self.collection
        ]
        for field, op, value in self.filters:
            assert op == "==", f"unexpected operator {op}"
            rows = [r for r in rows if r.get(field) == value]
        return [_FakeSnapshot(r) for r in rows]


class _FakeDb:
    def __init__(self, store: dict):
        self.store = store

    def collection(self, name: str):
        query = _FakeQuery(self.store, name)
        query.document = lambda doc_id: _FakeDocRef(self.store, (name, doc_id))  # type: ignore[attr-defined]
        return query


@pytest.fixture
def service(monkeypatch) -> DirectingDataService:
    store: dict = {}
    monkeypatch.setattr(
        "app.services.directing_data.get_db", lambda: _FakeDb(store), raising=True
    )
    svc = DirectingDataService()
    svc.store = store  # type: ignore[attr-defined]
    return svc


def _log(**overrides) -> DirectingLog:
    base = dict(
        id="dl-1",
        episode="EP01",
        cut_no=1,
        scene_desc="protagonist turns away from the door",
        emotion=Emotion.TENSION,
    )
    return DirectingLog(**{**base, **overrides})


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


def test_reason_code_has_the_eight_work_order_values():
    assert {c.value for c in ReasonCode} == {
        "scene_deletion",
        "stronger_opening",
        "order_change",
        "emotion_emphasis",
        "character_correction",
        "content_not_in_original",
        "ending_treatment",
        "length_adjustment",
    }


def test_every_reason_code_maps_to_a_frontend_pair_code():
    # The adaptation-pair capture (#736) records the same taxonomy under short
    # codes; an unmapped value would make the two datasets uncountable together.
    assert set(REASON_CODE_PAIR_CODES) == set(ReasonCode)
    assert len(set(REASON_CODE_PAIR_CODES.values())) == 8


def test_emotion_parse_falls_back_to_other_instead_of_dropping_a_row():
    assert Emotion.parse("Tension ") is Emotion.TENSION
    assert Emotion.parse("wistful") is Emotion.OTHER
    assert Emotion.parse(None) is Emotion.OTHER


# ---------------------------------------------------------------------------
# reference_log — text annotation only
# ---------------------------------------------------------------------------


def test_reference_log_rejects_links_to_source_media():
    for bad in ("https://cdn.example.com/cut.mp4", "s3://bucket/frame.png", "data:image/png;base64,AA"):
        with pytest.raises(ValidationError):
            ReferenceLog(
                id="r1",
                title="Reference Work",
                timecode="00:12:31",
                scene_desc="slow push-in on an empty chair",
                emotion=Emotion.SADNESS,
                cut_length=3.5,
                technique_note=bad,
            )


def test_reference_log_keeps_title_and_timecode_as_the_whole_provenance():
    entry = ReferenceLog(
        id="r1",
        title="Reference Work",
        timecode="00:12:31",
        scene_desc="slow push-in on an empty chair",
        emotion=Emotion.SADNESS,
        cut_length=3.5,
        technique_note="hold two beats past the exit",
        pattern_name="empty_frame_hold",
    )
    assert entry.timecode == "00:12:31"
    with pytest.raises(ValidationError):
        ReferenceLog(
            id="r2",
            title="Reference Work",
            timecode="00:12:31",
            scene_desc="x",
            emotion=Emotion.SADNESS,
            cut_length=-1,
        )


# ---------------------------------------------------------------------------
# NO_PATTERN vs null
# ---------------------------------------------------------------------------


def test_no_pattern_is_a_confirmed_real_row():
    record = make_no_pattern_record()
    assert record.id == NO_PATTERN_ID
    assert record.status is PatternStatus.CONFIRMED


@pytest.mark.asyncio
async def test_ensure_no_pattern_is_idempotent_and_never_rewrites(service):
    first = await service.ensure_no_pattern()
    stored = dict(service.store[(service.DIRECTING_PATTERN, NO_PATTERN_ID)])
    stored_desc = "curated by the director"
    service.store[(service.DIRECTING_PATTERN, NO_PATTERN_ID)]["description"] = stored_desc

    second = await service.ensure_no_pattern()

    assert first.id == second.id == NO_PATTERN_ID
    assert service.store[(service.DIRECTING_PATTERN, NO_PATTERN_ID)]["description"] == stored_desc
    assert stored["created_at"] is not None


def test_null_pattern_id_means_unlabeled_not_no_pattern():
    unlabeled = _log()
    reviewed = _log(id="dl-2", pattern_id=NO_PATTERN_ID)
    assert unlabeled.pattern_id is None and not unlabeled.is_labeled
    assert reviewed.is_labeled


def test_empty_string_is_not_a_third_pattern_state():
    with pytest.raises(ValidationError):
        _log(pattern_id="  ")


def test_pre_confirmation_rows_reference_patterns_by_name():
    # Constraint 4: before the Day-4 confirmation the annotators only have names.
    row = _log(pattern_name="empty_frame_hold", pattern_2nd="reaction_before_cause")
    assert row.pattern_id is None
    assert row.is_labeled


@pytest.mark.asyncio
async def test_set_pattern_id_migrates_a_name_reference_to_an_fk(service):
    await service.create_directing_log(_log(pattern_name="empty_frame_hold"))
    await service.set_pattern_id("dl-1", "p-empty-frame-hold")

    row = await service.get_directing_log("dl-1")
    assert row.pattern_id == "p-empty-frame-hold"
    # The name stays as the provenance of the migration.
    assert row.pattern_name == "empty_frame_hold"
    assert row.updated_at is not None


# ---------------------------------------------------------------------------
# ai_drafts — write-once
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ai_draft_is_write_once(service):
    draft = await service.create_ai_draft("ad-1", "the AI draft text", draft_id="d-1")
    assert draft.draft_content == "the AI draft text"

    with pytest.raises(DraftAlreadyExistsError):
        await service.create_ai_draft("ad-1", "a revised version", draft_id="d-1")

    stored = await service.get_ai_draft("d-1")
    assert stored.draft_content == "the AI draft text"


@pytest.mark.asyncio
async def test_adaptation_log_requires_the_frozen_draft_to_exist(service):
    entry = AdaptationLog(
        id="al-1",
        episode_cluster="EP01-03",
        axis_scene="rooftop confrontation",
        ai_draft_id="missing",
        director_revision="cut the rooftop, open on the aftermath",
        reason_code=ReasonCode.STRONGER_OPENING,
    )
    with pytest.raises(ValueError):
        await service.create_adaptation_log(entry)

    await service.create_ai_draft("al-1", "draft", draft_id="missing")
    saved = await service.create_adaptation_log(entry)
    assert saved.reason_code is ReasonCode.STRONGER_OPENING


# ---------------------------------------------------------------------------
# holdout isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_holdout_rows_are_invisible_to_the_default_listing(service):
    await service.create_directing_log(_log(id="tune-1", is_holdout=False))
    await service.create_directing_log(_log(id="hold-1", is_holdout=True))

    tuning = await service.list_directing_logs()
    assert [r.id for r in tuning] == ["tune-1"]

    measurement = await service.list_directing_logs(holdout_only=True)
    assert [r.id for r in measurement] == ["hold-1"]

    everything = await service.list_directing_logs(include_holdout=True)
    assert {r.id for r in everything} == {"tune-1", "hold-1"}


@pytest.mark.asyncio
async def test_listing_filters_by_episode(service):
    await service.create_directing_log(_log(id="a", episode="EP01"))
    await service.create_directing_log(_log(id="b", episode="EP02"))
    rows = await service.list_directing_logs(episode="EP02")
    assert [r.id for r in rows] == ["b"]


# ---------------------------------------------------------------------------
# round trips
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reference_and_pattern_round_trip(service):
    await service.create_reference_log(
        ReferenceLog(
            id="r1",
            title="Reference Work",
            timecode="00:12:31",
            scene_desc="slow push-in on an empty chair",
            emotion=Emotion.SADNESS,
            cut_length=3.5,
            pattern_name="empty_frame_hold",
        )
    )
    await service.create_directing_pattern(
        DirectingPattern(
            id="p1",
            pattern_name="empty_frame_hold",
            emotion=Emotion.SADNESS,
            description="hold on the vacated frame past the exit",
            ref_count=1,
            status=PatternStatus.CONFIRMED,
        )
    )

    refs = await service.list_reference_logs(pattern_name="empty_frame_hold")
    assert [r.id for r in refs] == ["r1"]
    confirmed = await service.list_directing_patterns(status=PatternStatus.CONFIRMED)
    assert [p.id for p in confirmed] == ["p1"]
    assert (await service.get_reference_log("r1")).emotion is Emotion.SADNESS
    assert (await service.get_reference_log("nope")) is None
