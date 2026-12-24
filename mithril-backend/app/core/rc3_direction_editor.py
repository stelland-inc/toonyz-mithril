"""Step 4 editor pass: pure logic (STEP4_FINAL_QUALITY_REPORT.md).

For a direction with the forward-only mark ``directionEditor``. After the 03
draft, a second call edits it. This module measures the draft (``code_facts``), builds the call's input, takes the
editor's ``review`` off the reply and decides whether the edited direction is kept.

The draft is always good enough to keep: a failed call, a blocked or invalid reply, or an edit that breaks a check the
draft passed or leaves more measured facts than the draft had, keeps the draft (``choose``). No provider, Firestore, S3
or settings.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_direction_reading as reading_rules
from app.core import rc3_duration, rc3_key_shots, rc3_watchers, rc4_start_state
from app.prompts.rc3 import contracts
from app.prompts.rc3_direction_editor import EDITOR_VERSION
from app.prompts.rc3_shot_budget import budget_report

# The forward-only mark a direction gets when it is created with the switch on; its value is the editor version.
MARK = "directionEditor"

# The longest the editor call may take before the draft is kept. The slowest of the 18 measured calls took under four
# minutes; one request of the same day never answered, and a stuck editor must not hold a finished draft.
TIMEOUT_SEC = 420

EDITED, KEPT_DRAFT, FAILED = "edited", "kept_draft", "failed"


def is_marked(doc: dict[str, Any] | None) -> bool:
    """True for a direction created with the editor pass on (forward only)."""
    value = (doc or {}).get(MARK)
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def mark() -> dict[str, int]:
    return {MARK: EDITOR_VERSION}


def shot_rules(doc: dict[str, Any] | None) -> bool:
    """True when the brief's text policy and the shot budget are check errors of this direction: it was made with the
    reading or the editor pass on."""
    return is_marked(doc) or reading_rules.is_marked(doc)


# --------------------------------------------------------------------------- what code can measure


def _key_beats(reading: dict[str, Any] | None) -> list[str]:
    """The beats the reading says must land."""
    if not isinstance(reading, dict):
        return []
    return [m.get("beat_id") for m in reading.get("must_land") or [] if isinstance(m, dict) and m.get("beat_id")]


def code_facts(
    direction: dict[str, Any],
    script: dict[str, Any],
    brief: dict[str, Any] | None,
    reading: dict[str, Any] | None = None,
    notes: list[dict[str, Any]] | None = None,
    watchers: Any = None,
    names: dict[str, str] | None = None,
    english: bool = False,
) -> list[dict[str, Any]]:
    """What code can measure about a draft, in words the editor can act on (``{shot_id, code, detail}``). ``notes`` are
    the shots' takes, when the direction has them.

    ``LINES_TOO_LONG``, ``REACTION_UNSEEN``, ``WATCHER_SEEN``, ``ON_SCREEN_TEXT``, ``TEXT_CUT_OFF``, ``KEY_CROWDED``,
    ``KEY_WEAK`` (G4, ``rc3_key_shots.weak``), ``START_AFTER_CHANGE`` (``rc4_start_state``; ``names``: what the story
    calls each person; None: not measured), ``SHOT_BUDGET``. The regex cut detector is not one of them: on plans it was not tuned on it named no real cut
    (STEP4_FINAL_QUALITY_REPORT.md). ``watchers`` (CD-104, ``rc3_watchers.Watchers``; the job passes them only with the
    timelines on): ``WATCHER_SEEN`` is a take that shows a watcher of a dream, memory or vision in a shot that does not
    place them, and ``REACTION_UNSEEN`` spares such a watcher; None: neither changes. ``english``: the details of a project
    that writes in English (the same facts; a Korean request is as before)."""
    facts: list[dict[str, Any]] = []
    budget = budget_report(direction, (brief or {}).get("target_duration_sec"))
    # Paid test 2026-12-19: at the most shots the length allows, an edit that only split a shot was thrown away
    # (``SHOT_BUDGET``) after it was paid for; so the numbers are said where a split is asked for.
    full = (f" 지금 샷은 {budget['shots']}개이고 최대 {budget['high']}개다. 한 샷을 나누면 이웃한 다른 두 샷을 하나로 묶어 "
            f"{budget['high']}개를 넘기지 않는다.") if budget and budget["shots"] >= budget["high"] else ""
    if full and english:
        full = (f" There are {budget['shots']} shots now and at most {budget['high']} are allowed. Splitting one shot means "
                f"joining two other neighbouring shots into one, so that there are never more than {budget['high']}.")
    for shot_id, (count, seconds) in reading_rules.lines_too_long(direction, script).items():
        facts.append({
            "shot_id": shot_id, "code": "LINES_TOO_LONG",
            "detail": f"Saying {count} line(s) and reacting needs {seconds} seconds. A clip is at most {rc3_duration.TESTED_MAX} "
                      "seconds. Move dialogue beats to another shot." + full if english else
                      f"대사 {count}개를 말하고 반응하는 데 {seconds}초가 필요하다. 클립은 최대 {rc3_duration.TESTED_MAX}초다. "
                      "대사 beat를 다른 샷으로 나눈다." + full,
        })
    for shot_id, beat_id, actor in reading_rules.reactions_unseen(notes or [], direction, script, watchers):
        facts.append({
            "shot_id": shot_id, "code": "REACTION_UNSEEN",
            "detail": f"{beat_id} is the reaction of {actor}, but the camera of this shot does not see that face. Move the camera to "
                      "where the face is seen, or split the shot." if english else
                      f"{beat_id}는 {actor}의 반응인데 이 샷의 카메라에는 그 얼굴이 보이지 않는다. 얼굴이 보이는 자리로 카메라를 옮기거나 샷을 나눈다.",
        })
    for shot_id, who in rc3_watchers.seen(notes or [], direction, script, watchers):
        facts.append({
            "shot_id": shot_id, "code": "WATCHER_SEEN",
            "detail": f"{who} watches their own younger or past self in a dream, a memory or an imagined scene from outside, but is in "
                      f"this shot's faces_seen. In this shot's script {who} neither does anything (a beat of kind action) nor says "
                      f"anything aloud. Take {who} out of faces_seen and out of the picture, and put the camera where {who} looks "
                      "from. Their reaction is heard (where a voice is not allowed: a breath without words, or the music)."
                      if english else
                      f"{who}는 꿈·기억·상상 속 자기의 어린 시절이나 과거 모습을 바깥에서 지켜보는 인물인데 이 샷의 faces_seen에 "
                      f"있다. 이 샷의 대본에서 {who}는 직접 움직이지도(kind가 action인 beat) 소리 내어 말하지도 않는다. "
                      f"{who}를 faces_seen과 화면에서 빼고 카메라를 {who}가 보는 시점에 둔다. "
                      "반응은 소리로 전한다(목소리가 허용되지 않으면 말이 아닌 숨소리나 음악).",
        })
    scene_of = {s.get("shot_id"): str(s.get("scene_id")) for s in direction.get("shots") or []}
    for fact in facts:  # whoever is only the eyes of a dream is not drawn in it, whatever they do (``rc3_watchers``)
        who = next((w for s, w in getattr(watchers, "eyes", None) or () if fact["code"] == "WATCHER_SEEN"
                    and s == scene_of.get(fact["shot_id"]) and fact["detail"].startswith(w)), None)
        if who:
            fact["detail"] = (f"{who} only looks on at their own younger or past self in this dream, memory or imagined scene; nobody in it "
                              f"touches or answers them. Take {who} out of faces_seen and out of every picture of this scene: the camera is "
                              "their eyes. A call is heard from where the camera stands, and of a reach only their own hand and forearm come in "
                              "from the lower edge of the picture." if english else
                              f"{who}는 이 꿈·기억·상상 속 자기의 어린 시절이나 과거 모습을 지켜보기만 하고, 장면 속 누구도 {who}를 만지거나 "
                              f"대답하지 않는다. {who}를 faces_seen과 이 장면의 모든 화면에서 빼고 카메라를 {who}의 눈으로 둔다. 외치는 말은 "
                              "카메라 자리에서 들리고, 손을 뻗는 동작은 화면 아래에서 들어오는 그 사람의 손과 팔뚝만 보인다.")
    for shot_id in reading_rules.text_policy_breaks(direction, brief, script):
        facts.append({"shot_id": shot_id, "code": "ON_SCREEN_TEXT",
                      "detail": "This story allows no text on the screen." if english else "이 이야기는 화면 글자를 허용하지 않는다."})
    for advice in reading_rules.cut_off_advice(direction):
        facts.append({"shot_id": advice["ref"], "code": "TEXT_CUT_OFF",
                      "detail": ("The sentence breaks off in the middle: " if english else "문장이 중간에 끊겼다: ") + ", ".join(advice["detail"])})
    for beat in dict.fromkeys(_key_beats(reading)):
        shot = next((s for s in direction.get("shots") or [] if beat in (s.get("primary_beat_ids") or [])), None)
        if shot and len(shot["primary_beat_ids"]) >= reading_rules.CROWDED_BEATS:
            facts.append({
                "shot_id": shot["shot_id"], "code": "KEY_CROWDED",
                "detail": f"{beat} must land, but it shares its shot with the others: {len(shot['primary_beat_ids'])} beats in one shot."
                          if english else f"반드시 꽂혀야 하는 {beat}가 beat {len(shot['primary_beat_ids'])}개짜리 샷에 묶여 있다.",
            })
    facts += rc3_key_shots.weak(direction, reading, english)
    facts += rc4_start_state.facts(direction, names, english) if names is not None else []
    if budget and (budget.get("over") or budget.get("under")):
        facts.append({
            "shot_id": None, "code": "SHOT_BUDGET",
            "detail": f"{budget['shots']} shots. A target of {budget['targetSec']} seconds takes {budget['low']} to {budget['high']}."
                      if english else f"샷 {budget['shots']}개. 목표 {budget['targetSec']}초에는 {budget['low']}~{budget['high']}개.",
        })
    return facts


def knowledge_facts(warnings: list[dict[str, Any]], english: bool = False) -> list[dict[str, Any]]:
    """Direction's own continuity warnings (``rc4_continuity`` ``check_direction``: acting that plays a fact before the
    character learns it) as facts the editor can act on (audit G6, 2026-12-19)."""
    return [{"shot_id": w.get("ref"), "code": w["code"],
             "detail": f"{(w.get('message') or {}).get('en', '')} Write this shot's acting as somebody who does not know it yet."
                       if english else f"{(w.get('message') or {}).get('ko', '')} 이 샷의 연기를 그 사실을 아직 모르는 사람으로 쓴다."}
            for w in warnings]


# --------------------------------------------------------------------------- the call


def editor_payload(
    base_payload: dict[str, Any],
    draft: dict[str, Any],
    facts: list[dict[str, Any]],
    reading: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The editor's input: the same inputs as 03, the draft, the reading behind it when there is one, and the facts."""
    return {
        **base_payload,
        **({"reading": reading} if reading else {}),
        "draft_direction": draft,
        "code_found": facts,
    }


