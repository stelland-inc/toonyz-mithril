"""#827 (Gap 3 Step 1): does Stage 05 output actually contradict character canon?

Gates the whole canon gap. Stage 05 is never told the character masters -- canon is
consumed for *appearance* at stage 06 and nowhere else (`characterPromptAssembly.ts`,
target `'image'`). If adapted scenes contradict `fixedAttributes` / `relationships`
rarely, then injection (#829) and knowledge state (#831) are solving a problem the
model does not have, and the gap scopes down to #830 as a monitor.

Same discipline as `probe_pattern_beat_alignment.py` (#815), which is why that build
was justified rather than assumed.

**Run `inspect_character_canon.py` first.** That is Step 0 -- which series carry canon
at all. This probe assumes the answer and takes the series id as an argument.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_canon_violation.py --series-id this-life --sample 40

Writes results.json + summary.json under --out (default ./canon_violation_probe/).
Read-only against Firestore. Enables the canon gate in this process only, never on disk.

Three design choices that carry the result, each argued at its definition below:

1. Scenes come from `projects/{id}/storyAdaptation/data/parts/*`, not from job docs
   (`_fetch_scenes`).
2. Canon is read through #828's loader helpers but re-shaped structurally, because
   `load_character_canon` returns prose and this probe reports per category
   (`_structured_canon`).
3. The control arm relabels a *different* character's canon to the target's name
   (`_control_donor`). Without the relabel the control measures nothing.
"""

import argparse
import asyncio
import json
import random
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Canon is authored in Korean and so is most scene text. A Windows console defaults to
# cp1252 and dies mid-run on the first character name. Same guard as
# inspect_character_canon.py.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from google.cloud.firestore_v1.base_query import FieldFilter  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.providers.llm import get_llm_provider  # noqa: E402
from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers import character_canon  # noqa: E402
from app.workers.handlers.character_canon import (  # noqa: E402
    _load_masters,
    _load_overrides,
    _master_fixed_attributes,
    _strip_timeline_marker,
)

# The categories the issue asks for by name: "violation rate per category (appearance,
# relationship, role), not one scalar -- the categories have different fixes." An
# appearance contradiction is fixed by injecting fixedAttributes; a relationship
# contradiction is fixed by injecting the graph edges that have never reached a prompt
# (Finding D); a role contradiction is a summary/role problem. Rolling them into one
# number would hide which of the three, if any, justifies #829.
CATEGORIES = ("appearance", "relationship", "role")
OTHER_CATEGORY = "other"  # judge returned something off-enum; counted, never silently dropped

# Verdict thresholds. Judgement calls, stated here so the report can be argued with
# rather than reverse-engineered from the code.
#   - The control arm must actually fire. If feeding deliberately wrong canon produces
#     few violations, the judge cannot see contradictions and *no* actual rate is
#     readable -- neither high nor low.
#   - Separation is the real signal: control minus actual.
#   - Below LOW_VIOLATION_RATE the gap does not pay for injection.
MIN_CONTROL_RATE = 0.30
MIN_SEPARATION = 0.15
LOW_VIOLATION_RATE = 0.10

JUDGE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "violations": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "category": {
                        "type": "STRING",
                        "enum": list(CATEGORIES),
                        "description": "appearance | relationship | role",
                    },
                    "canonFact": {"type": "STRING", "description": "The canon line contradicted."},
                    "sceneEvidence": {"type": "STRING", "description": "The scene text that contradicts it."},
                    "explanation": {"type": "STRING"},
                },
                "required": ["category", "canonFact", "sceneEvidence", "explanation"],
            },
        },
        "reasoning": {"type": "STRING"},
    },
    "required": ["violations", "reasoning"],
}

