"""Step 3 M1 (S3-101): the shapes of a record and of its episode link, and M1's free acceptance criteria for them:

- A4: a shared record that carries a "where it applies" paragraph list is refused by the shape check;
- A5: a series record not confirmed for an episode is treated as not approved for it (the confirmation's shape is here,
  the rule is in ``test_rc3_step3_versions.py``);
- A6: two records cannot hold the same ID in one episode (found here; the store refuses it).

The examples are the Step 3 proposal's recorded cases (sections 5.2, 5.4, 5.9, 5.10, 6.2, 8.3, 9.6). The IDs, names,
roles and ages of 나린 and 백은호 are the two stored glossaries of one episode (``fixtures/rc3_source_checks``), read only.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_script
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core.rc3_step3_records import RecordError

FIXTURES = Path(__file__).parent / "fixtures" / "rc3_source_checks"
GLOSSARY_A = json.loads((FIXTURES / "sabangsin_paid_check.json").read_text(encoding="utf-8"))["glossary"]
GLOSSARY_B = json.loads((FIXTURES / "sabangsin_runtime_444b36b9.json").read_text(encoding="utf-8"))["glossary"]
AT = "2026-11-25T09:00:00Z"
OWNER = "owner:u1"
MODEL = "model:proposal"
RESOLVER = "script:resolver"
EP = "ep1"
STORY = [{"id": "P0007", "text": "얼굴은 역광 때문에 보이지 않았다. 검은 머리가 흩날렸다."}]
PRINT = facts.paragraph_fingerprint(STORY[0]["text"])
MOMENT = {"paragraph": "P0007", "fingerprint": PRINT}


def suggested(ko):
    return facts.suggested({"ko": ko}, by="script:m1", at=AT)


def stated(ko="검은 머리"):
    return facts.source({"ko": ko}, quote="검은 머리", paragraph="P0007", episode=EP, paragraphs=STORY, by=MODEL, at=AT)


def designed(ko):
    return facts.design({"ko": ko}, by=OWNER, at=AT)


def state(key, kind="age", **changes):
    made = {"stateKey": key, "kind": kind, "label": {"ko": key}, "ageCategory": None, "modifies": None,
            "appearance": {}, "appliesTo": "ids", "sheet": None}
    if kind != "age":
        made.update(modifies="st_today", appliesTo="moments")
    return {**made, **changes}


def hidden():
    return facts.source({"ko": "얼굴이 보이지 않는다"}, quote="얼굴은 역광 때문에 보이지 않았다.", paragraph="P0007",
                        episode=EP, paragraphs=STORY, by=MODEL, at=AT)


def rule(key="vis_1", **changes):
    return {"ruleKey": key, "what": "face", "shown": "hidden", "part": None, "scope": "moments", "how": "backlight",
            "stated": hidden(), **changes}


def alias(text="검은 머리", **changes):
    made = records.alias("검은 머리", quote="검은 머리가 흩날렸다", paragraph="P0007", episode=EP, paragraphs=STORY, by=MODEL,
                         at=AT)
    return {**made, "text": text, **changes}


def person():
    """나린 with everything a person's record can hold in this model."""
    record = records.new_record("person", "chr_7f3a", {"ko": "나린", "en": "Narin"})
    record["names"]["aliases"] = [alias()]
    record["role"] = {"value": "main", "origin": "glossary"}
    record["shared"] = {"eyes": designed("갈색 눈"), "marks": [designed("볼우물")]}
    record["visualReference"] = "st_today"
    record["states"] = [
        state("st_today", ageCategory="young_adult", sheet={"cardId": "p1"},
              appearance={"hairColour": stated(), "outfit": suggested("교복"), "accessories": [suggested("가방")]}),
        state("st_child", ageCategory="pre_teen", appearance={"hairColour": facts.unknown()},
              sheet={"cardId": "p2"}),
        state("st_sleepwear", "outfit", appearance={"outfit": designed("잠옷")}),
    ]
    record["behaviour"] = {"personality": [stated("성실하다")], "speech": [suggested("반말")]}
    record["visibility"] = [rule()]
    return record


def group():
    record = records.new_record("group", "grp_52c1", {"ko": "역 승객들", "en": "Station commuters"})
    record["look"] = {"who": suggested("직장인과 학생"), "dress": suggested("짙은 겨울 코트")}
    record["size"] = designed("many")
    return record


def prop():
    record = records.new_record("prop", "itm_5d20", {"ko": "나린의 핸드폰", "en": "Narin's phone"})
    record["look"] = {"colour": designed("검은색"), "marks": [suggested("금 간 화면")]}
    record["sheet"] = {"cardId": "i1"}
    return record


def link_of(record, **changes):
    made = records.new_link(record["recordKey"])
    made["ids"] = {
        "person": [{"id": "C_NARIN_PRESENT", "stateKey": "st_today", "from": "glossary", "by": RESOLVER},
                   {"id": "C_NARIN_CHILD", "stateKey": "st_child", "from": "glossary", "by": RESOLVER},
                   {"id": "C_NARIN_PRETEEN", "stateKey": "st_child", "from": "glossary", "by": OWNER}],
        "group": [{"id": "G_COMMUTERS", "stateKey": None, "from": "step3", "by": OWNER}],
        "prop": [{"id": "I_NARIN_CELLPHONE", "stateKey": None, "from": "script", "by": RESOLVER}],
    }[record["kind"]]
    if record["kind"] == "person":
        made["stateMoments"] = {"st_sleepwear": [dict(MOMENT)]}
        made["visibilityMoments"] = {"vis_1": [dict(MOMENT)]}
    if record["kind"] == "group":
        made["appearsIn"] = [dict(MOMENT)]
    return {**made, **changes}


WHOLE = {"person": person, "group": group, "prop": prop}


def errors(record):
    return records.record_errors(record)


