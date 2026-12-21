"""Identity gender (coordinator decision C4; C-12's C12-A10 / C12-D1 / C12-R-I2): an optional gender fact of a Step 3
character record, stated in C-06's LOOK line and C-12's sheet look, and (GD-2) E-04's storyboard look, and only there.

- The fact: ``shared.gender`` or ``states.<key>.gender``, a fact like every other (design, story fact, suggestion,
  override), approved the same way; every text it holds is one of ``records.GENDERS`` exactly.
- Stated: an approved one, first, next to the age (``"female; age …"``), in C-06's line and C-12's sheet text; never a
  suggestion, never a pending change; a hidden face keeps it; layered as every field (a state's own wins, a state whose
  fact does not count leaves it unstated); in E-04's storyboard look in the same words (coordinator decision CD-76 b,
  GD-2: ``tests/test_e04_gender.py``), never in its Direction or staging blocks; no D-04 question.
- No gender fact: the base's output exactly (``tests/test_identity_gender_off_baseline.py``).

The packages are real (A-19): built through the entry point from the Step 3 store of the A-19 tests (QA-S1 episode 1),
as C-06's and C-12's own tests build them. Offline and $0.
"""

from __future__ import annotations

import concurrent.futures
import copy

import pytest

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_planning as P
from app.core import rc3_step3_records as records
from app.core import rc3_step3_versions as V
from app.core import rc4_approved_look as L
from app.core import rc4_record_check_questions as Q
from app.core import rc4_sheet_from_record as S
from tests.test_rc3_step3_package import add_rule
from tests.test_rc4_render_c06_approved_look import both, design, script
from tests.test_rc4_sheet_from_record import HAYUN, HAYUN_NO_FACE
from tests.test_rc4_sheet_from_record import package as c12_package

FEMALE, MALE = both("여성", "female"), both("남성", "male")
AT = "2026-12-05T00:00:00Z"
OWNER = "owner:u1"


# --- episodes: QA-S1 records, made through the store once each (its store runs its own event loop: in a thread) --------

_EPISODES: dict = {}


def episode(name):
    """``female``: 하윤 approved as in C-12's ``approved`` episode, with a shared gender; ``pending``: the same without
    a gender, then a gender designed after the approval (waiting); ``suggested``: a gender suggestion approved with the
    version (a suggestion never counts); ``veiled``: ``female`` with a face rule for every scene; ``blind``: ``female``
    with a by-ID condition state (CD-71) whose own gender is ``male``; ``blind_open``: the same condition with a gender
    suggestion of its own (a fact that does not count at that layer); ``state_only``: a gender only on the age state."""
    if name not in _EPISODES:
        from tests.test_rc3_step3_package import Episode

        def make():
            e = Episode()
            age = e.age("C_HAYUN")
            look = [design("shared.hairColour", "흑발", "black"), design("shared.hairStyle", "긴 머리", "long, tied back"),
                    design("shared.eyes", "검은 눈", "dark brown"),
                    design("shared.marks[+]", "턱의 흉터", "a thin scar on the chin"),
                    design(f"states.{age}.build", "마른 체형", "slim"),
                    design(f"states.{age}.outfit", "교복", "school uniform")]
            gender = {"op": "design", "where": "shared.gender", "text": FEMALE}
            if name in ("gender_only", "gender_face"):  # review GEN-R-M2: a gender alone, or with face facts only
                look = [gender, *([design("shared.eyes", "검은 눈", "dark brown")] if name == "gender_face" else [])]
            elif name == "gender_height":  # world builder review H1: a gender and a height, nothing else
                look = [gender, design("shared.height", "158 cm", "158 cm")]
            elif name in ("female", "veiled", "blind", "blind_open"):
                look.append(gender)
            elif name == "suggested":
                look.append({"op": "suggest", "where": "shared.gender", "text": FEMALE})
            elif name == "state_only":
                look.append({"op": "design", "where": f"states.{age}.gender", "text": MALE})
            e.change("C_HAYUN", *look)
            if name in ("veiled", "gender_face"):
                e.change("C_HAYUN", {**add_rule("vis_face", scope="always"), "text": both("얼굴이 보이지 않는다")})
            if name in ("blind", "blind_open"):
                own = ({"op": "design", "where": "states.st_blind.gender", "text": MALE} if name == "blind" else
                       {"op": "suggest", "where": "states.st_blind.gender", "text": MALE})
                e.change("C_HAYUN", {"op": "addState", "stateKey": "st_blind", "kind": "condition",
                                     "label": both("실명"), "ageCategory": None, "modifies": age, "appearance": {},
                                     "appliesTo": "ids", "sheet": None},
                         design("states.st_blind.outfit", "환자복", "a hospital gown"), own)
            e.approve("C_HAYUN")
            if name == "pending":
                e.change("C_HAYUN", gender)  # waits: never approved
            if name in ("blind", "blind_open"):
                from app.core import rc3_step3_link_plan as LP
                from tests.test_rc3_step3_store_plan import PROJECT

                ids = e.link("C_HAYUN")["ids"]
                e.put_link("C_HAYUN", ids=[*ids, {**ids[0], "id": "C_HAYUN_BLIND", "stateKey": "st_blind"}])
                guard = e.client.docs[LP.guard_path(PROJECT)]
                e.client.docs[LP.guard_path(PROJECT)] = {**guard, "doc": {
                    **guard["doc"], "ids": {**guard["doc"]["ids"], "C_HAYUN_BLIND": e.key("C_HAYUN")}}}
            return e

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            _EPISODES[name] = pool.submit(make).result()
    return _EPISODES[name]


