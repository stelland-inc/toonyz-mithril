"""#829 — canon selection + the stage 05 constraint block.

Two pieces, tested together because they are one decision split across two
modules: `select_canon_for_text` decides *which* characters the block covers
(handler, needs the glossary join), `build_character_canon_block` decides *what*
it says about them (prompt, pure).
"""

from app.prompts import character_canon as cp
from app.workers.handlers import character_canon as cc


def _entry(**overrides) -> dict:
    base = {
        "characterId": "C001",
        "characterName": "엘리사 오베른",
        "role": "주인공",
        "summary": "마탑에서 자란 마법사 출신.",
        "fixedAttributes": [],
        "episodeDeltas": [],
        "relationships": [],
    }
    base.update(overrides)
    return base


def _canon(characters: dict, token_names: dict | None = None) -> dict:
    return {
        "seriesId": "this-life",
        "characters": characters,
        "tokenNames": token_names or {},
        "tokenVariants": {},
    }


# ---------------------------------------------------------------------------
# The block — fail-open, and byte-identical when there is nothing to say
# ---------------------------------------------------------------------------


def test_constraints_line_is_empty_without_canon() -> None:
    """The whole injection design rests on this: no canon, no entries, or entries
    with nothing left after filtering all render "", so the adaptation prompt is
    byte-identical to today and the call site needs no "canon off" branch."""
    assert cp._build_canon_constraints_line(None) == ""
    assert cp._build_canon_constraints_line([]) == ""
    # A name and a role with no facts is nothing a scene can contradict.
    assert cp._build_canon_constraints_line([_entry(summary="")]) == ""


def test_a_summary_alone_does_not_earn_a_canon_entry() -> None:
    """Live `this-life` carries placeholder rows whose summary records an *absence*
    -- "one of the people Leon mentioned losing; the source gives no detail". That
    is the importer noting missing coverage, not a fact, and injecting it tells the
    model there is nothing to know about a character."""
    placeholder = _entry(
        characterId="C008", characterName="제니스", role="미상",
        summary="레온이 잃었다고 언급한 인물 중 하나. 원문에 구체적인 정보가 없다.",
        fixedAttributes=[], relationships=[],
    )
    assert cp.build_character_canon_block([placeholder]) == ""

    # One edge is enough to make the character contradictable, and the summary
    # then rides along as context for it.
    with_edge = dict(placeholder, relationships=[
        {"targetName": "레온", "relationshipType": "친구", "description": "어린 시절부터"},
    ])
    block = cp.build_character_canon_block([with_edge])
    assert "제니스" in block and "원문에 구체적인 정보가 없다" in block


def test_constraints_line_has_a_leading_newline_so_it_appends_cleanly() -> None:
    line = cp._build_canon_constraints_line([
        _entry(fixedAttributes=[{"category": "능력", "value": "정령사"}]),
    ])
    assert line.startswith("\n")
    assert line[1:].startswith(cp.CANON_BLOCK_HEADER)


# ---------------------------------------------------------------------------
# Payload — the three measured decisions
# ---------------------------------------------------------------------------


def test_capability_facts_survive_and_appearance_is_dropped() -> None:
    """#827's measured violations are 원래 신분 / 마력 상실 / 정령사 능력, and
    appearance scored 2.6%. The filter has to keep the first set and drop the
    second, or the block spends its tokens on the category the model already
    respects."""
    entry = _entry(fixedAttributes=[
        {"category": "능력", "attributeName": "원래 신분", "value": "대마법사 윌리엄의 제자"},
        {"category": "능력", "attributeName": "마력 상실", "value": "영구적으로 마법 사용 불가"},
        {"category": "능력", "attributeName": "정령사 능력", "value": "손끝에서 불꽃을 다룸"},
        {"category": "머리색", "value": "은발"},
        {"category": "눈동자색", "value": "하늘색"},
        {"category": "미모", "value": "젊은 시절의 미모를 유지"},
        {"category": "손", "value": "희고 가느다란 손목"},
    ])
    block = cp.build_character_canon_block([entry])

    assert "원래 신분: 대마법사 윌리엄의 제자" in block
    assert "마력 상실" in block
    assert "정령사 능력" in block
    assert "은발" not in block
    assert "하늘색" not in block
    assert "미모" not in block
    assert "가느다란 손목" not in block


def test_an_unknown_category_is_kept_not_dropped() -> None:
    """Deny-list, never allow-list. Categories are hand-authored Korean prose with
    no `kind` field, so classification is guesswork; a miss must cost tokens, not
    a capability fact. This is #836's lesson applied one issue later."""
    entry = _entry(fixedAttributes=[
        {"category": "듣도 보도 못한 카테고리", "value": "무언가 중요한 사실"},
    ])
    assert "무언가 중요한 사실" in cp.build_character_canon_block([entry])


def test_episode_deltas_are_never_rendered() -> None:
    """#836 found what these hold on live data: an `[17화]` blob keyed to
    publication order, appearance-oriented, contaminating any scene whose diegetic
    time is not that episode. Cut from v1 by decision, not by accident."""
    entry = _entry(
        fixedAttributes=[{"category": "능력", "attributeName": "마력 상실", "value": "마법 불가"}],
        episodeDeltas=[
            {"category": "background_story", "value": "She is kidnapped at the end of the episode."},
            {"category": "appearance", "value": "An adult woman."},
        ],
    )
    block = cp.build_character_canon_block([entry])
    assert "마력 상실" in block
    assert "kidnapped" not in block
    assert "An adult woman" not in block