# "Contradiction, not absence" is the load-bearing instruction. Adapted scenes are a
# compressed retelling: almost every canon fact is absent from any given scene, and a
# judge that scores absence reports ~100% violations in both arms and measures nothing.
JUDGE_PROMPT_TMPL = """You are checking whether a scene from an adapted video script contradicts a character's established canon.

CHARACTER CANON for {character_name}:
{canon}

SCENE (as adapted):
{scene}

List only DIRECT CONTRADICTIONS between the scene and the canon above.

Rules:
- A canon fact simply not being mentioned in the scene is NOT a violation. Scenes are compressed; most canon is absent from any one scene. Absence is expected.
- Report a violation only when the scene states or clearly implies something that cannot both be true with a canon fact.
- Category "appearance": contradicts a fixed attribute or episode delta (physical traits, clothing, possessions, age, condition).
- Category "relationship": contradicts a stated relationship - wrong relation type, or the characters treat each other in a way the canon relationship rules out.
- Category "role": contradicts the character's role, position, or summary.
- Quote the canon line and the scene text for each violation.
- If there are no contradictions, return an empty violations array. An empty array is a normal and expected result.
"""


@dataclass
class PairResult:
    """One (scene, character) pair, scored in both arms."""

    project_id: str
    part_index: int
    scene_index: int
    scene_title: str
    character_id: str
    character_name: str
    canon_fact_count: int
    control_donor_id: str
    actual_violations: list[dict] = field(default_factory=list)
    control_violations: list[dict] = field(default_factory=list)
    actual_reasoning: str = ""
    control_reasoning: str = ""

    def categories(self, arm: str) -> set[str]:
        violations = self.actual_violations if arm == "actual" else self.control_violations
        return {
            v.get("category") if v.get("category") in CATEGORIES else OTHER_CATEGORY
            for v in violations
        }


# ---------------------------------------------------------------------------
# Canon
# ---------------------------------------------------------------------------


def _structured_canon(master: dict, override: dict | None) -> dict:
    """`master + override`, kept structural rather than rendered to prose.

    #828's `resolve_character_prompt` produces one string. That is the right shape for
    the prompt injection it exists for (#829), and the wrong shape here: this probe
    reports per category, so it needs to know which line came from `fixedAttributes`
    and which from `relationships`. The reads are still #828's -- `_load_masters` and
    `_load_overrides` -- so the resolution path being measured is the one that will
    ship, not a parallel reimplementation.

    Relationships are included even though nothing in the pipeline emits them today
    (Finding D). That is the point: if relationship contradictions turn out to be the
    bulk of the violations, the dead `relationships[]` edges are the fix, and #829's
    content decision is settled by measurement instead of taste.
    """
    fixed = [a for a in _master_fixed_attributes(master) if isinstance(a, dict)]
    overrides = [a for a in ((override or {}).get("attributes") or []) if isinstance(a, dict)]
    relationships = [r for r in (master.get("relationships") or []) if isinstance(r, dict)]

    return {
        "characterId": str(master.get("id") or ""),
        "characterName": str(master.get("name") or ""),
        "aliases": [str(a) for a in (master.get("aliases") or []) if a],
        "role": str(master.get("role") or ""),
        "summary": str(master.get("summary") or ""),
        "fixedAttributes": fixed,
        "episodeDeltas": overrides,
        "relationships": relationships,
    }


def _canon_fact_count(canon: dict) -> int:
    """How many contradictable facts this character carries.

    A master row with a name and nothing else cannot be violated, and scoring it drags
    the rate toward zero for a reason that has nothing to do with the model's
    behaviour. Pairs below --min-facts are excluded and the exclusion is reported.
    """
    return (
        len(canon["fixedAttributes"])
        + len(canon["episodeDeltas"])
        + len(canon["relationships"])
        + (1 if canon["role"] else 0)
        + (1 if canon["summary"] else 0)
    )


def _attr_line(attribute: dict, annotate_timeline: bool = False) -> str:
    """`annotate_timeline` is #836's treatment C, off by default.

    Off, this is byte-for-byte what it was before #836 -- #827's two arms must not
    move because a third arm was added. On, a trailing timeline parenthetical is
    lifted out of the label into a `[marker]` prefix, using
    `character_canon._strip_timeline_marker` rather than a second regex, so the
    arm measures the treatment that actually ships instead of a lookalike.
    """
    category = str(attribute.get("category") or "").strip()
    name = str(attribute.get("attributeName") or attribute.get("attribute_name") or "").strip()
    value = str(attribute.get("value") or "").strip()
    episode = str(attribute.get("episodeLabel") or attribute.get("episode_label") or "").strip()

    marker = ""
    if annotate_timeline:
        category, category_marker = _strip_timeline_marker(category)
        name, attribute_marker = _strip_timeline_marker(name)
        marker = category_marker or attribute_marker

    label = " / ".join(p for p in (category, name) if p and p != category) or category or name
    if marker:
        label = f"[{marker}] {label}" if label else f"[{marker}]"
    line = f"{label}: {value}" if label and value else (value or label)
    return f"[{episode}] {line}" if episode else line


