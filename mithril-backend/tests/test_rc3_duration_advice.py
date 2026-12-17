"""Production overhaul 12-18: the optional video-length suggestion (``app/core/rc3_duration_advice.py``) and its routes
(``app/api/routes/rc3_duration_advice.py``).

Every script here is invented. The M-7 case (a 30 s target for a script of 38 beats and 12 short lines, which the
Direction model said needs 45–52 s) is rebuilt from invented text of a similar size; the tests assert that the range
covers the need, not the trial's numbers. Offline and $0: the run store is an in-memory fake, no model is called.
"""

from __future__ import annotations

import copy
import math

import pytest
from fastapi import HTTPException

from app.api import deps
from app.api.rc3_gate import RC3_ROUTERS
from app.api.routes import rc3_duration_advice as route
from app.core import rc3_duration
from app.core import rc3_duration_advice as advice_core

USER = deps.CurrentUser(uid="u-owner", name="PD", email="pd@example.com")

# Invented lines: 7 Hangul syllables each (about 1.3 s spoken).
KO_LINES = [
    "오늘은 꼭 말할게", "문을 닫지 마세요", "어디 가는 거예요", "잠깐만 기다려줘", "그건 내 잘못이야", "이제 돌아가야 해",
    "약속은 지켜야지", "너무 늦었잖아요", "다시 해볼 거예요", "괜찮다고 했잖아", "우리 같이 갈까요", "고마워 정말로요",
]


def _beat(beat_id, kind, text, actors=("C_A",)):
    return {
        "beat_id": beat_id, "kind": kind, "actor_refs": list(actors), "text": text,
        "delivery": "spoken" if kind == "dialogue" else "visual", "source_refs": ["P1"], "event_refs": [],
    }


def _scene(scene_id, beats):
    return {"scene_id": scene_id, "location_ref": "L_ROOM", "time_context": "밤", "purpose": "만남",
            "estimated_duration_sec": 10, "beats": beats}


def m7_like_script():
    """38 beats in two scenes: 12 lines, 18 actions, 8 reactions (the M-7 script's size, invented text)."""
    flat = []
    for i in range(12):
        flat += ["dialogue", "action", "reaction" if i < 8 else "action"]
    flat += ["action", "action"]
    lines = iter(KO_LINES)
    beats = []
    for i, kind in enumerate(flat[:38]):
        text = next(lines) if kind == "dialogue" else ("그가 천천히 문 쪽으로 걸어간다" if kind == "action" else "그녀가 놀란다")
        beats.append(_beat(f"B{i + 1:02d}", kind, text))
    return {"scenes": [_scene("S01", beats[:19]), _scene("S02", beats[19:])]}


def short_script():
    return {"scenes": [_scene("S01", [
        _beat("B01", "action", "그가 창문을 연다"),
        _beat("B02", "dialogue", "바람이 좋네"),
        _beat("B03", "reaction", "그녀가 웃는다"),
    ])]}


def talky_script(lines=14, words_per_line=0):
    """A dialogue-heavy script: ``lines`` long Korean lines (about 20 syllables each), or English lines when
    ``words_per_line`` is set."""
    beats = []
    for i in range(lines):
        text = ("word " * words_per_line).strip() if words_per_line else "나는 그날 밤 네가 왜 떠났는지 아직도 모르겠어"
        beats.append(_beat(f"B{2 * i + 1:02d}", "dialogue", text))
        beats.append(_beat(f"B{2 * i + 2:02d}", "reaction", "상대가 고개를 숙인다"))
    return {"scenes": [_scene("S01", beats)]}


def direction_doc(script, issues=(), shots_per_beat=False):
    beat_ids = [b["beat_id"] for s in script["scenes"] for b in s["beats"]]
    if shots_per_beat:
        shots = [{"shot_id": f"SH{i:02d}", "scene_id": "S01", "primary_beat_ids": [b]} for i, b in enumerate(beat_ids)]
    else:
        shots = [{"shot_id": f"SH{i:02d}", "scene_id": "S01", "primary_beat_ids": beat_ids[i::6]} for i in range(6)]
    return {"status": "review", "direction": {"shots": shots}, "issues": list(issues), "checkErrors": []}