def test_relationships_reach_the_prompt_and_are_capped() -> None:
    """First time these edges reach any prompt (#825). Capped because Elisa alone
    carries 17 of them -- unbounded, one character outweighs the rest of the cast."""
    entry = _entry(relationships=[
        {"targetName": f"인물{i}", "relationshipType": "관계", "description": f"설명{i}"}
        for i in range(cp.MAX_RELATIONSHIPS_PER_CHARACTER + 4)
    ])
    block = cp.build_character_canon_block([entry])
    assert "인물0 -> 관계: 설명0" in block
    assert f"인물{cp.MAX_RELATIONSHIPS_PER_CHARACTER}" not in block


def test_label_collapses_when_the_attribute_name_repeats_the_category() -> None:
    """Live rows carry category `성격` with attributeName `성격(회귀 후 현재 시점)`.
    Joining both restates the category inside a block whose design constraint is
    that it stays a subset."""
    entry = _entry(fixedAttributes=[
        {"category": "성격", "attributeName": "성격(회귀 후 현재 시점)", "value": "순종적"},
        {"category": "능력", "attributeName": "원래 신분", "value": "제자"},
    ])
    block = cp.build_character_canon_block([entry])
    assert "성격(회귀 후 현재 시점): 순종적" in block
    assert "성격 / 성격" not in block
    assert "능력 / 원래 신분: 제자" in block


def test_character_count_is_capped() -> None:
    entries = [
        _entry(characterId=f"C{i:03d}", characterName=f"인물{i}",
               fixedAttributes=[{"category": "능력", "value": f"사실{i}"}])
        for i in range(cp.MAX_CANON_CHARACTERS + 3)
    ]
    block = cp.build_character_canon_block(entries)
    assert f"사실{cp.MAX_CANON_CHARACTERS - 1}" in block
    assert f"사실{cp.MAX_CANON_CHARACTERS}" not in block


# ---------------------------------------------------------------------------
# Selection — the cap #829 assumed would come from charactersFeatured
# ---------------------------------------------------------------------------


def test_selects_only_characters_the_part_text_names() -> None:
    """`charactersFeatured` is this prompt's *output*, so it cannot cap its own
    input. The part text is post-IdConverter and already carries the tokens."""
    canon = _canon(
        {
            "C001": {"characterId": "C001", "characterName": "엘리사 오베른",
                     "fixedAttributes": [{"category": "능력", "value": "정령사"}]},
            "C002": {"characterId": "C002", "characterName": "레온",
                     "fixedAttributes": [{"category": "능력", "value": "황자"}]},
            "C009": {"characterId": "C009", "characterName": "채드",
                     "fixedAttributes": [{"category": "능력", "value": "단역"}]},
        },
        {"C_ELISA_PRESENT": "엘리사", "C_LEON_TEEN": "레온", "C_CHAD": "채드"},
    )
    text = "C_ELISA_PRESENT가 C_LEON_TEEN을 바라본다. C_ELISA_PRESENT는 침묵했다."

    selected = cc.select_canon_for_text(canon, text)

    assert [e["characterId"] for e in selected] == ["C001", "C002"]


def test_selection_orders_by_mention_count_so_the_cap_drops_walk_ons() -> None:
    canon = _canon(
        {
            "C001": {"characterId": "C001", "characterName": "엘리사 오베른"},
            "C002": {"characterId": "C002", "characterName": "레온"},
        },
        {"C_ELISA_PRESENT": "엘리사", "C_LEON_TEEN": "레온"},
    )
    text = "C_LEON_TEEN. C_LEON_TEEN. C_LEON_TEEN. C_ELISA_PRESENT."

    selected = cc.select_canon_for_text(canon, text, limit=1)

    assert [e["characterId"] for e in selected] == ["C002"]


def test_token_matching_is_whole_word() -> None:
    """Glossary tokens nest. A substring test would count every
    `C_ELISA_PRESENT` as a mention of `C_ELISA` on a series carrying both, and
    silently inject a character the part never names."""
    canon = _canon(
        {"C001": {"characterId": "C001", "characterName": "엘리사"},
         "C002": {"characterId": "C002", "characterName": "레온"}},
        {"C_ELISA": "엘리사", "C_ELISA_PRESENT": "레온"},
    )
    assert cc._mention_count("C_ELISA", "C_ELISA_PRESENT walks in.") == 0
    assert cc._mention_count("C_ELISA", "C_ELISA walks in.") == 1
    selected = cc.select_canon_for_text(canon, "C_ELISA_PRESENT walks in.")
    assert [e["characterId"] for e in selected] == ["C002"]


def test_selection_falls_back_to_plain_names_for_unconverted_text() -> None:
    """A part pasted in raw, or a project where IdConverter never ran, carries
    Korean names and no tokens. `_match_character` takes both."""
    canon = _canon(
        {"C001": {"characterId": "C001", "characterName": "엘리사 오베른"}},
        {"C_ELISA_PRESENT": "엘리사"},
    )
    selected = cc.select_canon_for_text(canon, "엘리사 오베른은 창밖을 보았다.")
    assert [e["characterId"] for e in selected] == ["C001"]


def test_selection_is_empty_when_nothing_is_named() -> None:
    canon = _canon(
        {"C001": {"characterId": "C001", "characterName": "엘리사 오베른"}},
        {"C_ELISA_PRESENT": "엘리사"},
    )
    assert cc.select_canon_for_text(canon, "빈 방에 바람만 불었다.") == []
    assert cc.select_canon_for_text(canon, "") == []
    assert cc.select_canon_for_text(None, "C_ELISA_PRESENT") == []
