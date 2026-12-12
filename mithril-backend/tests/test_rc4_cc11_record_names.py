"""CC-11 (character consistency audit 2026-12-11, G-13; ``rc4_record_names_enabled``): the pictures of one person at two
ages are told apart in their reference labels, from the approved Step 3 record.

- the age words (``app/core/rc4_record_names.py``): only a record whose IDs stand at two or more different age words,
  the age followed through outfit-on-outfit states, never in a loop; only approved person records;
- labels add the age; names and prompt text are never changed (review H-1/H-2 of the first draft: no "Name (ID)" text is
  garbled, no second name, no language change);
- the keyframe's sheet labels, the crops' labels (the crop call keeps the plain name), the clip roster and the native
  speaker labels;
- the service: off reads nothing; no package or a failure gives no words;
- the handlers set the words only with the switch.

Offline and $0.
"""

from __future__ import annotations

import inspect
import textwrap
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import provider_text
from app.core import rc4_record_names as N  # noqa: N812 - the module under test
from app.services import rc3_identity_assets, rc4_render_pins
from app.services import rc4_record_names as service
from app.workers.handlers import rc3_clip_generation, rc3_frame_generation

SWITCH = "rc4_record_names_enabled"


def entry(**over):
    base = {"recordKey": "chr_narin", "kind": "person", "version": 2, "digest": "d",
            "states": {"child": {"kind": "age", "ageCategory": "pre_teen", "modifies": None},
                       "adult": {"kind": "age", "ageCategory": "young_adult", "modifies": None},
                       "coat": {"kind": "outfit", "ageCategory": None, "modifies": "adult"},
                       "wet_coat": {"kind": "condition", "ageCategory": None, "modifies": "coat"}}}
    base.update(over)
    return base


def link(state, approved=True, key="chr_narin"):
    return {"recordKey": key, "stateKey": state, "approved": approved}


def package(entries=None, lookup=None):
    return {"entries": {"chr_narin": entry()} if entries is None else entries,
            "lookup": lookup if lookup is not None else {
                "C_NARIN_CHILD": link("child"), "C_NARIN": link("adult"), "C_NARIN_COAT": link("coat"),
                "C_NARIN_WET": link("wet_coat")}}


# --- the age words ------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())


def test_two_ages_of_one_person_get_their_ages_through_their_states():
    assert N.age_words(package()) == {"C_NARIN_CHILD": "child", "C_NARIN": "young adult",
                                      "C_NARIN_COAT": "young adult", "C_NARIN_WET": "young adult"}


def test_one_age_however_many_states_gets_nothing():
    lookup = {"C_NARIN": link("adult"), "C_NARIN_COAT": link("coat"), "C_NARIN_WET": link("wet_coat")}
    assert N.age_words(package(lookup=lookup)) == {}


def test_two_categories_with_one_word_are_one_age():
    states = {"small": {"kind": "age", "ageCategory": "young_child", "modifies": None},
              "child": {"kind": "age", "ageCategory": "pre_teen", "modifies": None}}
    lookup = {"C_A": link("small"), "C_B": link("child")}
    assert N.age_words(package({"chr_narin": entry(states=states)}, lookup)) == {}  # review L-1


def test_an_unknown_age_and_a_loop_add_nothing_for_that_id():
    states = {**entry()["states"], "dream": {"kind": "age", "ageCategory": None, "modifies": None},
              "loop_a": {"kind": "outfit", "modifies": "loop_b"}, "loop_b": {"kind": "outfit", "modifies": "loop_a"},
              "dangling": {"kind": "outfit", "modifies": "gone"}}
    lookup = {**package()["lookup"], "C_DREAM": link("dream"), "C_LOOP": link("loop_a"), "C_DANGLING": link("dangling")}
    got = N.age_words(package({"chr_narin": entry(states=states)}, lookup))
    assert got["C_NARIN_CHILD"] == "child" and not {"C_DREAM", "C_LOOP", "C_DANGLING"} & set(got)


def test_one_known_age_and_an_unknown_one_get_nothing():
    states = {**entry()["states"], "dream": {"kind": "age", "ageCategory": None, "modifies": None}}
    lookup = {"C_NARIN": link("adult"), "C_DREAM": link("dream")}
    assert N.age_words(package({"chr_narin": entry(states=states)}, lookup)) == {}


