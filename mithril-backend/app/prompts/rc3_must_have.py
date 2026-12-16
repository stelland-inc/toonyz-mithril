"""RC3 02: the must-have rule (#1147). Mithril's own block, appended in Python; ``02_adaptation_script.txt`` is not changed.

It is added to 02 only when the editorial contract carries ``must_keep_source_refs``. The draft wording needs a Korean
reader's check before release (spec §4, open question 1).
"""

MUST_HAVE_RULE = (
    "## 꼭 살릴 내용 규칙\n"
    "- `editorial_contract.must_keep_source_refs`는 PD가 이번 대본에서 반드시 살리도록 정한 내용이다. `moment`는 전달할 내용이고 "
    "`source_refs`는 그 근거 문단이다.\n"
    "- 대본만 본 관객이 각 `moment`의 뜻을 이해할 수 있어야 한다. 문단 ID만 연결하거나 표정과 분위기로 암시하는 것은 전달로 보지 않는다.\n"
    "- 전달 수단은 다음 순서로 고른다. (가) 원작의 직접 대사, (나) 뜻이 분명한 화면 행동, (다) `brief.allow_voiceover`가 true일 때의 "
    "voiceover.\n"
    "- 이 항목을 살리기 위해서라도 지문이나 인물의 생각을 실제로 말하는 대사(`spoken`)로 새로 만들지 않는다.\n"
    "- voiceover에는 `moment`와 근거 문단에 있는 사실만 담고, 인물이 아직 모르는 일을 말하게 하지 않는다.\n"
    "- 목표 시간에 담기 어려우면 부차적인 설명부터 줄인다. 위 수단으로 전달할 수 없으면 조용히 빼지 말고 status=review와 issues에 해당 "
    "`moment`와 이유를 남긴다."
)