def split_review(reply: Any) -> tuple[Any, list[dict[str, Any]]]:
    """``(package reply, review)``; the input is not changed."""
    if not isinstance(reply, dict):
        return reply, []
    package = {key: value for key, value in reply.items() if key != "review"}
    review = reply.get("review")
    return package, copy.deepcopy(review) if isinstance(review, list) else []


def package_schema_errors(reply: Any, positions: bool = False) -> list[str]:
    """The ``call_stage`` validator for an editor reply: the package schema on what is left without ``review`` and the
    shots' takes."""
    return contracts.schema_errors("direction", reading_rules.split_reply(split_review(reply)[0], positions).reply)


def shots_without_take(direction: dict[str, Any] | None, notes: list[dict[str, Any]] | None) -> int:
    """How many shots declare no take. Whose faces such a shot sees cannot be measured (``REACTION_UNSEEN``)."""
    declared = {note.get("shot_id") for note in notes or [] if "take" in note}
    return sum(shot.get("shot_id") not in declared for shot in (direction or {}).get("shots") or [])


def shows_a_watcher(draft_facts: list[dict[str, Any]], edited_facts: list[dict[str, Any]]) -> bool:
    """Whether an edit puts into a dream somebody the draft rightly kept out of it: fewer facts of other kinds do not pay for
    that (the story repair of 2026-12-19 was kept so)."""
    def seen(facts: list[dict[str, Any]]) -> set[Any]:
        return {f.get("shot_id") for f in facts if f.get("code") == "WATCHER_SEEN"}

    return bool(seen(edited_facts) - seen(draft_facts))


def choose(
    edited: dict[str, Any] | None,
    *,
    draft_errors: list[str],
    edited_errors: list[str] | None,
    draft_facts: list[dict[str, Any]],
    edited_facts: list[dict[str, Any]],
    draft_unmeasured: int = 0,
    edited_unmeasured: int = 0,
) -> tuple[str, str | None]:
    """``(outcome, reason)``. The edit is kept only when it passes every check the draft passed, leaves no more measured
    facts than the draft had, and is no less measurable: an edit that drops takes would otherwise hide its unseen
    reactions and count as better. ``*_unmeasured`` are the ``shots_without_take`` of a direction made with the reading."""
    if edited is None:
        return KEPT_DRAFT, "blocked"
    if any(error not in draft_errors for error in edited_errors or []):
        return KEPT_DRAFT, "new_check_errors"
    if len(edited_facts) > len(draft_facts):
        return KEPT_DRAFT, "more_facts"
    if edited_unmeasured > draft_unmeasured:
        return KEPT_DRAFT, "takes_lost"
    return EDITED, None