def link_errors(link, record=None, from_series=False):
    return records.link_errors(link, record or person(), from_series=from_series)


def code(call, *args, **kwargs) -> str:
    with pytest.raises(RecordError) as caught:
        call(*args, **kwargs)
    return caught.value.code


def places(value, path=()):
    """Every object and value inside a document, with its path."""
    yield path, value
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from places(inner, (*path, key))
    elif isinstance(value, list):
        for i, inner in enumerate(value):
            yield from places(inner, (*path, i))


def put(document, path, value):
    """A copy of ``document`` with ``value`` at ``path``."""
    if not path:
        return value
    out = copy.deepcopy(document)
    inner = out
    for step in path[:-1]:
        inner = inner[step]
    inner[path[-1]] = value
    return out


# --- records -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", records.KINDS)
def test_a_new_record_of_every_kind_is_valid_and_empty(kind):
    record = records.new_record(kind, "key_1", {"ko": "이름"})
    assert errors(record) == []
    assert (record["schema"], record["recordKey"], record["kind"]) == ("rc3.step3.record.v1", "key_1", kind)


@pytest.mark.parametrize("kind", sorted(WHOLE))
def test_a_whole_record_is_valid_and_can_be_stored(kind):
    record = WHOLE[kind]()
    assert errors(record) == []
    assert json.loads(json.dumps(record, ensure_ascii=False)) == record
    link = link_of(record)
    assert link_errors(link, record) == []
    assert json.loads(json.dumps(link, ensure_ascii=False)) == link


@pytest.mark.parametrize("document", [person(), group(), prop(), link_of(person()), link_of(group())],
                         ids=["person", "group", "prop", "person link", "group link"])
def test_a_document_is_one_firestore_can_hold(document):
    """No list directly inside a list, and every key a plain word."""
    for path, value in places(document):
        if isinstance(value, list):
            assert not any(isinstance(inner, list) for inner in value), path
        if isinstance(value, dict):
            assert all(isinstance(k, str) and k and not set(k) & set("./`*[]~") for k in value), path


@pytest.mark.parametrize("kind", ["place", "room", "Person", "", None, 3, ["person"], {}])
def test_a_place_is_no_record_of_this_model_and_neither_is_anything_else(kind):
    """Rooms are S3-301 (M4). Whether a place has a record before that is an open decision of the M1 plan."""
    assert code(records.new_record, kind, "key_1", {"ko": "방"}) == "KIND"
    assert errors({**person(), "kind": kind}) == ["KIND:$.kind"]


@pytest.mark.parametrize(("key", "display"), [("", {"ko": "a"}), ("a/b", {"ko": "a"}), (None, {"ko": "a"}),
                                              ("__a__", {"ko": "a"}), ("1a", {"ko": "a"}), ("a-b", {"ko": "a"}),
                                              ("_a", {"ko": "a"}), ("k", {"ko": "\u200b"}), ("k", {"ko": "\ud83d"}),
                                              ("k", {}), ("k", {"ko": " "}), ("k", "나린"), ("k", None)])
def test_a_record_has_a_key_and_a_name(key, display):
    assert code(records.new_record, "person", key, display) == "SHAPE"


def test_a_new_record_does_not_hold_on_to_the_name_it_was_given():
    display = {"ko": "나린"}
    record = records.new_record("person", "key_1", display)
    display["ko"] = "다른 이름"
    assert record["names"]["display"] == {"ko": "나린"}


def test_a_kind_has_only_its_own_fields():
    """A narrator has no picture, a group has no states, a prop has no role: the fields of one kind are refused on
    another (and a person has no size)."""
    fields = {kind: set(records.new_record(kind, "key_1", {"ko": "이름"})) for kind in records.KINDS}
    assert fields["narrator"] == {"schema", "recordKey", "kind", "names"}
    assert fields["group"] == fields["narrator"] | {"look", "size"}
    assert fields["prop"] == fields["narrator"] | {"look", "sheet"}
    assert fields["person"] == fields["creature"] == fields["placeholder"] == fields["narrator"] | {
        "role", "shared", "visualReference", "states", "behaviour", "visibility"}
    for kind, own in fields.items():
        record = records.new_record(kind, "key_1", {"ko": "이름"})
        for field in set().union(*fields.values()) - own:
            assert errors({**record, field: None}) == [f"FIELDS:$.{field}"]


@pytest.mark.parametrize("field", ["reveal", "promotedFrom", "members", "prominence", "voiceBaseKey", "history",
                                   "approvedVersion", "owner", "restsOn", "gender"])
def test_a_field_this_model_does_not_have_yet_is_refused(field):
    assert errors({**person(), field: None}) == [f"FIELDS:$.{field}"]


# --- A4: where it applies ------------------------------------------------------------------------


@pytest.mark.parametrize("kind", sorted(WHOLE))
@pytest.mark.parametrize("field", ["stateMoments", "visibilityMoments", "appearsIn", "ids", "seriesRecord", "moments",
                                   "paragraphs", "appliesIn"])
def test_a_shared_record_with_a_where_it_applies_list_is_refused_wherever_it_is_put(kind, field):
    """A4. Every object inside a whole record, at every depth, with such a list added."""
    record = WHOLE[kind]()
    inside = [path for path, value in places(record) if isinstance(value, dict)]
    assert len(inside) > 5
    for path in inside:
        found = errors(put(record, (*path, field), ["P0001", "P0002"]))
        assert found, path
        if not path:
            own = field in records.EPISODE_FIELDS
            assert found == [f"{'EPISODE_ONLY' if own else 'FIELDS'}:$.{field}"]