@pytest.mark.parametrize("pkg", [
    package(lookup={"C_NARIN_CHILD": link("child", approved=False), "C_NARIN": link("adult")}),
    package({"chr_narin": entry(kind="prop")}),
    package(lookup={"C_NARIN_CHILD": link("child", key="gone"), "C_NARIN": link("adult")}),
    None,
])
def test_no_words_without_an_approved_person_at_two_ages(pkg):
    assert N.age_words(pkg) == {}


def test_aged_and_the_job_context():
    assert N.current() is None and N.aged("C_A", "Narin") == "Narin"
    with N.use({"C_A": "child"}):
        assert N.aged("C_A", "Narin") == "Narin (child)"
        assert N.aged("C_B", "Narin") == "Narin" and N.aged("C_A", "") == "" and N.aged("C_A", None) is None
        assert N.aged(None, "Narin") == "Narin"
        with N.use(None):
            assert N.aged("C_A", "Narin") == "Narin"
        assert N.current() == {"C_A": "child"}
    assert N.current() is None


# --- names and text are unchanged; labels add the age ------------------------------------------------------------------


TEXT = "Narin (C_NARIN_CHILD) runs to Narin (C_NARIN, partially visible). C_NARIN_CHILD smiles."


def test_review_h1_prompt_names_and_text_are_never_changed():
    run = {"storyPack": {"entities": [{"entity_id": "C_NARIN_CHILD", "display_name": "Narin"},
                                      {"entity_id": "C_NARIN", "display_name": "Narin"}]}}
    before_names = provider_text.names_for(run, {}, TEXT)
    before = provider_text.clean(TEXT, before_names)
    with N.use({"C_NARIN_CHILD": "child", "C_NARIN": "young adult"}):
        names = provider_text.names_for(run, {}, TEXT)
        assert names == before_names and provider_text.clean(TEXT, names) == before
    assert "(" not in before.replace("(partially", "")  # the ID pairs are gone, no nested name


def test_a_rebuilt_sheet_label_adds_the_age():
    names = {"C_NARIN_CHILD": "Narin"}
    assert provider_text.label("CHAR:C_NARIN_CHILD", names, "CHAR:C_NARIN_CHILD") == "Narin's character sheet"
    with N.use({"C_NARIN_CHILD": "child"}):
        assert provider_text.label("CHAR:C_NARIN_CHILD", names, "CHAR:C_NARIN_CHILD") == "Narin (child)'s character sheet"
        assert provider_text.label("Narin's face", names, "CHAR:C_NARIN_CHILD") == "Narin's face"  # no ID: kept
        assert provider_text.label("ITEM:I_PHONE", {"I_PHONE": "phone"}, "ITEM:I_PHONE") == "phone (item)"
        assert provider_text.label("CHAR:C_NARIN_CHILD", {}, "CHAR:C_NARIN_CHILD") == "a character sheet"


@pytest.mark.asyncio
async def test_the_crop_labels_add_the_age_and_the_crop_call_keeps_the_name(monkeypatch):
    asked = []

    async def crops_for(runs, job, project_id, name, image_ref, cut_now=True):
        asked.append(name)
        return {"status": "auto", "crops": {"face": f"{image_ref}#f", "body": f"{image_ref}#b"}, "key": "k"}

    monkeypatch.setattr(rc3_identity_assets, "crops_for", crops_for)
    refs = [{"assetId": "CHAR:C_NARIN_CHILD", "name": "C_NARIN_CHILD", "role": "sheet", "imageRef": "s1"}]
    kw = {"names": {"C_NARIN_CHILD": "나린"}, "face_hidden": set(), "outfit_changed": set()}
    out, _ = await rc3_identity_assets.identity_references(None, None, "p", refs, **kw)
    assert [r["name"] for r in out] == ["나린's face", "나린, head to toe"]
    with N.use({"C_NARIN_CHILD": "child"}):
        out, _ = await rc3_identity_assets.identity_references(None, None, "p", refs, **kw)
    assert [r["name"] for r in out] == ["나린 (child)'s face", "나린 (child), head to toe"]
    assert asked == ["나린", "나린"]  # review L-3: the crop call is given the plain name


class _Converter:
    async def get_data(self, project_id):
        return {"glossary": [{"type": "CHARACTER", "name": "나린", "variants": [
            {"id": "C_NARIN_CHILD", "description": "어린 나린, 노란 우비"}, {"id": "C_NARIN", "description": "어른 나린"}]}]}


