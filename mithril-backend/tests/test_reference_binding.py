import pytest
from pydantic import ValidationError

from app.core.reference_binding import (
    OPENING_FRAME_LINE,
    ordered_references,
    resolve_placeholders,
)
from app.models.job import JobSubmitRequest

START = "https://cdn/start.webp"
END = "https://cdn/end.webp"
SHEET_A = "https://cdn/a.webp"
SHEET_B = "https://cdn/b.webp"


def urls(refs):
    return [r.url for r in refs]


def resolve(prompt, refs, enabled=True, multi=True):
    return resolve_placeholders(prompt, refs, enabled=enabled, multi_reference=multi)


# --- ordered_references ------------------------------------------------------


def test_start_then_extras():
    refs = ordered_references(START, None, [SHEET_A, SHEET_B], ["C_A", "C_B"])
    assert urls(refs) == [START, SHEET_A, SHEET_B]
    assert [r.id for r in refs] == [None, "C_A", "C_B"]


def test_end_frame_takes_image_2_and_pushes_sheets_down():
    refs = ordered_references(START, END, [SHEET_A], ["C_A"])
    assert urls(refs) == [START, END, SHEET_A]


def test_extra_equal_to_start_is_not_added_again():
    refs = ordered_references(START, None, [START, SHEET_A], [None, "C_A"])
    assert urls(refs) == [START, SHEET_A]


def test_extra_equal_to_end_is_not_added_again():
    refs = ordered_references(START, END, [END, SHEET_A])
    assert urls(refs) == [START, END, SHEET_A]


def test_cap_at_nine_counts_start_and_end():
    extras = [f"https://cdn/{i}.webp" for i in range(9)]
    refs = ordered_references(START, END, extras)
    assert len(refs) == 9
    assert urls(refs)[:2] == [START, END]
    assert urls(refs)[2:] == extras[:7]


def test_no_start_frame_sheets_lead():
    refs = ordered_references(None, None, [SHEET_A])
    assert urls(refs) == [SHEET_A]
    assert refs[0].role == "ref"


def test_ids_empty_means_no_ids():
    refs = ordered_references(START, None, [SHEET_A], [])
    assert [r.id for r in refs] == [None, None]


def test_blank_urls_are_skipped():
    refs = ordered_references(START, None, ["", SHEET_A], [None, "C_A"])
    assert urls(refs) == [START, SHEET_A]
    assert refs[1].id == "C_A"


# --- resolve_placeholders ----------------------------------------------------


def test_two_characters_get_two_numbers_and_opening_frame_line():
    refs = ordered_references(START, None, [SHEET_A, SHEET_B], ["C_A", "C_B"])
    out = resolve("[0s] The woman {C_A} hands the letter to the man {C_B}.", refs)
    assert out == (
        f"{OPENING_FRAME_LINE}\n"
        "[0s] The woman from Image 2 hands the letter to the man from Image 3."
    )


def test_numbers_shift_with_end_frame():
    refs = ordered_references(START, END, [SHEET_A], ["C_A"])
    assert "from Image 3" in resolve("She {C_A} waits.", refs)


def test_same_id_twice_uses_lowest_number():
    refs = ordered_references(START, None, [SHEET_A, SHEET_B], ["C_A", "C_A"])
    out = resolve("{C_A} and {C_A} again", refs)
    assert out.count("from Image 2") == 2


def test_two_ids_on_one_url_share_a_number():
    refs = ordered_references(START, None, [SHEET_A, SHEET_A], ["C_A", "C_B"])
    out = resolve("A {C_A} meets B {C_B}.", refs)
    assert "A from Image 2 meets B from Image 2." in out


def test_item_placeholder_resolves_too():
    refs = ordered_references(START, None, [SHEET_A], ["I_PHONE"])
    assert "the phone from Image 2" in resolve("the phone {I_PHONE}", refs)


def test_unresolved_id_is_stripped_and_spacing_cleaned():
    refs = ordered_references(START, None, [SHEET_A], ["C_A"])
    out = resolve("The woman {C_A} hands it to the man {C_B}, smiling.", refs)
    assert out.endswith("The woman from Image 2 hands it to the man, smiling.")


def test_id_cut_by_the_cap_is_stripped():
    extras = [f"https://cdn/{i}.webp" for i in range(8)] + [SHEET_A]
    ids = [None] * 8 + ["C_A"]
    refs = ordered_references(START, None, extras, ids)
    assert len(refs) == 9 and SHEET_A not in urls(refs)
    assert resolve("The woman {C_A} waits.", refs) == "The woman waits."


