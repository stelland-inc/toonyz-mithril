"""Story Reasoning review (production overhaul, 2026-12-18): one review of the whole production plan after Direction.

After the Direction job's own passes (03, the editor, staging) succeed, one Gemini 4 Neon call (task ``story_reasoning``,
``FIXED_ROUTES``; stage ``rc3_story_reasoning``) reads the plan end to end and lists the material story problems, each
with the stage that caused it (``introducedAt``). This module is the pure part:

- ``build_payload``: the review's input, built from an allow-list of what the run and the direction doc already hold
  (the approved script, the StoryPack, the narrative plan when one exists, the approved facts, the target length and
  shot budget, the Direction's shots). Nothing is recomputed, and nothing from a later stage (storyboard, keyframes,
  video), the raw source text, another episode or an earlier review is ever sent.
- ``reply_errors``: the lenient check ``call_stage`` runs, so one bad issue never throws away a paid reply.
- ``normalise``: keeps only issues with a known code and severity, at least one ref, every ref a script beat or a
  Direction shot, and every fact ref an approved fact; the rest are counted as dropped, with the reason.
- ``record``: the ``storyReasoning`` field stored on the direction doc.

The review reviews only: it never rewrites a fact, the script or a shot. The approved facts are read, copied into the
request and never changed. Behind ``rc3_story_reasoning_enabled`` (off); fail-open in the handler.
Pure: no I/O.
"""

from __future__ import annotations

import copy
import json
from typing import Any

STAGE = "rc3_story_reasoning"
TASK = "story_reasoning"
FILE_NAME = "03_story_reasoning.json"
FIELD = "storyReasoning"
SCHEMA = "rc4.story_reasoning.v1"
TIMEOUT_SEC = 300

CODES = (
    "MISSING_BEAT",
    "BROKEN_CAUSE",
    "MOTIVATION_CONTRADICTION",
    "CHRONOLOGY",
    "SETUP_WITHOUT_PAYOFF",
    "PAYOFF_WITHOUT_SETUP",
    "KNOWLEDGE_LEAK",
    "UNNATURAL_TRANSITION",
    "PACING",
    "FACT_CONTRADICTION",
    "IMPOSSIBLE_STAGING",
)
SEVERITIES = ("critical", "major", "minor")
STAGES = ("story_understanding", "adaptation", "direction", "storyboard", "unknown")
VERDICTS = ("pass", "fix_recommended", "fix_required")
MAX_ISSUES = 20

# The request's size ceiling, in characters of its JSON. Korean text runs about one token per 1-2 characters, so this
# keeps a long episode well under 100K input tokens. Over it, the narrative plan's beats go first, then the StoryPack's
# locations and unknowns; a request still over it is not sent (``build_payload`` returns None, the reason is recorded).
MAX_PAYLOAD_CHARS = 160_000

OK, FAILED, SKIPPED = "ok", "failed", "skipped"

# What one script beat, scene, shot, acting note and StoryPack entry may carry into the review (allow-lists).
_SCENE_KEYS = ("scene_id", "location_ref", "time_context", "purpose", "estimated_duration_sec")
_BEAT_KEYS = ("beat_id", "kind", "actor_refs", "text", "delivery", "event_refs")
_SHOT_KEYS = ("shot_id", "scene_id", "primary_beat_ids", "purpose", "entry_state", "exit_state", "focus")
_ACTING_KEYS = ("actor_ref", "beat_id", "instruction")
_ENTITY_KEYS = ("entity_id", "display_name", "facts")
_LOCATION_KEYS = ("location_id", "facts")
_EVENT_KEYS = ("event_id", "cause", "result", "knowledge_state")
_ISSUE_KEYS = ("code", "path", "message")
_BUDGET_KEYS = ("targetSec", "shots", "low", "high", "over", "under", "allocatedShots")