class _BindRuns:
    async def get_run(self, project_id, run_id):
        return {"storyPack": {"entities": []}}


def _bind_request():
    return {"providerPrompt": "Narin (CHAR:C_NARIN_CHILD) waves at CHAR:C_NARIN.",
            "references": [{"assetId": "CHAR:C_NARIN_CHILD", "imageRef": "a"},
                           {"assetId": "CHAR:C_NARIN", "imageRef": "b"},
                           {"assetId": "BG:L_ROOM", "imageRef": "c"}],
            "startImage": {"imageUrl": "k"}}


async def _bind(monkeypatch, words, first_frame=False):
    monkeypatch.setattr(rc3_clip_generation, "get_id_converter_service", lambda: _Converter())
    with N.use(words):
        return await rc3_clip_generation._bind_prompt(
            "p", "r", _bind_request(), {"assetSources": {"BG:L_ROOM": {"name": "방"}}}, _BindRuns(),
            first_frame=first_frame)


@pytest.mark.asyncio
async def test_the_clip_roster_adds_the_age_only_with_words(monkeypatch):
    before = await _bind(monkeypatch, None)
    on = await _bind(monkeypatch, {"C_NARIN_CHILD": "child", "C_NARIN": "young adult", "L_ROOM": "child"})
    names = {r["assetId"]: r.get("name") for r in on["roster"]}
    assert names["CHAR:C_NARIN_CHILD"] == "나린 (child)" and names["CHAR:C_NARIN"] == "나린 (young adult)"
    assert names["BG:L_ROOM"] == {r["assetId"]: r.get("name") for r in before["roster"]}["BG:L_ROOM"]
    assert "나린 (child)" in on["sent_prompt"] and "나린 (child)" not in before["sent_prompt"]
    assert await _bind(monkeypatch, {}) == before  # no words: as before


@pytest.mark.asyncio
async def test_review_n1_first_frame_text_never_gets_the_age(monkeypatch):
    before = await _bind(monkeypatch, None, first_frame=True)
    on = await _bind(monkeypatch, {"C_NARIN_CHILD": "child", "C_NARIN": "young adult"}, first_frame=True)
    assert on == before and "(child)" not in on["sent_prompt"]


# --- the service --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_service_off_reads_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)

    async def package_for(*a):
        raise AssertionError("read with the switch off")

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    assert await service.words_for_run(object(), "p", "r") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,expected", [((None, "NOT_OPTED_IN"), {}), ("raise", {}),
                                             ((package(), None), "words")])
async def test_service_on(monkeypatch, answer, expected):
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        if answer == "raise":
            raise RuntimeError("down")
        return answer

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    got = await service.words_for_run(object(), "p", "r")
    assert got == (N.age_words(package()) if expected == "words" else expected)


# --- the handlers -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_clip_job_sets_the_words_only_with_the_switch(monkeypatch, on):
    seen, reads = [], []

    async def generate_in(job, ids, plan_id, shot_id, update_clip, tmpdir):
        seen.append(N.current())
        return {}

    async def words_for_run(runs, project_id, run_id):
        reads.append((project_id, run_id))
        return {"C_NARIN_CHILD": "child"}

    monkeypatch.setattr(rc3_clip_generation.settings, SWITCH, on)
    monkeypatch.setattr(rc3_clip_generation, "_generate_in", generate_in)
    monkeypatch.setattr(service, "words_for_run", words_for_run)
    monkeypatch.setattr(rc3_clip_generation, "get_rc3_run_service", lambda: object())
    await rc3_clip_generation._generate(SimpleNamespace(id="j"), ("p", "r", "d", "s"), "pl", "SH1", None)
    assert seen == ([{"C_NARIN_CHILD": "child"}] if on else [None]) and reads == ([("p", "r")] if on else [])
    assert N.current() is None


def test_the_keyframe_job_and_card_labels_are_wired():
    src = textwrap.dedent(inspect.getsource(rc3_frame_generation.process_rc3_frame))
    at = src.index("result = await steps()")
    head = src[at - 500:at]
    assert "with rc4_record_names.use(record_names):" in head
    assert "rc4_record_names_service.words_for_run(runs, project_id, run_id)" in head
    assert "if rc4_record_names_service.enabled(settings) else None" in head
    assert "rc4_record_names.aged(_entity(r.get('assetId')), cast[_entity(r.get('assetId'))])" in src
