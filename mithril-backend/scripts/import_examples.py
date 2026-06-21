import json, re, uuid, sys
from pathlib import Path
from app.services.examples import add_example
from app.config import get_settings

settings = get_settings()

# Column names as they appear in the exported JSON (taken from spreadsheet headers)
_MG_CODE_COL = "MG_I01"
_MG_SCENE_TYPE_COL = "감정선 컷 (표정)"
_MG_DIRECTION_COL = "ECU 정지화면 → 천천히 줌인 또는 팬"


def _build_mg_lookup(tabs: dict) -> dict:
    key = next((k for k in tabs if "25_MEDIA_GRAMMAR_MAP" in k), None)
    if not key:
        return {}
    lookup = {}
    for row in tabs[key].get("data", []):
        code = row.get(_MG_CODE_COL, "")
        scene_type = row.get(_MG_SCENE_TYPE_COL, "")
        direction = row.get(_MG_DIRECTION_COL, "")
        # Skip summary rows (scene_type contains scene IDs like "IP_001_...")
        if not code or not direction or "IP_" in scene_type:
            continue
        lookup[code] = {"mg_scene_type": scene_type, "mg_direction": direction}
    return lookup


def _build_hook_lookup(tabs: dict) -> dict:
    key = next((k for k in tabs if "21_HOOK_TAXONOMY" in k), None)
    if not key:
        return {}
    return {
        row["hook_id"]: {
            "hook_type_en": row.get("hook_type_en", ""),
            "hook_definition": row.get("정의", ""),
        }
        for row in tabs[key].get("data", [])
        if "hook_id" in row
    }


def _decode_visual_focus(vf: str, mg_lookup: dict, hook_lookup: dict) -> dict:
    result = {}
    if not vf:
        return result
    mg_match = re.search(r"MG_\w+", vf)
    if mg_match:
        result.update(mg_lookup.get(mg_match.group(), {}))
    hook_match = re.search(r"hook:(H\w+)", vf)
    if hook_match:
        result.update(hook_lookup.get(hook_match.group(1), {}))
    return result


def import_file(json_path: Path) -> tuple[int, int]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    genre = data.get("genre", "general")
    tabs = data.get("tabs", {})
    vmap_key = next((k for k in tabs if "10_VIDEO_STRUCTURE_MAP" in k), None)
    if not vmap_key:
        return 0, 0
    rows = tabs[vmap_key].get("data", [])

    mg_lookup = _build_mg_lookup(tabs)
    hook_lookup = _build_hook_lookup(tabs)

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

        visual = _decode_visual_focus(row.get("visual_focus", ""), mg_lookup, hook_lookup)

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
            mg_scene_type=visual.get("mg_scene_type", ""),
            mg_direction=visual.get("mg_direction", ""),
            hook_type_en=visual.get("hook_type_en", ""),
            hook_definition=visual.get("hook_definition", ""),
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