M7_ISSUE = {
    "code": "SHOT_BUDGET_DURATION_CONFLICT", "path": "/payload/shots",
    "message": "The approved script needs about 52 s (38 beats, 12 lines) but the target is 30 s; suggest 45–52 s.",
    "repair_owner": "02_adaptation",
}


# --- the estimate -----------------------------------------------------------------------------------------------------


def test_uses_the_planners_speech_rates():
    line = {"kind": "dialogue", "text": "오늘은 꼭 말할게"}
    assert advice_core.beat_sec(line) == pytest.approx(7 / rc3_duration.SYLLABLES_PER_SEC + advice_core.LINE_GAP_SEC, abs=0.01)
    english = {"kind": "dialogue", "text": "I will come back tomorrow"}
    assert advice_core.beat_sec(english) == pytest.approx(5 / rc3_duration.WORDS_PER_SEC + advice_core.LINE_GAP_SEC, abs=0.01)
    assert advice_core.beat_sec({"kind": "action", "text": "x"}) == advice_core.ACTION_SEC
    assert advice_core.beat_sec({"kind": "reaction", "text": "x"}) == advice_core.REACTION_SEC


def test_long_dialogue_heavy_script_for_30_seconds_gets_advice():
    advice = advice_core.advise(talky_script(), 30)
    assert advice is not None
    assert advice["basis"] == "estimate" and advice["confidence"] == "medium"
    assert advice["suggestedLowSec"] > 30 + rc3_duration.tolerance(30)
    assert advice["suggestedLowSec"] <= advice["recommendedSec"] <= advice["suggestedHighSec"]
    assert advice["suggestedLowSec"] >= math.floor(advice["needSec"])
    keys = [r["key"] for r in advice["reasons"]]
    assert keys[0] == "lines" and "moments" in keys and "scenes" in keys
    assert all(r["text"] and isinstance(r["values"], dict) for r in advice["reasons"])


def test_english_lines_are_timed_by_words():
    advice = advice_core.advise(talky_script(lines=14, words_per_line=9), 30)
    assert advice is not None
    lines = next(r for r in advice["reasons"] if r["key"] == "lines")
    assert lines["values"]["sec"] == round(14 * (9 / rc3_duration.WORDS_PER_SEC + advice_core.LINE_GAP_SEC))


def test_short_script_gets_none():
    assert advice_core.advise(short_script(), 30) is None


def test_no_advice_when_the_target_is_already_enough():
    script = m7_like_script()
    need = advice_core.script_need(script)["totalSec"]
    assert advice_core.advise(script, math.ceil(need)) is None
    # Within the planner's own tolerance over the target: still enough.
    assert advice_core.advise(script, math.ceil(need - rc3_duration.tolerance(need) + 0.5)) is None
    assert advice_core.advise(script, 180) is None


def test_no_advice_without_a_script_or_a_usable_target():
    assert advice_core.advise(None, 30) is None
    assert advice_core.advise({"scenes": []}, 30) is None
    for target in (None, 0, -5, 181, True, "30s", float("nan")):
        assert advice_core.advise(talky_script(), target) is None


def test_m7_like_script_without_direction_covers_the_need():
    advice = advice_core.advise(m7_like_script(), 30)
    assert advice is not None and advice["basis"] == "estimate"
    need = advice["needSec"]
    # The range covers the story's need, well above the target.
    assert 40 <= need <= 60
    assert advice["suggestedLowSec"] <= math.ceil(need) <= advice["suggestedHighSec"]
    assert advice["targetSec"] == 30


