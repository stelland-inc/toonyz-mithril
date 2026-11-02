"""Classification logic of scripts/audit_frame_references.py (#967)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from audit_frame_references import (  # noqa: E402
    Sheet,
    character_base_key,
    classify_references,
    evaluate_job_refs,
    _ts,
    find_adapted_clip,
)

ELISA = Sheet("C_ELISA_PRESENT", "C_ELISA_PRESENT: the protagonist", "https://cdn/elisa.png")
HAN = Sheet("C_한세훈_ADULT", "한세훈", "https://cdn/han.png")


def job(prompt="", urls=(), labels=(), error=""):
    return {"prompt": prompt, "reference_urls": list(urls), "reference_labels": list(labels),
            "error_message": error}


def clip(*ids, focus=None):
    return {"charactersFeatured": list(ids), **({"focusCharacter": focus} if focus else {})}


def test_base_key_drops_state_tags():
    assert character_base_key("C_설용호_ADULT_BEFORE_REGRESSION") == "설용호"
    assert character_base_key("C_SEOLYONGHO_BEFORE_ADULT") == "SEOLYONGHO"
    assert character_base_key("I_PHONE") is None


def test_classify_roles():
    urls = ["https://cdn/elisa.png", "https://cdn/bg.png", "https://cdn/f1.png", "https://cdn/x.png"]
    labels = ["Character: Elisa", "Background: Throne", "", ""]
    roles = classify_references(urls, labels, [ELISA], {"https://cdn/f1.png"})
    assert roles == ["sheet", "background", "earlier_frame", "other"]


def test_cache_buster_query_does_not_hide_a_sheet():
    r = evaluate_job_refs(job("C_ELISA_PRESENT", ["https://cdn/elisa.png?t=123"], ["Character: Elisa"]),
                          [ELISA], set(), None)
    assert r.roles["sheet"] == 1 and r.misses == []


def test_sheet_sent_is_not_a_miss():
    r = evaluate_job_refs(job("C_ELISA_PRESENT stands", ["https://cdn/elisa.png"], ["Character: Elisa"]),
                          [ELISA], set(), clip("C_ELISA_PRESENT"))
    assert r.expected == 1 and r.misses == []


def test_prompt_token_without_sheet_attached_is_token_variant_miss():
    r = evaluate_job_refs(job("C_ELISA_FUTURE stands"), [ELISA], set(), None)
    assert [(m.sheet_id, m.cause) for m in r.misses] == [("C_ELISA_PRESENT", "token_variant_miss")]
    assert r.joined is False


def test_roster_only_character_is_plain_name_miss():
    r = evaluate_job_refs(job("Elisa stands at the window"), [ELISA], set(), clip("C_ELISA_PRESENT"))
    assert [(m.sheet_id, m.cause) for m in r.misses] == [("C_ELISA_PRESENT", "plain_name")]
    assert r.joined is True


def test_character_without_sheet_is_not_an_attachment_miss():
    r = evaluate_job_refs(job("C_ELISA_PRESENT"), [HAN], set(), clip("C_ELISA_PRESENT"))
    assert r.expected == 0 and r.misses == []


def test_prompt_and_roster_count_one_character_once():
    r = evaluate_job_refs(job("C_ELISA_PRESENT"), [ELISA], set(), clip("C_ELISA_PRESENT"))
    assert r.expected == 1 and len(r.misses) == 1


def test_over_cap_and_too_many_error():
    urls = [f"https://cdn/{i}.png" for i in range(11)]
    r = evaluate_job_refs(job(urls=urls, error="Too many reference images (max 10)"), [], set(), None)
    assert r.over_cap and r.too_many_error and r.total == 11


def test_label_without_sheet_token_is_counted():
    r = evaluate_job_refs(job(urls=["https://cdn/elisa.png"], labels=["Character: Elisa"]), [ELISA], set(), None)
    assert r.sheet_refs == 1 and r.sheet_labels_off_token == 1
    r = evaluate_job_refs(job(urls=["https://cdn/elisa.png"], labels=["C_ELISA_PRESENT (Elisa)"]), [ELISA], set(), None)
    assert r.sheet_labels_off_token == 0


def test_plain_name_roster_entries_are_ignored():
    # clip_roster keeps glossary IDs only (pre-#954 clips hold plain names)
    r = evaluate_job_refs(job("Elisa"), [ELISA], set(), clip("Elisa"))
    assert r.misses == []


def test_find_adapted_clip_by_position():
    parts = {0: [{"clips": [{"id": "a"}]}, {"clips": [{"id": "b"}, {"id": "c"}]}]}
    frame = {"partIndex": 0, "sceneIndex": 1, "clipIndex": 1}
    assert find_adapted_clip(parts, frame, {}) == {"id": "c"}
    assert find_adapted_clip(parts, {"partIndex": 1, "sceneIndex": 0, "clipIndex": 0}, {}) is None
    assert find_adapted_clip(parts, {"sceneIndex": 5, "clipIndex": 0}, {}) is None
    # no frame doc: fall back to the job's own indexes
    assert find_adapted_clip(parts, None, {"scene_index": 0, "clip_index": 0}) == {"id": "a"}


def test_ts_parses_iso_strings():
    assert _ts("2026-10-01T12:00:00Z").year == 2026
    assert _ts("2026-10-01T12:00:00").tzinfo is not None
    assert _ts("garbage") is None and _ts(None) is None