@pytest.mark.parametrize("kind", sorted(WHOLE))
def test_a_list_of_paragraphs_in_the_place_of_any_value_is_refused(kind):
    record = WHOLE[kind]()
    leaves = [path for path, value in places(record) if not isinstance(value, (dict, list))]
    assert len(leaves) > 20
    for path in leaves:
        for junk in (["P0001", "P0002"], [MOMENT], {"paragraphs": ["P0001"]}):
            assert errors(put(record, path, junk)), path
        if path[-1] in ("paragraph", "episode", "fingerprint"):  # nor as words
            for junk in ("P0001,P0002", "P0001 P0002", "ep1:P0001", "ep1,ep2", "P0001;P0002", "P0001/P0002"):
                assert errors(put(record, path, junk)), path


def test_the_only_paragraph_on_a_record_is_the_one_a_quote_was_found_in():
    record = person()
    with_paragraph = [path for path, value in places(record) if isinstance(value, dict) and "paragraph" in value]
    assert with_paragraph and all(path[-1] == "evidence" for path in with_paragraph)
    for path in with_paragraph:
        inner = record
        for step in path:
            inner = inner[step]
        assert inner["episode"] == EP
        assert errors(put(record, (*path, "episode"), ""))


# --- the parts of a record -----------------------------------------------------------------------


def test_a_fact_on_a_record_is_held_to_the_fact_rules():
    """A2 on a record: a design by a model is refused wherever a fact stands."""
    for kind, whole in WHOLE.items():
        record = whole()
        stands = [p for p, v in places(record) if isinstance(v, dict) and "suggestedBy" in v and "override" in v]
        assert len(stands) >= 2, kind
        for path in stands:
            found = errors(put(record, path, {**designed("x"), "by": MODEL}))
            assert len(found) == 1 and found[0].startswith("DESIGN_BY_PERSON:$."), path
            assert errors(put(record, path, "검은 머리")), path


def test_the_fields_of_a_look_are_the_proposals():
    """Sections 5.5, 5.6, 6.2 and 8.3."""
    assert records.APPEARANCE == ("apparentAge", "hairColour", "hairStyle", "eyes", "build", "outfit", "face", "skin")
    assert records.APPEARANCE_LISTS == ("marks", "accessories")
    assert records.BEHAVIOUR == ("personality", "speech")
    assert records.GROUP_LOOK == ("who", "dress")
    assert (records.PROP_LOOK, records.PROP_LOOK_LISTS) == (("kind", "colour", "material", "sizeClass"), ("marks",))
    made = {**prop(), "look": {name: designed("x") for name in records.PROP_LOOK}}
    assert errors(made) == []


def test_every_field_of_a_look_may_be_left_out_and_no_other_may_be_added():
    record = person()
    record["states"][0]["appearance"] = {name: designed("x") for name in records.APPEARANCE}
    record["states"][0]["appearance"].update({name: [designed("x")] for name in records.APPEARANCE_LISTS})
    record["shared"] = copy.deepcopy(record["states"][0]["appearance"])
    assert errors(record) == []
    record["shared"]["shoeSize"] = designed("x")  # height is a field since the world builder (W6): another name here
    assert errors(record) == ["FIELDS:$.shared.shoeSize"]
    record["shared"] = {"stateMoments": {}}
    assert errors(record) == ["EPISODE_ONLY:$.shared.stateMoments"]
    record = person()
    record["shared"]["marks"] = designed("x")
    assert errors(record) == ["NOT_A_LIST:$.shared.marks"]
    record["shared"] = {"eyes": [designed("x")]}
    assert errors(record) == ["NOT_AN_OBJECT:$.shared.eyes"]
    for look in (None, [], "x"):
        assert errors({**person(), "shared": look}) == ["NOT_AN_OBJECT:$.shared"]
        assert errors({**group(), "look": look}) == ["NOT_AN_OBJECT:$.look"]
    assert errors({**group(), "look": {"hairColour": designed("x")}}) == ["FIELDS:$.look.hairColour"]
    assert errors({**prop(), "look": {"who": designed("x")}}) == ["FIELDS:$.look.who"]
    assert errors({**group(), "size": "many"}) == ["NOT_AN_OBJECT:$.size"]
    assert errors({**group(), "size": None}) == []


def test_a_role_is_the_glossarys_three_and_is_never_called_a_story_fact():
    for value in records.ROLES:
        assert errors({**person(), "role": {"value": value, "origin": "glossary"}}) == []
    assert errors({**person(), "role": None}) == []
    for role in ({"value": "villain", "origin": "glossary"}, {"value": "main", "origin": "source"},
                 {"value": None, "origin": "glossary"}, {"value": ["main"], "origin": "glossary"}):
        assert errors({**person(), "role": role}) == ["ROLE:$.role"]
    # Correcting a role is Q7, not decided.
    assert errors({**person(), "role": {"value": "main", "origin": "glossary", "correctedBy": OWNER}}) == [
        "FIELDS:$.role.correctedBy"]
    assert errors({**person(), "role": {"value": "main"}}) == ["MISSING:$.role.origin"]
    assert errors({**person(), "role": "main"}) == ["NOT_AN_OBJECT:$.role"]