def test_m7_like_script_takes_the_direction_models_range_when_it_agrees():
    script = m7_like_script()
    advice = advice_core.advise(script, 30, direction_doc(script, [M7_ISSUE]))
    assert advice["basis"] == "direction" and advice["confidence"] == "high"
    assert (advice["suggestedLowSec"], advice["suggestedHighSec"]) == (45, 52)
    assert advice["recommendedSec"] == 48
    assert advice["suggestedLowSec"] <= math.ceil(advice["needSec"]) <= advice["suggestedHighSec"]
    assert advice["reasons"][-1]["key"] == "direction_agrees"


def test_a_direction_range_far_from_the_count_is_not_used():
    script = m7_like_script()
    far = {**M7_ISSUE, "message": "Needs about 110 s; suggest 100–120 s."}
    advice = advice_core.advise(script, 30, direction_doc(script, [far]))
    assert advice["basis"] == "estimate"
    assert advice["suggestedLowSec"] < 100
    differs = next(r for r in advice["reasons"] if r["key"] == "direction_differs")
    assert differs["values"] == {"low": 100, "high": 120}


def test_direction_shots_raise_the_floor():
    script = m7_like_script()
    advice = advice_core.advise(script, 30, direction_doc(script, shots_per_beat=True))
    # 38 shots of at least 4 s each.
    assert advice["needSec"] >= 38 * rc3_duration.RENDER_MIN
    assert any(r["key"] == "shots" and r["values"]["count"] == 38 for r in advice["reasons"])


def test_a_story_longer_than_the_longest_video_is_capped_with_low_confidence():
    advice = advice_core.advise(talky_script(lines=80), 30)
    assert advice["suggestedLowSec"] == advice["suggestedHighSec"] == 180
    assert advice["confidence"] == "low"
    assert advice["reasons"][-1]["key"] == "over_max"


def test_no_advice_when_the_capped_suggestion_is_not_longer_than_the_target():
    """12-18 review: a story longer than the longest video, with the target already at the longest, must not offer
    "Use 180 seconds" for 180 seconds, again on every load. Below it, the longest is still a real suggestion."""
    assert advice_core.advise(talky_script(lines=80), 180) is None
    assert advice_core.advise(talky_script(lines=80), 175)["recommendedSec"] == 180


@pytest.mark.parametrize("message, expected", [
    ("script needs ≈52 s; suggest 45–52 s", (45, 52)),
    ("대본은 약 52초가 필요하므로 45~52초를 권장", (45, 52)),
    ("raise the target to 45-52 seconds", (45, 52)),
    ("from 45 to 52 sec", (45, 52)),
])
def test_reads_a_range_from_the_models_issue(message, expected):
    found = advice_core.model_range([{"code": "ANYTHING_DURATION", "message": message}])
    assert (found["lowSec"], found["highSec"]) == expected


def test_ignores_issues_that_are_not_about_length():
    assert advice_core.model_range([{"code": "CHARACTER_MISSING", "message": "shots 3-5 miss the hat"}]) is None
    assert advice_core.model_range([{"code": "SHOT_BUDGET_DURATION_CONFLICT", "message": "too long"}]) is None
    assert advice_core.model_range(None) is None


# --- showing it again -------------------------------------------------------------------------------------------------


def test_dismissed_advice_is_not_shown_again_but_a_different_one_is():
    advice = advice_core.advise(m7_like_script(), 30)
    decision = {"suggested": advice_core.stored_suggestion(advice), "dismissedAt": "t", "fromSec": 30, "toSec": 30}
    assert advice_core.visible(advice, None)
    assert not advice_core.visible(advice, decision)
    bigger = advice_core.advise(talky_script(lines=30), 30)
    assert advice_core.visible(bigger, decision)
    # A new target is a new question.
    assert advice_core.visible(advice, {**decision, "fromSec": 20})
    assert not advice_core.visible(None, None)


# --- the routes -------------------------------------------------------------------------------------------------------


