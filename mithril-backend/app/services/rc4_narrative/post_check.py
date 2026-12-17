"""The script against its narrative plan (warn-only): did 02 tell the story the plan decided on?

Deterministic, no model call. 02 tags each scene with the plan beats it shows (``narrative_beat_ids``, taken off the
script by ``scene_tags.pop_tags``): a plan beat some scene is tagged with is shown by those scenes (``beatSources``
"tagged"). A beat no scene is tagged with, or every beat when 02 tagged nothing, is matched by where it happens in the
source (``"matched"``): a scene that cites a paragraph only this plan beat cites shows it; when every paragraph of the
beat is shared with another beat, the scene must also cite one of the beat's StoryPack events (``event_refs``); a plan
beat with no paragraphs falls back to its events. A plan beat that cannot be told apart this way (shared paragraphs and
no events, or no refs at all) is listed as unchecked, never as missing. A tag naming an unknown beat or a scene the script no longer has is ignored.

Checked:
- every critical or must-preserve on-screen beat appears (``BEAT_MISSING``);
- a dropped critical beat's carrier appears (``CARRIER_MISSING``);
- the climax appears (``CLIMAX_MISSING``) and a resolution beat appears (``RESOLUTION_MISSING``), and the last
  resolution scene does not come before the climax's first scene (``RESOLUTION_BEFORE_CLIMAX``);
- the scenes' ``estimated_duration_sec`` add up to the target within ``rc3_duration.tolerance`` (``DURATION_OFF``).

The result is a run doc record (``narrativeCheck``) the page shows as warnings. It never changes ``checkErrors`` and
never blocks approval. ``beatScenes`` (plan beat id -> script scene ids) is also what the storyboard stage reads to tie
shots to plan beats (``store.load_beat_scenes``). Pure: no I/O.
"""

from __future__ import annotations

from typing import Any

from app.core.rc3_duration import tolerance
from app.services.rc4_narrative.prompt_view import is_critical, on_screen_ids, plan_digest
from app.services.rc4_narrative.schema import NarrativePlan

CHECK_VERSION = 1

BEAT_MISSING = "BEAT_MISSING"
CARRIER_MISSING = "CARRIER_MISSING"
CLIMAX_MISSING = "CLIMAX_MISSING"
RESOLUTION_MISSING = "RESOLUTION_MISSING"
RESOLUTION_BEFORE_CLIMAX = "RESOLUTION_BEFORE_CLIMAX"
DURATION_OFF = "DURATION_OFF"


def _scene_refs(script: dict[str, Any]) -> list[tuple[str, set[str], set[str]]]:
    """``(scene_id, paragraph ids, event ids)`` per scene, in script order."""
    out = []
    for scene in (script or {}).get("scenes") or []:
        sources: set[str] = set()
        events: set[str] = set()
        for beat in scene.get("beats") or []:
            sources.update(r for r in beat.get("source_refs") or [] if isinstance(r, str))
            events.update(r for r in beat.get("event_refs") or [] if isinstance(r, str))
        out.append((str(scene.get("scene_id") or ""), sources, events))
    return out


def beat_scenes(
    plan: NarrativePlan, script: dict[str, Any], scene_tags: dict[str, list[str]] | None = None
) -> tuple[dict[str, list[str]], list[str], dict[str, str]]:
    """``({plan beat id: [script scene ids]}, [beat ids that cannot be checked], {beat id: "tagged" | "matched"})``.

    ``scene_tags`` is 02's own ``{scene id: [plan beat ids]}``; a beat it names wins over matching by refs."""
    scenes = _scene_refs(script)
    scene_ids = [s[0] for s in scenes]
    known = {b.beat_id for b in plan.beats}
    tagged: dict[str, list[str]] = {}
    for scene_id in scene_ids:
        for bid in (scene_tags or {}).get(scene_id, []):
            if bid in known and scene_id not in tagged.setdefault(bid, []):
                tagged[bid].append(scene_id)
    found: dict[str, list[str]] = {}
    unknown: list[str] = []
    sources: dict[str, str] = {}
    cited_by: dict[str, int] = {}
    for beat in plan.beats:
        for ref in set(beat.source_refs):
            cited_by[ref] = cited_by.get(ref, 0) + 1
    for beat in plan.beats:
        if beat.beat_id in tagged:
            found[beat.beat_id] = tagged[beat.beat_id]
            sources[beat.beat_id] = "tagged"
            continue
        own = {r for r in beat.source_refs if cited_by.get(r, 0) == 1}
        shared = set(beat.source_refs) - own
        events = set(beat.event_refs)
        if own:
            # A paragraph only this beat cites: a scene citing it shows this beat.
            found[beat.beat_id] = [sid for sid, paras, _ in scenes if paras & own]
        elif shared and events:
            # Every paragraph is shared with another beat: the scene must also cite one of this beat's events.
            found[beat.beat_id] = [sid for sid, paras, evs in scenes if paras & shared and evs & events]
        elif shared:
            unknown.append(beat.beat_id)  # cannot be told from its neighbours without a tag or an event
            continue
        elif events:
            found[beat.beat_id] = [sid for sid, _, evs in scenes if evs & events]
        else:
            unknown.append(beat.beat_id)
            continue
        sources[beat.beat_id] = "matched"
    return found, unknown, sources


