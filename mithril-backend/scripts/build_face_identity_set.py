"""#875 (WP3) — build the identity-labelled image set the face-model probe scores against.

The VLM half of #875 needed renders joined to intent. The face half needs something
simpler and, unlike the VLM set, already abundant: images whose *character identity* is
known by construction. Every project's CharacterSheet stage produces exactly that:

    projects/{pid}/characterSheet/settings/characters/{cid}
        profileImageRef       1:1 headshot           -> the reference ("master" operand)
        masterSheetImageRef   16:9, four views       -> same identity, same generation
        modes/{mid}.imageRef  outfit/state variants  -> same identity, separate generation

That gives, per project, several images per character in ONE art style — which is the
comparison WP4 actually makes. `identity_continuity.py` only ever scores shots within one
scene of one project, so the negatives that matter are *other characters drawn in the
same style*, not characters from another show. Cross-project negatives are deliberately
not produced: two styles apart is an easy negative, and it would inflate every model's
separation with pairs production never asks about.

Measured 2026-09-28: only 2 of 172 projects carry `profileImageRef`, so the headshot
cannot be required. A master sheet alone is enough — its four views are four faces of one
identity — but those are same-generation positives, easier than production's
render-vs-render comparison, so the probe reports same-image and cross-image positives
separately. Projects need >= 2 characters (one character has no same-style negative).

Read-only against Firestore. Writes images + manifest.json under --out.

    python -m scripts.build_face_identity_set --out outputs/face_identity_set --max-projects 60
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - best effort, never fatal
        pass

from app.services.firestore import JobQueueService  # noqa: E402
from app.services.s3 import download_image  # noqa: E402

CHARACTERS_PATH = ("characterSheet", "settings", "characters")


def _identity(name: str) -> str:
    """The part of `name` before the first colon — some projects store the whole
    labelling blurb in `name` (see setup_series_identity_demo._is_elisa)."""
    return str(name).split(":", 1)[0].strip()


def _ext(url: str) -> str:
    tail = url.split("?", 1)[0].rsplit(".", 1)
    return f".{tail[1].lower()}" if len(tail) == 2 and len(tail[1]) <= 4 else ".png"


async def _collect_project(db, pid: str) -> list[dict]:
    chars_ref = (
        db.collection("projects").document(pid)
        .collection(CHARACTERS_PATH[0]).document(CHARACTERS_PATH[1])
        .collection(CHARACTERS_PATH[2])
    )
    out = []
    async for d in chars_ref.stream():
        c = d.to_dict() or {}
        images = []
        profile = c.get("profileImageRef")
        if profile:
            images.append({"kind": "profile", "url": profile})
        sheet = c.get("masterSheetImageRef") or c.get("imageRef")
        if sheet and sheet != profile:
            images.append({"kind": "master_sheet", "url": sheet})
        async for m in chars_ref.document(d.id).collection("modes").stream():
            ref = (m.to_dict() or {}).get("imageRef")
            if ref:
                images.append({"kind": "mode", "url": ref})
        if images:
            out.append({"character_id": d.id, "name": _identity(c.get("name", d.id)),
                        "images": images})
    return out


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=Path("outputs/face_identity_set"))
    ap.add_argument("--max-projects", type=int, default=60)
    args = ap.parse_args()

    db = JobQueueService().db
    args.out.mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []
    scanned = 0

    async for p in db.collection("projects").stream():
        if len(manifest) >= args.max_projects:
            break
        scanned += 1
        characters = await _collect_project(db, p.id)
        if len(characters) < 2:
            continue
        for ch in characters:
            for img in ch["images"]:
                digest = hashlib.sha1(img["url"].encode()).hexdigest()[:12]
                rel = Path(p.id) / ch["character_id"] / f"{img['kind']}_{digest}{_ext(img['url'])}"
                dest = args.out / rel
                if not dest.exists():
                    try:
                        data = await download_image(img["url"])
                    except Exception as exc:  # noqa: BLE001 - skip, count below
                        print(f"  skip {img['url'][-60:]}: {exc}")
                        img["path"] = None
                        continue
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                img["path"] = rel.as_posix()
            ch["images"] = [i for i in ch["images"] if i.get("path")]
        characters = [c for c in characters if c["images"]]
        if len(characters) < 2:
            continue
        manifest.append({"project_id": p.id, "characters": characters})
        n_img = sum(len(c["images"]) for c in characters)
        print(f"[{len(manifest):3}] {p.id}  {len(characters)} characters, {n_img} images")

    (args.out / "manifest.json").write_text(
        json.dumps({"projects": manifest}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"\nscanned {scanned} projects, kept {len(manifest)}; "
          f"{sum(len(p['characters']) for p in manifest)} characters, "
          f"{sum(len(c['images']) for p in manifest for c in p['characters'])} images")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
