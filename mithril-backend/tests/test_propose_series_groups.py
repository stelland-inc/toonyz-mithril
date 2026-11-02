"""Pure helpers of the series proposal script (#986). No Firestore."""

from pathlib import Path

from scripts import propose_series_groups as prop


def _p(pid, names, owner="u1", ptype="text-to-video", series=None, name=None):
    return {"id": pid, "ownerId": owner, "projectType": ptype, "seriesId": series,
            "names": set(names), "name": name or pid}


def test_character_names_only_characters_normalized():
    glossary = [
        {"type": "CHARACTER", "name": " 수완 "},
        {"type": "character", "name": "태섭"},
        {"type": "LOCATION", "name": "마당"},
        {"type": "CHARACTER", "name": ""},
        "junk",
    ]
    assert prop.character_names(glossary) == {"수완", "태섭"}
    assert prop.character_names(None) == set()


def test_two_shared_names_make_a_group():
    groups = prop.group_projects([_p("a", "XYZ"), _p("b", "XYQ"), _p("c", "Q")])
    assert len(groups) == 1
    assert groups[0]["project_ids"] == ["a", "b"]
    assert groups[0]["shared_names"] == ["X", "Y"]


def test_one_shared_name_is_not_enough():
    assert prop.group_projects([_p("a", ["x", "y"]), _p("b", ["x", "z"])]) == []


def test_grouping_is_transitive():
    groups = prop.group_projects([_p("a", ["1", "2"]), _p("b", ["2", "3", "1"]), _p("c", ["3", "2"])])
    assert [g["project_ids"] for g in groups] == [["a", "b", "c"]]


def test_never_groups_across_owner_or_type():
    same = ["x", "y"]
    projects = [_p("a", same), _p("b", same, owner="u2"), _p("c", same, ptype="text-to-video-nsfw")]
    assert prop.group_projects(projects) == []


def test_projects_with_a_series_are_left_alone():
    same = ["x", "y"]
    assert prop.group_projects([_p("a", same, series="s1"), _p("b", same)]) == []


def test_missing_type_counts_as_text_to_video():
    same = ["x", "y"]
    projects = [_p("a", same, ptype=None), _p("b", same)]
    assert len(prop.group_projects(projects)) == 1


def test_legacy_type_single_or_split():
    assert prop.propose_legacy_type(["text-to-video", "text-to-video"]) == "text-to-video"
    assert prop.propose_legacy_type(["text-to-video", "text-to-video-nsfw"]) == "split"


def test_legacy_proposals_split_on_mixed_owner_and_skip_typed_docs():
    projects = [
        _p("a", [], series="old"), _p("b", [], series="old", owner="u2"),
        _p("c", [], series="typed"), _p("d", [], series="gone"),
    ]
    docs = {"old": {"name": "Old"}, "typed": {"projectType": "text-to-video"}}
    rows = prop.legacy_proposals(projects, docs)
    assert [r["series_id"] for r in rows] == ["old"]
    assert rows[0]["owner_id"] == "split"
    assert rows[0]["project_type"] == "text-to-video"


def test_file_name_hint():
    assert prop.file_name_hint(["My Novel 1", "My Novel 2"]) == "My Novel"
    assert prop.file_name_hint(["Alpha", "Beta"]) == ""
    assert prop.file_name_hint(["Only"]) == ""


def test_build_rows_starts_unapproved_with_ids():
    same = ["x", "y"]
    rows = prop.build_rows([_p("a", same), _p("b", same)], {})
    assert rows[0]["proposal_id"] == "P001"
    assert rows[0]["approved"] == ""
    assert rows[0]["project_ids"] == "a|b"
    assert list(rows[0]) == prop.COLUMNS


def _row(**kw):
    base = {"proposal_id": "P001", "series_id": "", "owner_id": "u1", "project_type": "text-to-video",
            "project_ids": "a|b", "series_name": "Novel", "approved": "yes"}
    return {**base, **kw}


def test_apply_ignores_unapproved_rows():
    assert prop.plan_apply([_row(approved="")], {"a": None, "b": None}, {}) == []


def test_apply_creates_for_free_projects():
    acts = prop.plan_apply([_row()], {"a": None, "b": None}, {})
    assert acts[0]["action"] == "create"
    assert acts[0]["project_ids"] == ["a", "b"]


def test_apply_skips_projects_that_gained_a_series():
    acts = prop.plan_apply([_row()], {"a": "s9", "b": None}, {})
    assert acts == [{"action": "skip", "proposal_id": "P001", "reason": "fewer than 2 projects still free"}]


def test_apply_keeps_free_ones_when_group_of_three_partly_taken():
    acts = prop.plan_apply([_row(project_ids="a|b|c")], {"a": "s9", "b": None, "c": None}, {})
    assert acts[0]["project_ids"] == ["b", "c"]


def test_apply_skips_blank_name_and_undecided_split():
    cur = {"a": None, "b": None}
    assert prop.plan_apply([_row(series_name="")], cur, {})[0]["action"] == "skip"
    assert prop.plan_apply([_row(project_type="split")], cur, {})[0]["action"] == "skip"
    assert prop.plan_apply([_row(owner_id="split")], cur, {})[0]["action"] == "skip"


def test_apply_types_legacy_doc_once():
    row = _row(series_id="old", series_name="")
    assert prop.plan_apply([row], {}, {"old": {}})[0]["action"] == "type"
    assert prop.plan_apply([row], {}, {"old": {"projectType": "text-to-video"}})[0]["action"] == "skip"
    assert prop.plan_apply([row], {}, {})[0]["action"] == "skip"


def test_refuses_path_inside_repo():
    assert prop.is_inside_repo(Path(prop.REPO_ROOT) / "tmp" / "x")
    assert not prop.is_inside_repo(Path(prop.REPO_ROOT).parent.parent / "outside")