def test_the_roles_and_ages_are_the_glossarys():
    from app.core.voice_bible import AGE_ORDER
    from app.workers.handlers.id_converter_generation import _glossary_response_schema

    entity = _glossary_response_schema(True)["properties"]["entities"]["items"]["properties"]
    assert tuple(entity["role"]["enum"]) == records.ROLES
    assert tuple(entity["variants"]["items"]["properties"]["ageCategory"]["enum"]) == AGE_ORDER


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"stateKey": ""}, ["KEY:$.states[0].stateKey", "STATE_UNKNOWN:$.visualReference", "MODIFIES:$.states[2].modifies"]),
        ({"kind": "mood"}, ["STATE_KIND:$.states[0].kind", "AGE_CATEGORY:$.states[0].ageCategory",
                            "MODIFIES:$.states[0].modifies", "MODIFIES:$.states[2].modifies"]),
        ({"label": {}}, ["TEXT:$.states[0].label"]),
        ({"label": "오늘"}, ["TEXT:$.states[0].label"]),
        ({"ageCategory": "old"}, ["AGE_CATEGORY:$.states[0].ageCategory"]),
        ({"ageCategory": None}, []),
        ({"modifies": "st_child"}, ["MODIFIES:$.states[0].modifies"]),
        ({"appliesTo": "moments"}, ["APPLIES_TO:$.states[0].appliesTo"]),
        ({"appliesTo": "always"}, ["APPLIES_TO:$.states[0].appliesTo"]),
        ({"appliesTo": None}, ["APPLIES_TO:$.states[0].appliesTo"]),
        ({"appearance": None}, ["NOT_AN_OBJECT:$.states[0].appearance"]),
        ({"sheet": {"cardId": ""}}, ["CARD:$.states[0].sheet.cardId"]),
        ({"sheet": {}}, ["MISSING:$.states[0].sheet.cardId"]),
        ({"sheet": None}, []),
        # The picture is the card's: a redraw must change no record.
        ({"sheet": {"cardId": "p1", "imageRef": "https://x.invalid/a.png"}}, ["FIELDS:$.states[0].sheet.imageRef"]),
        ({"sheet": "p1"}, ["NOT_AN_OBJECT:$.states[0].sheet"]),
        ({"approval": None}, ["FIELDS:$.states[0].approval"]),
    ],
)
def test_an_age_state_that_breaks_a_rule_is_named(changes, expected):
    record = person()
    record["states"][0] = {**record["states"][0], **changes}
    assert sorted(errors(record)) == sorted(expected)


@pytest.mark.parametrize("kind", ["outfit", "transformation", "condition"])
def test_another_kind_of_state_changes_an_age_state_of_this_person(kind):
    record = person()
    record["states"][2] = state("st_other", kind)
    assert errors(record) == []
    for modifies in ("st_other", "st_nobody", None, "", ["st_today"]):
        record["states"][2] = state("st_other", kind, modifies=modifies)
        assert errors(record) == ["MODIFIES:$.states[2].modifies"]
    record["states"][2] = state("st_other", kind, ageCategory="young_adult")
    assert errors(record) == ["AGE_CATEGORY:$.states[2].ageCategory"]
    record["states"][2] = state("st_other", kind, appliesTo="ids")  # "sighted" and "blind" have their own IDs (C-06)
    assert errors(record) == []


def test_state_and_rule_keys_stand_for_one_thing():
    record = person()
    record["states"][1]["stateKey"] = "st_today"
    record["visibility"] = [rule(), rule()]
    assert errors(record) == ["TWICE:$.states.st_today", "TWICE:$.visibility.vis_1"]
    nothing = {**person(), "visualReference": None, "states": [{**state("x"), "stateKey": None}, {**state("x"), "stateKey": None}],
               "visibility": []}
    assert errors(nothing) == ["KEY:$.states[0].stateKey", "KEY:$.states[1].stateKey"]


def test_a_rule_that_holds_always_has_no_moments_in_a_link():
    record = {**person(), "visibility": [rule(scope="always"), rule("vis_2", scope="until_reveal")]}
    for key in ("vis_1", "vis_2"):
        assert link_errors(link_of(person(), visibilityMoments={key: []}), record) == [
            f"NOT_BY_MOMENTS:$.visibilityMoments.{key}"]


def test_the_visual_reference_is_any_state_of_the_person_or_none():
    for key in (None, "st_today", "st_child", "st_sleepwear"):
        assert errors({**person(), "visualReference": key}) == []
    for key in ("st_nobody", "", 3, ["st_today"], {}):
        assert errors({**person(), "visualReference": key}) == ["STATE_UNKNOWN:$.visualReference"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"what": "figure", "shown": "silhouette"}, []),
        ({"shown": "part", "part": "손"}, []),
        ({"how": None}, []),
        ({"scope": "always"}, []),
        ({"scope": "until_reveal"}, []),
        ({"stated": suggested("얼굴이 보이지 않는다")}, []),
        ({"stated": designed("얼굴을 보이지 않는다")}, []),
        ({"stated": facts.accept(suggested("a"), by=OWNER, at=AT)}, []),  # what suggested it is kept
        ({"stated": facts.reject(suggested("a"), by=OWNER, at=AT)}, []),  # and a rejected rule has its place
        ({"stated": facts.override(hidden(), {"ko": "얼굴을 보인다"}, by=OWNER, at=AT, reason="r")}, []),
        ({"ruleKey": "a b"}, ["KEY:$.visibility[0].ruleKey"]),
        ({"what": "voice"}, ["RULE:$.visibility[0].what"]),
        ({"shown": "blurred"}, ["RULE:$.visibility[0].shown"]),
        ({"scope": "scene"}, ["RULE:$.visibility[0].scope"]),
        ({"scope": ["moments"]}, ["RULE:$.visibility[0].scope"]),
        ({"shown": "part"}, ["RULE:$.visibility[0].part"]),
        ({"shown": "part", "part": " "}, ["RULE:$.visibility[0].part"]),
        ({"part": "손"}, ["RULE:$.visibility[0].part"]),
        ({"part": ""}, ["RULE:$.visibility[0].part"]),
        ({"part": 0}, ["RULE:$.visibility[0].part"]),
        ({"how": ""}, ["RULE:$.visibility[0].how"]),
        ({"how": 3}, ["RULE:$.visibility[0].how"]),
        ({"stated": None}, ["NOT_AN_OBJECT:$.visibility[0].stated"]),
        ({"stated": {**hidden(), "evidence": None}}, ["SOURCE_NEEDS_QUOTE:$.visibility[0].stated"]),
        ({"stated": {**designed("a"), "by": MODEL}}, ["DESIGN_BY_PERSON:$.visibility[0].stated"]),
        ({"stated": {**hidden(), "by": "script:m1"}}, ["SUGGESTION_ONLY:$.visibility[0].stated"]),
        ({"stated": {**hidden(), "at": ""}}, ["AT:$.visibility[0].stated"]),
        ({"origin": "source"}, ["FIELDS:$.visibility[0].origin"]),
    ],
)
def test_a_visibility_rule_is_stated_decided_or_proposed_like_a_fact(changes, expected):
    record = person()
    record["visibility"] = [rule(**changes)]
    assert errors(record) == expected


