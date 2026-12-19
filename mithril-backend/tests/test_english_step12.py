"""Steps 1 and 2 read an English story as carefully as a Korean one: names, quotation marks, "no", family words, gender.

Every case is invented. Where a Korean twin exists the two must get the same answer.
"""

from __future__ import annotations

import pytest

from app.core import english_text as en
from app.core import rc3_source_checks as sc
from app.core import span_tagging as st
from app.core import tag_fidelity as tf


def _entity(kind, name, vid, gender=None):
    return {"type": kind, "name": name, "variants": [{"id": vid, **({"gender": gender} if gender else {})}]}


GLOSSARY = [
    _entity("CHARACTER", "Elena Cross", "C_ELENA", "female"),
    _entity("CHARACTER", "Junho", "C_JUNHO", "male"),
    _entity("CHARACTER", "Captain Harlan", "C_HARLAN", "male"),
    _entity("CHARACTER", "Junho's Mother", "C_MOTHER", "female"),
    _entity("CHARACTER", "Night Watchman", "C_WATCH", "male"),
    _entity("LOCATION", "The House of Glass", "L_GLASS"),
    _entity("LOCATION", "Convenience Store", "L_STORE"),
    _entity("LOCATION", "Elena's Studio", "L_STUDIO"),
    _entity("ITEM", "Red Umbrella", "I_UMBRELLA"),
]
BY_ID, NAMED = sc._glossary(GLOSSARY)


def _names(text):
    return {m.key for m in sc._mentions(text, NAMED, BY_ID)}


@pytest.mark.parametrize(("text", "expected"), [
    ("Elena opened the door.", {"Elena Cross"}),
    ("Elena's hand shook.", {"Elena Cross"}),
    ("Mrs. Cross sighed.", {"Elena Cross"}),
    ("“Elena,” he said.", {"Elena Cross"}),
    ("Do not cross the line.", set()),
    ("Harlan nodded.", {"Captain Harlan"}),
    ("The captain of the team waved.", set()),
    ("His mother put down the cup.", {"Junho's Mother"}),
    ("Junho put down the cup.", {"Junho"}),
    ("The night was cold.", set()),
    ("The night watchman lifted his lamp.", {"Night Watchman"}),
    ("Out of the dark came the cold.", set()),
    ("They met at the convenience store.", {"Convenience Store"}),
    ("It was a convenience for everyone.", set()),
    ("She went back to her studio.", {"Elena's Studio"}),
    ("She found a studio downtown.", set()),
    ("She opened the umbrella.", {"Red Umbrella"}),
    ("Junho가 문을 연다.", {"Junho"}),
])
def test_a_name_is_found_the_way_an_english_story_writes_it(text, expected):
    assert _names(text) == expected


def test_korean_names_are_found_in_english_sentences():
    by_id, named = sc._glossary([_entity("CHARACTER", "나린", "C_NARIN"), _entity("CHARACTER", "백은호", "C_EUNHO")])
    found = [(m.key, m.quoted) for m in sc._mentions("나린 opens the door and 은호's bag falls. “나린!”", named, by_id)]
    assert found == [("나린", False), ("백은호", False), ("나린", True)]


@pytest.mark.parametrize(("line", "outside"), [
    ("Junho didn't move. Elena couldn't speak.", ["Junho", "Elena"]),
    ("Elena’s hand shook, and Junho wouldn’t look.", ["Elena", "Junho"]),
    ("The boys' room was dark. Junho waited.", ["Junho"]),
    ("“Don't go,” Elena said. ‘I can't stay,’ Junho thought.", ["Elena", "Junho"]),
    ("\"He told me 'go home' twice,\" Elena said.", ["Elena"]),
])
def test_an_apostrophe_does_not_open_a_line_of_speech(line, outside):
    ranges = st._quoted_ranges(line)
    for name in outside:
        at = line.index(name)
        assert not any(a <= at < b for a, b in ranges), (name, ranges)


@pytest.mark.parametrize(("line", "inside"), [
    ("“Don't go, Elena,” he said.", "Elena"),
    ("‘I can't leave Elena,’ he thought.", "Elena"),
    ("'I can't leave Elena,' he thought.", "Elena"),
    ("\"He said 'go' to Elena.\"", "Elena"),
    ("- Elena, where are you?", "Elena"),
    ("그는 ‘나린은 어디에’ 하고 생각했다.", "나린"),
])
def test_speech_and_thoughts_stay_as_written(line, inside):
    at = line.index(inside)
    assert any(a <= at < b for a, b in st._quoted_ranges(line))


