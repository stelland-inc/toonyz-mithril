from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

from google import genai

from app.services.chroma import get_collection, upsert, query
from app.services.datasets.taxonomy import MG_TAXONOMY, HOOK_TAXONOMY
from app.services.datasets.direction_type import genre_lookup_keys

if TYPE_CHECKING:
    from app.models.job import TemplateSlot, ProductionTemplate

logger = logging.getLogger(__name__)

COLLECTION = "mithril_examples"

_HANGUL_RE = re.compile(r"[가-힣]")


def _collection_for(text: str) -> str:
    """#886: the ingested corpus (`scripts/ingest_train_jsonl.py`) is English-embedded.
    A Korean query against it degrades nearest-neighbour quality rather than erroring, so
    it would fail silently. Namespace by language instead of mixing: a Korean query (post
    #884 gate) hits its own, currently-empty collection and comes back with zero examples
    — `rag_skipped` surfaces that honestly — rather than noisy English neighbours scored
    against Korean text. Re-populating the Korean collection is a separate ingestion effort,
    not this gate.
    """
    return f"{COLLECTION}_ko" if _HANGUL_RE.search(text) else COLLECTION


def normalize_genre(genre: str) -> str:
    """Canonicalize a genre label for storage/lookup.

    Ingested docs are stored lowercase (see scripts/ingest_train_jsonl.py GENRE_MAP),
    but genre_hint arrives free-form (e.g. "Fantasy"). Lowercasing both sides keeps the
    Chroma $eq genre filter from silently missing on case alone.
    """
    return genre.strip().lower()


def classify_shot(
    *,
    scene_summary: str,
    key_line: str,
    transition_note: str,
    structure_slot: str,
    api_key: str,
) -> dict:
    """Use Gemini to pick the best-fit MG type and hook type for a shot.

    Returns a dict with mg_scene_type, mg_direction, hook_type_en, hook_definition,
    plus the raw mg_id / hook_id keys and an estimated hook_strength (1-5).
    Falls back to empty strings / 0 on any error so the caller is never blocked.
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

TASK 3 — Estimate this shot's hook strength on a 1-5 scale (5 = strongest hook / most compelling, 1 = weak/filler).

Reply with ONLY a JSON object, no markdown, no explanation:
{{"mg_id": "<key>", "hook_id": "<key>", "hook_strength": <1-5>}}"""

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=prompt,
        )
        raw = response.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        result = json.loads(raw)
        mg_id = result.get("mg_id", "")
        hook_id = result.get("hook_id", "")
        try:
            hook_strength = int(result.get("hook_strength", 0))
        except (TypeError, ValueError):
            hook_strength = 0
        mg = MG_TAXONOMY.get(mg_id, {})
        hook = HOOK_TAXONOMY.get(hook_id, {})
        return {
            "mg_id": mg_id,
            "hook_id": hook_id,
            "hook_strength": hook_strength,
            "mg_scene_type": mg.get("mg_scene_type", ""),
            "mg_direction": mg.get("mg_direction", ""),
            "hook_type_en": hook.get("hook_type_en", ""),
            "hook_definition": hook.get("hook_definition", ""),
        }
    except Exception as exc:
        logger.warning("[EXAMPLES] classify_shot failed: %s", exc)
        return {
            "mg_id": "", "hook_id": "", "hook_strength": 0,
            "mg_scene_type": "", "mg_direction": "", "hook_type_en": "", "hook_definition": "",
        }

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
    project_id: str = "",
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
    genre = normalize_genre(genre)
    doc = f"{genre} {structure_slot} {scene_summary}"
    col = get_collection(_collection_for(doc), api_key)
    metadata: dict = {
        "genre": genre,
        "structure_slot": structure_slot,
        "adaptation_action": adaptation_action,
        "key_line": key_line[:500],
        "transition_note": transition_note,
        "hook_strength": str(hook_strength),
        "approved_by": approved_by,
    }
    if project_id:
        metadata["project_id"] = project_id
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