def package(name, *refs):
    from app.core import rc3_step3_package as K
    from tests.test_rc4_render_c06_approved_look import PARAGRAPHS

    paragraphs = [{"id": f"P{i + 1:04d}", "text": t} for i, t in enumerate(PARAGRAPHS)]
    return K.build(episode(name).read(), episode="p1", script=script(*refs), paragraphs=paragraphs)


def c06_line(built, script_id, hidden=False, costume=True):
    look, source = L.look_of(built, script_id, "SC1", hidden)
    assert look is not None, source
    return L.line(script_id, look, costume)


# --- the fact in the record -----------------------------------------------------------------------------------------


def person(**shared):
    record = records.new_record(records.PERSON, "chr_a", both("하윤"))
    record["shared"].update(shared)
    return record


def test_the_field_is_an_optional_fact_beside_section_5_5_s_look_fields_which_are_unchanged():
    assert records.APPEARANCE == ("apparentAge", "hairColour", "hairStyle", "eyes", "build", "outfit", "face", "skin")
    assert records.IDENTITY == ("gender", "height") and records.GENDER == "gender"  # height: the world builder (W6)
    assert records.GENDERS == ({"ko": "여성", "en": "female"}, {"ko": "남성", "en": "male"})
    assert records.record_errors(person()) == []  # absent: a record as it was


@pytest.mark.parametrize("text", [FEMALE, MALE, {"en": "female", "ko": "여성"}])
def test_a_gender_of_the_set_is_a_valid_fact_shared_or_a_state_s_own(text):
    assert records.record_errors(person(gender=facts.design(text, by=OWNER, at=AT))) == []
    record = person()
    record["states"].append({"stateKey": "st_a", "kind": "age", "label": both("어른"), "ageCategory": None,
                             "modifies": None, "appearance": {"gender": facts.suggested(text, by="model:x", at=AT)},
                             "appliesTo": "ids", "sheet": None})
    assert records.record_errors(record) == []


@pytest.mark.parametrize("text", [{"ko": "여성"}, {"en": "female"}, {"ko": "여자", "en": "female"},
                                  {"ko": "여성", "en": "woman"}, {"ko": "여성", "en": "Female"},
                                  {"ko": "남성", "en": "female"}, {"ko": "논바이너리", "en": "non-binary"}])
def test_any_other_gender_text_is_refused_in_both_places(text):
    assert records.record_errors(person(gender=facts.design(text, by=OWNER, at=AT))) == ["GENDER:$.shared.gender"]
    record = person()
    record["states"].append({"stateKey": "st_a", "kind": "age", "label": both("어른"), "ageCategory": None,
                             "modifies": None, "appearance": {"gender": facts.suggested(text, by="model:x", at=AT)},
                             "appliesTo": "ids", "sheet": None})
    assert records.record_errors(record) == ["GENDER:$.states[0].appearance.gender"]