def test_names_after_an_apostrophe_are_tagged_in_step_1():
    chunk = "Junho didn't answer, so Elena walked to the convenience store."
    reply = {"references": [
        {"line": 1, "text": "Junho", "occurrence": 1, "id": "C_JUNHO", "kind": "name"},
        {"line": 1, "text": "Elena", "occurrence": 1, "id": "C_ELENA", "kind": "name"},
        {"line": 1, "text": "convenience store.", "occurrence": 1, "id": "L_STORE", "kind": "name"},
    ]}
    result = st.apply_references(chunk, reply, GLOSSARY)
    assert result.rejected == []
    assert result.text == "C_JUNHO didn't answer, so C_ELENA walked to the L_STORE."
    assert st.restore(result.text, result.spans) == chunk


def test_small_words_and_titles_are_never_a_name():
    names = set(tf._entity_forms("LOCATION", "The House of Glass").names)
    assert {"The", "the", "of"} & names == set() and "House" in names
    assert "Mrs." not in tf._entity_forms("CHARACTER", "Mrs. Cross").names
    assert "Elena's" not in tf._entity_forms("LOCATION", "Elena's Studio").names
    assert st.named_entities("Anna came in.", [_entity("CHARACTER", "Ann", "C_ANN")]) == []
    assert st.named_entities("Ann came in.", [_entity("CHARACTER", "Ann", "C_ANN")]) == ["Ann"]


def _story(lang, source, line, facts=("", ""), gender=("female", "male")):
    """Two people, one paragraph of speech, one dialogue beat."""
    a, b = ("민지", "준호") if lang == "ko" else ("Minji", "Junho")
    paragraphs = [{"id": "P001", "text": f"{a}{'는 ' if lang == 'ko' else ' '}…"}, {"id": "P002", "text": source}]
    if lang == "mixed":
        a, b = "민지", "준호"
    pack = {"entities": [{"entity_id": "C_A", "display_name": a, "facts": facts[0], "source_refs": ["P001"]},
                         {"entity_id": "C_B", "display_name": b, "facts": facts[1], "source_refs": ["P002"]}],
            "events": [], "locations": [{"location_id": "L_X", "facts": "", "source_refs": ["P002"]}]}
    script = {"scenes": [{"scene_id": "S001", "location_ref": "L_X", "beats": [
        {"beat_id": "S001_01", "kind": "dialogue", "actor_refs": ["C_B"], "text": line, "source_refs": ["P002"],
         "event_refs": []}]}], "adaptation_changes": []}
    glossary = [_entity("CHARACTER", a, "C_A", gender[0]), _entity("CHARACTER", b, "C_B", gender[1])]
    return {f["code"] for f in sc.check(pack, script, paragraphs, glossary)["findings"]}


LINES = [
    ("“나는 절대 거기 가지 않을 거야.”", "나는 거기 갈 거야.", "“I am never going to go there.”", "I am going to go there.",
     "DIALOGUE_MEANING_FLIPPED"),
    ("“절대 혼자서 그 길로 가지 마.”", "혼자서 그 길로 가.", "“Never take that road on your own.”", "Take that road on your own.",
     "DIALOGUE_MEANING_FLIPPED"),
    ("“나는 그 편지를 태우지 않았어.”", "나는 그 편지를 태웠어.", "“I didn't burn that letter.”", "I burned that letter.",
     "DIALOGUE_MEANING_FLIPPED"),
    ("“빨간 우산을 가져와.”", "의사가 새벽에 도착한대.", "“Bring me the red umbrella.”", "The doctor will arrive before dawn.",
     "DIALOGUE_NOT_IN_SOURCE"),
    ("“아니, 그건 내가 할게.”", "그건 내가 할게.", "“No, I will do that.”", "I will do that.", None),
    ("“비가 오기 전에 집으로 돌아가자, 준호야.”", "비가 오기 전에 집으로 돌아가자.", "“Let's go home before it rains, Junho.”",
     "Let's go home before it rains.", None),
]
DIALOGUE = {"DIALOGUE_MEANING_FLIPPED", "DIALOGUE_NOT_IN_SOURCE", "DIALOGUE_CHANGED", "DIALOGUE_FROM_NARRATION"}


