"""#1120: frame approval with reasons, and the doubles-only lookup the gate and the page share.

Synthetic docs on fake stores; no provider and no Firestore.
"""

from types import SimpleNamespace

import pytest

from app.core import rc3_video
from app.services import rc3_places as places
from app.services.firestore import Rc3RunService

# --- the doubles-only lookup (D16, R10) -----------------------------------------------------------------------------


def _check(ref, people, doubled=True):
    return {"imageRef": ref, "people": people, "duplicates": [{"element": "window"}] if doubled else [],
            "status": "fail"}


class Query:
    def __init__(self, checks, asked, wanted=None):
        self.checks, self.asked, self.wanted = checks, asked, wanted

    def where(self, *, filter):
        assert (filter.field_path, filter.op_string) == ("imageRef", "in")
        self.asked.append(list(filter.value))
        return Query(self.checks, self.asked, filter.value)

    async def get(self):
        return [SimpleNamespace(to_dict=lambda c=c: dict(c)) for c in self.checks if c["imageRef"] in self.wanted]


class Checks(Rc3RunService):
    """The real query method over a fake collection."""

    def __init__(self, *checks, error=None):
        self.checks, self.asked, self.error = checks, [], error

    def _people_checks(self, project_id):
        if self.error:
            raise self.error
        return Query(self.checks, self.asked)


def _frame(*refs, check="fail"):
    return {"envTrace": {"backgrounds": [{"picture": {"imageRef": r, "peopleCheck": check}} for r in refs]}}


@pytest.fixture
def warn(monkeypatch):
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: True)


@pytest.mark.asyncio
async def test_an_image_is_doubles_only_when_every_check_of_it_found_no_people(warn):
    runs = Checks(_check("a", 0), _check("a", 0), _check("b", 0), _check("b", 3))
    found = await places.doubles_only_images(runs, "p", [_frame("a"), _frame("b", "c")])
    assert found == {"a"}  # b has people in one check; c has no check


@pytest.mark.asyncio
async def test_two_frames_on_one_image_make_one_query(warn):
    runs = Checks(_check("a", 0))
    assert await places.doubles_only_images(runs, "p", [_frame("a"), _frame("a")]) == {"a"}
    assert runs.asked == [["a"]]


@pytest.mark.asyncio
async def test_31_images_make_two_queries(warn):
    refs = [f"i{n}" for n in range(31)]
    runs = Checks(*[_check(r, 0) for r in refs])
    assert await places.doubles_only_images(runs, "p", [_frame(*refs)]) == set(refs)
    assert [len(chunk) for chunk in runs.asked] == [30, 1]


@pytest.mark.asyncio
async def test_a_read_error_keeps_every_reason(warn):
    assert await places.doubles_only_images(Checks(error=RuntimeError("down")), "p", [_frame("a")]) == frozenset()


@pytest.mark.asyncio
async def test_nothing_is_read_when_nothing_failed_or_the_gate_is_off(monkeypatch):
    runs = Checks(error=AssertionError("read"))
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: True)
    assert await places.doubles_only_images(runs, "p", [_frame("a", check="pass"), {}, {"envTrace": None}]) == set()
    monkeypatch.setattr(places.rc3_video, "_warn_gate", lambda: False)
    assert await places.doubles_only_images(runs, "p", [_frame("a")]) == set()


# --- the gate reads the same set (R2, R10) --------------------------------------------------------------------------


@pytest.mark.parametrize("acknowledged, doubles_only, admitted", [
    ([], frozenset(), False),
    ([], frozenset({"a"}), True),
    (["BACKGROUND_PEOPLE_CHECK_FAILED"], frozenset(), True),
])
def test_frame_approved_holds_a_review_reason_until_it_is_acknowledged(monkeypatch, acknowledged, doubles_only,
                                                                       admitted):
    monkeypatch.setattr(rc3_video, "_acceptance_gate", lambda: (True, False))
    monkeypatch.setattr(rc3_video, "_warn_gate", lambda: True)
    monkeypatch.setattr(rc3_video, "_director_approved", lambda *args: True)
    frame = {**_frame("a"), "status": "done", "imageKey": "k1"}
    frame["envTrace"]["warnings"] = ["BACKGROUND_PEOPLE_CHECK_FAILED"]
    frame["approval"] = {"imageKey": "k1", "acknowledgedReasons": acknowledged}
    assert rc3_video.frame_approved(frame, {}, doubles_only=doubles_only) is admitted
