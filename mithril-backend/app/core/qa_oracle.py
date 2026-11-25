"""Compare an RC3 text run with the QA-S1 oracle (master QA plan INF-1, intent rc3-qa-has-no-known-answer).

The product checks that IDs exist; it does not check that the story was understood. These checks
compare what a run stored (glossary, story pack, script, direction, ledger) with the fixture's known
answer and fill each catalog test's ``actual``. Characters are matched by their Korean name through
the run's own glossary, since the glossary's IDs are not known in advance; paragraphs by ``P####``.

Each check returns ``{test, status: pass|fail|not_run, actual, details}``. ``not_run`` means the data
it needs is not in the run (for example a gate was off); it is never counted as a pass. Pure.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

PASS, FAIL, NOT_RUN = "pass", "fail", "not_run"


def result(test: str, status: str, actual: str, **details: Any) -> dict[str, Any]:
    return {"test": test, "status": status, "actual": actual, "details": details}


def _norm(text: Any) -> str:
    return re.sub(r"[\s\"'“”‘’.,!?…~·-]+", "", str(text or "")).lower()


# --- what the run says, indexed ----------------------------------------------------------------------


class Run:
    """The stored documents of one text run, indexed for the checks."""

    def __init__(self, oracle: dict[str, Any], episode: int, run: dict[str, Any] | None,
                 direction: dict[str, Any] | None = None, ledger: list[dict[str, Any]] | None = None,
                 glossary: list[dict[str, Any]] | None = None, previous_state: Any = None):
        self.oracle, self.episode = oracle, episode
        self.run, self.direction = run or {}, direction or {}
        self.ledger, self.glossary, self.previous_state = ledger or [], glossary or [], previous_state
        self.paragraphs = {p["paragraph"]: p for p in oracle["paragraphs"] if p["episode"] == episode}
        self.lines = {p["paragraph"]: p for p in oracle["lines"] if p["episode"] == episode}
        self.events = [e for e in oracle["events"] if e["episode"] == episode]
        self.scenes = [s for s in oracle["scenes"] if s["episode"] == episode]
        self.script = self.run.get("script") or {}
        self.script_scenes = [s for s in self.script.get("scenes") or [] if s.get("scene_id")]
        self.names = {}  # glossary variant ID -> entity name
        self.variants = {}  # glossary variant ID -> variant dict
        for entity in self.glossary:
            for variant in entity.get("variants") or []:
                if variant.get("id"):
                    self.names[str(variant["id"])] = str(entity.get("name") or "")
                    self.variants[str(variant["id"])] = variant
        self.cited: dict[str, list[tuple[str, dict[str, Any]]]] = {}  # paragraph -> [(script scene, beat)]
        for scene in self.script_scenes:
            for beat in scene.get("beats") or []:
                for ref in beat.get("source_refs") or []:
                    self.cited.setdefault(str(ref), []).append((scene["scene_id"], beat))

    def oracle_scene_of(self, paragraph: str) -> str | None:
        p = self.paragraphs.get(paragraph)
        return p["scene"] if p else None

    def oracle_scenes_of(self, script_scene: dict[str, Any]) -> list[str]:
        found = []
        for beat in script_scene.get("beats") or []:
            for ref in beat.get("source_refs") or []:
                scene = self.oracle_scene_of(str(ref))
                if scene and scene not in found:
                    found.append(scene)
        return found

    def scene_map(self) -> dict[str, list[str]]:
        """Script scene ID -> the oracle scenes its beats cite."""
        return {s["scene_id"]: self.oracle_scenes_of(s) for s in self.script_scenes}

    def name(self, entity_id: Any) -> str | None:
        return self.names.get(str(entity_id))

    def place(self, oracle_scene: str) -> str | None:
        return next((s["place"] for s in self.scenes if s["scene"] == oracle_scene), None)


def _characters(oracle: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in oracle["characters"]}


# --- script and story ----------------------------------------------------------------------------------


def check_paragraphs(r: Run) -> dict[str, Any]:
    source = r.run.get("source") or {}
    want = len(r.paragraphs)
    got, split = source.get("paragraphCount"), source.get("paragraphSplit")
    if got is None:
        return result("SCR-003", NOT_RUN, "the run records no paragraph count")
    ok = got == want and split == "line"
    return result("SCR-003", PASS if ok else FAIL, f"{got} paragraphs ({split or 'blank'} rule), oracle {want}")


def check_cast(r: Run) -> list[dict[str, Any]]:
    if not r.glossary:
        return [result("SCR-010", NOT_RUN, "no glossary"), result("SCR-011", NOT_RUN, "no glossary")]
    cast = _characters(r.oracle)
    text = " ".join(p["text"] for p in r.paragraphs.values())
    expected = {n for n, c in cast.items() if n in text or any(a in text for a in c["aliases"])}
    named = {str(e.get("name") or "") for e in r.glossary if str(e.get("type") or "").upper() == "CHARACTER"}
    aliases = {a: n for n, c in cast.items() for a in c["aliases"]}
    missing = sorted(expected - named)
    split_aliases = sorted(n for n in named if n in aliases)
    phantom = sorted(n for n in named if n not in cast and n not in aliases)
    cast_ok = not missing and not phantom
    return [
        result("SCR-010", PASS if cast_ok else FAIL,
               f"glossary characters {sorted(named)}; missing {missing or 'none'}; not in the story {phantom or 'none'}",
               missing=missing, phantom=phantom),
        result("SCR-011", FAIL if split_aliases else PASS,
               f"aliases kept as separate characters: {split_aliases or 'none'}", aliases=split_aliases),
    ]


def check_scenes(r: Run) -> list[dict[str, Any]]:
    if not r.script_scenes:
        return [result(t, NOT_RUN, "no script") for t in ("SCR-004", "SCR-005", "SCR-009")]
    mapping = r.scene_map()
    mixed = {sid: scenes for sid, scenes in mapping.items() if len({r.place(s) for s in scenes}) > 1}
    covered = {s for scenes in mapping.values() for s in scenes}
    uncovered = [s["scene"] for s in r.scenes if s["scene"] not in covered]
    scenes_ok = not mixed and not uncovered
    out = [result("SCR-004", PASS if scenes_ok else FAIL,
                  f"{len(r.script_scenes)} script scenes for {len(r.scenes)} oracle scenes; spanning two places: "
                  f"{sorted(mixed) or 'none'}; oracle scenes not cited: {uncovered or 'none'}",
                  mapping=mapping, mixed=mixed, uncovered=uncovered)]

    firsts = []
    for scene in r.script_scenes:
        refs = [int(str(ref)[1:]) for b in scene.get("beats") or [] for ref in b.get("source_refs") or []
                if re.fullmatch(r"P\d+", str(ref))]
        if refs:
            firsts.append((scene["scene_id"], min(refs)))
    inversions = [(a[0], b[0]) for a, b in zip(firsts, firsts[1:], strict=False) if b[1] < a[1]]
    declared = [c for c in r.script.get("adaptation_changes") or [] if c.get("operation") == "reorder"]
    order_ok = len(inversions) <= len(declared)
    out.append(result("SCR-005", PASS if order_ok else FAIL,
                      f"{len(inversions)} order inversion(s) {inversions or ''}; {len(declared)} declared reorder(s)",
                      inversions=inversions))

    seen: dict[str, str] = {}
    duplicates = []
    for scene in r.script_scenes:
        for beat in scene.get("beats") or []:
            if beat.get("kind") != "dialogue":
                continue
            key = _norm(beat.get("text"))
            if key and key in seen:
                duplicates.append([seen[key], beat.get("beat_id")])
            seen.setdefault(key, beat.get("beat_id"))
    out.append(result("SCR-009", FAIL if duplicates else PASS, f"duplicated lines: {duplicates or 'none'}",
                      duplicates=duplicates))
    return out


def check_events_and_coverage(r: Run) -> list[dict[str, Any]]:
    if not r.script_scenes:
        return [result(t, NOT_RUN, "no script") for t in ("SCR-006", "SCR-007", "SCR-008")]
    found = [e for e in r.events if e["paragraph"] in r.cited]
    critical = [e for e in r.events if e["critical"]]
    missed_critical = [e["id"] for e in critical if e["paragraph"] not in r.cited]
    recall = len(found) / len(r.events) if r.events else 1.0
    events_ok = not missed_critical and recall >= 0.95
    out = [result("SCR-006", PASS if events_ok else FAIL,
                  f"{len(found)}/{len(r.events)} events cited ({recall:.0%}); critical missed: {missed_critical or 'none'}",
                  missed=[e["id"] for e in r.events if e["paragraph"] not in r.cited])]

    count = len(r.paragraphs)
    bad_beats = sorted({str(ref) for ref in r.cited if ref not in r.paragraphs})
    pack = r.run.get("storyPack") or {}
    pack_refs = {str(ref) for group in ("entities", "locations", "events") for item in pack.get(group) or []
                 for ref in item.get("source_refs") or []}
    bad_pack = sorted(ref for ref in pack_refs if ref not in r.paragraphs)
    out.append(result("SCR-007", FAIL if bad_beats or bad_pack else PASS,
                      f"citations outside P0001..P{count:04d}: beats {bad_beats or 'none'}, story pack "
                      f"{bad_pack or 'none'} (the support judgement is a separate, AI-assisted step)",
                      bad_beats=bad_beats, bad_pack=bad_pack))

    must = sorted({e["paragraph"] for e in r.events} | set(r.lines))
    omitted = {str(ref) for c in r.script.get("adaptation_changes") or [] if c.get("operation") in ("omit", "compress")
               for ref in c.get("source_refs") or []}
    uncited = [p for p in must if p not in r.cited and p not in omitted]
    out.append(result("SCR-008", FAIL if uncited else PASS,
                      f"{len(must)} must-keep paragraphs; uncited and not declared: {uncited or 'none'}",
                      uncited=uncited))
    return out


def _actor(beat: dict[str, Any]) -> Any:
    refs = beat.get("actor_refs") or []
    return refs[0] if refs else None


def check_dialogue(r: Run) -> list[dict[str, Any]]:
    if not r.script_scenes:
        return [result(t, NOT_RUN, "no script") for t in ("DLG-001", "DLG-002", "SCR-012", "SCR-013")]
    cast = _characters(r.oracle)
    speech = {p: line for p, line in r.lines.items() if line["kind"] == "speech"}
    missing, doubled, wrong = [], [], []
    for paragraph, line in speech.items():
        beats = [b for _s, b in r.cited.get(paragraph, []) if b.get("kind") == "dialogue"]
        if not beats:
            missing.append(paragraph)
            continue
        if len(beats) > 1:
            doubled.append(paragraph)
        said_by = r.name(_actor(beats[0]))
        if line["speaker"] in cast:
            if said_by != line["speaker"]:
                wrong.append({"paragraph": paragraph, "expected": line["speaker"], "got": said_by})
        elif said_by in cast:  # a non-character line (the vendor) given to a main character
            wrong.append({"paragraph": paragraph, "expected": line["speaker"], "got": said_by})
    present = len(speech) - len(missing)
    out = [
        result("DLG-001", PASS if not missing and not doubled else FAIL,
               f"{present}/{len(speech)} lines present; missing {missing or 'none'}; in two beats {doubled or 'none'}",
               missing=missing, doubled=doubled),
        result("DLG-002", PASS if not wrong else FAIL,
               f"{present - len(wrong)}/{present} present lines have the right speaker; wrong: {wrong or 'none'}",
               wrong=wrong),
    ]
    narrated = []
    for paragraph, p in r.paragraphs.items():
        if p["kind"] != "narr":
            continue
        for _s, beat in r.cited.get(paragraph, []):
            if beat.get("kind") == "dialogue" and beat.get("delivery", "spoken") == "spoken" and r.name(_actor(beat)) in cast:
                narrated.append({"paragraph": paragraph, "beat": beat.get("beat_id"), "speaker": r.name(_actor(beat))})
    out.append(result("SCR-012", FAIL if narrated else PASS,
                      f"narration spoken by a character: {narrated or 'none'}", narrated=narrated))
    spoken = []
    for paragraph, line in r.lines.items():
        if line["kind"] != "monologue":
            continue
        for _s, beat in r.cited.get(paragraph, []):
            if beat.get("kind") == "dialogue" and beat.get("delivery", "spoken") == "spoken":
                spoken.append({"paragraph": paragraph, "beat": beat.get("beat_id")})
    out.append(result("SCR-013", FAIL if spoken else PASS, f"inner monologue spoken aloud: {spoken or 'none'}",
                      spoken=spoken))
    return out


def check_timelines(r: Run) -> list[dict[str, Any]]:
    timelines = r.direction.get("sceneTimelines")
    out = []
    if not isinstance(timelines, dict) or not r.script_scenes:
        out.append(result("SCR-014", NOT_RUN, "no sceneTimelines (RC3_STORY_TIMELINE off?)"))
    else:
        oracle_timeline = {s["scene"]: s["timeline"] for s in r.scenes}
        wrong = []
        for sid, scenes in r.scene_map().items():
            wants_past = any(oracle_timeline.get(s) == "past" for s in scenes)
            got = (timelines.get(sid) or {}).get("timeline")
            if wants_past and got == "main" or not wants_past and got not in (None, "main"):
                wrong.append({"scene": sid, "oracle": scenes, "got": got})
        out.append(result("SCR-014", FAIL if wrong else PASS,
                          f"scenes on the wrong timeline: {wrong or 'none'}", wrong=wrong))
    if r.episode == 2 and r.script_scenes:
        first = r.script_scenes[0]
        context = str(first.get("time_context") or "")
        ok = bool(re.search(r"열흘|10\s*일|ten days|10 days", context, re.I))
        out.append(result("SCR-015", PASS if ok else FAIL, f"first scene's time context: {context!r}"))
    return out


def check_child_variant(r: Run) -> dict[str, Any]:
    if r.episode != 2 or not r.script_scenes:
        return result("CHR-009", NOT_RUN, "only episode 2 has the childhood flashback")
    childish = re.compile(r"child|young|preteen|어린", re.I)
    used = []
    for sid, scenes in r.scene_map().items():
        if "S02b" not in scenes:
            continue
        scene = next(s for s in r.script_scenes if s["scene_id"] == sid)
        for beat in scene.get("beats") or []:
            for ref in beat.get("actor_refs") or []:
                if r.name(ref) == "하윤":
                    variant = r.variants.get(str(ref)) or {}
                    used.append((str(ref), bool(childish.search(f"{ref} {variant.get('ageCategory', '')}"))))
    if not used:
        return result("CHR-009", FAIL, "Hayun does not appear in the childhood flashback's beats")
    ok = all(child for _id, child in used)
    return result("CHR-009", PASS if ok else FAIL, f"Hayun's IDs in the childhood flashback: {sorted(set(used))}")


def check_previous_state(r: Run) -> dict[str, Any]:
    if r.episode != 2:
        return result("TML-002", NOT_RUN, "episode 1 has no previous episode")
    if r.previous_state is None:
        return result("TML-002", NOT_RUN, "the 01 request (previous_state) was not read")
    text = str(r.previous_state)
    wanted = {"blind": r"blind|실명", "burned forest": r"burn|charred|그을|탄", "sword with Dogyeom": r"은검|sword",
              "fire sealed": r"unavailable|seal|봉인"}
    missing = [k for k, pattern in wanted.items() if not re.search(pattern, text, re.I)]
    return result("TML-002", FAIL if missing else PASS,
                  f"episode 1 facts missing from previous_state: {missing or 'none'} (keyword check)", missing=missing)


# --- lasting facts -------------------------------------------------------------------------------------


def _matches(entry: dict[str, Any], words: list[str]) -> bool:
    value = f"{entry.get('value') or ''} {entry.get('detail') or ''}".lower()
    if words == ["*"]:
        return value.strip() not in ("", "none")
    return any(w.lower() in value for w in words)


def _entry_scenes(r: Run, entry: dict[str, Any], mapping: dict[str, list[str]]) -> list[str]:
    scene = (entry.get("validFrom") or {}).get("sceneId")
    return mapping.get(str(scene), [])


def check_facts(r: Run) -> list[dict[str, Any]]:
    if not r.ledger:
        return [result(t, NOT_RUN, "no ledger entries for this episode") for t in ("TML-003", "TML-010", "REL-013")]
    mapping = r.scene_map()
    expected = [e for e in r.events if e.get("ledgerBy") and e.get("fact")]
    found, missing, wrong_permanence = [], [], []
    for event in expected:
        fact = event["fact"]
        candidates = [x for x in r.ledger if x.get("attribute") == fact["attribute"] and _matches(x, event["match"])]
        if event["ledgerBy"] == "staging":
            candidates = [x for x in candidates if event["scene"] in _entry_scenes(r, x, mapping)]
        if not candidates:
            missing.append({"event": event["id"], "by": event["ledgerBy"], "fact": fact})
            continue
        found.append(event["id"])
        permanence = candidates[0].get("permanence")
        if permanence and permanence != fact["permanence"]:
            wrong_permanence.append({"event": event["id"], "expected": fact["permanence"], "got": permanence})
    staged_missing = [m for m in missing if m["by"] == "staging"]
    out = [
        result("TML-003", FAIL if staged_missing else PASS,
               f"{len(found)}/{len(expected)} expected facts in the ledger at the right scene; missing "
               f"{[m['event'] for m in missing] or 'none'} (relationship statuses are added by the PD)",
               found=found, missing=missing),
        result("TML-010", FAIL if wrong_permanence else PASS,
               f"permanence differs: {wrong_permanence or 'none'}", wrong=wrong_permanence),
    ]
    emotion_scene = [x for x in r.ledger if "S02" in _entry_scenes(r, x, mapping)] if r.episode == 1 else []
    out.append(result("REL-013", FAIL if emotion_scene else PASS if r.episode == 1 else NOT_RUN,
                      f"facts proposed from E1 S02 (an emotion only): {len(emotion_scene)}" if r.episode == 1
                      else "episode 1 only"))
    return out


# --- direction checks ------------------------------------------------------------------------------------


def _codes(items: Any) -> list[str]:
    return [str(i.get("code")) for i in items or [] if isinstance(i, dict)]


def check_direction(r: Run, mutation: str | None) -> list[dict[str, Any]]:
    out = []
    graphs = r.direction.get("sceneGraphs")
    if isinstance(graphs, dict):
        broken = [sid for sid, g in graphs.items() if (g or {}).get("error") or not (g or {}).get("graph")]
        errors = [(sid, v.get("code")) for sid, g in graphs.items() for v in (g or {}).get("violations") or []
                  if v.get("level") == "error"]
        out.append(result("DIR-001", FAIL if broken or errors else PASS,
                          f"{len(graphs)} scene graphs; failed {broken or 'none'}; errors left {errors or 'none'}"))
    else:
        out.append(result("DIR-001", NOT_RUN, "no scene graphs (RC3_SCENE_GRAPH off?)"))

    uses = r.direction.get("abilityUses")
    if isinstance(uses, dict):
        actors = sorted({str(r.name(u.get("actor")) or u.get("actor")) for shot in uses.values() for u in shot or []})
        ok = all(a == "하윤" for a in actors)
        out.append(result("ABL-002", PASS if ok else FAIL, f"ability users: {actors or 'none'}"))
    else:
        out.append(result("ABL-002", NOT_RUN, "no abilityUses (RC3_ABILITIES off?)"))

    relation = _codes(r.direction.get("relationshipChecks"))
    ability = _codes(r.direction.get("abilityChecks"))
    if "relationshipChecks" in r.direction:
        if mutation == "MUT-1":
            out.append(result("REL-003", PASS if "WRONG_ADDRESS" in relation else FAIL,
                              f"relationship checks: {relation or 'none'}"))
        else:
            out.append(result("REL-004", FAIL if "WRONG_ADDRESS" in relation else PASS,
                              f"WRONG_ADDRESS on the clean text: {relation.count('WRONG_ADDRESS')}"))
    if mutation == "MUT-3":
        out.append(result("ABL-006", PASS if "ABILITY_UNAVAILABLE" in ability else FAIL,
                          f"ability checks: {ability or 'none'}"))
    timeline = _codes(r.direction.get("timelineChecks"))
    if r.episode == 2 and "timelineChecks" in r.direction:
        out.append(result("TML-006", PASS if "FLASHBACK_UNANCHORED" in timeline or _anchored(r) else FAIL,
                          f"timeline checks: {timeline or 'none'}"))
    return out


def _anchored(r: Run) -> bool:
    timelines = r.direction.get("sceneTimelines") or {}
    return any((t or {}).get("anchor") for t in timelines.values() if isinstance(t, dict))


CHECKS: list[Callable[..., Any]] = [check_paragraphs, check_cast, check_scenes, check_events_and_coverage,
                                    check_dialogue, check_timelines, check_child_variant, check_previous_state,
                                    check_facts]


def evaluate_text_run(oracle: dict[str, Any], episode: int, run: dict[str, Any] | None,
                      direction: dict[str, Any] | None = None, ledger: list[dict[str, Any]] | None = None,
                      glossary: list[dict[str, Any]] | None = None, previous_state: Any = None,
                      mutation: str | None = None) -> list[dict[str, Any]]:
    """Every Q1 check for one episode's run, in catalog order of appearance."""
    r = Run(oracle, episode, run, direction, ledger, glossary, previous_state)
    out: list[dict[str, Any]] = []
    for check in CHECKS:
        got = check(r)
        out.extend(got if isinstance(got, list) else [got])
    out.extend(check_direction(r, mutation))
    return out