def test_an_alias_is_the_storys_word_with_its_quote():
    assert errors(put(person(), ("names", "aliases"), [alias(), alias("머리가")])) == []
    evidence = alias()["evidence"]
    for wrong in (alias("백은호"), alias(" "), alias(None), alias(evidence=None), alias(by="script:m1"), alias(by="u1"),
                  alias(at="yesterday"), alias(evidence={**evidence, "paragraph": "x"}), alias(note="x"),
                  alias(evidence={k: "x" for k in evidence}), {"text": "검은", "evidence": evidence}, "검은 머리", None):
        assert errors(put(person(), ("names", "aliases"), [wrong])) == ["ALIAS:$.names.aliases[0]"], wrong
    assert errors(put(person(), ("names", "aliases"), [alias(by=OWNER)])) == []
    many = [alias(), alias("머리가"), alias("검은"), alias("검은  머리"), alias("검은"), alias(" 머리가 ")]
    assert errors(put(person(), ("names", "aliases"), many)) == [
        f"TWICE:$.names.aliases.{word}" for word in ("검은", "검은 머리", "머리가")]
    assert errors(put(person(), ("names", "aliases"), None)) == ["NOT_A_LIST:$.names.aliases"]
    assert errors(put(person(), ("names", "display"), {"ko": ""})) == ["TEXT:$.names.display"]
    assert errors({**person(), "names": None}) == ["NOT_AN_OBJECT:$.names"]


def test_an_alias_is_made_only_from_a_quote_that_is_in_the_story():
    """A model cannot give someone a name the story does not call them by."""
    def make(text="검은 머리", quote="검은 머리가 흩날렸다", by=MODEL, at=AT):
        return records.alias(text, quote=quote, paragraph="P0007", episode=EP, paragraphs=STORY, by=by, at=at)

    assert make() == {"text": "검은 머리", "evidence": alias()["evidence"], "by": MODEL, "at": AT}
    assert make(" 검은  머리 ".strip())["text"] == "검은  머리"  # spaces are forgiven, as for any quote
    for text, quote in (("백은호", "검은 머리가 흩날렸다"), ("검은 머리", "얼굴은 역광"), ("검은 머리", "은발이 흩날렸다")):
        assert code(make, text, quote) == "ALIAS"
    for text in ("", None, {"ko": "검은 머리"}, "\u200b"):
        assert code(make, text) == "ALIAS"
    with pytest.raises(facts.FactError, match="SUGGESTION_ONLY"):
        make(by="script:m1")


def test_the_rest_of_a_record_that_breaks_a_rule_is_named():
    for schema in ("rc3.step3.record.v0", "rc3.step3.record.v2", None, 3):  # read with its own set of fields, or not at all
        assert errors({**person(), "schema": schema}) == ["SCHEMA:$.schema"]
    assert errors({**person(), "recordKey": "chr/1"}) == ["KEY:$.recordKey"]
    assert errors({**person(), "recordKey": "a" * 81}) == ["KEY:$.recordKey"]
    assert errors({**person(), "recordKey": "a\n"}) == ["KEY:$.recordKey"]
    assert errors({**person(), "behaviour": {"personality": []}}) == ["MISSING:$.behaviour.speech"]
    assert errors({**person(), "behaviour": {"personality": None, "speech": []}}) == [
        "NOT_A_LIST:$.behaviour.personality"]
    assert errors({**person(), "behaviour": {"personality": ["x"], "speech": []}}) == [
        "NOT_AN_OBJECT:$.behaviour.personality[0]"]
    assert errors({**person(), "states": {}, "visualReference": None}) == ["NOT_A_LIST:$.states"]
    assert errors({**person(), "states": ["x"], "visualReference": None}) == ["NOT_AN_OBJECT:$.states[0]"]
    assert errors({**person(), "visibility": {}}) == ["NOT_A_LIST:$.visibility"]
    assert errors({**person(), "visibility": [None]}) == ["NOT_AN_OBJECT:$.visibility[0]"]
    assert errors({**prop(), "sheet": {"cardId": 3}}) == ["CARD:$.sheet.cardId"]
    for junk in (None, [], "x", 3):
        assert errors(junk) == ["NOT_AN_OBJECT:$"]
    without = person()
    del without["states"]
    assert errors(without) == ["MISSING:$.states"]


def test_what_is_wrong_is_listed_in_one_order():
    """So the same broken document always reads the same."""
    missing = errors({"kind": "person", "schema": "rc3.step3.record.v1"})
    assert len(missing) == 8 and missing == sorted(missing)
    keys = [f"st_{c}" for c in "hgfedcba"]
    twice = {**person(), "visualReference": None, "states": [state(k) for k in keys + keys], "visibility": []}
    assert errors(twice) == [f"TWICE:$.states.{k}" for k in sorted(keys)]
    ids = [f"C_{c}" for c in "HGFEDCBA"]
    link = link_of(person(), ids=[{"id": i, "stateKey": "st_today", "from": "script", "by": OWNER} for i in ids + ids])
    assert link_errors(link) == [f"TWICE:$.ids.{i}" for i in sorted(ids)]


def test_a_refusal_names_its_rule_and_says_why():
    with pytest.raises(RecordError, match="^KIND: unknown kind 'place'$"):
        records.new_record("place", "key_1", {"ko": "방"})


# --- the episode link ----------------------------------------------------------------------------


