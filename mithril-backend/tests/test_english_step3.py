"""Step 3 reads an English story as it reads a Korean one (owner, 2026-12-19): who somebody is, how old, what a room and a
thing are, whose name is no name, what a card says. Two kinds of English: an English sentence with Korean names (a Korean
novel in an English project) and an English novel. A Korean text is read as before."""
# ruff: noqa: RUF001

import pytest

from app.core import english_generic_names as generic
from app.core import english_quotes
from app.core import rc3_background_inventory as inventory
from app.core import rc3_bible_drafts as drafts
from app.core import rc3_environments as env
from app.core import rc3_place_plan as plan
from app.core import rc3_script_characters as people
from app.core import rc3_state_v2 as state
from app.core import rc3_step3_carry as carry
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_look as look
from app.core import rc3_voices as voices
from app.core import rc4_card_needed as cards
from app.core import story_entities as entities
from app.core.rc3_scene_graph import HAIR, identity_text

# --- how old ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("ko", "en", "stage"), [
    ("스무 살 여자", "a twenty-year-old woman", "young_adult"),
    ("서른다섯 살 남자", "a thirty-five-year-old man", "middle_aged"),
    ("여덟 살 아이", "a child eight years old", "pre_teen"),
    ("열 살쯤 된 남자아이", "a boy of about ten", "pre_teen"),
    ("17살 학생", "a student aged 17", "teenager"),
    ("사십대 남자", "a man in his forties", "middle_aged"),  # was a teenager: 십대 was read inside 사십대
    ("40대 초반의 여자", "a woman in her early 40s", "middle_aged"),
    ("이십대 후반", "late twenties", "young_adult"),
    ("60대 노인", "a man in his 60s", "elderly"),
    ("십대 소년", "a teenage boy", "teenager"),
    ("고등학생", "a high school student", "teenager"),
    ("중학생", "a middle-schooler", "teenager"),
    ("초등학생", "an elementary school student", "pre_teen"),
    ("어린 여자아이", "a little girl", "pre_teen"),
    ("갓난아기", "a newborn", "young_child"),
])
def test_an_age_is_read_the_same_in_both_languages(ko, en, stage):
    assert (people.age_hint(ko), people.age_hint(en)) == (stage, stage)


@pytest.mark.parametrize("text", [
    "a high school teacher", "a woman with a child", "a mother of three children", "carrying a baby", "a baby-faced man",
    "the girl's mother", "as a child he lived by the sea", "he has a teenage daughter", "a man with a ten-year-old scar",
    "ten years of service", "a singer of the 1990s", "born in the 80s", "a man of two faces", "버스 20대가 지나간다",
    "수십대의 차", "a manager", "나린's childhood friend",
])
def test_an_age_is_not_read_where_there_is_none(text):
    assert people.age_hint(text) is None


def test_a_name_in_korean_does_not_hide_the_english_around_it():
    pack = {"entities": [{"entity_id": "C_X", "display_name": "유모", "source_refs": [],
                          "facts": "나린's grandmother, a woman in her sixties."}]}
    assert people.voice_entity(pack, "C_X")["variants"] == [{"id": "C_X", "gender": "female", "ageCategory": "elderly"}]


# --- man or woman (the shared cases are in fixtures/voice_gender_cases.json, read by the page too) --------------------


def test_the_gender_is_of_the_person_not_of_whom_they_belong_to():
    assert voices.description_gender("the king's daughter") == people.gender_hint("the king's daughter") == "female"
    assert voices.description_gender("She’s the head nurse") == "female"
    assert voices.description_gender("She serves the king's brother") is None  # two people are said
    assert voices.description_gender("키가 큰 사람 (a man)") is None  # a Korean text with a gloss is read as Korean


# --- rooms and things ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("ko", "en", "kind"), [
    ("벽시계", "a wall clock", "decor"), ("현관", "front entrance", "structural"), ("대문", "the gate", "structural"),
    ("왼쪽 벽에 붙은 침대", "a wooden bed against the left wall", "furniture"), ("책장", "bookshelves", "furniture"),
    ("계단", "stairs", "structural"), ("커튼", "a curtain over the window", "decor"), ("벤치", "benches", "furniture"),
    ("상자", "boxes", "prop"), ("창문", "a window with white curtains", "structural"),
    ("현관문", "a door in the far wall", "structural"), ("안락의자", "an armchair by the window", "furniture"),
    ("벽", "wall", "structural"),
])
def test_a_thing_is_the_same_kind_in_both_languages(ko, en, kind):
    assert (env.classify(ko), env.classify(en)) == (kind, kind)


