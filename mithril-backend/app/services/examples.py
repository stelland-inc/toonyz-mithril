import json
import logging

from google import genai

from app.services.chroma import get_collection, upsert, query
from app.services.datasets.taxonomy import MG_TAXONOMY, HOOK_TAXONOMY

logger = logging.getLogger(__name__)

COLLECTION = "mithril_examples"


def classify_shot(
    *,
    scene_summary: str,
    key_line: str,
    transition_note: str,
    structure_slot: str,
    api_key: str,
) -> dict:
    """Use Gemini to pick the best-fit MG type and hook type for a shot.

    Returns a dict with mg_scene_type, mg_direction, hook_type_en, hook_definition.
    Falls back to empty strings on any error so the caller is never blocked.
    """
    mg_candidates = "\n".join(
        f'  "{k}": {v["mg_scene_type"]} — {v["mg_direction"]}'
        for k, v in MG_TAXONOMY.items()
    )
    hook_candidates = "\n".join(
        f'  "{k}": {v["hook_type_en"]} — {v["hook_definition"]}'
        for k, v in HOOK_TAXONOMY.items()
    )

    prompt = f"""You are classifying a single animation storyboard shot into two taxonomies.

SHOT DATA:
- structure_slot: {structure_slot}
- scene_summary (emotion): {scene_summary}
- key_line (dialogue): {key_line}
- transition_note: {transition_note}

TASK 1 — Pick the best MG (Media Grammar) type from this list:
{mg_candidates}

TASK 2 — Pick the best Hook type from this list:
{hook_candidates}

Reply with ONLY a JSON object, no markdown, no explanation:
{{"mg_id": "<key>", "hook_id": "<key>"}}"""

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
        )
        raw = response.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        result = json.loads(raw)
        mg_id = result.get("mg_id", "")
        hook_id = result.get("hook_id", "")
        mg = MG_TAXONOMY.get(mg_id, {})
        hook = HOOK_TAXONOMY.get(hook_id, {})
        return {
            "mg_scene_type": mg.get("mg_scene_type", ""),
            "mg_direction": mg.get("mg_direction", ""),
            "hook_type_en": hook.get("hook_type_en", ""),
            "hook_definition": hook.get("hook_definition", ""),
        }
    except Exception as exc:
        logger.warning("[EXAMPLES] classify_shot failed: %s", exc)
        return {"mg_scene_type": "", "mg_direction": "", "hook_type_en": "", "hook_definition": ""}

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