class FakeRuns:
    """The run store, in memory: the run, its directions, storyboards and video plans."""

    def __init__(self, run, directions=None, storyboards=None, plans=None):
        self.run = copy.deepcopy(run)
        self.directions = directions or {}
        self.storyboards = storyboards or {}
        self.plans = plans or {}
        self.writes = []

    async def get_run(self, project_id, run_id):
        return copy.deepcopy(self.run) if run_id == "r1" and self.run else None

    async def get_direction(self, project_id, run_id, direction_id):
        return copy.deepcopy(self.directions.get(direction_id))

    async def update_run(self, project_id, run_id, fields):
        self.writes.append(fields)
        for key, value in fields.items():
            target = self.run
            *path, last = key.split(".")
            for part in path:
                target = target.setdefault(part, {})
            target[last] = value

    async def list_directions(self, project_id, run_id):
        return [{**d, "id": k} for k, d in self.directions.items()]

    async def list_storyboards(self, project_id, run_id, direction_id):
        return [{"id": b} for b in self.storyboards.get(direction_id, [])]

    async def list_video_plans(self, project_id, run_id, direction_id, storyboard_id):
        return [{"id": p} for p in self.plans.get(storyboard_id, [])]


@pytest.fixture
def access(monkeypatch):
    checked = []

    async def allow(project_id, user):
        checked.append((project_id, user.uid))

    monkeypatch.setattr(route, "require_project_access", allow)
    return checked


def _install(monkeypatch, runs):
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    return runs


def _run(script=None, target=30, **extra):
    return {"status": "ready", "brief": {"target_duration_sec": target, "purpose": "series_regular"},
            "script": script if script is not None else m7_like_script(), **extra}


def test_router_is_mounted_with_the_other_rc3_routes():
    assert route.router in RC3_ROUTERS
    paths = {r.path for r in route.router.routes}
    assert paths == {"/rc3-duration-advice", "/rc3-duration-advice/accept", "/rc3-duration-advice/dismiss"}


@pytest.mark.asyncio
async def test_get_computes_on_read_and_writes_nothing(monkeypatch, access):
    runs = _install(monkeypatch, FakeRuns(_run(), {"d1": direction_doc(m7_like_script(), [M7_ISSUE])}))
    view = await route.get_rc3_duration_advice("p1", "r1", USER)
    assert view["show"] is True and view["advice"]["basis"] == "estimate" and view["targetSec"] == 30
    with_direction = await route.get_rc3_duration_advice("p1", "r1", USER, direction_id="d1")
    assert with_direction["advice"]["basis"] == "direction" and with_direction["advice"]["recommendedSec"] == 48
    assert runs.writes == [] and access == [("p1", "u-owner"), ("p1", "u-owner")]


@pytest.mark.asyncio
async def test_get_short_script_shows_nothing(monkeypatch, access):
    _install(monkeypatch, FakeRuns(_run(short_script())))
    view = await route.get_rc3_duration_advice("p1", "r1", USER)
    assert view["advice"] is None and view["show"] is False


@pytest.mark.asyncio
async def test_missing_run_or_direction_is_404(monkeypatch, access):
    _install(monkeypatch, FakeRuns(_run()))
    for call in (route.get_rc3_duration_advice("p1", "nope", USER),
                 route.get_rc3_duration_advice("p1", "r1", USER, direction_id="gone")):
        with pytest.raises(HTTPException) as raised:
            await call
        assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_access_is_checked_before_anything_is_read(monkeypatch):
    async def refuse(project_id, user):
        raise HTTPException(status_code=403, detail={"code": "forbidden"})

    runs = _install(monkeypatch, FakeRuns(_run()))
    monkeypatch.setattr(route, "require_project_access", refuse)
    for call in (route.get_rc3_duration_advice("p1", "r1", USER),
                 route.accept_rc3_duration_advice(route.Rc3DurationAdviceAccept(project_id="p1", run_id="r1", to_sec=48), USER),
                 route.dismiss_rc3_duration_advice(route.Rc3DurationAdviceDecision(project_id="p1", run_id="r1"), USER)):
        with pytest.raises(HTTPException) as raised:
            await call
        assert raised.value.status_code == 403
    assert runs.writes == [] and runs.run["brief"]["target_duration_sec"] == 30


