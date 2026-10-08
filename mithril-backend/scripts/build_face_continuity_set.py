"""#875/#871 — build the set that decides whether face-to-name ASSIGNMENT works.

`_load_backend()` ships CCIP for `.embed` only. The missing half is `.embed_faces`: a
detector hands back N unlabelled boxes and something has to decide which one is "Elena".
The plan is to embed each character's sheet once as a reference and take the nearest
match. That plan rests on one unmeasured assumption — that the same character, drawn in
two SEPARATE generations, embeds to similar vectors.

`probe_face_candidates.py` measured two things and neither is that assumption:

  * same-project    AUC 0.992 — positives are four views off ONE master sheet, i.e. one
                    generation. Easy, and silent about the assumption.
  * cross-generation AUC 0.526, 1-NN 16/38 — positives are two PROJECTS months apart,
                    possibly drifted styles. Harsher than production ever is.

Production sits between them: a character sheet compared to a render, inside one project,
one session, one style. This script builds that set.

WHERE THE LABELS COME FROM — NO HAND-LABELLING
----------------------------------------------
Only clips whose `AdaptedClip.charactersFeatured` holds EXACTLY ONE name are kept. Then
every face the detector finds in that clip's media is that character, by construction, and
the label is the same field production reads (`shot_spec._characters`). Hand-labelling
which box is Elena would be labelling the very thing under test.

TWO MEDIA SOURCES
-----------------
`--source frames` (default)
    `ClipDocument.imageRef` — the stage-09 generated still. No video job, no #867 origin
    stamp, no ffmpeg. This is the high-volume source and it answers the assignment
    question in full: the still is a separate generation from the character sheet, which
    is the only property the assumption depends on.

`--source renders`
    Completed video jobs joined back through the #867 stamp, frames pulled with ffmpeg —
    the same join `build_shotspec_eval_set.py` does. This is the true production medium
    and additionally exposes drift ACROSS a scene, but #867's audit found only renders
    made after the stamp landed are joinable, "on the order of tens". Expect a small set.

Run frames first. If it is thin too, the corpus is the problem, not the source.

ATTRITION IS THE HEADLINE OUTPUT
--------------------------------
Every drop reason is counted and printed. On a thin corpus the script says so loudly and
exits non-zero rather than quietly writing a set someone later quotes a number off — the
same discipline `build_shotspec_eval_set.py` ends with.

    python -m scripts.build_face_continuity_set --out outputs/face_continuity_set
    python -m scripts.build_face_continuity_set --source renders --project <pid>

Then score it with `python -m scripts.score_face_assignment --set outputs/face_continuity_set`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - best effort, never fatal
        pass

# The join, the origin-provenance query and the frame extraction are already correct in
# the #875 VLM set builder. Import them rather than forking: if that join changes, this
# set has to change with it or the two probes stop describing the same corpus.
from scripts.build_shotspec_eval_set import (  # noqa: E402
    _find_adapted,
    _load_adaptation,
    _load_candidate_jobs,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("build-face-continuity-set")

# Below either of these the set cannot rank models, let alone decide anything. Stated as
# constants so the bar exists before the number does — #870's rule, and the one the grid
# retry gate and the anchor-ratio detector both skipped.
MIN_FACES = 50
MIN_CHARACTERS = 3

# Reference operand: what plays the "master" side in `character_similarity.score()`.
#
# Three sources, because character sheets moved. The CharacterSheetGenerator stage is a
# `tool` in `projectTypes.ts` and in practice was never run; character design sheets are
# produced by the PROP DESIGNER stage instead, as props with `category == "character"`.
# Reading only the legacy `characterSheet` path found zero references on every project
# that had generated frames — the corpus looked disjoint when it was only being read in
# the wrong place.
#
# PropDesigner itself writes two shapes: the frontend saves a `props` subcollection, the
# backend handler updates a `props` array inside one `propDesignerResult` document
# (`firestore.py:2945`). Both are read; whichever a project has, it works.
#
# `mode` (outfit/state variants on the legacy path) is included. It was excluded at first
# on the theory that extra generations make the reference side too easy, but a mode image
# is still a separate generation from the sample, which is the only property the
# assignment question depends on. `headlessSheetImageRef` is deliberately NOT used: it is
# a head crop OF `designSheetImageRef`, the same generation, so it would double-weight one
# sheet rather than add independent signal.
REFERENCE_KINDS = ("profile", "master_sheet", "mode", "design_sheet", "prop_reference")


@dataclass
class Attrition:
    """Why candidates were dropped. Printed in full — a set this small is only
    interpretable next to what it lost."""

    counts: Counter = field(default_factory=Counter)

    def drop(self, reason: str) -> None:
        self.counts[reason] += 1

    def report(self) -> str:
        if not self.counts:
            return "  (nothing dropped)"
        width = max(len(r) for r in self.counts)
        return "\n".join(
            f"  {reason:<{width}}  {n}" for reason, n in self.counts.most_common()
        )


def single_character(adapted_clip: dict | None) -> str | None:
    """The one name in `charactersFeatured`, or None if absent / zero / more than one.

    Exactly-one is the whole labelling trick: with two characters on screen, deciding
    which detected face belongs to which name IS the problem under test, so such a clip
    cannot label itself.
    """
    if not isinstance(adapted_clip, dict):
        return None
    featured = adapted_clip.get("charactersFeatured")
    if not isinstance(featured, list):
        return None
    names = [n.strip() for n in featured if isinstance(n, str) and n.strip()]
    return names[0] if len(names) == 1 else None


def match_reference(name: str, reference_names: list[str]) -> str | None:
    """Map a `charactersFeatured` name onto a character-sheet name.

    Stage 05 and the character sheet are written by different stages and do not agree on
    casing or decoration — the sheet stores `"Elisa: the protagonist, 19"` where stage 05
    says `"ELISA"`. Exact casefold first, then unambiguous containment either way; an
    ambiguous hit returns None and is counted, never guessed. #827 found no token-to-master
    join exists, so this is a heuristic and the attrition report is how you see its cost.
    """
    target = name.casefold().strip()
    if not target:
        return None
    exact = [r for r in reference_names if r.casefold().strip() == target]
    if len(exact) == 1:
        return exact[0]
    loose = [
        r
        for r in reference_names
        if target in r.casefold() or r.casefold().split(":", 1)[0].strip() in target
    ]
    return loose[0] if len(loose) == 1 else None


def _identity(name: str) -> str:
    """The part before the first colon — some projects store the whole labelling blurb in
    `name` (same normalisation `build_face_identity_set.py` applies)."""
    return str(name).split(":", 1)[0].strip()


def _ext(url: str) -> str:
    tail = url.split("?", 1)[0].rsplit(".", 1)
    return f".{tail[1].lower()}" if len(tail) == 2 and len(tail[1]) <= 4 else ".png"


def _prop_reference_urls(prop: dict) -> list[tuple[str, str]]:
    """Reference image URLs for one PropDesigner prop, ignoring non-character props."""
    if prop.get("category") != "character":
        return []
    urls: list[tuple[str, str]] = []
    sheet = prop.get("designSheetImageRef")
    if sheet:
        urls.append(("design_sheet", sheet))
    for ref in prop.get("referenceImageRefs") or []:
        if isinstance(ref, str) and ref:
            urls.append(("prop_reference", ref))
    single = prop.get("referenceImageRef")
    if single and all(single != u for _k, u in urls):
        urls.append(("prop_reference", single))
    return urls


async def _read_reference_sources(
    db, project_id: str
) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """(character_id, name, [(kind, url)]) from all three reference sources.

    Streams are drained fully before any caller downloads: a gRPC stream held open across
    slow HTTP idles out and surfaces as `asyncio.CancelledError` from `grpc/aio/_call.py`.
    """
    project_ref = db.collection("projects").document(project_id)
    pending: list[tuple[str, str, list[tuple[str, str]]]] = []

    # 1. PropDesigner subcollection — where the frontend writes.
    props_ref = (
        project_ref.collection("propDesigner").document("settings").collection("props")
    )
    async for doc in props_ref.stream():
        data = doc.to_dict() or {}
        urls = _prop_reference_urls(data)
        if urls:
            pending.append((doc.id, _identity(data.get("name", doc.id)), urls))

    # 2. propDesignerResult — where the backend handler writes (a props array).
    result_doc = await project_ref.collection("mithril").document(
        "propDesignerResult"
    ).get()
    if result_doc.exists:
        seen = {doc_id for doc_id, _n, _u in pending}
        for prop in (result_doc.to_dict() or {}).get("props") or []:
            if not isinstance(prop, dict):
                continue
            prop_id = str(prop.get("id") or "")
            if not prop_id or prop_id in seen:
                continue
            urls = _prop_reference_urls(prop)
            if urls:
                pending.append((prop_id, _identity(prop.get("name", prop_id)), urls))

    # 3. Legacy CharacterSheetGenerator path — kept for older projects.
    chars_ref = (
        project_ref.collection("characterSheet").document("settings").collection("characters")
    )
    legacy: list[tuple[str, str, list[tuple[str, str]]]] = []
    async for doc in chars_ref.stream():
        data = doc.to_dict() or {}
        urls = []
        profile = data.get("profileImageRef")
        if profile:
            urls.append(("profile", profile))
        sheet = data.get("masterSheetImageRef") or data.get("imageRef")
        if sheet and sheet != profile:
            urls.append(("master_sheet", sheet))
        legacy.append((doc.id, _identity(data.get("name", doc.id)), urls))

    # Mode images are a second stream per character — collected after the character
    # stream has closed rather than nested inside it.
    for doc_id, _name, urls in legacy:
        async for mode in chars_ref.document(doc_id).collection("modes").stream():
            ref = (mode.to_dict() or {}).get("imageRef")
            if ref:
                urls.append(("mode", ref))

    names = {name.casefold() for _i, name, _u in pending}
    pending.extend(
        entry for entry in legacy if entry[2] and entry[1].casefold() not in names
    )
    return pending


async def _load_references(
    db, project_id: str, out_dir: Path, attrition: Attrition
) -> list[dict]:
    """Character reference images for one project, downloaded to disk.

    Sources and the reasoning for each are in `REFERENCE_KINDS` / `_read_reference_sources`.
    """
    from app.services.s3 import download_image

    pending = await _read_reference_sources(db, project_id)

    out: list[dict] = []
    for doc_id, name, urls in pending:
        paths: list[str] = []
        kinds: list[str] = []
        for kind, url in urls:
            if kind not in REFERENCE_KINDS:
                continue
            digest = hashlib.sha1(url.encode()).hexdigest()[:12]
            rel = Path(project_id) / "references" / doc_id / f"{kind}_{digest}{_ext(url)}"
            dest = out_dir / rel
            if not dest.exists():
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(await download_image(url))
                except Exception as exc:  # noqa: BLE001
                    attrition.drop("reference download failed")
                    logger.info("    reference download failed (%s): %s", exc, url[-60:])
                    continue
            paths.append(rel.as_posix())
            kinds.append(kind)

        if paths:
            out.append(
                {"character_id": doc_id, "name": name, "paths": paths, "kinds": kinds}
            )
        else:
            attrition.drop("character has no usable reference image")
    return out


async def _read_image_gen_frames(db, project_id: str) -> list[dict]:
    """Stage-09 generated stills for a project.

    NOT `ClipDocument.imageRef`: `firestore.py:3826` creates storyboard clips with
    `"imageRef": ""` and nothing backfills it — the generated image is written to
    `projects/{pid}/imageGen/settings/frames/{frameId}` by
    `image_frame_service.update_frame_status` (`image_generation.py:373`). Reading the clip
    field instead finds an empty string on every clip, which is what the first run of this
    script did.

    A frame carries `partIndex` / `sceneIndex` / `clipIndex`, so the join back to a clip is
    positional. Drained fully before any download — see `_load_references`.
    """
    frames_ref = (
        db.collection("projects")
        .document(project_id)
        .collection("imageGen")
        .document("settings")
        .collection("frames")
    )
    out: list[dict] = []
    async for doc in frames_ref.stream():
        data = doc.to_dict() or {}
        data["__frame_id"] = doc.id
        out.append(data)
    return out


async def _samples_from_frames(
    project_id: str, out_dir: Path, attrition: Attrition
) -> list[dict]:
    """One sample per generated still whose clip features exactly one character."""
    from app.services.firestore import get_job_queue_service, get_storyboard_service
    from app.services.s3 import download_image

    db = get_job_queue_service().db
    frames = await _read_image_gen_frames(db, project_id)
    if not frames:
        return []

    # Frames carry their own partIndex, so resolve clips and the adaptation per part
    # rather than guessing one part for the project.
    by_part: dict[int, list[dict]] = {}
    for frame in frames:
        part = frame.get("partIndex")
        by_part.setdefault(int(part) if isinstance(part, int) else 0, []).append(frame)

    storyboard = get_storyboard_service()
    samples: list[dict] = []

    for part, part_frames in by_part.items():
        clips = await storyboard.get_all_clips(project_id, part_index=part)
        if not clips:
            # Projects written before the per-part path store everything flat.
            clips = await storyboard.get_all_clips(project_id, part_index=None)
        clip_at = {
            (c.get("__scene_index"), c.get("__clip_index")): c for c in clips
        }
        scenes = await _load_adaptation(project_id, part)

        for frame in part_frames:
            url = frame.get("imageRef")
            if not url:
                attrition.drop("frame not generated yet (no imageRef)")
                continue
            scene_index, clip_index = frame.get("sceneIndex"), frame.get("clipIndex")
            clip = clip_at.get((scene_index, clip_index))
            if clip is None:
                # Distinguish "this project's storyboard is gone" from "the storyboard
                # exists but has drifted from the frame's position" — very different
                # problems, and the first is not fixable by improving the join.
                attrition.drop(
                    "project has no storyboard clips at all"
                    if not clip_at
                    else "storyboard has no clip at the frame's position"
                )
                continue
            if not scenes:
                attrition.drop("project has no stage-05 adaptation doc")
                continue

            adapted_clip, _scene, _i, _n, join_kind = _find_adapted(
                scenes, clip.get("clipUid"), scene_index, clip_index
            )
            if adapted_clip is None:
                attrition.drop("adaptation has no clip at that uid/position")
                continue
            character = single_character(adapted_clip)
            if character is None:
                attrition.drop("not exactly one charactersFeatured")
                continue

            digest = hashlib.sha1(str(url).encode()).hexdigest()[:12]
            rel = Path(project_id) / "samples" / f"frame_{digest}{_ext(url)}"
            dest = out_dir / rel
            if not dest.exists():
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(await download_image(url))
                except Exception as exc:  # noqa: BLE001
                    attrition.drop("sample download failed")
                    logger.info("    sample download failed (%s): %s", exc, str(url)[-60:])
                    continue

            samples.append(
                {
                    "frame_id": frame.get("__frame_id"),
                    "clip_uid": clip.get("clipUid"),
                    "scene_uid": clip.get("sceneUid"),
                    "scene_index": scene_index,
                    "clip_index": clip_index,
                    "part_index": part,
                    "character": character,
                    "adaptation_join": join_kind,
                    "paths": [rel.as_posix()],
                }
            )
    return samples


async def _samples_from_renders(
    project_id: str | None, limit: int, frame_count: int, out_dir: Path, attrition: Attrition
) -> dict[str, list[dict]]:
    """Samples from completed video renders, keyed by project id.

    Uses #867's origin stamp exactly as `build_shotspec_eval_set.py` does, and WP6's frame
    extraction so the probe sees the frames the real evaluator would see.
    """
    from app.services.firestore import get_storyboard_service
    from app.workers.handlers.video_technical_qc import (
        _download_video,
        _extract_frames,
        _frame_timestamps,
        _run_ffprobe,
    )

    jobs = await _load_candidate_jobs(limit, project_id)
    by_project: dict[str, list[dict]] = {}

    for job in jobs:
        pid = job.get("project_id")
        if not pid:
            attrition.drop("job has no project_id")
            continue

        clips = await get_storyboard_service().get_all_clips(
            pid, part_index=job.get("origin_part_index")
        )
        clip = next(
            (c for c in clips if c.get("clipUid") == job.get("origin_clip_uid")), None
        )
        if clip is None and job.get("origin_clip_index") is not None:
            clip = next(
                (
                    c
                    for c in clips
                    if c.get("__clip_index") == job["origin_clip_index"]
                    and (
                        job.get("origin_scene_index") is None
                        or c.get("__scene_index") == job["origin_scene_index"]
                    )
                ),
                None,
            )
        if clip is None:
            attrition.drop("no storyboard clip matched")
            continue

        scenes = await _load_adaptation(pid, job.get("origin_part_index"))
        adapted_clip, _scene, _i, _n, join_kind = _find_adapted(
            scenes,
            clip.get("clipUid"),
            job.get("origin_scene_index"),
            job.get("origin_clip_index"),
        )
        if adapted_clip is None:
            attrition.drop("adaptation has no clip at that uid/position")
            continue
        character = single_character(adapted_clip)
        if character is None:
            attrition.drop("not exactly one charactersFeatured")
            continue

        with tempfile.TemporaryDirectory() as tmpdir:
            video_path = os.path.join(tmpdir, "clip.mp4")
            try:
                await _download_video(job["video_url"], video_path)
                probe = await asyncio.to_thread(_run_ffprobe, video_path)
                timestamps = _frame_timestamps(probe.duration_seconds or 0.0, frame_count)
                blobs = await asyncio.to_thread(_extract_frames, video_path, timestamps)
            except Exception as exc:  # noqa: BLE001
                attrition.drop("render media failed")
                logger.info("    %s: media failed (%s)", job["id"], exc)
                continue

        if not blobs:
            attrition.drop("no frames extracted")
            continue

        rel_dir = Path(pid) / "samples" / job["id"]
        (out_dir / rel_dir).mkdir(parents=True, exist_ok=True)
        paths = []
        for i, blob in enumerate(blobs):
            rel = rel_dir / f"frame_{i:02d}.jpg"
            (out_dir / rel).write_bytes(blob)
            paths.append(rel.as_posix())

        by_project.setdefault(pid, []).append(
            {
                "job_id": job["id"],
                "clip_uid": clip.get("clipUid"),
                "scene_uid": clip.get("sceneUid"),
                "scene_index": job.get("origin_scene_index"),
                "clip_index": job.get("origin_clip_index"),
                "character": character,
                "adaptation_join": join_kind,
                "paths": paths,
            }
        )
    return by_project


def _attach_references(
    samples: list[dict], references: list[dict], attrition: Attrition
) -> list[dict]:
    """Drop samples whose character has no resolvable reference sheet.

    A sample with no reference cannot be scored on assignment — there is nothing to match
    against — so it is removed here rather than silently counted as a miss later.
    """
    names = [r["name"] for r in references]
    kept = []
    for sample in samples:
        matched = match_reference(sample["character"], names)
        if matched is None:
            attrition.drop("no character sheet for this name")
            continue
        sample["reference_name"] = matched
        kept.append(sample)
    return kept


async def run(args: argparse.Namespace) -> int:
    from app.services.firestore import get_job_queue_service

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    db = get_job_queue_service().db
    attrition = Attrition()

    if args.source == "renders":
        samples_by_project = await _samples_from_renders(
            args.project, args.limit, args.frames, out_dir, attrition
        )
        project_ids = list(samples_by_project)
    else:
        project_ids = (
            [args.project]
            if args.project
            else [doc.id async for doc in db.collection("projects").stream()][
                : args.max_projects
            ]
        )
        samples_by_project = {}
        for pid in project_ids:
            samples = await _samples_from_frames(pid, out_dir, attrition)
            if samples:
                samples_by_project[pid] = samples
        project_ids = list(samples_by_project)

    # Per-project ledger. A project that produced samples but lost them all downstream is
    # a near-miss, and on a corpus this thin the near-misses are where the work is — an
    # aggregate drop count cannot show you which project to go fix.
    ledger: list[tuple[str, int, int, int]] = []
    projects: list[dict] = []
    for pid in project_ids:
        raw_samples = samples_by_project[pid]
        references = await _load_references(db, pid, out_dir, attrition)
        if len(references) < 2:
            # One reference means 1-NN has nothing to choose between: every guess is
            # right. Scoring it would report accuracy the operation never earned.
            attrition.drop("project has fewer than 2 reference characters")
            ledger.append((pid, len(raw_samples), len(references), 0))
            continue
        samples = _attach_references(raw_samples, references, attrition)
        ledger.append((pid, len(raw_samples), len(references), len(samples)))
        if not samples:
            continue
        projects.append({"project_id": pid, "references": references, "samples": samples})

    sample_count = sum(len(p["samples"]) for p in projects)
    characters = {
        (p["project_id"], s["reference_name"]) for p in projects for s in p["samples"]
    }
    manifest = {
        "source": args.source,
        "frames_per_clip": args.frames if args.source == "renders" else 1,
        "counts": {
            "projects": len(projects),
            "samples": sample_count,
            "distinct_characters": len(characters),
            "dropped": dict(attrition.counts),
        },
        "projects": projects,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    print(f"\nwrote {out_dir / 'manifest.json'}  (source: {args.source})")
    print(f"  projects:             {len(projects)}")
    print(f"  labelled samples:     {sample_count}")
    print(f"  distinct characters:  {len(characters)}")
    print("\ndropped:")
    print(attrition.report())

    if ledger:
        print("\nper-project (only projects that produced at least one labelled sample):")
        print(f"  {'project':24} {'samples':>8} {'refs':>5} {'kept':>5}")
        for pid, raw, refs, kept in sorted(ledger, key=lambda r: -r[1]):
            note = "  <- no usable reference sheets" if refs < 2 else ""
            print(f"  {pid:24} {raw:>8} {refs:>5} {kept:>5}{note}")

    # Sample count is an upper bound on faces: detection has not run yet and a still with
    # no detectable face contributes nothing. The scorer reports the real face count.
    if sample_count < MIN_FACES or len(characters) < MIN_CHARACTERS:
        print(
            f"\nTOO THIN TO DECIDE. Need >= {MIN_FACES} samples across >= {MIN_CHARACTERS}\n"
            f"characters before the 1-NN number means anything; this set has {sample_count}\n"
            f"across {len(characters)}. Do not quote an assignment accuracy off it.\n"
            + (
                "Try --source frames: stage-09 stills need no #867 origin stamp and are\n"
                "far more numerous than joinable renders.\n"
                if args.source == "renders"
                else "The stills corpus is thin too — the join or the corpus is the problem,\n"
                "not the media source. Check the dropped counts above for which.\n"
            )
        )
        return 1

    print("\nEnough to rank models. Score it with:")
    print(f"  python -m scripts.score_face_assignment --set {out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=Path("outputs/face_continuity_set"))
    ap.add_argument(
        "--source",
        choices=("frames", "renders"),
        default="frames",
        help="stage-09 stills (high volume) or joined video renders (production medium)",
    )
    ap.add_argument("--project", default=None, help="restrict to one project id")
    ap.add_argument("--max-projects", type=int, default=60)
    ap.add_argument("--limit", type=int, default=200, help="renders: max jobs to build")
    ap.add_argument("--frames", type=int, default=8, help="renders: frames per clip")
    args = ap.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