@pytest.mark.parametrize(("ko", "en", "kind"), [
    ("나린의 원룸", "나린's studio apartment", "bedroom"), ("나린의 방", "나린's room", "bedroom"),
    ("골목", "a narrow alleyway", "street"), ("숲", "the woods", "nature"), ("복도", "the corridor", "hallway"),
    ("회의실", "a meeting room", "unknown"), ("강당", "a lecture hall", "unknown"),
])
def test_a_room_is_the_same_kind_in_both_languages(ko, en, kind):
    assert (env.room_type(ko), env.room_type(en)) == (kind, kind)


def test_a_door_is_a_door_and_an_indoor_plant_is_not():
    assert drafts.is_door("structural", "front entrance") and drafts.is_door("structural", "Iron gate")
    assert not drafts.is_door("structural", "indoor steps") and not drafts.is_door("structural", "door mat")
    record = {"elements": [{"element": "indoor plant"}, {"element": "front door"}, {"element": "doormat"}]}
    assert inventory.completeness([{"record": record, "images": []}])["doors"] == 1


def test_the_owner_of_a_place_is_read_whatever_the_name():
    assert inventory.owner("나린의 방") == inventory.owner("나린's room") == inventory.owner("나린’s room") == "나린"
    assert inventory.owner("Alexander’s room") == "Alexander" and inventory.owner("Elena Cross's flat") == "Elena Cross"
    assert inventory.owner("school hallway") is None


# --- names that name nobody ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("ko", "en"), [("엄마", "Mom"), ("의사", "The Doctor"), ("할머니", "grandmother")])
def test_a_role_is_no_name_in_either_language(ko, en):
    assert entities.is_generic("C", ko) and entities.is_generic("C", en)


@pytest.mark.parametrize(("ko", "en"), [("카페", "Café"), ("병원", "the hospital"), ("복도", "Hallway")])
def test_a_kind_of_place_is_no_name_in_either_language(ko, en):
    assert entities.is_generic("L", ko) and entities.is_generic("L", en)


@pytest.mark.parametrize("name", ["Elena's mother", "Dr. Cross", "Harlan Hospital", "나린's studio", "Rose", "Hope", ""])
def test_a_name_of_its_own_is_joined_across_episodes(name):
    assert not generic.is_role(name) and not generic.is_place(name)


def test_two_episodes_mothers_stay_two_people():
    def glossary(name):
        return [{"type": "CHARACTER", "name": name, "role": "supporting", "variants": [{"id": "C_MOTHER"}]}]
    index = entities.series_index({"p1": glossary("Mother"), "p2": glossary("Mother")})
    assert index["keys"]["p1"]["C_MOTHER"] != index["keys"]["p2"]["C_MOTHER"]
    named = entities.series_index({"p1": glossary("Elena Cross"), "p2": glossary("Elena Cross")})
    assert named["keys"]["p1"] == named["keys"]["p2"]


def test_a_card_is_not_carried_to_another_episodes_doctor():
    def card(name):
        return {"kind": "person", "names": {"display": {"ko": name}}}
    assert carry.same_person(card("The Doctor"), [card("The Doctor")]) is None
    assert carry.same_person(card("Elena Cross"), [card("Elena Cross")]) == card("Elena Cross")


def test_a_paragraph_names_a_person_by_the_whole_name_only():
    paragraphs = [{"id": "P0001", "text": "Annette left."}, {"id": "P0002", "text": "Ann's hand shook."},
                  {"id": "P0003", "text": "나린은 웃었다."}]
    assert state._paragraphs_naming("C_ANN", paragraphs, {"C_ANN": ("Ann",)}) == ["P0002"]
    assert state._paragraphs_naming("C_NARIN", paragraphs, {"C_NARIN": ("나린",)}) == ["P0003"]


# --- what the story says and what a card says ---------------------------------------------------------------------------


def test_an_english_quote_is_found_however_its_marks_are_typed():
    story = [{"id": "P0001", "text": "She didn’t tie her black hair — “never,” she said."}, {"id": "P0002", "text": "It rained."}]

    def check(quote, paragraph, paragraphs):
        return facts.check_quote(english_quotes.as_printed(quote, paragraph, paragraphs), paragraph, "ep1", paragraphs)

    evidence, why = check("didn't tie her black hair", "P0001", story)
    assert why is None and evidence["quote"] == "didn’t tie her black hair"  # as the novel prints it
    assert check('"never," she said', "P0002", story)[0]["paragraph"] == "P0001"
    assert check("did tie her black hair", "P0001", story) == (None, "QUOTE_NOT_FOUND")
    korean = [{"id": "P0001", "text": "“싫어.” 나린이 말했다."}]
    assert check('"싫어."', "P0001", korean) == (None, "QUOTE_NOT_FOUND")  # as before