def test_an_override_or_a_kept_other_outside_the_set_is_refused_too():
    stated = facts.source(FEMALE, quote="하윤이 교복을", paragraph="P0001", episode="p1",
                          paragraphs=[{"id": "P0001", "text": "하윤이 교복을 입고 학교에 갔다."}], by="model:x", at=AT)
    assert records.record_errors(person(gender=stated)) == []
    assert records.record_errors(person(gender=facts.override(stated, MALE, by=OWNER, at=AT, reason="r"))) == []
    bad = facts.override(stated, {"ko": "남자", "en": "man"}, by=OWNER, at=AT, reason="r")
    assert records.record_errors(person(gender=bad)) == ["GENDER:$.shared.gender"]
    edited = facts.accept(facts.suggested(FEMALE, by="model:x", at=AT), by=OWNER, at=AT, text=MALE)
    assert records.record_errors(person(gender=edited)) == []
    broken = copy.deepcopy(edited)
    broken["others"][0]["value"]["text"] = {"en": "woman"}
    assert records.record_errors(person(gender=broken)) == ["GENDER:$.shared.gender"]


def test_a_gender_that_is_no_fact_is_reported_once_as_a_broken_fact():
    assert records.record_errors(person(gender="female")) == ["NOT_AN_OBJECT:$.shared.gender"]
    assert records.record_errors(person(gender=facts.unknown())) == []
    assert records.record_errors(person(gender=None)) == ["NOT_AN_OBJECT:$.shared.gender"]
    # A holder that is no object is reported once, and the gender check does not fail on it.
    record = person()
    record["shared"] = "female"
    assert records.record_errors(record) == ["NOT_AN_OBJECT:$.shared"]
    record = person()
    record["states"].append({"stateKey": "st_a", "kind": "age", "label": both("어른"), "ageCategory": None,
                             "modifies": None, "appearance": ["female"], "appliesTo": "ids", "sheet": None})
    assert records.record_errors(record) == ["NOT_AN_OBJECT:$.states[0].appearance"]


def test_the_store_refuses_a_change_to_a_gender_outside_the_set_and_takes_one_inside():
    history = V.applied(None, V.create(person(), by=OWNER, at=AT, reason="r"))
    said = {"decisions": history["head"]["decisions"], "by": OWNER, "at": AT, "reason": "r", "links": []}
    with pytest.raises(V.VersionError) as refused:
        V.change(history, [{"op": "design", "where": "shared.gender", "text": {"ko": "여자"}}], **said)
    assert refused.value.code == "CONTENT" and "GENDER:$.shared.gender" in str(refused.value)
    made = V.applied(history, V.change(history, [{"op": "design", "where": "shared.gender", "text": FEMALE}], **said))
    assert facts.value(V.current(made)["shared"]["gender"]) == FEMALE


# --- C-06: the LOOK line ----------------------------------------------------------------------------------------------


def test_an_approved_gender_is_the_first_word_of_the_look_line_next_to_the_age():
    built = package("female")
    assert c06_line(built, "C_HAYUN") == f"C_HAYUN: female; {HAYUN}"
    assert c06_line(built, "C_HAYUN", costume=False) == (
        "C_HAYUN: female; hair black, long, tied back; eyes dark brown; build slim; a thin scar on the chin.")
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert look["parts"]["gender"] == "female"
    look["parts"]["apparentAge"] = "early 20s"
    assert L.body(look).startswith("female; age early 20s; hair black")


def test_the_approved_look_record_s_defaults_are_empty_not_blank():
    """The ``approvedLook`` record of a draw that names nothing (the module-level defaults the diff-scoped mutation run
    reaches through C4's change of ``FIELDS``)."""
    assert L.record() == {"schema": L.SCHEMA, "imageKey": None, "jobId": None, "refused": None, "language": "en",
                          "looks": [], "fallback": [], "sent": []}


def test_the_line_with_a_gender_is_found_as_sent():
    built = package("female")
    looks, _, _ = L.looks_of(built, ["C_HAYUN"], "SC1")
    assert L.sent_ids("LOOK\n" + c06_line(built, "C_HAYUN"), looks) == ["C_HAYUN"]


