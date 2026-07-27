"""Pure-function helpers for scene_purpose-driven camera selection.

These helpers are called by the storyboard prompt engine to inject
codebook-mandated cameraTechnique rules into the prompt when adapted_scenes
carry a recognised scene_purpose value.
"""

import random as _random

from app.services.datasets.camera_codebook import CAMERA_CODEBOOK, get_codebook_entry


def select_technique_for_purpose(
    scene_purpose: str | None,
    rng: _random.Random | None = None,
) -> str | None:
    """Return one candidate cameraTechnique for the given scene_purpose.

    Uses the first entry in candidate_techniques by default; supply a seeded
    ``rng`` instance for reproducible sampling in tests.

    Returns None when scene_purpose is not recognised in the codebook.
    """
    entry = get_codebook_entry(scene_purpose)
    if entry is None:
        return None
    candidates = entry["candidate_techniques"]
    r = rng or _random.Random()
    return r.choice(candidates)


def build_camera_purpose_block(adapted_scenes: list[dict]) -> str:
    """Build a Korean-language prompt block that enforces codebook rules per scene.

    Iterates over adapted_scenes, finds every scene with a recognised
    scene_purpose, and emits one instruction line per matching scene.
    Returns an empty string when no scenes have a recognised purpose.
    """
    lines: list[str] = []
    for scene in adapted_scenes:
        purpose = scene.get("scenePurpose") or scene.get("scene_purpose")
        title = scene.get("sceneTitle") or scene.get("scene_title") or "?"
        entry = get_codebook_entry(purpose)
        if entry is None:
            continue
        techniques = " / ".join(f"`{t}`" for t in entry["candidate_techniques"])
        line = (
            f'- 씬 "{title}" (purpose: {purpose}): '
            f"shot_size={entry['shot_size']}, camera_angle={entry['camera_angle']}, "
            f"movement은 반드시 {techniques} 중 하나를 사용. "
            f'videoPrompt에 "{entry["prompt_instruction_en"]}" 지시어를 포함할 것. '
        )
        # #670: codebook stays the primary selector — this only breaks the tie
        # between its candidates using the clip's own emotionIntensity, rather
        # than leaving the choice arbitrary among equally-valid candidates.
        if len(entry["candidate_techniques"]) > 1:
            line += (
                "후보가 여러 개일 때는 이 클립의 emotionIntensity를 선택 기준으로 삼으십시오: "
                "낮을수록(1-3) 더 절제되고 느린 기법을, 높을수록(7-10) 더 역동적이고 에너지 넘치는 "
                "기법을 고르십시오."
            )
        if entry["reaction_cut_instruction"]:
            line += (
                f' 추가로 videoPrompt 마지막에 다음 문장을 삽입: '
                f'"{entry["reaction_cut_instruction"]}"'
            )
        lines.append(line)

    if not lines:
        return ""

    header = (
        "\n**[씬별 카메라 코드북 규칙 (scene_purpose 기반 필수 적용)]**\n"
        "아래 각 씬에서는 cameraTechnique 선택과 videoPrompt 카메라 지시문을 반드시 해당 규칙에 따르십시오:\n"
    )
    footer = (
        "\n이 규칙은 #278의 30% 분배 제약보다 우선 적용됩니다. "
        "다만 전체 시퀀스에서 분배 제약을 최대한 지키면서 위 purpose 씬들에만 지정 기법을 적용하십시오.\n"
    )
    return header + "\n".join(lines) + footer
