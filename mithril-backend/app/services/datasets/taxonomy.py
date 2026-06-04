"""Static taxonomy tables for MG (Media Grammar) types and Hook types."""

from typing import TypedDict


class MGEntry(TypedDict):
    mg_scene_type: str
    mg_direction: str


class HookEntry(TypedDict):
    hook_type_en: str
    hook_definition: str


MG_TAXONOMY: dict[str, MGEntry] = {
    "MG_I01": {"mg_scene_type": "감정선 컷 (표정)",    "mg_direction": "ECU 정지화면 → 천천히 줌인 또는 팬"},
    "MG_I02": {"mg_scene_type": "액션선(집중선)",      "mg_direction": "카메라 셰이크 + 모션블러"},
    "MG_I03": {"mg_scene_type": "말풍선 대사",         "mg_direction": "캐릭터 컷 → 반응컷 교차"},
    "MG_I04": {"mg_scene_type": "침묵 컷(무대사)",     "mg_direction": "3~5s 슬로우줌 정지화면"},
    "MG_I05": {"mg_scene_type": "다중분할 컷",         "mg_direction": "순차 컷 편집 or PIP 분할화면"},
    "MG_I06": {"mg_scene_type": "배경 전환 컷",        "mg_direction": "슬라이드/와이프 전환"},
    "MG_I07": {"mg_scene_type": "크기변화 컷(원근)",   "mg_direction": "달리줌 or 점프컷"},
    "MG_I08": {"mg_scene_type": "효과음 텍스트",       "mg_direction": "SFX + 화면효과 동기화"},
    "MG_N01": {"mg_scene_type": "내레이션(1인칭)",     "mg_direction": "보이스오버 + 캐릭터 표정 클로즈업"},
    "MG_N02": {"mg_scene_type": "서술(3인칭 관찰)",    "mg_direction": "캐릭터 표정 ECU + 느린 줌인"},
    "MG_N03": {"mg_scene_type": "대사(직접화법)",      "mg_direction": "캐릭터 립싱크 컷 + 반응샷"},
    "MG_N04": {"mg_scene_type": "감정 서술 절정",      "mg_direction": "슬로우모션 클로즈업 + 빗소리 등 환경음"},
    "MG_N06": {"mg_scene_type": "공간묘사",            "mg_direction": "와이드샷 확장 + 카메라 드라이브인"},
    "MG_N07": {"mg_scene_type": "내적독백(이탤릭체)",  "mg_direction": "화면 블러 + 보이스오버 (속삭임)"},
    "MG_N08": {"mg_scene_type": "복선/암시 문장",      "mg_direction": "의미심장 클로즈업 + 불길한 BGM"},
}

HOOK_TAXONOMY: dict[str, HookEntry] = {
    "H01": {"hook_type_en": "Question Hook",        "hook_definition": "시청자에게 직접 질문 또는 미해결 의문 제시"},
    "H02": {"hook_type_en": "Reversal Hook",        "hook_definition": "기대를 뒤집는 충격 정보 또는 장면"},
    "H03": {"hook_type_en": "Emotional Shock Hook", "hook_definition": "극단적 감정(눈물/분노/공포) 유발 장면 선제 노출"},
    "H04": {"hook_type_en": "Information Gap Hook", "hook_definition": "핵심 정보를 의도적으로 숨겨 궁금증 유발"},
    "H05": {"hook_type_en": "Visual Shock Hook",    "hook_definition": "강렬한 시각 자극(폭발/변신/스케일) 선제 노출"},
    "H06": {"hook_type_en": "Empathy Hook",         "hook_definition": "시청자 일상 경험과 동일시되는 상황 제시"},
    "H07": {"hook_type_en": "Tension Build Hook",   "hook_definition": "위기감·공포·긴박감을 즉시 조성"},
    "H08": {"hook_type_en": "Character Impact Hook","hook_definition": "강렬한 캐릭터 첫 등장 또는 퍼스널리티 충격"},
    "none": {"hook_type_en": "No Hook",             "hook_definition": "훅 없음"},
}
