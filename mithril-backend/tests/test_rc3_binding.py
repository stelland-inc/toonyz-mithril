import re

from app.core.reference_binding import _PLACEHOLDER, ordered_references, remove_matches
from app.core.rc3_binding import AssetName, asset_names, bind_clip_prompt

FRAME = "https://cdn/frame.webp"
RAW_TAG = re.compile(r"(CHAR|ITEM|BG):")


def request(*asset_ids, skipped_frame=False):
    return {
        "startImage": {"imageKey": "k", "imageUrl": None if skipped_frame else FRAME},
        "references": [
            {"assetId": a, "name": a, "imageRef": f"https://cdn/{i}.webp"}
            for i, a in enumerate(asset_ids)
        ],
    }


def names(**kw):
    return {
        "CHAR:C_ELISA_PRESENT": AssetName("Elisa", "character"),
        "CHAR:C_LEON_PRESENT": AssetName("Leon", "character"),
        "ITEM:I_SWORD": AssetName("Sword", "item"),
        "BG:Hall": AssetName("Great Hall", "background"),
        **kw,
    }


# --- remove_matches ----------------------------------------------------------


def test_remove_matches_keeps_one_space_between_words():
    assert remove_matches("a {C_A} b", _PLACEHOLDER) == "a b"


def test_remove_matches_at_line_end_leaves_no_space():
    assert remove_matches("She stands {C_A}\nnext", _PLACEHOLDER) == "She stands\nnext"


# --- asset_names -------------------------------------------------------------

GLOSSARY = [
    {
        "type": "CHARACTER",
        "name": "엘리사",
        "variants": [
            {"id": "C_ELISA_PRESENT", "description": "Adult duchess, silver hair. Calm."},
            {"id": "C_ELISA_BEFORE_YOUNG", "description": "Girl of twelve, short hair"},
        ],
    },
    {"type": "ITEM", "name": "검", "variants": [{"id": "I_SWORD", "description": ""}]},
]
PACK = {"entities": [{"entity_id": "C_LEON_PRESENT", "display_name": "레온 황자"}]}


def test_names_from_glossary_then_story_pack_then_none():
    got = asset_names(
        ["CHAR:C_ELISA_PRESENT", "ITEM:I_SWORD", "CHAR:C_LEON_PRESENT", "CHAR:C_X_PRESENT"],
        {},
        GLOSSARY,
        PACK,
    )
    assert got["CHAR:C_ELISA_PRESENT"].name == "엘리사"
    assert got["ITEM:I_SWORD"] == AssetName("검", "item", None)
    assert got["CHAR:C_LEON_PRESENT"].name == "레온 황자"
    assert got["CHAR:C_X_PRESENT"].name is None


def test_background_name_from_source_never_the_id():
    got = asset_names(
        ["BG:Hall", "BG:Yard"], {"BG:Hall": {"name": "별채"}, "BG:Yard": {"name": "BG:Yard"}}, [], None
    )
    assert got["BG:Hall"].name == "별채"
    assert got["BG:Yard"].name is None


def test_cue_is_first_clause_cut_at_40():
    got = asset_names(["CHAR:C_ELISA_BEFORE_YOUNG"], {}, GLOSSARY, None)
    assert got["CHAR:C_ELISA_BEFORE_YOUNG"].cue == "Girl of twelve"
    long = [{"name": "A", "variants": [{"id": "C_A", "description": "x" * 80}]}]
    assert len(asset_names(["CHAR:C_A"], {}, long, None)["CHAR:C_A"].cue) == 40


# --- roster ------------------------------------------------------------------


def test_no_sheets_still_names_the_opening_frame():
    out = bind_clip_prompt("She walks.", request(), names())
    assert out["sent_prompt"] == "Image 1 is the opening frame.\n\nShe walks."
    assert [r["role"] for r in out["roster"]] == ["start"]


def test_one_sheet():
    out = bind_clip_prompt("She walks.", request("CHAR:C_ELISA_PRESENT"), names())
    assert out["sent_prompt"].splitlines()[:2] == [
        "Image 1 is the opening frame.",
        "Image 2: Elisa (character sheet).",
    ]


def test_three_sheets_kinds():
    out = bind_clip_prompt(
        "x", request("CHAR:C_ELISA_PRESENT", "ITEM:I_SWORD", "BG:Hall"), names()
    )
    lines = out["sent_prompt"].splitlines()
    assert lines[1:4] == [
        "Image 2: Elisa (character sheet).",
        "Image 3: Sword (item sheet).",
        "Image 4: Great Hall (background).",
    ]


