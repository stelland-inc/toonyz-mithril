"""Re-index existing examples in the mithril_examples ChromaDB collection.

Legacy seed docs may lack the mg_scene_type / mg_direction / hook_type_en /
hook_definition metadata that slot-filtered RAG retrieval depends on. This
script re-runs classify_shot over each example and re-ingests it (via the same
example_id) so those metadata fields get populated.

Walks both language collections (#886): `mithril_examples` and
`mithril_examples_ko`. `add_example` routes its write by the language of the
document it builds, so re-ingesting a Hangul-bearing doc that is sitting in the
English collection lands it in the `_ko` one. That relocation is handled here —
the stale copy is deleted from the source collection, otherwise a re-index would
silently leave the example in both and every retrieval would see a duplicate.

COST: each re-indexed example triggers ONE gemini-3.5-flash classify_shot call.
A --dry-run still makes those classify calls (so you can preview the result),
it just skips the write back to Chroma — and reports relocations without
performing them.
"""

import argparse
import logging
import time

from app.services.examples import add_example, classify_shot, COLLECTION, _collection_for
from app.services.chroma import get_collection
from app.config import get_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Re-index mithril_examples so legacy docs gain mg_scene_type/mg_direction/"
            "hook_type_en/hook_definition metadata. Each re-indexed example makes ONE "
            "gemini-3.5-flash classify_shot call (cost implication). A --dry-run still "
            "makes those classify calls; it only skips writing back to Chroma."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Still calls classify_shot and prints before/after, but does NOT write to Chroma.",
    )
    parser.add_argument(
        "--force",
        "--all",
        dest="force",
        action="store_true",
        help="Re-index ALL examples, including ones that already have populated metadata.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.5,
        help="Seconds to sleep between live Gemini calls (default: 0.5).",
    )
    return parser.parse_args()


def recover_scene_summary(document: str, genre: str, structure_slot: str) -> str:
    """Recover the original scene_summary from a stored document.

    add_example builds the document as: f"{genre} {structure_slot} {scene_summary}".
    Strip the known prefix to get scene_summary back. If the prefix doesn't match
    (unexpected document shape), fall back to the whole document and warn.
    """
    prefix = f"{genre} {structure_slot} "
    if document.startswith(prefix):
        return document[len(prefix):]
    logger.warning(
        "[REINDEX] document does not start with expected prefix %r — using whole document",
        prefix,
    )
    return document


def reindex_one(
    example_id: str,
    document: str,
    meta: dict,
    *,
    dry_run: bool,
    force: bool,
    api_key: str,
) -> str:
    """Re-index a single example. Returns 'reindexed' / 'skipped' / 'failed'."""
    # Idempotency: skip already-populated examples unless forced.
    if not force and meta.get("mg_scene_type") and meta.get("hook_type_en"):
        return "skipped"

    genre = meta.get("genre", "")
    structure_slot = meta.get("structure_slot", "")
    scene_summary = recover_scene_summary(document, genre, structure_slot)

    result = classify_shot(
        scene_summary=scene_summary,
        key_line=meta.get("key_line", ""),
        transition_note=meta.get("transition_note", ""),
        structure_slot=structure_slot,
        api_key=api_key,
    )

    # classify_shot never raises (returns all-empty dict on error). Never write
    # empty classification over potentially good existing data.
    if not result.get("mg_scene_type") or not result.get("hook_type_en"):
        return "failed"

    # Use the STORED hook_strength (PD-approved seed value), NOT classify_shot's estimate.
    try:
        hs = int(meta.get("hook_strength", 3))
    except (TypeError, ValueError):
        hs = 3

    if dry_run:
        print(
            f"    [dry-run] {example_id}\n"
            f"      mg:   {meta.get('mg_scene_type', '')!r} -> {result['mg_scene_type']!r}\n"
            f"      hook: {meta.get('hook_type_en', '')!r} -> {result['hook_type_en']!r}"
        )
        return "reindexed"

    add_example(
        example_id=example_id,
        genre=genre,
        project_id=meta.get("project_id", ""),
        structure_slot=structure_slot,
        adaptation_action=meta.get("adaptation_action", ""),
        scene_summary=scene_summary,
        key_line=meta.get("key_line", ""),
        transition_note=meta.get("transition_note", ""),
        hook_strength=hs,
        approved_by=meta.get("approved_by", ""),
        api_key=api_key,
        mg_scene_type=result["mg_scene_type"],
        mg_direction=result["mg_direction"],
        hook_type_en=result["hook_type_en"],
        hook_definition=result["hook_definition"],
        shot_type=meta.get("shot_type", ""),
        angle=meta.get("angle", ""),
        movement=meta.get("movement", ""),
        technique=meta.get("technique", ""),
        key_pose=meta.get("key_pose", ""),
        sound=meta.get("sound", ""),
        color_hex=meta.get("color_hex", ""),
    )
    return "reindexed"