@pytest.mark.asyncio
async def test_dismiss_persists_and_the_same_advice_is_not_reshown(monkeypatch, access):
    runs = _install(monkeypatch, FakeRuns(_run()))
    result = await route.dismiss_rc3_duration_advice(route.Rc3DurationAdviceDecision(project_id="p1", run_id="r1"), USER)
    stored = runs.run["durationAdvice"]
    assert result["decision"] == stored
    assert stored["dismissedAt"] and stored["fromSec"] == stored["toSec"] == 30 and "acceptedAt" not in stored
    assert stored["suggested"]["recommendedSec"] > 30
    assert runs.run["brief"]["target_duration_sec"] == 30  # the length never changes on a dismiss
    again = await route.get_rc3_duration_advice("p1", "r1", USER)
    assert again["advice"] is not None and again["show"] is False and again["decision"] == stored
    # The script grows a lot (an edit): a materially different suggestion shows once more.
    runs.run["script"] = talky_script(lines=30)
    assert (await route.get_rc3_duration_advice("p1", "r1", USER))["show"] is True


@pytest.mark.asyncio
async def test_dismiss_without_advice_is_refused(monkeypatch, access):
    runs = _install(monkeypatch, FakeRuns(_run(short_script())))
    with pytest.raises(HTTPException) as raised:
        await route.dismiss_rc3_duration_advice(route.Rc3DurationAdviceDecision(project_id="p1", run_id="r1"), USER)
    assert raised.value.status_code == 409 and runs.writes == []


@pytest.mark.asyncio
async def test_accept_changes_the_length_records_it_and_lists_what_to_redo(monkeypatch, access):
    runs = _install(monkeypatch, FakeRuns(
        _run(), {"d1": direction_doc(m7_like_script(), [M7_ISSUE])}, storyboards={"d1": ["sb1"]},
    ))
    result = await route.accept_rc3_duration_advice(
        route.Rc3DurationAdviceAccept(project_id="p1", run_id="r1", direction_id="d1", to_sec=48), USER)
    assert runs.run["brief"] == {"target_duration_sec": 48, "purpose": "series_regular"}
    stored = runs.run["durationAdvice"]
    assert stored["acceptedAt"] and stored["fromSec"] == 30 and stored["toSec"] == 48
    assert stored["suggested"]["basis"] == "direction"
    assert result["targetSec"] == 48 and result["redo"] == ["direction", "storyboard"]
    # One write, both fields: the length and the decision.
    assert runs.writes == [{"brief.target_duration_sec": 48, "durationAdvice": stored}]
    # 48 s is enough for this story: nothing more to suggest.
    assert (await route.get_rc3_duration_advice("p1", "r1", USER))["show"] is False


@pytest.mark.asyncio
async def test_accept_before_any_direction_has_nothing_to_redo(monkeypatch, access):
    _install(monkeypatch, FakeRuns(_run()))
    result = await route.accept_rc3_duration_advice(
        route.Rc3DurationAdviceAccept(project_id="p1", run_id="r1", to_sec=55), USER)
    assert result["redo"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("to_sec", [0, -3, 181, 600])
async def test_accept_validates_the_range(monkeypatch, access, to_sec):
    runs = _install(monkeypatch, FakeRuns(_run()))
    with pytest.raises(HTTPException) as raised:
        await route.accept_rc3_duration_advice(route.Rc3DurationAdviceAccept(project_id="p1", run_id="r1", to_sec=to_sec), USER)
    assert raised.value.status_code == 400
    assert raised.value.detail["code"] == "target_duration_out_of_range"
    assert runs.writes == [] and runs.run["brief"]["target_duration_sec"] == 30


@pytest.mark.asyncio
async def test_accept_is_refused_while_the_script_is_being_written(monkeypatch, access):
    runs = _install(monkeypatch, FakeRuns(_run(status="running")))
    with pytest.raises(HTTPException) as raised:
        await route.accept_rc3_duration_advice(route.Rc3DurationAdviceAccept(project_id="p1", run_id="r1", to_sec=48), USER)
    assert raised.value.status_code == 409 and runs.writes == []