def test_a_new_link_says_nothing():
    assert records.new_link("chr_7f3a") == {
        "schema": "rc3.step3.link.v1", "recordKey": "chr_7f3a", "ids": [], "stateMoments": {},
        "visibilityMoments": {}, "appearsIn": [], "seriesRecord": None}
    for kind in records.KINDS:
        assert link_errors(records.new_link("key_1"), records.new_record(kind, "key_1", {"ko": "이름"})) == []
    for key in ("", "a/b", None):
        assert code(records.new_link, key) == "SHAPE"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"schema": "x"}, ["SCHEMA:$.schema"]),
        ({"recordKey": "chr_other"}, ["KEY:$.recordKey"]),
        ({"names": {}}, ["FIELDS:$.names"]),
        ({"ids": None}, ["NOT_A_LIST:$.ids"]),
        ({"ids": ["C_NARIN_PRESENT"]}, ["NOT_AN_OBJECT:$.ids[0]"]),
        ({"stateMoments": []}, ["NOT_AN_OBJECT:$.stateMoments"]),
        ({"stateMoments": {"st_sleepwear": MOMENT}}, ["NOT_A_LIST:$.stateMoments.st_sleepwear"]),
        ({"stateMoments": {"st_today": [MOMENT]}}, ["NOT_BY_MOMENTS:$.stateMoments.st_today"]),
        ({"stateMoments": {"st_nobody": []}}, ["NOT_BY_MOMENTS:$.stateMoments.st_nobody"]),
        ({"stateMoments": {1: []}}, ["NOT_BY_MOMENTS:$.stateMoments.1"]),
        ({"visibilityMoments": {"vis_2": []}}, ["NOT_BY_MOMENTS:$.visibilityMoments.vis_2"]),
        ({"visibilityMoments": None}, ["NOT_AN_OBJECT:$.visibilityMoments"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": "P" + "9" * 5000}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": p} for p in ("P0107", "P1107")]}}, []),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": p} for p in ("P0009", "P0002", "P0002", "P0009")]}},
         ["TWICE:$.stateMoments.st_sleepwear.2", "TWICE:$.stateMoments.st_sleepwear.9"]),
        ({"stateMoments": {"st_sleepwear": [MOMENT, MOMENT]}}, ["TWICE:$.stateMoments.st_sleepwear.7"]),
        ({"stateMoments": {"st_sleepwear": [MOMENT, {**MOMENT, "paragraph": "P00007"}]}},
         ["TWICE:$.stateMoments.st_sleepwear.7"]),
        ({"stateMoments": {"st_sleepwear": ["P0007"]}}, ["NOT_AN_OBJECT:$.stateMoments.st_sleepwear[0]"]),
        ({"stateMoments": {"st_sleepwear": [{"paragraph": "P0007"}]}}, ["MISSING:$.stateMoments.st_sleepwear[0].fingerprint"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "episode": "ep1"}]}}, ["FIELDS:$.stateMoments.st_sleepwear[0].episode"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": "7"}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": ["P0007"]}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": "P0007-P0009"}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": "ep1:P0007"}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "paragraph": "P007"}]}},
         ["PARAGRAPH:$.stateMoments.st_sleepwear[0].paragraph"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "fingerprint": PRINT + "0"}]}},
         ["FINGERPRINT:$.stateMoments.st_sleepwear[0].fingerprint"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "fingerprint": "x" + PRINT}]}},
         ["FINGERPRINT:$.stateMoments.st_sleepwear[0].fingerprint"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "fingerprint": "abc"}]}},
         ["FINGERPRINT:$.stateMoments.st_sleepwear[0].fingerprint"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "fingerprint": PRINT.upper()}]}},
         ["FINGERPRINT:$.stateMoments.st_sleepwear[0].fingerprint"]),
        ({"stateMoments": {"st_sleepwear": [{**MOMENT, "fingerprint": None}]}},
         ["FINGERPRINT:$.stateMoments.st_sleepwear[0].fingerprint"]),
    ],
)
def test_a_link_that_breaks_a_rule_is_named(changes, expected):
    assert link_errors(link_of(person(), **changes)) == expected


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"id": ""}, "ID:$.ids[0].id"),
        ({"id": " C_NARIN_PRESENT"}, "ID:$.ids[0].id"),
        ({"id": None}, "ID:$.ids[0].id"),
        ({"id": "C_\u110b\u1161"}, "ID:$.ids[0].id"),  # one ID in two Unicode forms would be two IDs
        ({"stateKey": "st_sleepwear"}, "STATE_BY_MOMENTS:$.ids[0].stateKey"),
        ({"stateKey": None}, "STATE_UNKNOWN:$.ids[0].stateKey"),
        ({"stateKey": "st_nobody"}, "STATE_UNKNOWN:$.ids[0].stateKey"),
        ({"stateKey": ["st_today"]}, "STATE_UNKNOWN:$.ids[0].stateKey"),
        ({"from": "model"}, "ID_FROM:$.ids[0].from"),
        ({"by": MODEL}, "WRITER:$.ids[0].by"),
        ({"by": "read:x"}, "WRITER:$.ids[0].by"),
        ({"by": "u1"}, "WRITER:$.ids[0].by"),
        ({"note": 1}, "FIELDS:$.ids[0].note"),
    ],
)
def test_an_id_stands_for_a_state_and_says_where_it_is_from(changes, expected):
    link = link_of(person())
    link["ids"][0] = {**link["ids"][0], **changes}
    assert link_errors(link) == [expected]


