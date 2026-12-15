#!/usr/bin/env python
"""
Read-only audit: which language is each RC3 output field in? (#1010)

No writes, no provider calls, no spend. Walks every RC3 run on the connected Firestore:

  projects/{p}/rc3Runs/{r}                                    story (storyPack) + adaptation (script)
    .../directions/{d}                                        direction
    .../directions/{d}/storyboards/{s}                        storyboard
    .../storyboards/{s}/videoPlans/{plan}                     generation (provider_prompt)

For each free-text field (spec section 1, finding 2) it counts values that are Hangul-only,
Latin-only, mixed or empty, using `hangul_share` with quoted spans removed. Provider-bound
fields (start_state, visual_instruction, provider_prompt) also get their share distribution so
the D5 threshold (`FLAG_SHARE`) can be confirmed or moved, and a count of values above it.

Results are split by the `promptVersion` recorded on the stage's own call (v1 = before the
language block, v2 = after). Docs with no recorded call count as "unknown".

A project with ``outputLanguage: "en"`` (#1122) is counted apart, in a second table: the share of Hangul letters in
every field, glossary descriptions included, and how many values are above ``FLAG_SHARE``. Names and quoted source
text are expected there; anything else flagged is a stage that drifted to Korean.

Usage:
    python scripts/audit_rc3_language.py --env-file sandbox/.env
    python scripts/audit_rc3_language.py --env-file sandbox/.env --verbose
"""

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

# stage -> (call stage name candidates, [(field label, provider_bound)])
PROVIDER_BOUND = {"start_state", "visual_instruction", "provider_prompt"}

# Hangul share >= this is "Hangul-only"; <= LATIN_MAX is "Latin-only"; else "mixed".
HANGUL_MIN = 0.95
LATIN_MAX = 0.05


def classify(share: float, has_letters: bool) -> str:
    if not has_letters:
        return "empty"
    if share >= HANGUL_MIN:
        return "hangul"
    if share <= LATIN_MAX:
        return "latin"
    return "mixed"


