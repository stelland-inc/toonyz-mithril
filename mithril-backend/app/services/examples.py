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
    structure_slot: str,
    adaptation_action: str,
    scene_summary: str,
    key_line: str,
    transition_note: str,
    hook_strength: int,
    approved_by: str,
    api_key: str,
    mg_scene_type: str = "",
    mg_direction: str = "",
    hook_type_en: str = "",
    hook_definition: str = "",
    # D1Shot camera/visual fields
    shot_type: str = "",
    angle: str = "",
    movement: str = "",
    technique: str = "",   # comma-separated
    key_pose: str = "",
    sound: str = "",
    color_hex: str = "",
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
    for key, val in [
        ("mg_scene_type", mg_scene_type),
        ("mg_direction", mg_direction),
        ("hook_type_en", hook_type_en),
        ("hook_definition", hook_definition),
        ("shot_type", shot_type),
        ("angle", angle),
        ("movement", movement),
        ("technique", technique),
        ("key_pose", key_pose),
        ("sound", sound),
        ("color_hex", color_hex),
    ]:
        if val:
            metadata[key] = val
    upsert(col, ids=[example_id], documents=[doc], metadatas=[metadata])


def _base_query(genre: str | None, source_text: str, api_key: str, n_results: int) -> list[dict]:
    col = get_collection(COLLECTION, api_key)
    query_text = f"{genre} {source_text[:600]}" if genre else source_text[:600]
    where = {"genre": genre} if genre else None
    results = query(col, query_text, n_results=n_results, where=where)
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
            "shot_type": meta.get("shot_type", ""),
            "angle": meta.get("angle", ""),
            "movement": meta.get("movement", ""),
            "technique": meta.get("technique", ""),
            "key_pose": meta.get("key_pose", ""),
            "sound": meta.get("sound", ""),
            "color_hex": meta.get("color_hex", ""),
        })
    return examples


def format_storyboard_rag_context(examples: list[dict]) -> str:
    """Format RAG examples for injection into the storyboard prompt."""
    if not examples:
        return ""
    lines = ["**[PD 승인 유사 장면 사례 — 이미지·비디오 프롬프트 스타일 참고용]**"]
    for i, ex in enumerate(examples, 1):
        entry = f"\n[사례 {i}] 슬롯: {ex['structure_slot']} | 강도: {ex['hook_strength']}/5"
        if ex.get("shot_type"):
            entry += f"\n샷 타입: {ex['shot_type']}"
        if ex.get("angle"):
            entry += f" | 앵글: {ex['angle']}"
        if ex.get("movement"):
            entry += f" | 카메라 무빙: {ex['movement']}"
        if ex.get("technique"):
            entry += f" | 기법: {ex['technique']}"
        if ex.get("key_pose"):
            entry += f"\n피사체 포즈: {ex['key_pose']}"
        if ex.get("mg_scene_type"):
            entry += f"\n장면 유형: {ex['mg_scene_type']}"
        if ex.get("mg_direction"):
            entry += f"\n연출 방향: {ex['mg_direction']}"
        if ex.get("sound"):
            entry += f"\n사운드: {ex['sound']}"
        if ex.get("color_hex"):
            entry += f" | 컬러 톤: {ex['color_hex']}"
        if ex.get("key_line"):
            entry += f"\n핵심 대사: {ex['key_line']}"
        lines.append(entry)
    lines.append("\n위 사례의 샷 타입·카메라 무빙·포즈·컬러 톤을 참고하여 imagePrompt와 videoPrompt를 작성하세요.")
    return "\n".join(lines)


def format_direction_rag_context(examples: list[dict]) -> str:
    """Format RAG examples for injection into the direction analysis prompt."""
    if not examples:
        return ""
    lines = ["## PD 승인 연출 사례 (참고용)"]
    for i, ex in enumerate(examples, 1):
        parts = []
        if ex.get("shot_type"):
            parts.append(f"샷: {ex['shot_type']}")
        if ex.get("angle"):
            parts.append(f"앵글: {ex['angle']}")
        if ex.get("movement"):
            parts.append(f"무빙: {ex['movement']}")
        if ex.get("technique"):
            parts.append(f"기법: {ex['technique']}")
        entry = f"\n[사례 {i}] " + " | ".join(parts)
        if ex.get("key_pose"):
            entry += f"\n피사체: {ex['key_pose']}"
        if ex.get("mg_scene_type"):
            entry += f"\n장면 유형: {ex['mg_scene_type']}"
        if ex.get("mg_direction"):
            entry += f"\n연출 지시: {ex['mg_direction']}"
        if ex.get("hook_type_en") and ex.get("hook_definition"):
            entry += f"\n훅: {ex['hook_type_en']} — {ex['hook_definition']}"
        if ex.get("color_hex"):
            entry += f"\n컬러: {ex['color_hex']}"
        lines.append(entry)
    lines.append("\n위 사례의 샷 타입·카메라 무빙·피사체 포즈를 dynamic_description과 style_mood 작성 시 참고하세요.")
    return "\n".join(lines)


def query_storyboard_examples(
    source_text: str, api_key: str, genre: str | None = None, n_results: int = 5
) -> str:
    """Return a formatted RAG context string for storyboard prompt injection."""
    try:
        examples = _base_query(genre, source_text, api_key, n_results)
        return format_storyboard_rag_context(examples)
    except Exception as exc:
        logger.warning("[EXAMPLES] query_storyboard_examples failed: %s", exc)
        return ""


def query_direction_examples(
    source_text: str, api_key: str, genre: str | None = None, n_results: int = 5
) -> str:
    """Return a formatted RAG context string for direction analysis prompt injection."""
    try:
        examples = _base_query(genre, source_text, api_key, n_results)
        return format_direction_rag_context(examples)
    except Exception as exc:
        logger.warning("[EXAMPLES] query_direction_examples failed: %s", exc)
        return ""


def query_examples(
    genre: str,
    source_text: str,
    api_key: str,
    n_results: int = 5,
) -> list[dict]:
    return _base_query(genre, source_text, api_key, n_results)
