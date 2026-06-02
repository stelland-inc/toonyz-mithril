import json, uuid, sys
from pathlib import Path
from app.services.examples import add_example
from app.config import get_settings

settings = get_settings()

def import_file(json_path: Path) -> tuple[int, int]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    genre = data.get("genre", "general")
    tabs = data.get("tabs", {})
    vmap_key = next((k for k in tabs if "10_VIDEO_STRUCTURE_MAP" in k), None)
    if not vmap_key:
        return 0, 0
    rows = tabs[vmap_key].get("data", [])

    imported = skipped = 0
    for row in rows:
        reason = row.get("reason_for_selection", "")
        if "adaptation_priority=high" not in reason:
            skipped += 1
            continue
        if "hook_strength=5/5" not in reason and "hook_strength=4/5" not in reason:
            skipped += 1
            continue
        scene_id = row.get("selected_scene_id", "")
        structure_slot = row.get("structure_slot", "").upper()
        if not scene_id or not structure_slot:
            skipped += 1
            continue

        add_example(
            example_id=str(uuid.uuid5(uuid.NAMESPACE_URL, scene_id + structure_slot)),
            genre=genre,
            structure_slot=structure_slot,
            adaptation_action=row.get("adaptation_action", "visualize"),
            scene_summary=row.get("scene_summary", ""),
            key_line=row.get("key_line", ""),
            transition_note=row.get("transition_note", ""),
            hook_strength=5 if "hook_strength=5/5" in reason else 4,
            approved_by="seed_import",
            api_key=settings.gemini_api_key,
        )
        imported += 1

    return imported, skipped

def run(path: str) -> None:
    p = Path(path)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]

    total_imported = total_skipped = 0
    for f in files:
        imp, skp = import_file(f)
        if imp or skp:
            print(f"  {f.name}: {imp} imported, {skp} skipped")
        total_imported += imp
        total_skipped += skp

    print(f"Done: {total_imported} imported, {total_skipped} skipped.")

if __name__ == "__main__":
    run(sys.argv[1])