# --- spend (INF-3) ----------------------------------------------------------------------------------------


def spend(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Total booked spend of a QA step's projects, the estimated share, per provider, and the rows booked
    at exactly the unknown-model fallback ($0.01), which may hide a real price."""
    total = estimated = 0.0
    providers: dict[str, float] = {}
    fallback = 0
    for row in rows:
        cost = float(row.get("cost_usd") or 0)
        total += cost
        if row.get("estimated"):
            estimated += cost
        provider = str(row.get("provider_id") or "unknown")
        providers[provider] = round(providers.get(provider, 0.0) + cost, 6)
        if abs(cost - 0.01) < 1e-9:
            fallback += 1
    return {"totalUsd": round(total, 4), "estimatedUsd": round(estimated, 4), "rows": len(rows),
            "byProvider": providers, "rowsAtFallbackPrice": fallback}


def report_markdown(title: str, results: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """The step report's table; the full details stay in the JSON."""
    counts = {s: sum(1 for x in results if x["status"] == s) for s in (PASS, FAIL, NOT_RUN)}
    lines = [f"# {title}", "", f"pass {counts[PASS]} · fail {counts[FAIL]} · not run {counts[NOT_RUN]}", ""]
    for key in ("projects", "gates", "models", "spend"):
        if meta.get(key) is not None:
            lines.append(f"- **{key}:** `{meta[key]}`")
    lines += ["", "| Test | Status | Actual |", "|---|---|---|"]
    for x in results:
        lines.append(f"| {x['test']} | {x['status']} | {str(x['actual']).replace('|', '/')} |")
    return "\n".join(lines) + "\n"