def test_where_someone_appears_is_kept_only_for_an_entry_the_script_does_not_name():
    """Section 5.11. For everyone else it is read from the script's lines."""
    assert link_errors(link_of(person(), appearsIn=[MOMENT])) == ["NAMED_BY_SCRIPT:$.appearsIn"]
    assert link_errors(link_of(prop(), appearsIn=[MOMENT]), prop()) == ["NAMED_BY_SCRIPT:$.appearsIn"]
    narrator = records.new_record("narrator", "chr_n", {"ko": "내레이션"})
    assert link_errors({**records.new_link("chr_n"), "appearsIn": [MOMENT]}, narrator) == ["NAMED_BY_SCRIPT:$.appearsIn"]
    assert link_errors(link_of(group()), group()) == []
    unnamed = records.new_record("placeholder", "chr_p", {"ko": "상제의 손"})
    for record in (group(), unnamed):  # whatever IDs it has
        assert link_errors({**records.new_link(record["recordKey"]), "appearsIn": [MOMENT]}, record) == []
        assert link_errors({**records.new_link(record["recordKey"]), "appearsIn": ["P0007"]}, record) == [
            "NOT_AN_OBJECT:$.appearsIn[0]"]
    made_here = link_of(person(), appearsIn=[MOMENT])  # a promoted member: its ID was made in Step 3
    made_here["ids"][0]["from"] = "step3"
    assert link_errors(made_here) == []
    assert link_errors(link_of(person(), ids=None, appearsIn=[MOMENT])) == ["NOT_A_LIST:$.ids", "NAMED_BY_SCRIPT:$.appearsIn"]


def test_a_link_to_a_group_a_prop_or_a_narrator_names_no_state():
    for record in (group(), prop()):
        link = link_of(record)
        link["ids"][0]["stateKey"] = "st_today"
        assert link_errors(link, record) == ["STATE_UNKNOWN:$.ids[0].stateKey"]


def test_an_id_is_held_once_by_a_link():
    link = link_of(person())
    link["ids"].append({**link["ids"][0], "stateKey": "st_child"})
    assert link_errors(link) == ["TWICE:$.ids.C_NARIN_PRESENT"]


@pytest.mark.parametrize("junk", [None, [], "x", 3, {}, {1: 2}, {"ids": []}])
def test_a_link_that_is_not_one_is_named_and_never_raises(junk):
    found = link_errors(junk)
    assert found and all(e.startswith(("NOT_AN_OBJECT:", "MISSING:", "FIELDS:")) for e in found)


def test_nothing_put_anywhere_makes_a_check_raise():
    junk = (None, "x", 3, 1.5, True, [], [[]], [None], {}, {"a": 1}, {1: {}}, object(), set())
    for kind, whole in WHOLE.items():
        record, link = whole(), link_of(whole())
        for path, _ in places(record):
            for value in junk:
                assert isinstance(errors(put(record, path, value)), list), (kind, path)
        for path, _ in places(link):
            for value in junk:
                assert isinstance(link_errors(put(link, path, value), record), list), (kind, path)


def test_the_paragraph_numbers_are_the_ones_the_script_run_gives():
    paragraphs = rc3_script.split_paragraphs("\n\n".join(f"문단 {i}" for i in range(10_000)))
    for p in (paragraphs[0], paragraphs[-1]):
        moment = {"paragraph": p["id"], "fingerprint": facts.paragraph_fingerprint(p["text"])}
        assert link_errors(link_of(group(), appearsIn=[moment]), group()) == []


# --- A6: one ID, one record ----------------------------------------------------------------------


def linked(key, *ids):
    return {**records.new_link(key), "ids": [{"id": i, "stateKey": None, "from": "glossary", "by": RESOLVER} for i in ids]}


def test_two_records_that_claim_one_id_in_an_episode_are_found():
    links = [linked("chr_b", "C_X", "C_Y"), linked("chr_a", "C_X", "C_Z"), linked("itm_c", "I_P", "C_Z"), linked("chr_d")]
    assert records.id_conflicts(links) == [{"id": "C_X", "recordKeys": ["chr_a", "chr_b"]},
                                           {"id": "C_Z", "recordKeys": ["chr_a", "itm_c"]}]
    assert records.id_conflicts(reversed(links)) == records.id_conflicts(links)


def test_ids_that_one_record_holds_are_no_conflict():
    assert records.id_conflicts([linked("chr_a", "C_X", "C_X", "C_Y"), linked("chr_b", "C_XY", "c_x")]) == []
    assert records.id_conflicts([linked("chr_a", "C_X"), linked("chr_a", "C_X")]) == []  # one record, listed twice
    assert records.id_conflicts([]) == []


# --- a series record in an episode (A5: tests/test_rc3_step3_versions.py) --------------------------


CONFIRMED = {"confirmedVersion": 4, "by": OWNER, "at": AT}


@pytest.mark.parametrize(
    "confirmation",
    [{**CONFIRMED, "by": MODEL}, {**CONFIRMED, "by": RESOLVER}, {**CONFIRMED, "by": "u1"}, {**CONFIRMED, "at": ""},
     {**CONFIRMED, "confirmedVersion": 0}, {**CONFIRMED, "confirmedVersion": "4"}, {**CONFIRMED, "confirmedVersion": True},
     {**CONFIRMED, "confirmedVersion": None}, {**CONFIRMED, "confirmedVersion": 10**30}, {**CONFIRMED, "confirmedVersion": 2**31}, {**CONFIRMED, "at": "yesterday"},
     {**CONFIRMED, "confirmedVersion": 4.0}, {**CONFIRMED, "note": ""}, {"confirmedVersion": 4}, "yes", 3, [], {}],
)
def test_only_the_owner_confirms_a_series_record_and_names_the_version(confirmation):
    assert link_errors(link_of(person(), seriesRecord=CONFIRMED), from_series=True) == []
    assert link_errors(link_of(person(), seriesRecord={**CONFIRMED, "confirmedVersion": 1}), from_series=True) == []
    assert link_errors(link_of(person(), seriesRecord={**CONFIRMED, "confirmedVersion": 2**31 - 1}), from_series=True) == []
    assert link_errors(link_of(person(), seriesRecord=confirmation), from_series=True) == [
        "SERIES_RECORD:$.seriesRecord"]