@pytest.mark.parametrize(("ko", "en", "category"), [
    ("갈색 단발", "a brown bob", "identity"), ("머리를 묶은", "her hair tied back", "identity"),
    ("외꺼풀", "monolids", "identity"), ("잠옷", "pajamas", "outfit"), ("환자복", "a hospital gown", "outfit"),
    ("트레이닝복", "a tracksuit", "outfit"), ("건장한", "sturdy", "build"), ("넓은 어깨", "broad shoulders", "build"),
    ("갸름한 얼굴", "an oval face", "face"), ("오똑한 코", "a high nose", "face"),
])
def test_a_look_is_seen_in_both_languages(ko, en, category):
    assert category in look.look_of(ko)["categories"] and category in look.look_of(en)["categories"]


@pytest.mark.parametrize("text", ["bobs his head", "a fringe of trees", "ties the rope", "the phone rings", "face of the cliff"])
def test_no_look_is_seen_where_none_is_said(text):
    assert look.look_of(text) == {"stated": False, "categories": []}


def test_a_height_is_read_of_the_body_only():
    assert plan.height_from_words("short and slim", "", "woman") == plan.height_from_words("작은 키", "", "여성")
    assert plan.height_from_words("small woman with big eyes", "", "female") == 1.56
    for said in ("short black hair", "slim, small hands", "a small straight nose", "not tall"):
        assert plan.height_from_words(said, "", "female") is None


@pytest.mark.parametrize("worn", ["잠옷", "striped pajamas", "a white nightwear set", "her night clothes", "a patient gown"])
def test_what_is_worn_to_bed_is_known(worn):
    assert cards._NIGHT.search(worn)


def test_a_bed_is_one_to_sleep_in():
    assert cards._BED.search("나린 sleeps under the quilt") and cards._BED.search("lies in bed")
    assert not cards._BED.search("beside the flower bed") and not cards._BED.search("on the truck bed")
    assert cards._described("나린’s canvas bag", "I_BAG", "", "carries a canvas bag")


# --- the hair, scars and eyes of a sheet's description (rc3_scene_graph.identity_text: LOOK, staging, the picture check) --

@pytest.mark.parametrize(("ko", "en", "hair"), [
    ("짧은 검은 머리", "short black hair", True), ("단발", "a short bob", True), ("포니테일", "a long ponytail", True),
    ("금발의 여자", "a blonde woman", True), ("은발의 남자", "a silver-haired man", True), ("대머리 남자", "a bald man", True),
    ("뺨에 흉터", "a scar on the cheek", False), ("파란 눈", "blue eyes", False), ("짙은 갈색 눈의 소녀", "a blue-eyed girl", False),
])
def test_a_look_is_read_in_both_languages(ko, en, hair):
    for text in (ko, en):
        assert identity_text(f"x1, {text}, x2") == text
        assert identity_text(text, only=HAIR) == (text if hair else "")


@pytest.mark.parametrize("text", [
    "the company chairman", "uses a wheelchair", "a scared boy", "a red scarf", "Oscar's friend", "scarce words", "a scarlet dress",
    "a mohair sweater", "a hairdresser", "a hair salon owner", "hair-raising stories", "he bangs on the door", "a braided belt",
    "Harlan Baldwin", "Bob", "a bun in her hand", "wide-eyed with wonder",
    "조직의 우두머리", "머리가 좋은 천재", "머리 좋은 학생", "머리맡의 시계", "음주운전으로 적발된 남자", "백발백중의 명사수", "단발마의 비명",
    "파란 눈이 내린다", "검은 눈썹", "하얀 눈",
])
def test_a_word_that_only_holds_the_hairs_is_no_look(text):
    assert identity_text(text) == ""


@pytest.mark.parametrize("text", [
    "black hair brushed back", "hair dressed in pearls", "dry hair", "머리가 좋고 긴 검은 머리", "Short hair의 소년", "a scarred face",
    "나린 has long dark hair", "적발의 기사", "백발의 노인", "검은 머리를 쓸어 넘긴 남자",
])
def test_a_real_look_beside_such_a_word_is_kept(text):
    assert identity_text(text) == text