@pytest.mark.parametrize("name", ["pending", "suggested"])
def test_a_gender_that_is_not_approved_is_not_said(name):
    built = package(name)
    assert c06_line(built, "C_HAYUN") == f"C_HAYUN: {HAYUN}"
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert "gender" not in look["parts"]


def test_no_gender_is_the_line_it_was():
    built = package("pending")
    base = c12_package("approved")
    assert c06_line(built, "C_HAYUN") == c06_line(base, "C_HAYUN")
    assert L.look_of(built, "C_HAYUN", "SC1")[0] == L.look_of(base, "C_HAYUN", "SC1")[0]


def test_a_hidden_face_keeps_the_gender_by_the_source_and_by_a_rule():
    assert c06_line(package("female"), "C_HAYUN", hidden=True) == f"C_HAYUN: female; {HAYUN_NO_FACE}"
    look, source = L.look_of(package("veiled"), "C_HAYUN", "SC1")
    assert source["faceHidden"] is True
    assert L.line("C_HAYUN", look) == f"C_HAYUN: female; {HAYUN_NO_FACE}"


def test_layers_a_state_s_own_gender_wins_and_one_that_does_not_count_leaves_it_unstated():
    built = package("blind")
    assert c06_line(built, "C_HAYUN") == f"C_HAYUN: female; {HAYUN}"
    assert c06_line(built, "C_HAYUN_BLIND").startswith("C_HAYUN_BLIND: male; hair black")
    # A suggestion on the state: that layer's fact does not count, and the shared one is not used in its place.
    open_ = package("blind_open")
    assert c06_line(open_, "C_HAYUN_BLIND").startswith("C_HAYUN_BLIND: hair black")
    assert c06_line(package("state_only"), "C_HAYUN") == f"C_HAYUN: male; {HAYUN}"