def _pick(item: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {}
    return {k: copy.deepcopy(item[k]) for k in keys if item.get(k) not in (None, "", [])}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


# ----------------------------------------------------------------------------------------------- the approved facts


def fact_list(approved_facts: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The approved facts (``rc4_direction_facts.approved_facts``) as a flat list, each with a stable ``id`` the review
    cites in ``factRefs``: ``F:place:<place>``, ``F:door:<place>:<n>``, ``F:object:<place>:<n>``, ``F:look:<scene>:<id>``.
    A copy: the approved facts themselves are never changed."""
    if not isinstance(approved_facts, dict):
        return []
    out: list[dict[str, Any]] = []
    for place in _list(approved_facts.get("places")):
        if not isinstance(place, dict) or not place.get("place"):
            continue
        key = str(place["place"])
        out.append({"id": f"F:place:{key}", "kind": "place", "place": key,
                    **({"name": place["name"]} if place.get("name") else {}),
                    **({"backgrounds": list(place["backgrounds"])} if place.get("backgrounds") else {})})
        for n, door in enumerate(_list(place.get("doorways")), start=1):
            if isinstance(door, dict):
                out.append({"id": f"F:door:{key}:{n}", "kind": "doorway", "place": key, **copy.deepcopy(door)})
        for n, thing in enumerate(_list(place.get("objects")), start=1):
            if thing:
                out.append({"id": f"F:object:{key}:{n}", "kind": "object", "place": key, "object": thing})
    for scene in _list(approved_facts.get("people_by_scene")):
        if not isinstance(scene, dict):
            continue
        for person in _list(scene.get("people")):
            if not isinstance(person, dict) or not person.get("look"):
                continue
            ids = [str(i) for i in _list(person.get("ids"))]
            out.append({"id": f"F:look:{scene.get('scene_id')}:{'+'.join(ids)}", "kind": "look",
                        "scene_id": scene.get("scene_id"), "person_ids": ids, "look": person["look"]})
    return out


# --------------------------------------------------------------------------------------------------- the payload


def _script_view(script: dict[str, Any] | None) -> dict[str, Any]:
    scenes = []
    for scene in _list((script or {}).get("scenes")):
        view = _pick(scene, _SCENE_KEYS)
        view["beats"] = [_pick(b, _BEAT_KEYS) for b in _list((scene or {}).get("beats")) if isinstance(b, dict)]
        scenes.append(view)
    return {"scenes": scenes}


def _story_pack_view(pack: dict[str, Any] | None) -> dict[str, Any]:
    pack = pack if isinstance(pack, dict) else {}
    return {
        "entities": [_pick(e, _ENTITY_KEYS) for e in _list(pack.get("entities"))],
        "locations": [_pick(e, _LOCATION_KEYS) for e in _list(pack.get("locations"))],
        "events": [_pick(e, _EVENT_KEYS) for e in _list(pack.get("events"))],
        "unknowns": [u for u in _list(pack.get("unknowns")) if isinstance(u, str)],
    }


def _plan_dict(plan: Any) -> dict[str, Any] | None:
    if plan is None:
        return None
    if hasattr(plan, "model_dump"):
        plan = plan.model_dump(mode="json")
    return plan if isinstance(plan, dict) else None


def _plan_view(plan: Any) -> dict[str, Any] | None:
    """The narrative plan, compact: its analysis and its beats' functions, without seconds, scores or reasons."""
    data = _plan_dict(plan)
    if not data:
        return None
    adaptation = data.get("adaptation") or {}
    kept = set(_list(adaptation.get("kept_beat_ids")))
    beats = []
    for beat in _list(data.get("beats")):
        if not isinstance(beat, dict) or not beat.get("beat_id"):
            continue
        view = {
            "plan_beat_id": beat["beat_id"],
            "event": beat.get("event"),
            "role": beat.get("narrative_role"),
            "importance": beat.get("importance"),
            "on_screen": beat["beat_id"] in kept,
        }
        for key in ("characters_involved", "causal_dependencies", "pays_off", "event_refs"):
            if beat.get(key):
                view[key] = copy.deepcopy(beat[key])
        if beat.get("knowledge_changes"):
            view["knowledge_changes"] = copy.deepcopy(beat["knowledge_changes"])
        beats.append({k: v for k, v in view.items() if v not in (None, "")})
    climax = data.get("climax") or {}
    return {
        "premise": data.get("premise"),
        "central_conflict": data.get("central_conflict"),
        "protagonist_ids": copy.deepcopy(_list(data.get("protagonist_ids"))),
        "characters": [
            {k: copy.deepcopy(c.get(k)) for k in ("id", "name", "motivation", "relationships", "arc") if c.get(k)}
            for c in _list(data.get("characters")) if isinstance(c, dict)
        ],
        "climax": {"plan_beat_id": climax.get("beat_id"), "reason": climax.get("reason")} if climax else None,
        "beats": beats,
        "tradeoffs": [t for t in _list(adaptation.get("tradeoffs")) if isinstance(t, str)],
    }


def _direction_view(direction: dict[str, Any] | None, direction_doc: dict[str, Any] | None) -> dict[str, Any]:
    shots = []
    for shot in _list((direction or {}).get("shots")):
        if not isinstance(shot, dict):
            continue
        view = _pick(shot, _SHOT_KEYS)
        acting = [_pick(a, _ACTING_KEYS) for a in _list(shot.get("acting")) if isinstance(a, dict)]
        if acting:
            view["acting"] = acting
        shots.append(view)
    doc = direction_doc or {}
    return {
        "shots": shots,
        "issues": [_pick(i, _ISSUE_KEYS) for i in _list(doc.get("issues")) if isinstance(i, dict)],
        "check_errors": [str(e) for e in _list(doc.get("checkErrors"))],
    }


def _size(payload: dict[str, Any]) -> int:
    return len(json.dumps(payload, ensure_ascii=False))


def build_payload(
    *,
    run: dict[str, Any],
    direction: dict[str, Any],
    direction_doc: dict[str, Any] | None,
    approved_facts: dict[str, Any] | None,
    narrative_plan: Any = None,
    output_language: str = "ko",
    max_chars: int = MAX_PAYLOAD_CHARS,
    off_screen: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(payload, meta)``: the review's request, or None when even the trimmed request is over ``max_chars``.

    ``meta`` holds ``chars`` (the request's size) and ``trimmed`` (what was left out to fit). Only allow-listed fields
    are read from ``run`` (``brief``, ``script``, ``storyPack``), ``direction`` (its shots) and ``direction_doc``
    (``issues``, ``checkErrors``, ``shotBudget``); any other field of either is never sent."""
    brief = run.get("brief") or {}
    payload: dict[str, Any] = {
        "output_language": "en" if output_language == "en" else "ko",
        "brief": {k: brief[k] for k in ("target_duration_sec", "purpose") if brief.get(k) is not None},
    }
    budget = _pick((direction_doc or {}).get("shotBudget"), _BUDGET_KEYS)
    if budget:
        payload["shot_budget"] = budget
    payload["script"] = _script_view(run.get("script"))
    payload["story_pack"] = _story_pack_view(run.get("storyPack"))
    plan = _plan_view(narrative_plan)
    if plan is not None:
        payload["narrative_plan"] = plan
    facts = fact_list(approved_facts)
    if facts:
        payload["approved_facts"] = facts
    payload["direction"] = _direction_view(direction, direction_doc)
    if off_screen:  # who watches a dream or a memory of their own from outside it (``rc3_watchers.for_review``)
        payload["direction"]["off_screen_watchers"] = copy.deepcopy(off_screen)

    trimmed: list[str] = []
    if _size(payload) > max_chars and plan is not None and plan.get("beats"):
        payload["narrative_plan"] = {**plan, "beats": []}
        trimmed.append("narrative_plan.beats")
    if _size(payload) > max_chars:
        payload["story_pack"] = {**payload["story_pack"], "locations": [], "unknowns": []}
        trimmed.append("story_pack.locations+unknowns")
    chars = _size(payload)
    meta = {"chars": chars, "trimmed": trimmed}
    return (None, meta) if chars > max_chars else (payload, meta)


def known_ids(payload: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    """``(script beat ids, Direction shot ids, approved fact ids)`` the request named: the only ids a ref may be."""
    beats = {b["beat_id"] for s in payload["script"]["scenes"] for b in s["beats"] if b.get("beat_id")}
    shots = {s["shot_id"] for s in payload["direction"]["shots"] if s.get("shot_id")}
    facts = {f["id"] for f in payload.get("approved_facts") or []}
    return beats, shots, facts


# ------------------------------------------------------------------------------------------------- the reply


def reply_errors(reply: Any) -> list[str]:
    """``call_stage``'s check: only the reply's shape. Bad issues are dropped by ``normalise``, never the paid reply."""
    if not isinstance(reply, dict):
        return ["the reply is not an object"]
    if not isinstance(reply.get("issues"), list):
        return ["issues is not a list"]
    return []


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _drop_reason(raw: Any, beats: set[str], shots: set[str], facts: set[str]) -> str | None:
    if not isinstance(raw, dict):
        return "not_an_object"
    if raw.get("code") not in CODES:
        return "unknown_code"
    if raw.get("severity") not in SEVERITIES:
        return "unknown_severity"
    refs = raw.get("refs")
    if not isinstance(refs, list) or not refs:
        return "no_refs"
    if any(not isinstance(r, str) or r not in beats | shots for r in refs):
        return "unknown_ref"
    fact_refs = raw.get("factRefs") if raw.get("factRefs") is not None else []
    if not isinstance(fact_refs, list) or any(not isinstance(f, str) or f not in facts for f in fact_refs):
        return "unknown_fact_ref"
    if raw["code"] == "FACT_CONTRADICTION" and not fact_refs:
        return "no_fact_ref"
    if not _text(raw.get("why")) or not _text(raw.get("fix")):
        return "no_text"
    return None


def normalise(reply: Any, *, beats: set[str], shots: set[str], facts: set[str]
              ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(kept issues, dropped)``. Kept issues are new dicts (critical first, then major, then minor, in reply order);
    an unknown ``introducedAt`` reads as ``unknown``. A repeat of an earlier issue (same code and refs) is dropped."""
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for raw in _list((reply or {}).get("issues") if isinstance(reply, dict) else None):
        reason = _drop_reason(raw, beats, shots, facts)
        if reason is None:
            key = (raw["code"], tuple(sorted(raw["refs"])))
            if key in seen:
                reason = "repeat"
            else:
                seen.add(key)
        if reason is not None:
            dropped.append({"reason": reason, "code": raw.get("code") if isinstance(raw, dict) else None})
            continue
        kept.append({
            "code": raw["code"],
            "severity": raw["severity"],
            "refs": list(dict.fromkeys(raw["refs"])),
            "introducedAt": raw.get("introducedAt") if raw.get("introducedAt") in STAGES else "unknown",
            "why": _text(raw["why"]),
            "fix": _text(raw["fix"]),
            "factRefs": list(dict.fromkeys(raw.get("factRefs") or [])),
        })
    kept.sort(key=lambda issue: SEVERITIES.index(issue["severity"]))
    for extra in kept[MAX_ISSUES:]:
        dropped.append({"reason": "over_limit", "code": extra["code"]})
    return kept[:MAX_ISSUES], dropped


def verdict_of(issues: list[dict[str, Any]]) -> str:
    """The verdict of the kept issues: any critical → fix_required, any other → fix_recommended, none → pass."""
    if any(i["severity"] == "critical" for i in issues):
        return "fix_required"
    return "fix_recommended" if issues else "pass"


def record(
    *,
    status: str,
    reason: str | None = None,
    model: dict[str, Any] | None = None,
    prompt_version: str | None = None,
    reply: Any = None,
    issues: list[dict[str, Any]] | None = None,
    dropped: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
    cost_ref: dict[str, Any] | None = None,
    direction_digest: str | None = None,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    """The ``storyReasoning`` field of the direction doc. ``verdict`` comes from the kept issues; the model's own is
    kept as ``modelVerdict``. A failed or skipped review has no issues and verdict None (nothing was reviewed)."""
    kept = list(issues or [])
    model_verdict = reply.get("verdict") if isinstance(reply, dict) else None
    return {
        "schema": SCHEMA,
        "status": status,
        "reason": reason,
        "model": model,
        "promptVersion": prompt_version,
        "issues": kept,
        "verdict": verdict_of(kept) if status == OK else None,
        "modelVerdict": model_verdict if model_verdict in VERDICTS else None,
        "criticalCount": sum(1 for i in kept if i["severity"] == "critical"),
        "dropped": list(dropped or []),
        "request": meta,
        "costRef": cost_ref,
        "directionDigest": direction_digest,
        "reviewedAt": reviewed_at,
    }


# ------------------------------------------------------------------------------------------------- the repair round


def repairable(review: dict[str, Any] | None, direction: dict[str, Any] | None, english: bool = False) -> list[dict[str, Any]]:
    """Audit G6 (2026-12-19): the review's critical and major issues that Direction itself caused, as facts for the editor
    (``{shot_id, code, detail}``). An issue from the script or the story is never one: it is fixed in its own step."""
    shots = (direction or {}).get("shots") or []
    ids = {s.get("shot_id") for s in shots}
    of_beat = {b: s.get("shot_id") for s in shots for b in s.get("primary_beat_ids") or []}
    return [{"shot_id": next((r if r in ids else of_beat[r] for r in i["refs"] if r in ids or r in of_beat), None),
             "code": i["code"], "detail": f"Found by the story review: {i['why']} How to fix it: {i['fix']}" if english else f"이야기 검토에서 찾은 문제: {i['why']} 고치는 방법: {i['fix']}"}
            for i in (review or {}).get("issues") or []
            if i.get("severity") in ("critical", "major") and i.get("introducedAt") == "direction"]
