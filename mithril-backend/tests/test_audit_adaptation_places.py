"""Pure helpers of the part-start place audit (#970). No Firestore, no S3."""

from datetime import UTC, datetime
from pathlib import Path

from scripts import audit_adaptation_places as audit


def test_location_ids_keep_order_and_skip_other_prefixes():
    text = "C_SUWAN은 L_SUWAN_YARD에 있었다. I_KEY를 들고 L_TAESEOB_HOUSE로 갔다. L_SUWAN_YARD"
    assert audit.location_ids(text) == ["L_SUWAN_YARD", "L_TAESEOB_HOUSE", "L_SUWAN_YARD"]


def test_location_id_glued_to_a_particle():
    assert audit.location_ids("L_SUWAN_YARD까지 걸었다") == ["L_SUWAN_YARD"]


def test_first_place_ratio():
    assert audit.first_place_ratio("") is None
    assert audit.first_place_ratio("장소가 없다") is None
    assert audit.first_place_ratio("L_A_B 시작") == 0.0
    assert audit.first_place_ratio("C_X 만 있다") is None


def test_starts_without_place():
    body = "가" * 100
    assert audit.starts_without_place(body)  # no tag at all
    assert audit.starts_without_place(body + " L_HOME")  # tag far past the head
    assert not audit.starts_without_place("L_HOME " + body)
    assert not audit.starts_without_place("가" * 10 + " L_HOME " + "가" * 100)  # inside the first 15%


def test_last_place():
    assert audit.last_place("L_A 그리고 L_B 끝") == "L_B"
    assert audit.last_place("장소 없음") is None


def test_location_names_only_locations():
    glossary = [
        {"type": "LOCATION", "name": "수완의 집 마당", "variants": [{"id": "L_SUWAN_YARD"}]},
        {"type": "location", "name": "태섭의 집", "id": "L_TAESEOB_HOUSE"},
        {"type": "CHARACTER", "name": "수완", "variants": [{"id": "C_SUWAN"}]},
        "bad entry",
    ]
    assert audit.location_names(glossary) == {"L_SUWAN_YARD": "수완의 집 마당", "L_TAESEOB_HOUSE": "태섭의 집"}
    assert audit.location_names(None) == {}


def test_evaluate_parts_repro_shape():
    part1 = "가" * 50 + " L_SUWAN_YARD " + "나" * 20
    part2 = "다" * 150 + " L_TAESEOB_HOUSE"
    rows = audit.evaluate_parts([part1, part2])
    assert len(rows) == 1
    assert rows[0].index == 1
    assert rows[0].starts_without_place
    assert rows[0].has_carry
    assert rows[0].carried == "L_SUWAN_YARD"


def test_evaluate_parts_no_carry_when_previous_part_has_no_tag():
    rows = audit.evaluate_parts(["장소 없음", "L_HOME 시작"])
    assert not rows[0].starts_without_place
    assert not rows[0].has_carry
    assert rows[0].carried is None


def test_evaluate_parts_single_part_has_no_rows():
    assert audit.evaluate_parts(["L_A"]) == []


def test_split_has_no_places():
    assert audit.split_has_no_places(["가", "나"])
    assert not audit.split_has_no_places(["가", "L_A 나"])


def test_sample_is_deterministic_and_ordered():
    items = list(range(100))
    a = audit.sample(items, 10)
    assert a == audit.sample(items, 10)
    assert a == sorted(a)
    assert len(a) == 10
    assert audit.sample([1, 2], 10) == [1, 2]


def test_tag_context_keeps_neighbouring_sentences():
    text = "첫 문장이다. 둘째 문장이다. 그는 L_HOME에 들어갔다. 다음 문장이다. 마지막 문장이다."
    start = text.index("L_HOME")
    context = audit.tag_context(text, start, start + len("L_HOME"))
    assert "둘째 문장이다." in context
    assert "L_HOME에 들어갔다." in context
    assert "다음 문장이다." in context
    assert "첫 문장이다." not in context
    assert "마지막" not in context


def test_tag_context_at_text_edges():
    assert audit.tag_context("L_HOME", 0, 6) == "L_HOME"


def test_tag_occurrences_offsets():
    text = "가 L_A 나 C_B 다 L_C"
    found = audit.tag_occurrences(text)
    assert [t for t, _, _ in found] == ["L_A", "L_C"]
    assert all(text[s:e] == t for t, s, e in found)


def test_clip_backgrounds_skips_empty_and_malformed():
    scenes = [
        {"clips": [{"backgroundContext": " 마당 "}, {"backgroundContext": ""}, "x", {"action": "a"}]},
        "bad scene",
        {"clips": [{"backgroundContext": "주방"}]},
    ]
    assert audit.clip_backgrounds(scenes) == [(0, 0, "마당"), (1, 0, "주방")]
    assert audit.clip_backgrounds(None) == []


def test_wall_clock_seconds():
    t0 = datetime(2026, 10, 22, 10, 0, tzinfo=UTC)
    t1 = datetime(2026, 10, 22, 10, 2, 30, tzinfo=UTC)
    assert audit.wall_clock_seconds(t0, t1) == 150
    assert audit.wall_clock_seconds(None, t1) is None
    assert audit.wall_clock_seconds(t1, t0) is None


def test_is_inside_repo(tmp_path):
    assert audit.is_inside_repo(audit.REPO_ROOT / "scratch")
    assert not audit.is_inside_repo(Path(tmp_path))