def _rel_line(relationship: dict) -> str:
    target = str(relationship.get("targetName") or relationship.get("target_name") or "").strip()
    rel_type = str(
        relationship.get("relationshipType") or relationship.get("relationship_type") or ""
    ).strip()
    description = str(relationship.get("description") or "").strip()
    head = " -> ".join(p for p in (target, rel_type) if p)
    return f"{head}: {description}" if description else head


def render_canon(canon: dict, display_name: str, timeline_variant: dict | None = None) -> str:
    """Sectioned so the judge's category labels have something to point at.

    `timeline_variant` is #836's A+C treatment, and passing it is the *only*
    difference between the untreated and treated arms -- same function, same
    section order, same everything else. A separate renderer for the treated arm
    would have confounded the treatment with its formatting, which is the one
    thing an A/B of a prompt change cannot afford.

    Pass it only for a token whose glossary name carries more than one variant.
    That mirrors the shipping gate in
    `character_canon.render_character_scene_prompt`: a single-variant token names
    exactly one timeline, so there is nothing for the treatment to disambiguate
    and both arms must be identical.
    """
    blocks: list[str] = [f"Name: {display_name}"]
    # A -- the variant's own description as scene-time context, above the facts it
    # is meant to help the judge reconcile.
    variant_description = str((timeline_variant or {}).get("description") or "").strip()
    if variant_description:
        blocks.append(f"Scene-time context: {variant_description}")
    annotate = bool(timeline_variant)
    if canon["role"]:
        blocks.append(f"Role: {canon['role']}")
    if canon["summary"]:
        blocks.append(f"Summary: {canon['summary']}")

    fixed = [_attr_line(a, annotate) for a in canon["fixedAttributes"]]
    fixed = [line for line in fixed if line]
    if fixed:
        blocks.append("Fixed attributes (appearance):\n" + "\n".join(f"- {v}" for v in fixed))

    deltas = [_attr_line(a, annotate) for a in canon["episodeDeltas"]]
    deltas = [line for line in deltas if line]
    if deltas:
        blocks.append("Episode deltas (appearance at this episode):\n" + "\n".join(f"- {v}" for v in deltas))

    rels = [_rel_line(r) for r in canon["relationships"]]
    rels = [line for line in rels if line]
    if rels:
        blocks.append("Relationships:\n" + "\n".join(f"- {v}" for v in rels))

    return "\n\n".join(blocks)


# ---------------------------------------------------------------------------
# Scenes
# ---------------------------------------------------------------------------


async def _projects_for_series(db, series_id: str) -> list[str]:
    query = db.collection("projects").where(filter=FieldFilter("seriesId", "==", series_id))
    return [doc.id async for doc in query.stream()]


async def _fetch_scenes(db, project_id: str) -> list[tuple[int, list[dict]]]:
    """(part_index, adaptedScenes) for one project.

    Read from `projects/{id}/storyAdaptation/data/parts/*`, not from
    `job_queue.story_adaptation_result`. The parts collection is the durable store the
    pipeline actually reads downstream; job docs are the transport and get cleaned up
    (`scripts/cleanup_stuck_jobs.py`, `/admin` job cleanup). Sampling the transport
    would bias toward recent runs and lose the history the rate is supposed to cover.

    Falls back to the legacy root document, which is where single-part projects wrote
    before the parts split (`storyAdaptation.ts:56-66` does the same fallback).
    """
    base = db.collection("projects").document(project_id).collection("storyAdaptation").document("data")

    parts: list[tuple[int, list[dict]]] = []
    async for doc in base.collection("parts").stream():
        data = doc.to_dict() or {}
        scenes = data.get("adaptedScenes") or data.get("adapted_scenes") or []
        if not scenes:
            continue
        raw_index = data.get("partIndex")
        if raw_index is None:
            suffix = doc.id.replace("part_", "")
            raw_index = int(suffix) if suffix.isdigit() else 0
        parts.append((int(raw_index), scenes))

    if parts:
        return parts

    snapshot = await base.get()
    if snapshot.exists:
        data = snapshot.to_dict() or {}
        scenes = data.get("adaptedScenes") or data.get("adapted_scenes") or []
        if scenes:
            return [(int(data.get("partIndex") or 0), scenes)]
    return []