@pytest.mark.parametrize(("ko_source", "ko_line", "en_source", "en_line", "code"), LINES)
def test_a_line_is_judged_the_same_in_both_languages(ko_source, ko_line, en_source, en_line, code):
    want = {code} if code else set()
    assert _story("ko", ko_source, ko_line) & DIALOGUE == want
    assert _story("en", en_source, en_line) & DIALOGUE == want


def test_one_letter_that_turns_a_long_line_around_is_seen():
    source = "“I can go back to the old harbour with all of my friends before the winter comes.”"
    assert "DIALOGUE_MEANING_FLIPPED" in _story("en", source, source.strip("“”").replace("can", "can't"))


@pytest.mark.parametrize(("line", "source", "cut"), [
    ("leave the house", "Don't leave the house.", True),
    ("you should go", "I don't think you should go.", True),
    ("go home", "I don't care, go home.", False),
    ("that was me", "No, that was me.", False),
])
def test_a_no_cut_off_an_english_line(line, source, cut):
    assert sc._cut_off_no(line, source) is cut


@pytest.mark.parametrize(("source", "facts", "found"), [
    ("민지와 준호는 같은 반이다.", ("준호의 누나.", ""), True),
    ("민지는 준호의 여동생이다.", ("준호의 누나.", ""), False),
    ("Minji and Junho share a desk.", ("Junho's older sister.", ""), True),
    ("Minji is Junho's little sister.", ("Junho's older sister.", ""), False),
    ("Minji and her brother share a desk.", ("The older sister of Junho.", ""), False),
    ("The mailman's father-in-law waved at Junho.", ("Junho's father.", ""), True),
    ("The person next door waved at Junho.", ("Junho's dad.", ""), True),
])
def test_a_family_tie_the_story_never_states(source, facts, found):
    lang = "ko" if "준호" in source else "en"
    assert ("RELATION_UNSUPPORTED" in _story(lang, source, "…", facts)) is found


def test_a_family_tie_said_in_english_about_a_korean_story():
    assert "RELATION_UNSUPPORTED" in _story("mixed", "민지와 준호는 같은 반이다.", "…", ("준호's older sister.", ""))
    assert "RELATION_UNSUPPORTED" not in _story("mixed", "민지는 준호의 여동생이다.", "…", ("준호's older sister.", ""))


@pytest.mark.parametrize(("lang", "facts", "found"), [
    ("ko", "역에서 일하는 남자.", True),
    ("en", "A quiet man who works at the station.", True),
    ("en", "A quiet woman who works at the station.", False),
    ("en", "The old man's driver.", False),
    ("en", "Works at the station. He is never late.", True),
    ("en", "Looks for a man at the station. He is never late.", False),
    ("mixed", "Works at the station. He is never late.", True),
])
def test_a_gender_word_against_the_known_gender(lang, facts, found):
    assert ("GENDER_CONFLICT" in _story(lang, "…", "…", (facts, ""))) is found


def test_he_may_mean_somebody_named_two_sentences_back():
    characters = [_entity("CHARACTER", "Minji", "C_A", "female"), _entity("CHARACTER", "Junho", "C_B", "male")]
    by_id, named = sc._glossary(characters)
    people = {n.key: n for n in named}

    def found(text):
        t = sc._Text(sc.SCRIPT, "S001_01", "text", [], text, "")
        return sc._english_pronouns(t, people, by_id, named, sc._genders(characters))

    assert not found("Junho comes in. Minji looks up. He smiles.")
    assert found("Minji looks up. He smiles.")
    assert not found("Minji looks up at a man. He smiles.")


def test_mr_does_not_end_a_sentence():
    assert sc._sentences("Mr. Cross waited. Then he left.") == ["Mr. Cross waited.", "Then he left."]


@pytest.mark.parametrize("text", ["(To be continued)", "- Continued -", "In the next episode…", "The End", "(계속)"])
def test_a_closing_marker_is_not_story(text):
    assert sc._MARKER.match(text)


@pytest.mark.parametrize("text", ["나린 opens her eyes.", "He reads \"출입금지\" on the door of the room."])
def test_english_with_korean_names_is_english(text):
    assert en.is_english(text)


def test_korean_with_an_english_word_is_korean():
    assert not en.is_english("나린은 TV를 켠다.")
