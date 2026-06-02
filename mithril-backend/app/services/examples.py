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
) -> None:
    col = get_collection(COLLECTION, api_key)
    doc = f"{genre} {structure_slot} {scene_summary}"
    upsert(col, ids=[example_id], documents=[doc], metadatas=[{
        "genre": genre,
        "structure_slot": structure_slot,
        "adaptation_action": adaptation_action,
        "key_line": key_line[:500],
        "transition_note": transition_note,
        "hook_strength": str(hook_strength),
        "approved_by": approved_by,
    }])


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
        })
    return examples