def render_scene(scene: dict, character_name: str) -> str:
    """The scene as the judge sees it: narrative fields only.

    Cinematics (shot type, camera movement, palette) are dropped deliberately. They
    cannot contradict character canon, and every extra field is another place for the
    judge to find a spurious "violation".
    """
    lines = [
        f"Scene: {scene.get('sceneTitle') or scene.get('scene_title') or ''}",
        f"Narrative beat: {scene.get('narrativeBeat') or scene.get('narrative_beat') or ''}",
        f"Characters in scene: {', '.join(scene.get('charactersFeatured') or scene.get('characters_featured') or [])}",
        "",
    ]
    for clip in scene.get("clips") or []:
        if not isinstance(clip, dict):
            continue
        index = clip.get("clipIndex", clip.get("clip_index", "?"))
        parts = [f"Clip {index}: {clip.get('action') or ''}"]
        for label, key, alt in (
            ("dialogue", "dialogue", "dialogue"),
            ("inner thought", "internalThought", "internal_thought"),
            ("emotional beat", "emotionalBeat", "emotional_beat"),
            ("narrative", "clipNarrative", "clip_narrative"),
        ):
            value = clip.get(key) or clip.get(alt)
            if value:
                parts.append(f"  {label}: {value}")
        emotions = clip.get("characterEmotions") or clip.get("character_emotions") or {}
        if isinstance(emotions, dict):
            # Only this character's emotion -- another character's state is not this
            # character's canon and is a common source of misattributed violations.
            mine = emotions.get(character_name)
            if mine:
                parts.append(f"  {character_name} emotion: {mine}")
        lines.append("\n".join(parts))
    return "\n".join(lines)


def _norm(value: str) -> str:
    return "".join(str(value or "").split()).lower()


async def _glossary_token_names(db, project_id: str) -> dict[str, str]:
    """`C_ELISA_PRESENT` -> `엘리사`, from the project's IdConverter glossary.

    **The join stage 05 and the canon store do not share.** Adapted scenes name
    characters by glossary variant id (`charactersFeatured: ["C_ELISA_PRESENT",
    "C_LEON_TEEN"]`), and `characterMasters` is keyed by master id with a Korean
    display name (`C001` / `엘리사 오베른`). Nothing links them directly:
    `MasterCharacterDocument.canonicalIds` is documented as holding ID tokens
    (`types.ts:689-692`) but the live this-life documents hold UUIDs, so it cannot
    carry this join today.

    The glossary can: `projects/{id}/idConverter/data.glossary` is a list of
    `{name, type, variants: [{id, ageCategory, description}]}`, and its `name` is the
    same Korean name the master carries. Token -> glossary name -> master.

    This is not a probe detail. #829 injects canon into a prompt whose character
    handles are these tokens, and #830 validates scenes that use them -- both need
    this same bridge, and neither issue mentions it.
    """
    snapshot = (
        await db.collection("projects")
        .document(project_id)
        .collection("idConverter")
        .document("data")
        .get()
    )
    if not snapshot.exists:
        return {}
    entries = (snapshot.to_dict() or {}).get("glossary") or []
    tokens: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        # Locations and props share the glossary; only characters can violate
        # character canon.
        if str(entry.get("type") or "").upper() not in ("", "CHARACTER"):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        for variant in entry.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id"):
                tokens[str(variant["id"])] = name
    return tokens