def _base_query(
    genre: str | None,
    source_text: str,
    api_key: str,
    n_results: int,
    mg_scene_type: str | None = None,
    hook_type_en: str | None = None,
    heldout_project_ids: frozenset[str] | None = None,
) -> list[dict]:
    genre = normalize_genre(genre) if genre else genre
    query_text = f"{genre} {source_text[:600]}" if genre else source_text[:600]
    col = get_collection(_collection_for(query_text), api_key)

    # Build where filter dynamically
    extra_filters: list[dict] = []
    if mg_scene_type:
        extra_filters.append({"mg_scene_type": mg_scene_type})
    if hook_type_en:
        extra_filters.append({"hook_type_en": hook_type_en})

    # The v1.1 id and its pre-#920 labels ("romance_fantasy" also matches "romance fantasy").
    genre_keys = genre_lookup_keys(genre)
    genre_filter = {"genre": {"$in": genre_keys}} if len(genre_keys) > 1 else {"genre": genre}
    if genre and not extra_filters:
        where: dict | None = genre_filter
    elif genre and extra_filters:
        where = {"$and": [genre_filter] + extra_filters}
    elif not genre and len(extra_filters) == 1:
        where = extra_filters[0]
    elif not genre and len(extra_filters) > 1:
        where = {"$and": extra_filters}
    else:
        where = None

    # Request extra rows so post-filter has enough candidates
    fetch = n_results * 2 if heldout_project_ids else n_results
    results = query(col, query_text, n_results=fetch, where=where)
    examples = []
    for doc, meta in zip(results.get("documents", [[]])[0], results.get("metadatas", [[]])[0]):
        pid = meta.get("project_id", "")
        if heldout_project_ids and pid and pid in heldout_project_ids:
            continue
        examples.append({
            "project_id": pid,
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
    return examples[:n_results]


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
    source_text: str,
    api_key: str,
    genre: str | None = None,
    n_results: int = 5,
    heldout_project_ids: frozenset[str] | None = None,
) -> str:
    """Return a formatted RAG context string for storyboard prompt injection."""
    try:
        examples = _base_query(genre, source_text, api_key, n_results,
                               heldout_project_ids=heldout_project_ids)
        return format_storyboard_rag_context(examples)
    except Exception as exc:
        logger.warning("[EXAMPLES] query_storyboard_examples failed: %s", exc)
        return ""


def query_direction_examples(
    source_text: str,
    api_key: str,
    genre: str | None = None,
    n_results: int = 5,
    heldout_project_ids: frozenset[str] | None = None,
) -> str:
    """Return a formatted RAG context string for direction analysis prompt injection."""
    try:
        examples = _base_query(genre, source_text, api_key, n_results,
                               heldout_project_ids=heldout_project_ids)
        return format_direction_rag_context(examples)
    except Exception as exc:
        logger.warning("[EXAMPLES] query_direction_examples failed: %s", exc)
        return ""


def query_examples(
    genre: str,
    source_text: str,
    api_key: str,
    n_results: int = 5,
    heldout_project_ids: frozenset[str] | None = None,
) -> list[dict]:
    return _base_query(genre, source_text, api_key, n_results,
                       heldout_project_ids=heldout_project_ids)


def format_template_context(
    template_slot: TemplateSlot | None,
    template: ProductionTemplate | None = None,  # accepted for future use; unused today
) -> str:
    """Return a hard constraint block (MUST-style) for injection into the storyboard prompt.

    Expands mg_id and hook_id via the taxonomy tables into human-readable Korean direction
    text.  Returns an empty string when template_slot is None.
    """
    if template_slot is None:
        return ""

    mg = MG_TAXONOMY.get(template_slot.mg_id, {})
    hook = HOOK_TAXONOMY.get(template_slot.hook_id, {})

    mg_scene_type = mg.get("mg_scene_type", template_slot.mg_id)
    mg_direction = mg.get("mg_direction", "")
    hook_type_en = hook.get("hook_type_en", template_slot.hook_id)
    hook_definition = hook.get("hook_definition", "")

    lines = [
        "**[템플릿 하드 제약 — 아래 조건을 반드시 준수하세요 (MUST)]**",
        f"- 구조 슬롯: {template_slot.structure_slot}",
        f"- 장면 유형(MG): {mg_scene_type}" + (f" — {mg_direction}" if mg_direction else ""),
        f"- 훅 유형: {hook_type_en}" + (f" — {hook_definition}" if hook_definition else ""),
        f"- 목표 훅 강도: {template_slot.target_hook_strength}/5",
    ]

    if template_slot.shot_type:
        lines.append(f"- 샷 타입: {template_slot.shot_type}")
    if template_slot.angle:
        lines.append(f"- 앵글: {template_slot.angle}")
    if template_slot.movement:
        lines.append(f"- 카메라 무빙: {template_slot.movement}")
    if template_slot.technique:
        lines.append(f"- 기법: {template_slot.technique}")
    if template_slot.color_hex:
        lines.append(f"- 컬러 톤: {template_slot.color_hex}")
    if template_slot.notes:
        lines.append(f"- PD 메모: {template_slot.notes}")

    lines.append(
        "\n위 제약은 PD가 승인한 템플릿 조건입니다. "
        "imagePrompt·videoPrompt·연출 방향 모두 이 조건을 MUST로 반영하세요."
    )
    return "\n".join(lines)


def query_slot_examples(
    template_slot: TemplateSlot | None,
    source_text: str,
    api_key: str,
    genre: str | None = None,
    n_results: int = 5,
    heldout_project_ids: frozenset[str] | None = None,
) -> str:
    """Return slot-scoped RAG exemplars formatted for storyboard prompt injection.

    Looks up mg_scene_type and hook_type_en from the slot's mg_id/hook_id via the
    taxonomy dicts and passes them to _base_query for filtered retrieval.  Falls back
    to an unfiltered storyboard query when the slot is None, the filtered query raises,
    or the filtered query returns no results.

    Pass heldout_project_ids to enforce the Gate 1 retrieval guard: documents whose
    project_id is in the held-out set are stripped from the result.
    """
    if template_slot is None:
        return query_storyboard_examples(
            source_text, api_key, genre=genre, n_results=n_results,
            heldout_project_ids=heldout_project_ids,
        )

    mg = MG_TAXONOMY.get(template_slot.mg_id, {})
    hook = HOOK_TAXONOMY.get(template_slot.hook_id, {})
    slot_mg_scene_type: str | None = mg.get("mg_scene_type") or None
    slot_hook_type_en: str | None = hook.get("hook_type_en") or None

    try:
        examples = _base_query(
            genre,
            source_text,
            api_key,
            n_results,
            mg_scene_type=slot_mg_scene_type,
            hook_type_en=slot_hook_type_en,
            heldout_project_ids=heldout_project_ids,
        )
        if examples:
            return format_storyboard_rag_context(examples)
        # Filtered query returned nothing — fall back to unfiltered
        logger.warning(
            "[EXAMPLES] query_slot_examples: filtered query empty for genre=%s mg=%s hook=%s "
            "— collection may need re-indexing with mg_scene_type/hook_type_en metadata",
            genre,
            slot_mg_scene_type,
            slot_hook_type_en,
        )
    except Exception as exc:
        logger.warning("[EXAMPLES] query_slot_examples filtered query failed: %s", exc)

    # Fallback: unfiltered storyboard query
    return query_storyboard_examples(
        source_text, api_key, genre=genre, n_results=n_results,
        heldout_project_ids=heldout_project_ids,
    )