def test_only_unresolved_means_no_opening_frame_line():
    refs = ordered_references(START, None, [], [])
    assert resolve("The woman {C_A} waits.", refs) == "The woman waits."


def test_no_start_image_means_no_opening_frame_line():
    refs = ordered_references(None, None, [SHEET_A], ["C_A"])
    assert resolve("The woman {C_A} waits.", refs) == "The woman from Image 1 waits."


@pytest.mark.parametrize("kwargs", [{"enabled": False}, {"multi": False}])
def test_gate_off_or_single_image_provider_strips_everything(kwargs):
    refs = ordered_references(START, None, [SHEET_A], ["C_A"])
    out = resolve("[0s] The woman {C_A} waits for {C_B}.", refs, **kwargs)
    assert out == "[0s] The woman waits for."


def test_placeholder_at_line_edges_leaves_no_stray_space():
    refs = ordered_references(START, None, [], [])
    assert resolve("{C_A} walks in.\nThen {C_B}", refs) == "walks in.\nThen"


def test_prompt_without_placeholders_is_byte_identical():
    refs = ordered_references(START, END, [SHEET_A], ["C_A"])
    prompt = "  [0s] A figure walks.  \nAvoid: blur\n"
    assert resolve(prompt, refs) == prompt
    assert resolve(prompt, refs, enabled=False) == prompt
    assert resolve(prompt, refs, multi=False) == prompt


# --- request model -----------------------------------------------------------


def request(**overrides):
    base = {
        "project_id": "p",
        "scene_index": 0,
        "clip_index": 0,
        "provider_id": "seedance",
        "prompt": "x",
        "duration": 5,
        "aspect_ratio": "16:9",
    }
    return JobSubmitRequest(**(base | overrides))


def test_reference_ids_default_empty():
    assert request(reference_image_urls=[SHEET_A]).reference_ids == []


def test_reference_ids_parallel_to_urls():
    req = request(reference_image_urls=[SHEET_A, SHEET_B], reference_ids=["C_A", None])
    assert req.reference_ids == ["C_A", None]


def test_reference_ids_length_mismatch_rejected():
    with pytest.raises(ValidationError):
        request(reference_image_urls=[SHEET_A], reference_ids=["C_A", "C_B"])


# --- subject_noun (#978, ID only) ---------------------------------------------

NOUN = "the character"


def resolve_id_only(prompt, refs, enabled=True, multi=True):
    return resolve_placeholders(
        prompt, refs, enabled=enabled, multi_reference=multi, subject_noun=NOUN
    )


def test_noun_none_matches_todays_output():
    refs = ordered_references(START, None, [SHEET_A, SHEET_B], ["C_A", "C_B"])
    prompt = "[0s] The woman {C_A} hands it to {C_B}, then {C_Z} leaves."
    assert resolve_placeholders(prompt, refs, enabled=True, multi_reference=True, subject_noun=None) == resolve(
        prompt, refs
    )


def test_noun_names_a_resolved_subject():
    refs = ordered_references(START, None, [SHEET_A, SHEET_B], ["C_A", "C_B"])
    out = resolve_id_only("[0s] {C_A} hands the letter to {C_B}.", refs)
    assert out == (
        f"{OPENING_FRAME_LINE}\n"
        "[0s] the character from Image 2 hands the letter to the character from Image 3."
    )


def test_noun_replaces_an_unresolved_id_instead_of_removing_it():
    refs = ordered_references(START, None, [SHEET_A], ["C_A"])
    out = resolve_id_only("{C_A} hands it to {C_B}, smiling.", refs)
    assert out.endswith("the character from Image 2 hands it to the character, smiling.")


def test_noun_with_no_image_at_all_gives_no_opening_frame_line():
    refs = ordered_references(START, None, [], [])
    assert resolve_id_only("{C_A} waits.", refs) == "the character waits."


@pytest.mark.parametrize("kwargs", [{"enabled": False}, {"multi": False}])
def test_noun_when_binding_is_off_still_keeps_a_subject(kwargs):
    refs = ordered_references(START, None, [SHEET_A], ["C_A"])
    assert resolve_id_only("[0s] {C_A} waits for {C_B}.", refs, **kwargs) == (
        "[0s] the character waits for the character."
    )


def test_noun_leaves_a_prompt_without_placeholders_untouched():
    refs = ordered_references(START, END, [SHEET_A], ["C_A"])
    prompt = "  [0s] A figure walks.  \nAvoid: blur\n"
    assert resolve_id_only(prompt, refs) == prompt
