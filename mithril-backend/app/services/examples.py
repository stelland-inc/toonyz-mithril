from app.services.chroma import get_collection, upsert, query

COLLECTION = "mithril_examples"

def add_example(
    *,
    example_id: str,
    genre: str,
    structure_slot: str,       # HOOK / SETUP / CONFLICT / REVEAL / CLIMAX / CLIFFHANGER / PAYOFF / ENDING_HOOK
    adaptation_action: str,    # keep / compress / visualize / merge / reorder / omit
    scene_summary: str,        # embedded text
    key_line: str,             # must-preserve dialogue or moment
    transition_note: str,      # directing instruction
    hook_strength: int,        # 1–5
    approved_by: str,          # "seed_import" | "pd"
    api_key: str,
    mg_scene_type: str = "",   # decoded from visual_focus MG code (e.g. "감정 서술 절정")
    mg_direction: str = "",    # decoded camera/direction instruction (e.g. "슬로우모션 클로즈업")
    hook_type_en: str = "",    # decoded hook type in English (e.g. "Tension Build Hook")
    hook_definition: str = "", # decoded hook definition (e.g. "위기감·공포·긴박감을 즉시 조성")
) -> None:
    col = get_collection(COLLECTION, api_key)
    doc = f"{genre} {structure_slot} {scene_summary}"
    metadata: dict = {
        "genre": genre,
        "structure_slot": structure_slot,
        "adaptation_action": adaptation_action,
        "key_line": key_line[:500],
        "transition_note": transition_note,
        "hook_strength": str(hook_strength),
        "approved_by": approved_by,
    }
    if mg_scene_type:
        metadata["mg_scene_type"] = mg_scene_type
    if mg_direction:
        metadata["mg_direction"] = mg_direction
    if hook_type_en:
        metadata["hook_type_en"] = hook_type_en
    if hook_definition:
        metadata["hook_definition"] = hook_definition
    upsert(col, ids=[example_id], documents=[doc], metadatas=[metadata])


def query_examples(
    genre: str,
    source_text: str,
    api_key: str,
    n_results: int = 5,
) -> list[dict]:
    col = get_collection(COLLECTION, api_key)
    results = query(col, f"{genre} {source_text[:600]}", n_results=n_results, where={"genre": genre})
    examples = []
    for doc, meta in zip(results.get("documents", [[]])[0], results.get("metadatas", [[]])[0]):
        examples.append({
            "structure_slot": meta.get("structure_slot"),
            "adaptation_action": meta.get("adaptation_action"),
            "key_line": meta.get("key_line"),
            "transition_note": meta.get("transition_note"),
            "hook_strength": int(meta.get("hook_strength", 3)),
            "mg_scene_type": meta.get("mg_scene_type", ""),
            "mg_direction": meta.get("mg_direction", ""),
            "hook_type_en": meta.get("hook_type_en", ""),
            "hook_definition": meta.get("hook_definition", ""),
        })
    return examples