def relocate_if_needed(
    source_col,
    source_name: str,
    example_id: str,
    document: str,
    *,
    dry_run: bool,
) -> bool:
    """Drop the stale copy when add_example wrote the example to the other
    language collection (#886).

    add_example rebuilds the same `f"{genre} {structure_slot} {scene_summary}"`
    document this script read back, so `_collection_for(document)` is exactly the
    collection it just wrote to. When that is not the collection we read from, the
    example now exists twice — once freshly re-indexed at the target, once stale
    at the source — and every retrieval against the source would keep serving the
    un-reindexed copy. Delete the source copy.

    Returns True when a relocation happened (or would have, under --dry-run).
    """
    target_name = _collection_for(document)
    if target_name == source_name:
        return False

    if dry_run:
        print(f"    [dry-run] {example_id}: would relocate {source_name} -> {target_name}")
        return True

    source_col.delete(ids=[example_id])
    print(f"    relocated {example_id}: {source_name} -> {target_name} (stale copy deleted)")
    return True


def run(args: argparse.Namespace) -> None:
    api_key = settings.gemini_api_key

    # Both language namespaces (#886). An example is re-ingested through
    # add_example, which picks its collection from the document language, so a
    # run that only read the English collection would leave every Korean-bearing
    # doc duplicated across the two.
    #
    # Base first, `_ko` second: a doc relocated base -> `_ko` during the first
    # pass shows up again in the second pass's snapshot. It is idempotent by then
    # (metadata populated, so `reindex_one` skips it — and under --force it
    # re-classifies to the same collection and relocates nothing), it just costs
    # one extra listing. A doc relocated `_ko` -> base is never revisited, since
    # the base snapshot was taken before that write.
    source_names = [COLLECTION, f"{COLLECTION}_ko"]

    total = reindexed = skipped = failed = relocated = 0

    for source_name in source_names:
        col = get_collection(source_name, api_key)

        # Collection.get() returns FLAT lists (data["ids"], data["documents"],
        # data["metadatas"]) — NOT the nested [[...]] shape that query() returns.
        # ids are always returned even without being in `include`.
        #
        # A single get() is fine for the current small dataset. If the collection
        # grows, paginate with limit/offset (col.get(limit=N, offset=M)) to avoid
        # loading everything into memory at once.
        data = col.get(include=["documents", "metadatas"])

        if not data.get("ids"):
            print(f"{source_name}: empty — nothing to re-index.")
            continue

        ids = data["ids"]
        documents = data["documents"]
        metadatas = data["metadatas"]
        count = len(ids)
        total += count
        print(f"{source_name}: {count} example(s).")

        for i, (example_id, document, meta) in enumerate(
            zip(ids, documents, metadatas), 1
        ):
            meta = meta or {}
            document = document or ""
            status = reindex_one(
                example_id,
                document,
                meta,
                dry_run=args.dry_run,
                force=args.force,
                api_key=api_key,
            )
            print(f"[{source_name} {i}/{count}] {example_id} -> {status}")

            if status == "reindexed":
                reindexed += 1
                if relocate_if_needed(
                    col, source_name, example_id, document, dry_run=args.dry_run
                ):
                    relocated += 1
            elif status == "skipped":
                skipped += 1
            else:
                failed += 1

            # A classify call was made for every non-skipped example (including
            # dry-run reindexed). Throttle to avoid hammering the Gemini API.
            if status != "skipped":
                time.sleep(args.sleep)

    print(
        f"\nDone: {total} total / {reindexed} reindexed / "
        f"{skipped} skipped / {failed} failed / {relocated} relocated."
    )


if __name__ == "__main__":
    run(parse_args())