def check(
    plan: NarrativePlan,
    script: dict[str, Any],
    target_sec: Any,
    script_digest: str | None,
    scene_tags: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """The ``narrativeCheck`` record for ``script`` against ``plan`` (``scene_tags``: 02's own, see ``beat_scenes``)."""
    mapping, unknown, sources = beat_scenes(plan, script, scene_tags)
    shown = on_screen_ids(plan)
    by_id = {b.beat_id: b for b in plan.beats}
    order = {sid: i for i, (sid, _, _) in enumerate(_scene_refs(script))}
    warnings: list[dict[str, Any]] = []

    def present(bid: str | None) -> bool | None:
        """True / False when it can be told, None when the beat has no refs to match."""
        if bid is None or bid not in by_id or bid in unknown:
            return None
        return bool(mapping.get(bid))

    climax = plan.climax.beat_id
    if present(climax) is False:
        warnings.append({"code": CLIMAX_MISSING, "beatId": climax, "event": by_id[climax].event})
    for beat in plan.beats:
        if beat.beat_id == climax or not is_critical(beat) or beat.beat_id not in shown:
            continue
        if beat.beat_id in plan.structure.resolution:
            continue  # reported once below, as the resolution
        if present(beat.beat_id) is False:
            warnings.append({"code": BEAT_MISSING, "beatId": beat.beat_id, "event": beat.event})
    for drop in plan.adaptation.dropped:
        beat = by_id.get(drop.beat_id)
        if beat is None or not is_critical(beat):
            continue
        if present(drop.function_carried_by) is False:
            warnings.append({"code": CARRIER_MISSING, "beatId": drop.beat_id, "event": beat.event,
                             "carrierId": drop.function_carried_by,
                             "carrierEvent": by_id[drop.function_carried_by].event})
    resolution = [bid for bid in plan.structure.resolution if bid in shown]
    told = [present(bid) for bid in resolution]
    if resolution and all(t is False for t in told):
        warnings.append({"code": RESOLUTION_MISSING, "beatId": resolution[-1], "event": by_id[resolution[-1]].event})
    climax_at = [order[s] for s in mapping.get(climax, []) if s in order]
    resolution_at = [order[s] for bid in resolution for s in mapping.get(bid, []) if s in order]
    if climax_at and resolution_at and max(resolution_at) < min(climax_at):
        warnings.append({"code": RESOLUTION_BEFORE_CLIMAX, "beatId": resolution[-1]})

    total = round(sum(float(s.get("estimated_duration_sec") or 0) for s in (script or {}).get("scenes") or []), 1)
    target = float(target_sec) if isinstance(target_sec, int | float) and target_sec > 0 else None
    allowed = tolerance(target) if target is not None else None
    if target is not None and abs(total - target) > allowed:
        warnings.append({"code": DURATION_OFF, "totalSec": total, "targetSec": target})
    return {
        "version": CHECK_VERSION,
        "planDigest": plan_digest(plan),
        "scriptDigest": script_digest,
        "warnings": warnings,
        "beatScenes": mapping,
        "beatSources": sources,
        "unchecked": unknown,
        "totalSec": total,
        "targetSec": target,
        "toleranceSec": allowed,
    }
