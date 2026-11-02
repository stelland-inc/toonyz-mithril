"""Pure helpers of the series audit (#986). No Firestore."""

from scripts import audit_series as audit


def _p(pid, series=None, ptype=None, owner="u1"):
    return {"id": pid, "seriesId": series, "projectType": ptype, "ownerId": owner}


def test_missing_project_type_defaults_to_text_to_video():
    assert audit.project_type_of(_p("a")) == "text-to-video"
    assert audit.project_type_of(_p("a", ptype="manga-to-video")) == "manga-to-video"


def test_blank_series_id_counts_as_none():
    assert audit.series_id_of(_p("a", series="  ")) is None
    assert audit.series_id_of(_p("a", series=None)) is None
    assert audit.series_id_of(_p("a", series=" s1 ")) == "s1"


def test_classify_series_ids():
    projects = [_p("a", "s1"), _p("b", "s1"), _p("c", "typo"), _p("d")]
    docs = {"s1": {"projectType": "text-to-video"}, "old": {}, "s2": {"projectType": "text-to-video"}}
    cls = audit.classify_series_ids(projects, docs)
    assert cls.with_series == ["a", "b", "c"]
    assert cls.without_series == ["d"]
    assert cls.members == {"s1": ["a", "b"], "typo": ["c"]}
    assert cls.missing_doc == ["typo"]
    assert cls.untyped_docs == ["old"]
    assert cls.unused_docs == ["old", "s2"]


def test_type_mix_only_reports_mixed_series():
    projects = [
        _p("a", "s1", "text-to-video"),
        _p("b", "s1", "text-to-video-nsfw"),
        _p("c", "s2", "text-to-video"),
        _p("d", "s2"),  # default type, same as c
        _p("e"),
    ]
    assert audit.type_mix(projects) == {"s1": {"text-to-video", "text-to-video-nsfw"}}


def test_cross_owner_only_reports_shared_series():
    projects = [_p("a", "s1", owner="u1"), _p("b", "s1", owner="u2"), _p("c", "s2", owner="u1"),
                _p("d", "s2", owner="u1"), _p("e", "s3", owner=None), _p("f", "s3", owner="u1")]
    assert audit.cross_owner(projects) == {"s1": {"u1", "u2"}, "s3": {"", "u1"}}


def test_type_counts():
    projects = [_p("a"), _p("b", ptype="text-to-video"), _p("c", ptype="video-to-video")]
    assert audit.type_counts(projects) == {"text-to-video": 2, "video-to-video": 1}


def test_report_prints_counts_without_names(capsys):
    audit.report([_p("a", "s1"), _p("b")], {"s1": {"projectType": "text-to-video"}})
    out = capsys.readouterr().out
    assert "with     1 (50%)" in out
    assert "S6" in out