def test_a_look_of_nothing_but_a_gender_keeps_today_s_line():
    """Review GEN-R-M2: a gender alone is no look (``EMPTY``), so the keyframe keeps today's card line, as at the base;
    a hidden face's words do not count as more (a gender and eyes, the face hidden by a rule or by the source)."""
    assert L.look_of(package("gender_only"), "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.EMPTY})
    assert L.look_of(package("gender_face"), "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.EMPTY})
    looks, sources, fallback = L.looks_of(package("gender_only"), ["C_HAYUN"], "SC1")
    assert (looks, sources, fallback) == ({}, [], [{"id": "C_HAYUN", "reason": L.EMPTY}])
    # A gender with anything that is said is a look; a face fact counts while the face is shown.
    built = package("gender_face")
    built["scenes"]["SC1"]["cast"] = [{**m, "visibility": []} for m in built["scenes"]["SC1"]["cast"]]
    look, _ = L.look_of(built, "C_HAYUN", "SC1")
    assert L.line("C_HAYUN", look) == "C_HAYUN: female; eyes dark brown."
    assert L.look_of(built, "C_HAYUN", "SC1", face_hidden=True) == (None, {"id": "C_HAYUN", "reason": L.EMPTY})
    assert L.gender_only({"gender": "female"}, False) and L.gender_only({"gender": "female", "eyes": "x", "face": "y"}, True)
    assert not L.gender_only({"gender": "female", "eyes": "x"}, False)
    assert not L.gender_only({"gender": "female", "skin": "pale"}, True)
    assert not L.gender_only({"eyes": "x"}, True) and not L.gender_only({}, False)  # no gender: as at the base


# --- C-12: the sheet look ---------------------------------------------------------------------------------------------


def test_the_sheet_look_states_an_approved_gender_first():
    look, source = S.look_of(package("female"), "C_HAYUN")
    assert look == {"text": f"female; {HAYUN}"}
    assert source["faceHiddenBy"] == []


@pytest.mark.parametrize("name", ["pending", "suggested"])
def test_the_sheet_look_never_states_a_gender_that_is_not_approved(name):
    assert S.look_of(package(name), "C_HAYUN")[0] == {"text": HAYUN}


def test_a_sheet_look_of_nothing_but_a_gender_keeps_today_s_sheet():
    """Review GEN-R-M2: C-12 answers no look (``EMPTY``) for a gender alone, so the sheet is drawn as today; also when a
    rule hides the face and the rest is face words."""
    assert S.look_of(package("gender_only"), "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.EMPTY})
    assert S.look_of(package("gender_face"), "C_HAYUN") == (None, {"id": "C_HAYUN", "reason": S.EMPTY})
    found, fallback = S.looks_of(package("gender_only"))
    assert "C_HAYUN" not in found and {"id": "C_HAYUN", "reason": S.EMPTY} in fallback


def test_the_sheet_look_without_a_gender_is_the_text_it_was():
    assert S.look_of(package("pending"), "C_HAYUN")[0] == S.look_of(c12_package("approved"), "C_HAYUN")[0]


def test_the_sheet_look_keeps_the_gender_for_a_hidden_face():
    assert S.look_of(package("female"), "C_HAYUN", face_hidden=True)[0] == {"text": f"female; {HAYUN_NO_FACE}"}
    look, source = S.look_of(package("veiled"), "C_HAYUN")
    assert look == {"text": f"female; {HAYUN_NO_FACE}"} and source["faceHiddenBy"] == [S.BY_RULE]


def test_the_sheet_look_layers_the_gender_as_c06_does():
    built = package("blind")
    assert S.look_of(built, "C_HAYUN_BLIND")[0]["text"].startswith("male; hair black")
    assert S.look_of(package("blind_open"), "C_HAYUN_BLIND")[0]["text"].startswith("hair black")
    found, _ = S.looks_of(built)
    assert found["C_HAYUN"]["text"] == f"female; {HAYUN}"


# --- only there ---------------------------------------------------------------------------------------------------


def test_planning_says_the_gender_only_in_the_storyboard_look():
    """GD-2 (CD-76 b): the storyboard look states it in C-06's words; Direction and staging never do."""
    built = package("female")
    base = package("pending")
    story = script("P0001")
    look, why, _ = P.look_of(built, "C_HAYUN", "SC1", False)
    assert why is None and look["look"] == "female; " + P.look_of(base, "C_HAYUN", "SC1", False)[0]["look"]
    assert look["look"] == L.body(L.look_of(built, "C_HAYUN", "SC1")[0])
    assert "female" in str(P.storyboard_block(built, story)[0])
    assert P.outfits_block(built, story) == P.outfits_block(base, story)
    assert P.direction_block(built, story) == P.direction_block(base, story)


def test_planning_layers_the_gender_of_a_by_id_state_s_look_as_c06_does():
    built = package("blind")
    look, why, _ = P.look_of(built, "C_HAYUN_BLIND", "SC1", False)
    assert why is None and look["look"].startswith("male; ")
    assert look["look"] == L.body(L.look_of(built, "C_HAYUN_BLIND", "SC1")[0])


def test_d04_asks_no_gender_question():
    with_gender, _ = L.look_of(package("female"), "C_HAYUN", "SC1")
    without, _ = L.look_of(package("pending"), "C_HAYUN", "SC1")
    for clip in (False, True):
        assert Q.items("C_HAYUN", "Hayun", with_gender, clip=clip, costume=True, face_asked=False) == Q.items(
            "C_HAYUN", "Hayun", without, clip=clip, costume=True, face_asked=False)


def test_a_height_is_never_a_look_part_so_a_gender_with_a_height_is_still_no_look():
    """World builder review H1: a height is a world fact; a look holding only a gender (and a height) stays no look on
    every path that draws one (C-06's keyframe LOOK, C-12's sheet, the storyboard's planning), and no line says it."""
    built = package("gender_height")
    assert L.look_of(built, "C_HAYUN", "SC1") == (None, {"id": "C_HAYUN", "reason": L.EMPTY})
    assert S.look_of(built, "C_HAYUN")[0] is None
    assert "height" not in L.FIELDS
    assert L.height_of(built, "C_HAYUN", "SC1") == "158 cm"
    assert L.height_of(built, "C_HAYUN", "SC_NONE") is None and L.height_of(built, "C_NOBODY", "SC1") is None
    female = package("female")
    look, _ = L.look_of(female, "C_HAYUN", "SC1")
    assert "height" not in look["parts"] and L.height_of(female, "C_HAYUN", "SC1") is None