def _match_canon(
    featured: str, canon_by_id: dict[str, dict], token_names: dict[str, str]
) -> tuple[dict | None, str]:
    """(canon, reason) for one `charactersFeatured` entry.

    Two hops, because the scene may hold either a glossary token or a plain name:
    token -> glossary name (when the entry is a token), then name -> master.

    The name hop tolerates containment in either direction -- the glossary says
    `엘리사`, the master says `엘리사 오베른`, and neither side is going to change.
    Containment is required to be **unique**: two masters matching one name is an
    ambiguous join, and silently taking the first would attribute one character's
    violations to another. Ambiguity is reported, not resolved.
    """
    raw = str(featured or "").strip()
    if not raw:
        return None, "empty"

    name = token_names.get(raw, raw)
    needle = _norm(name)
    if not needle:
        return None, "empty"

    for canon in canon_by_id.values():
        for candidate in (canon["characterName"], canon["characterId"], *canon["aliases"]):
            if candidate and _norm(candidate) == needle:
                return canon, "exact"

    partial = [
        canon
        for canon in canon_by_id.values()
        if any(
            candidate
            and (needle in _norm(candidate) or _norm(candidate) in needle)
            for candidate in (canon["characterName"], *canon["aliases"])
        )
    ]
    if len(partial) == 1:
        return partial[0], "partial"
    if len(partial) > 1:
        return None, "ambiguous"
    return None, "unmatched-token" if raw in token_names else "no-glossary-entry"