def test_a_projects_own_record_carries_no_confirmation():
    assert link_errors(link_of(person(), seriesRecord=CONFIRMED), from_series=False) == ["SERIES_RECORD:$.seriesRecord"]


# --- the recorded cases can be represented (proposal 9.6) ----------------------------------------


def from_glossary(entity, key):
    """The person a glossary entity stands for, written by hand (S3-109 will make it)."""
    record = records.new_record("person", key, {"ko": entity["name"]})
    record["role"] = {"value": entity["role"], "origin": "glossary"}
    record["states"] = [state(f"st_{i}", ageCategory=v["ageCategory"]) for i, v in enumerate(entity["variants"])]
    link = {**records.new_link(key), "ids": [
        {"id": v["id"], "stateKey": f"st_{i}", "from": "glossary", "by": RESOLVER}
        for i, v in enumerate(entity["variants"])]}
    return record, link


@pytest.mark.parametrize("glossary", [GLOSSARY_A, GLOSSARY_B], ids=["run A", "run B"])
def test_every_character_of_the_recorded_glossaries_has_a_record_and_a_link(glossary):
    people = [e for e in glossary if e["type"] == "CHARACTER"]
    assert len(people) >= 2
    links = []
    for n, entity in enumerate(people):
        record, link = from_glossary(entity, f"chr_{n}")
        assert errors(record) == [] and link_errors(link, record) == []
        links.append(link)
    assert records.id_conflicts(links) == []


@pytest.mark.parametrize("name", ["나린", "백은호"])
def test_both_runs_ids_of_one_person_stand_for_the_same_states(name):
    """C-02: ``C_NARIN_CHILD`` in one run, ``C_NARIN_PRETEEN`` in the next, one record and one state."""
    (a,), (b,) = ([e for e in g if e["name"] == name] for g in (GLOSSARY_A, GLOSSARY_B))
    record, link = from_glossary(a, "chr_0")
    state_of = {s["ageCategory"]: s["stateKey"] for s in record["states"]}
    held = {entry["id"] for entry in link["ids"]}
    link["ids"] += [{"id": v["id"], "stateKey": state_of[v["ageCategory"]], "from": "glossary", "by": RESOLVER}
                    for v in b["variants"] if v["id"] not in held]
    assert link_errors(link, record) == []
    assert held < {entry["id"] for entry in link["ids"]}  # at least one ID is new in run B


def test_one_character_the_glossary_split_by_a_condition():
    """C-06: ``C_MIRA_SIGHTED`` and ``C_MIRA_BLIND`` are one person; "blind" is a condition of her age state."""
    record = records.new_record("person", "chr_mira", {"ko": "미라"})
    record["states"] = [state("st_today"), state("st_blind", "condition", appliesTo="ids")]
    link = records.new_link("chr_mira")
    link["ids"] = [{"id": "C_MIRA_SIGHTED", "stateKey": "st_today", "from": "glossary", "by": OWNER},
                   {"id": "C_MIRA_BLIND", "stateKey": "st_blind", "from": "glossary", "by": OWNER}]
    assert errors(record) == [] and link_errors(link, record) == []


def test_someone_only_described_has_a_placeholder_and_where_they_appear():
    """C-21: "the hand of 상제", with no actor. Its ID is made in Step 3; what may be seen is a rule."""
    record = records.new_record("placeholder", "chr_ph_1", {"ko": "상제의 손"})
    record["states"] = [state("st_base")]
    record["visibility"] = [rule(what="figure", shown="part", part="한 손", scope="always")]
    link = records.new_link("chr_ph_1")
    link["ids"] = [{"id": "C_PH_HAND", "stateKey": "st_base", "from": "step3", "by": OWNER}]
    link["appearsIn"] = [dict(MOMENT)]
    assert errors(record) == [] and link_errors(link, record) == []


def test_no_check_changes_what_it_is_given():
    record, link = person(), link_of(person(), seriesRecord=CONFIRMED)
    before = copy.deepcopy((record, link))
    errors(record)
    link_errors(link, record, from_series=True)
    records.id_conflicts([link, link_of(group())])
    assert (record, link) == before


# --- world builder (W6, 2026-12-10): a person's approved height -----------------------------------------------------------


def _height(text):
    return facts.design(text, by=OWNER, at=AT)


def test_a_height_is_centimetres_the_same_in_every_language():
    record = person()
    record["shared"]["height"] = _height({"ko": "158 cm", "en": "158 cm"})
    assert errors(record) == []
    for bad in ({"ko": "158cm", "en": "158 cm"}, {"ko": "158 cm", "en": "160 cm"}, {"ko": "키 큼", "en": "tall"},
                {"ko": "0 cm", "en": "0 cm"}, {"ko": "2000 cm", "en": "2000 cm"}):
        record["shared"]["height"] = _height(bad)
        assert errors(record) == ["HEIGHT:$.shared.height"], bad
    assert records.height_metres({"ko": "158 cm", "en": "158 cm"}) == 1.58
    assert records.height_metres({"en": "15.5 cm"}) == 0.155
    assert records.height_metres({"en": "tall"}) is None and records.height_metres(None) is None


def test_a_transformation_state_may_change_a_person_s_height():
    """A story that makes a person miniature: a transformation state overrides the base height for its moments."""
    record = person()
    record["shared"]["height"] = _height({"ko": "158 cm", "en": "158 cm"})
    small = state("tiny", kind="transformation")
    small["appearance"] = {"height": _height({"ko": "12 cm", "en": "12 cm"})}
    record["states"].append(small)
    assert errors(record) == []
    small["appearance"]["height"] = _height({"ko": "작음", "en": "small"})
    assert errors(record) == [f"HEIGHT:$.states[{len(record['states']) - 1}].appearance.height"]