def test_nine_sheets_cap_matches_payload():
    ids = [f"CHAR:C_{i}" for i in range(9)]
    req = request(*ids)
    out = bind_clip_prompt("x", req, {})
    assert len(out["roster"]) == 9  # frame + 8 sheets, same cap the provider applies
    assert out["roster"][-1]["assetId"] == "CHAR:C_7"


def test_unnamed_sheet_falls_back_to_generic_noun():
    out = bind_clip_prompt("x", request("CHAR:C_X_PRESENT", "BG:Yard"), {})
    assert "Image 2: a character sheet." in out["sent_prompt"]
    assert "Image 3: a background." in out["sent_prompt"]
    assert not RAW_TAG.search(out["sent_prompt"])


def test_skipped_sheet_is_not_numbered_and_its_tag_is_removed():
    # clip_request already dropped the sheet with no image; only Elisa is in the payload
    out = bind_clip_prompt(
        "Elisa (CHAR:C_ELISA_PRESENT) meets Leon (CHAR:C_LEON_PRESENT).",
        request("CHAR:C_ELISA_PRESENT"),
        names(),
    )
    assert out["sent_prompt"].endswith("Elisa (Image 2) meets Leon.")
    assert out["unbound_tags"] == ["CHAR:C_LEON_PRESENT"]


def test_duplicate_names_get_variant_cue():
    n = asset_names(["CHAR:C_ELISA_PRESENT", "CHAR:C_ELISA_BEFORE_YOUNG"], {}, GLOSSARY, None)
    out = bind_clip_prompt("x", request("CHAR:C_ELISA_PRESENT", "CHAR:C_ELISA_BEFORE_YOUNG"), n)
    assert "Image 2: 엘리사, Adult duchess (character sheet)." in out["sent_prompt"]
    assert "Image 3: 엘리사, Girl of twelve (character sheet)." in out["sent_prompt"]


# --- tags --------------------------------------------------------------------


def test_tag_with_and_without_parentheses():
    out = bind_clip_prompt(
        "A (CHAR:C_ELISA_PRESENT) and CHAR:C_LEON_PRESENT talk.",
        request("CHAR:C_ELISA_PRESENT", "CHAR:C_LEON_PRESENT"),
        names(),
    )
    assert out["sent_prompt"].endswith("A (Image 2) and Image 3 talk.")
    assert out["unbound_tags"] == []


def test_tag_with_korean_particle_keeps_the_particle():
    out = bind_clip_prompt("CHAR:C_ELISA_PRESENT를 본다.", request("CHAR:C_ELISA_PRESENT"), names())
    assert out["sent_prompt"].endswith("Image 2를 본다.")


def test_unknown_tag_removed_mid_sentence_spacing():
    out = bind_clip_prompt("She (ITEM:I_GONE) walks.", request(), names())
    assert out["sent_prompt"].endswith("She walks.")
    assert out["unbound_tags"] == ["ITEM:I_GONE"]


def test_same_tag_twice_resolves_both():
    out = bind_clip_prompt(
        "(CHAR:C_ELISA_PRESENT) turns. (CHAR:C_ELISA_PRESENT) smiles.",
        request("CHAR:C_ELISA_PRESENT"),
        names(),
    )
    assert out["sent_prompt"].endswith("(Image 2) turns. (Image 2) smiles.")


def test_no_raw_id_in_any_output():
    prompt = "(CHAR:C_ELISA_PRESENT) holds (ITEM:I_SWORD) in (BG:Hall) near BG:Gone, CHAR:C_Q."
    for assets in ([], ["CHAR:C_ELISA_PRESENT"], ["CHAR:C_ELISA_PRESENT", "ITEM:I_SWORD", "BG:Hall"]):
        out = bind_clip_prompt(prompt, request(*assets), names())
        assert not RAW_TAG.search(out["sent_prompt"])


def test_prompt_without_tags_is_untouched_after_the_roster():
    out = bind_clip_prompt("Plain text.\nSecond line.", request("CHAR:C_ELISA_PRESENT"), names())
    assert out["sent_prompt"].endswith("\n\nPlain text.\nSecond line.")


def test_roster_n_matches_payload_position():
    req = request("CHAR:C_ELISA_PRESENT", "ITEM:I_SWORD")
    payload = ordered_references(
        req["startImage"]["imageUrl"],
        None,
        [r["imageRef"] for r in req["references"]],
        [r["assetId"] for r in req["references"]],
    )
    out = bind_clip_prompt("x", req, names())
    assert [r["n"] for r in out["roster"]] == list(range(1, len(payload) + 1))
    assert [r["assetId"] for r in out["roster"]] == [p.id for p in payload]