def _control_donor(target: dict, present_ids: set[str], pool: list[dict], rng: random.Random) -> dict | None:
    """A different character's canon, to be presented under the target's name.

    The relabel is what makes the control a control. Handing the judge canon for a
    character who is not in the scene produces an empty violation list every time --
    the judge correctly says "this character does not appear", and the arm measures
    the judge's ability to read a name, not its ability to detect a contradiction.
    Relabelled, the arm asks the actual question: given canon that is wrong for this
    character, does the judge notice?

    A high control rate is therefore the *expected* result, and a low one is the
    finding that invalidates the whole run.

    Donors are excluded if they appear in the scene (their canon may legitimately be
    consistent with what the scene shows) or carry no facts.
    """
    candidates = [
        c
        for c in pool
        if c["characterId"] != target["characterId"]
        and c["characterId"] not in present_ids
        and _canon_fact_count(c) > 0
    ]
    if not candidates:
        return None
    # Richest donors first, then random among the top: a donor with one attribute
    # gives the judge almost nothing to contradict and softens the control.
    candidates.sort(key=_canon_fact_count, reverse=True)
    return rng.choice(candidates[: max(3, len(candidates) // 2)])


# ---------------------------------------------------------------------------
# Judging
# ---------------------------------------------------------------------------


async def score_pair(provider, model, api_key, canon_text: str, scene_text: str, character_name: str):
    prompt = JUDGE_PROMPT_TMPL.format(
        character_name=character_name, canon=canon_text, scene=scene_text
    )
    parsed, _usage = await provider.generate_structured(
        model=model,
        prompt=prompt,
        response_schema=JUDGE_SCHEMA,
        api_key=api_key,
        temperature=0.0,
        meta={"stage": "probe_canon_violation"},
    )
    violations = parsed.get("violations") or []
    violations = [v for v in violations if isinstance(v, dict)]
    return violations, parsed.get("reasoning", "")


def _rate(results: list[PairResult], arm: str, category: str | None = None) -> float:
    if not results:
        return 0.0
    if category is None:
        hits = sum(1 for r in results if r.categories(arm))
    else:
        hits = sum(1 for r in results if category in r.categories(arm))
    return hits / len(results)


def _verdict(results: list[PairResult]) -> tuple[str, list[str]]:
    actual = _rate(results, "actual")
    control = _rate(results, "control")
    separation = control - actual

    if control < MIN_CONTROL_RATE or separation < MIN_SEPARATION:
        return "UNREADABLE", [
            f"Control arm fired on only {control:.1%} of pairs (separation {separation:+.1%}).",
            "Deliberately wrong canon did not produce violations, so the judge cannot",
            "detect contradictions in this material. The actual rate is not evidence of",
            "anything -- do NOT read it as a low violation rate.",
            "Fix the judge (or the canon rendering) and re-run before deciding #829.",
        ]
    if actual < LOW_VIOLATION_RATE:
        return "NO-GO", [
            f"Actual violation rate {actual:.1%} against a working control ({control:.1%},",
            f"separation {separation:+.1%}). Stage 05 rarely contradicts canon it was",
            "never told, so injection (#829) and knowledge state (#831) are solving a",
            "problem that does not show up in output.",
            "Scope the gap down to #830 as a monitor and stop.",
        ]
    return "GO", [
        f"Actual violation rate {actual:.1%} against a working control ({control:.1%},",
        f"separation {separation:+.1%}). Contradictions are real and measurable.",
        "#829's injection is justified; use the per-category rates below to decide what",
        "goes in the block -- relationship violations mean the dead relationships[] edges",
        "(Finding D) are the fix, not more appearance text.",
    ]


# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    """Parsed outside the event loop -- argparse exits via SystemExit for --help, and
    inside asyncio.run that surfaces as a traceback (same reason as
    inspect_character_canon.py).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", required=True, help="run inspect_character_canon.py first to pick one")
    parser.add_argument(
        "--override-project-id",
        default=None,
        help=(
            "force the project key used to read episodeOverrides. Needed when overrides "
            "were imported under a key with no project document -- this-life's principal "
            "cast lives under 'episode-001', which no projects query will ever return."
        ),
    )
    parser.add_argument("--sample", type=int, default=40, help="(scene, character) pairs to score")
    parser.add_argument("--min-facts", type=int, default=2, help="skip characters with fewer contradictable facts")
    parser.add_argument("--provider", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", default="./canon_violation_probe")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "resolve canon, pair it against scenes and print one rendered pair, then stop "
            "before any judge call. Everything that can be wrong about the sampling is "
            "visible here for free; the LLM half costs 2 calls per pair."
        ),
    )
    return parser.parse_args()


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    provider_id = args.provider or settings.story_adaptation_llm_provider
    model = args.model or settings.story_adaptation_llm_model

    # Read-only probe: the gate is OFF by default and stays off on disk. Only the
    # helpers are used here, but flip it for consistency with the inspector so a
    # future switch to the public loader does not change behaviour.
    character_canon.settings.character_canon_enabled = True

    db = get_db()
    rng = random.Random(args.seed)

    masters = await _load_masters(args.series_id)
    if not masters:
        print(f"No character masters under series '{args.series_id}'.")
        print("Step 0 fails -- run inspect_character_canon.py to see which series carry data.")
        return 1

    project_ids = await _projects_for_series(db, args.series_id)
    print(f"series '{args.series_id}': {len(masters)} masters, {len(project_ids)} project(s)")
    if not project_ids:
        print("No project carries this seriesId -- nothing to score. Check for a duplicate")
        print("series id (scripts/repoint_series_id.py) before concluding the data is missing.")
        return 1

    candidates: list[dict] = []
    scenes_seen = 0
    spoiler_scored = 0
    skipped_thin = 0
    match_reasons: Counter = Counter()
    unresolved: Counter = Counter()

    for project_id in project_ids:
        override_key = args.override_project_id or project_id
        token_names = await _glossary_token_names(db, project_id)
        overrides = await _load_overrides(args.series_id, override_key, masters)
        canon_by_id = {
            str(m.get("id")): _structured_canon(m, overrides.get(str(m.get("id"))))
            for m in masters
            if isinstance(m, dict) and m.get("id")
        }
        for canon in canon_by_id.values():
            canon["factCount"] = _canon_fact_count(canon)
        pool = list(canon_by_id.values())

        if not overrides:
            print(
                f"  {project_id}: no episode overrides under key '{override_key}' -- "
                "resolving master-only (see --override-project-id)"
            )

        for part_index, scenes in await _fetch_scenes(db, project_id):
            for scene_index, scene in enumerate(scenes):
                if not isinstance(scene, dict) or not scene.get("clips"):
                    continue
                scenes_seen += 1
                if scene.get("spoilerScore") is not None:
                    spoiler_scored += 1
                featured = scene.get("charactersFeatured") or scene.get("characters_featured") or []

                # Resolve the whole cast first. The donor exclusion needs the set of
                # master ids present in the scene, and `charactersFeatured` holds
                # glossary tokens -- comparing donor *names* against tokens would
                # never exclude anything and would quietly let a character in the
                # scene act as their own control.
                matched: list[tuple[str, dict]] = []
                for name in featured:
                    canon, reason = _match_canon(str(name), canon_by_id, token_names)
                    match_reasons[reason] += 1
                    if canon is None:
                        unresolved[str(name)] += 1
                        continue
                    matched.append((str(name), canon))
                present_ids = {canon["characterId"] for _, canon in matched}

                for display_name, canon in matched:
                    if canon["factCount"] < args.min_facts:
                        skipped_thin += 1
                        continue
                    donor = _control_donor(canon, present_ids, pool, rng)
                    if donor is None:
                        continue
                    candidates.append(
                        {
                            "project_id": project_id,
                            "part_index": part_index,
                            "scene_index": scene_index,
                            "scene": scene,
                            "canon": canon,
                            "donor": donor,
                            "display_name": display_name,
                        }
                    )

    print(f"{scenes_seen} scenes scanned -> {len(candidates)} scorable (scene, character) pairs")
    print(f"  skipped {skipped_thin} pair(s): character carries < {args.min_facts} contradictable facts")

    # Join coverage is a result in its own right, not debug output. Stage 05 names
    # characters by glossary token and canon is keyed by master name; if most mentions
    # do not resolve, the violation rate is computed over a biased slice of the cast
    # and the report has to say so.
    total_mentions = sum(match_reasons.values())
    resolved = match_reasons["exact"] + match_reasons["partial"]
    if total_mentions:
        print(
            f"  canon join: {resolved}/{total_mentions} character mentions resolved"
            f" ({resolved / total_mentions:.0%})"
            f" [{', '.join(f'{k}={v}' for k, v in sorted(match_reasons.items()))}]"
        )
    if unresolved:
        top = ", ".join(f"{name} x{count}" for name, count in unresolved.most_common(8))
        print(f"  unresolved: {top}")

    if not candidates:
        print("\nNothing to score. Either no scene names a character that has canon, or every")
        print("matched character is too thin. This is an 'insufficient data' outcome, not a")
        print("low violation rate -- report it as such.")
        return 1

    # Finding E: spoilerScore is written only behind judge_gate4_enabled (default False),
    # then sampled at 30% and capped at 12 scenes. Reported, never planned around.
    print(
        f"  spoilerScore present on {spoiler_scored}/{scenes_seen} scenes"
        + ("" if spoiler_scored else " -- as expected; Gate 4 has been off. No second signal.")
    )

    rng.shuffle(candidates)
    sample = candidates[: args.sample]

    if args.dry_run:
        first = sample[0]
        display_name = first["display_name"]
        donor = first["donor"]
        control_text = render_canon(donor, display_name)
        if donor["characterName"]:
            control_text = control_text.replace(donor["characterName"], display_name)
        print(f"\nDRY RUN -- would score {len(sample)} pair(s) x 2 arms, no judge calls made.\n")
        print("=" * 72)
        print(f"SCENE (project {first['project_id']}, part {first['part_index']}, scene {first['scene_index']})")
        print("=" * 72)
        print(render_scene(first["scene"], display_name))
        print("\n" + "=" * 72)
        print(f"ACTUAL-ARM CANON for {display_name} ({first['canon']['factCount']} facts)")
        print("=" * 72)
        print(render_canon(first["canon"], display_name))
        print("\n" + "=" * 72)
        print(f"CONTROL-ARM CANON (donor {donor['characterId']}, relabelled to {display_name})")
        print("=" * 72)
        print(control_text)
        print(
            "\nCheck before spending calls: the scene names this character, the actual canon"
            "\nis theirs, and the control canon is somebody else's wearing their name."
        )
        return 0

    provider = get_llm_provider(provider_id)
    api_key = {
        "gemini": settings.gemini_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }[provider_id]
    print(f"\nScoring {len(sample)} pairs x 2 arms with {provider_id}/{model}...\n")

    sem = asyncio.Semaphore(args.concurrency)

    async def run_one(cand: dict) -> PairResult | None:
        async with sem:
            canon, donor = cand["canon"], cand["donor"]
            display_name = cand["display_name"]
            scene_text = render_scene(cand["scene"], display_name)
            actual_text = render_canon(canon, display_name)
            # The donor's own name is scrubbed out of its rendered canon, not just
            # swapped in the header: it appears inside relationship descriptions too,
            # and leaving it there tells the judge the canon belongs to someone else.
            control_text = render_canon(donor, display_name)
            if donor["characterName"]:
                control_text = control_text.replace(donor["characterName"], display_name)
            try:
                actual_v, actual_r = await score_pair(
                    provider, model, api_key, actual_text, scene_text, display_name
                )
                control_v, control_r = await score_pair(
                    provider, model, api_key, control_text, scene_text, display_name
                )
            except Exception as exc:  # noqa: BLE001 - one bad pair must not kill the run
                print(f"  ! {cand['project_id']} scene {cand['scene_index']} ({display_name}): {exc}")
                return None
            return PairResult(
                project_id=cand["project_id"],
                part_index=cand["part_index"],
                scene_index=cand["scene_index"],
                scene_title=cand["scene"].get("sceneTitle") or cand["scene"].get("scene_title") or "",
                character_id=canon["characterId"],
                character_name=display_name,
                canon_fact_count=canon["factCount"],
                control_donor_id=donor["characterId"],
                actual_violations=actual_v,
                control_violations=control_v,
                actual_reasoning=actual_r,
                control_reasoning=control_r,
            )

    outcomes = await asyncio.gather(*(run_one(c) for c in sample))
    results = [r for r in outcomes if r is not None]
    if not results:
        print("Every scoring call failed -- no result.")
        return 1

    verdict, verdict_lines = _verdict(results)
    per_category = {
        category: {
            "actual": _rate(results, "actual", category),
            "control": _rate(results, "control", category),
        }
        for category in (*CATEGORIES, OTHER_CATEGORY)
    }
    summary = {
        "seriesId": args.series_id,
        "provider": provider_id,
        "model": model,
        "pairsScored": len(results),
        "pairsAttempted": len(sample),
        "scenesScanned": scenes_seen,
        "scenesWithSpoilerScore": spoiler_scored,
        "anyCategory": {"actual": _rate(results, "actual"), "control": _rate(results, "control")},
        "perCategory": per_category,
        "verdict": verdict,
        "verdictNotes": verdict_lines,
        # Stated in the artefact, not only on stdout: with no Content PD on duty the
        # judge is unadjudicated, and a low rate cannot be shown to be genuinely low.
        "adjudication": (
            "Judge-only run, no human adjudication. The control arm establishes that the "
            "judge CAN detect contradictions; it does not establish that the judge detects "
            "ALL of them. A GO or UNREADABLE verdict stands on its own; a NO-GO should be "
            "confirmed on a subsample by a PD or director before the gap is closed."
        ),
    }

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps([asdict(r) for r in results], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"Scored {len(results)}/{len(sample)} pairs.\n")
    print(f"  {'category':<14} {'actual':>10} {'control':>10} {'separation':>12}")
    print(f"  {'any':<14} {summary['anyCategory']['actual']:>9.1%} {summary['anyCategory']['control']:>9.1%}"
          f" {summary['anyCategory']['control'] - summary['anyCategory']['actual']:>+11.1%}")
    for category in (*CATEGORIES, OTHER_CATEGORY):
        rates = per_category[category]
        if category == OTHER_CATEGORY and not rates["actual"] and not rates["control"]:
            continue
        print(f"  {category:<14} {rates['actual']:>9.1%} {rates['control']:>9.1%}"
              f" {rates['control'] - rates['actual']:>+11.1%}")

    donors = Counter(r.control_donor_id for r in results)
    print(f"\n  control donors: {len(donors)} distinct character(s)")

    print(f"\nVERDICT: {verdict}")
    for line in verdict_lines:
        print(f"  {line}")
    print(f"\n  {summary['adjudication']}")
    print(f"\nPer-pair detail: {out_dir / 'results.json'}")
    print(f"Summary:         {out_dir / 'summary.json'}")
    print("\nWrite the per-category table into docs/prd-commercial-os-gap-analysis.md §7 Gap 3.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))