def version_of(doc: dict[str, Any], stage_hint: str) -> str:
    """promptVersion of the call that produced this doc's content."""
    calls = doc.get("calls") or []
    for call in calls:
        if stage_hint in str(call.get("stage", "")):
            return str(call.get("promptVersion") or "unknown")
    if calls:
        return str(calls[-1].get("promptVersion") or "unknown")
    return "unknown"


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def collect_story(pack: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for e in pack.get("entities") or []:
        out["story.entities.display_name"] += strings(e.get("display_name"))
        out["story.entities.facts"] += strings(e.get("facts"))
    for ev in pack.get("events") or []:
        for k in ("cause", "result", "knowledge_state"):
            out[f"story.events.{k}"] += strings(ev.get(k))
    for loc in pack.get("locations") or []:
        out["story.locations.facts"] += strings(loc.get("facts"))
    out["story.unknowns"] += strings(pack.get("unknowns"))
    return out


def collect_adaptation(script: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for scene in script.get("scenes") or []:
        out["adaptation.scenes.purpose"] += strings(scene.get("purpose"))
        out["adaptation.scenes.time_context"] += strings(scene.get("time_context"))
        for beat in scene.get("beats") or []:
            out["adaptation.beats.text"] += strings(beat.get("text"))
    for ch in script.get("adaptation_changes") or []:
        out["adaptation.changes.reason"] += strings(ch.get("reason"))
    return out


def collect_direction(direction: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for shot in direction.get("shots") or []:
        for k in (
            "composition", "focus", "purpose", "camera_movement",
            "entry_state", "exit_state", "audio_intent",
        ):
            out[f"direction.shots.{k}"] += strings(shot.get(k))
        for act in shot.get("acting") or []:
            out["direction.shots.acting.instruction"] += strings(act.get("instruction"))
    return out


def collect_storyboard(storyboard: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for frame in storyboard.get("frames") or []:
        out["storyboard.frames.start_state"] += strings(frame.get("start_state"))
        out["storyboard.frames.visual_instruction"] += strings(frame.get("visual_instruction"))
    return out


def collect_generation(generation: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for job in generation.get("jobs") or []:
        out["generation.jobs.provider_prompt"] += strings(job.get("provider_prompt"))
    return out


def collect_issues(label: str, issues: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for issue in issues or []:
        if isinstance(issue, dict):
            out[f"{label}.issues.message"] += strings(issue.get("message"))
    return out


def collect_glossary(glossary: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for entity in glossary or []:
        for variant in entity.get("variants") or []:
            out["glossary.variants.description"] += strings(variant.get("description"))
    return out


class Tally:
    def __init__(self, every_field: bool = False) -> None:
        self.every_field = every_field  # #1122: an English project's shares are kept for every field
        # (version, field) -> Counter(kind) ; shares only kept for provider-bound fields
        self.kinds: dict[tuple[str, str], Counter] = defaultdict(Counter)
        self.shares: dict[tuple[str, str], list[float]] = defaultdict(list)
        self.examples: dict[tuple[str, str], list[str]] = defaultdict(list)

    def add(self, version: str, fields: dict[str, list[str]], verbose: bool) -> None:
        from app.core.rc3_language import hangul_share, strip_allowed

        for field, values in fields.items():
            leaf = field.rsplit(".", 1)[-1]
            for text in values:
                has_letters = any(c.isalpha() for c in strip_allowed(text))
                share = hangul_share(text)
                key = (version, field)
                self.kinds[key][classify(share, has_letters)] += 1
                if (self.every_field or leaf in PROVIDER_BOUND) and has_letters:
                    self.shares[key].append(share)
                    if verbose and share > LATIN_MAX and len(self.examples[key]) < 3:
                        self.examples[key].append(text[:100])


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    return sorted_vals[min(len(sorted_vals) - 1, int(p * len(sorted_vals)))]


async def audit(verbose: bool) -> None:
    from google.cloud.firestore_v1.base_query import FieldFilter

    from app.core.rc3_language import FLAG_SHARE
    from app.services.firestore import get_db

    db = get_db()
    korean, english = Tally(), Tally(every_field=True)
    counts: Counter = Counter()

    projects = db.collection("projects")
    english_ids: set[str] = set()
    async for project_snap in projects.where(filter=FieldFilter("outputLanguage", "==", "en")).stream():
        english_ids.add(project_snap.id)
        data = await projects.document(project_snap.id).collection("idConverter").document("data").get()
        english.add("glossary", collect_glossary((data.to_dict() or {}).get("glossary")), verbose)

    async for run_snap in db.collection_group("rc3Runs").stream():
        run = run_snap.to_dict() or {}
        counts["runs"] += 1
        tally = english if run_snap.reference.parent.parent.id in english_ids else korean
        v = version_of(run, "story")
        tally.add(v, collect_story(run.get("storyPack") or {}), verbose)
        tally.add(version_of(run, "adaptation"), collect_adaptation(run.get("script") or {}), verbose)
        tally.add(v, collect_issues("story", run.get("storyIssues")), verbose)
        tally.add(version_of(run, "adaptation"), collect_issues("adaptation", run.get("scriptIssues")), verbose)

        async for d_snap in run_snap.reference.collection("directions").stream():
            direction_doc = d_snap.to_dict() or {}
            counts["directions"] += 1
            tally.add(
                version_of(direction_doc, "direction"),
                collect_direction(direction_doc.get("direction") or {}),
                verbose,
            )
            async for s_snap in d_snap.reference.collection("storyboards").stream():
                sb_doc = s_snap.to_dict() or {}
                counts["storyboards"] += 1
                tally.add(
                    version_of(sb_doc, "storyboard"),
                    collect_storyboard(sb_doc.get("storyboard") or {}),
                    verbose,
                )
                async for p_snap in s_snap.reference.collection("videoPlans").stream():
                    plan_doc = p_snap.to_dict() or {}
                    counts["videoPlans"] += 1
                    tally.add(
                        version_of(plan_doc, "generation"),
                        collect_generation(plan_doc.get("generation") or {}),
                        verbose,
                    )

    print(f"runs: {counts['runs']}  directions: {counts['directions']}  "
          f"storyboards: {counts['storyboards']}  videoPlans: {counts['videoPlans']}")
    print(f"English projects: {len(english_ids)}")
    print(f"flag threshold FLAG_SHARE = {FLAG_SHARE}\n")
    tally = korean
    print(f"{'version':<9}{'field':<42}{'hangul':>8}{'latin':>8}{'mixed':>8}{'empty':>7}")
    for (version, field), kinds in sorted(tally.kinds.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        print(
            f"{version:<9}{field:<42}{kinds['hangul']:>8}{kinds['latin']:>8}"
            f"{kinds['mixed']:>8}{kinds['empty']:>7}"
        )

    print("\nProvider-bound fields: share of Hangul letters (quotes removed)")
    print_shares(tally, FLAG_SHARE)
    if english_ids:
        print("\nEnglish projects: share of Hangul letters in every field (quotes removed)")
        print_shares(english, FLAG_SHARE)


def print_shares(tally: Tally, flag_share: float) -> None:
    print(f"{'version':<9}{'field':<42}{'n':>6}{'>thr':>6}{'p50':>7}{'p90':>7}{'max':>7}")
    for (version, field), shares in sorted(tally.shares.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        s = sorted(shares)
        over = sum(1 for x in s if x > flag_share)
        print(
            f"{version:<9}{field:<42}{len(s):>6}{over:>6}{pct(s, .5):>7.2f}{pct(s, .9):>7.2f}{s[-1]:>7.2f}"
        )
        for ex in tally.examples.get((version, field), []):
            print(f"    e.g. {ex!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 output language audit (read-only).")
    parser.add_argument("--verbose", action="store_true", help="Show example Korean-leaning provider text")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.verbose))


if __name__ == "__main__":
    main()
