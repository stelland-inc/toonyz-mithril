"""Character canon loader (#828, Gap 3 canon slice 2/5) — no caller yet."""

import pytest

from app.workers.handlers import character_canon as cc


class _FakeSnapshot:
    def __init__(self, doc_id: str, data: dict | None) -> None:
        self.id = doc_id
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return self._data


class _FakeDocRef:
    def __init__(self, doc_id: str, data: dict | None, subcollections: dict | None = None) -> None:
        self._doc_id = doc_id
        self._data = data
        self._subcollections = subcollections or {}

    async def get(self) -> _FakeSnapshot:
        return _FakeSnapshot(self._doc_id, self._data)

    def collection(self, name: str) -> "_FakeCollection":
        # Firestore subcollections exist independently of the parent document, so a
        # doc absent from the fixture still has a (empty) subcollection rather than
        # raising -- mirrors a project with no idConverter data.
        return self._subcollections.get(name, _FakeCollection({}))


class _FakeCollection:
    def __init__(self, docs: dict[str, _FakeDocRef]) -> None:
        self._docs = docs

    def document(self, doc_id: str) -> _FakeDocRef:
        # Firestore rejects an empty path segment with 400 InvalidArgument. The
        # fake mirrors that, so code that would build `.../episodeOverrides/`
        # against the real store fails here instead of passing against a
        # forgiving fake (which is how that bug reached production code once).
        if not doc_id:
            raise ValueError("document id must be non-empty")
        if doc_id in self._docs:
            return self._docs[doc_id]
        return _FakeDocRef(doc_id, None)

    async def get(self) -> list[_FakeSnapshot]:
        return [_FakeSnapshot(doc_id, ref._data) for doc_id, ref in self._docs.items()]


class _FakeDb:
    def __init__(self, characters: _FakeCollection, glossary_docs: dict[str, _FakeDocRef]) -> None:
        self._series_doc = _FakeDocRef("series", None, {"characters": characters})
        self._projects_root = _FakeCollection(glossary_docs)

    def collection(self, name: str) -> "_FakeCollection":
        assert name in ("characterMasters", "projects")

        if name == "projects":
            return self._projects_root

        class _Root:
            def __init__(self, series_doc: _FakeDocRef) -> None:
                self._series_doc = series_doc

            def document(self, series_id: str) -> _FakeDocRef:
                return self._series_doc

        return _Root(self._series_doc)


def _build_db(
    masters: dict[str, dict],
    overrides: dict[str, dict[str, dict]],
    glossary: dict[str, list[dict]] | None = None,
) -> _FakeDb:
    """`overrides` maps character_id -> {project_id: attribute_dict}.

    `glossary` maps project_id -> the `glossary` list stored at
    `projects/{id}/idConverter/data`.
    """
    character_docs: dict[str, _FakeDocRef] = {}
    for character_id, master_data in masters.items():
        override_docs = {
            project_id: _FakeDocRef(project_id, override_data)
            for project_id, override_data in overrides.get(character_id, {}).items()
        }
        character_docs[character_id] = _FakeDocRef(
            character_id, master_data, {"episodeOverrides": _FakeCollection(override_docs)}
        )

    project_docs: dict[str, _FakeDocRef] = {}
    for project_id, glossary_entries in (glossary or {}).items():
        id_converter_data = _FakeDocRef("data", {"glossary": glossary_entries})
        id_converter_collection = _FakeCollection({"data": id_converter_data})
        project_docs[project_id] = _FakeDocRef(
            project_id, {}, {"idConverter": id_converter_collection}
        )

    return _FakeDb(_FakeCollection(character_docs), project_docs)


# ---------------------------------------------------------------------------
# load_character_canon — fail-open contract
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_returns_none_when_gate_is_off(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", False)
    assert await cc.load_character_canon("series-1", "project-1", "[TEST]") is None


@pytest.mark.asyncio
async def test_returns_none_when_series_id_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    assert await cc.load_character_canon(None, "project-1", "[TEST]") is None


@pytest.mark.asyncio
async def test_returns_none_when_no_masters_exist(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    monkeypatch.setattr(cc, "get_db", lambda: _build_db({}, {}))
    assert await cc.load_character_canon("series-1", "project-1", "[TEST]") is None


@pytest.mark.asyncio
async def test_returns_none_and_swallows_firestore_error(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)

    def _raise():
        raise RuntimeError("firestore unavailable")

    monkeypatch.setattr(cc, "get_db", _raise)
    assert await cc.load_character_canon("series-1", "project-1", "[TEST]") is None


# ---------------------------------------------------------------------------
# load_character_canon — resolves masters ⊕ overrides
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolves_master_and_override_for_matching_project(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "LEON_PRESENT": {
            "id": "LEON_PRESENT",
            "name": "Leon",
            "role": "main",
            "summary": "A grizzled hitman.",
            "fixedAttributes": [
                {"category": "hair", "attributeName": "color", "value": "black"},
            ],
        },
    }
    overrides = {
        "LEON_PRESENT": {
            "project-1": {
                "attributes": [
                    {"category": "outfit", "attributeName": "coat", "value": "trench coat"},
                ],
            },
        },
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, overrides))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    assert canon["seriesId"] == "series-1"
    entry = canon["characters"]["LEON_PRESENT"]
    assert entry["characterName"] == "Leon"
    assert "hair / color: black" in entry["prompt"]
    assert "outfit / coat: trench coat" in entry["prompt"]


@pytest.mark.asyncio
async def test_omits_override_for_a_different_project(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"LEON_PRESENT": {"id": "LEON_PRESENT", "name": "Leon"}}
    overrides = {
        "LEON_PRESENT": {
            "some-other-project": {
                "attributes": [{"category": "outfit", "attributeName": "coat", "value": "trench coat"}],
            },
        },
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, overrides))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    assert "Episode deltas" not in canon["characters"]["LEON_PRESENT"]["prompt"]


@pytest.mark.asyncio
async def test_empty_project_id_resolves_master_only(monkeypatch) -> None:
    """An empty project_id must skip the override read, not attempt it.

    `.document("")` builds `.../episodeOverrides/` and Firestore rejects it with
    400 InvalidArgument. Found by running the loader against real Firestore
    (`scripts/inspect_character_canon.py`) -- the fakes accept an empty document
    id, so no unit test could have caught it. Fail-open swallowed the 400 and
    returned None, meaning a missing project id silently cost the *master* data
    too, rather than resolving master-only.
    """
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "LEON_PRESENT": {
            "id": "LEON_PRESENT",
            "name": "Leon",
            "fixedAttributes": [{"category": "hair", "attributeName": "color", "value": "black"}],
        },
    }

    # _FakeCollection.document rejects an empty id the way Firestore does, so an
    # attempted override read fails this test rather than passing silently.
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}))

    canon = await cc.load_character_canon("series-1", "", "[TEST]")

    assert canon is not None
    assert "hair / color: black" in canon["characters"]["LEON_PRESENT"]["prompt"]
    assert "Episode deltas" not in canon["characters"]["LEON_PRESENT"]["prompt"]


@pytest.mark.asyncio
async def test_malformed_attribute_row_does_not_escape_the_loader(monkeypatch) -> None:
    """Fail-open covers malformed documents, not only unreachable ones.

    Masters are hand-authored in Excel and imported, so a stray non-dict entry
    in an attribute array is a realistic shape. Before the guard + widened try,
    this raised `AttributeError: 'str' object has no attribute 'get'` straight
    out of the loader — which would fail a Stage 05 job once #829 wires a caller.
    """
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "LEON_PRESENT": {
            "id": "LEON_PRESENT",
            "name": "Leon",
            "fixedAttributes": ["black hair", {"category": "eye", "attributeName": "color", "value": "green"}],
        },
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    # The malformed row is skipped; the well-formed one still resolves.
    assert "eye / color: green" in canon["characters"]["LEON_PRESENT"]["prompt"]
    assert "black hair" not in canon["characters"]["LEON_PRESENT"]["prompt"]


@pytest.mark.asyncio
async def test_tolerates_snake_case_fixed_attributes(monkeypatch) -> None:
    # The xlsx import path and the labeling patch path disagree on casing.
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "MIRA": {
            "id": "MIRA",
            "name": "Mira",
            "fixed_attributes": [{"category": "eye", "attribute_name": "color", "value": "green"}],
        },
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    assert "eye / color: green" in canon["characters"]["MIRA"]["prompt"]


# ---------------------------------------------------------------------------
# resolve_character_prompt — equivalence with the frontend's
# resolveForModel(..., 'text') / assembleCharacterPrompt output shape
# (characterPromptAssembly.ts:46-61)
# ---------------------------------------------------------------------------


def test_resolve_character_prompt_matches_frontend_text_target_shape() -> None:
    master = {
        "id": "LEON_PRESENT",
        "name": "Leon",
        "role": "main",
        "summary": "A grizzled hitman.",
        "fixedAttributes": [
            {"category": "hair", "attributeName": "color", "value": "black"},
            {"category": "build", "attributeName": "build", "value": "lean"},
        ],
    }
    override = {
        "attributes": [
            {"category": "outfit", "attributeName": "coat", "value": "trench coat"},
        ],
    }

    prompt = cc.resolve_character_prompt(master, override)

    assert prompt == "\n".join(
        [
            "Character: LEON_PRESENT / Leon",
            "Role: main",
            "Summary: A grizzled hitman.",
            "Fixed master appearance:",
            "- hair / color: black",
            "- build: lean",
            "Episode deltas:",
            "- outfit / coat: trench coat",
        ]
    )


def test_resolve_character_prompt_omits_empty_sections() -> None:
    master = {"id": "LEON_PRESENT", "name": "Leon"}
    assert cc.resolve_character_prompt(master, None) == "Character: LEON_PRESENT / Leon"
    assert cc.resolve_character_prompt(master, {}) == "Character: LEON_PRESENT / Leon"


# ---------------------------------------------------------------------------
# resolve_characters_featured -- token -> glossary name -> master join (#834)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolves_glossary_token_to_master_by_exact_name(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"C001": {"id": "C001", "name": "엘리사"}}
    glossary = {
        "project-1": [
            {
                "name": "엘리사",
                "type": "CHARACTER",
                "variants": [{"id": "C_ELISA_PRESENT"}, {"id": "C_ELISA_CRUEL_ADULT"}],
            }
        ]
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}, glossary))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")
    assert canon["tokenNames"] == {
        "C_ELISA_PRESENT": "엘리사",
        "C_ELISA_CRUEL_ADULT": "엘리사",
    }

    # Both variants are the same person, so both resolve to C001 — and the pair
    # collapses to a single entry (`test_two_variants_of_one_character_resolve_once`).
    # Asserted one token at a time here so this test covers the *join*, not the dedup.
    for token in ("C_ELISA_PRESENT", "C_ELISA_CRUEL_ADULT"):
        assert [r["characterId"] for r in cc.resolve_characters_featured(canon, [token])] == ["C001"]


@pytest.mark.asyncio
async def test_resolves_glossary_token_by_containment_when_master_has_surname(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"C001": {"id": "C001", "name": "엘리사 오베른"}}
    glossary = {"project-1": [{"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "C_ELISA_PRESENT"}]}]}
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}, glossary))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")
    resolved = cc.resolve_characters_featured(canon, ["C_ELISA_PRESENT"])
    assert [r["characterId"] for r in resolved] == ["C001"]


@pytest.mark.asyncio
async def test_ambiguous_containment_match_is_refused_not_resolved(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "C001": {"id": "C001", "name": "엘리사 오베른"},
        "C002": {"id": "C002", "name": "엘리사 카이든"},
    }
    glossary = {"project-1": [{"name": "엘리사", "type": "CHARACTER", "variants": [{"id": "C_ELISA_X"}]}]}
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}, glossary))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")
    resolved = cc.resolve_characters_featured(canon, ["C_ELISA_X"])
    assert resolved == []


@pytest.mark.asyncio
async def test_no_glossary_falls_back_to_master_only_without_raising(monkeypatch) -> None:
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"C001": {"id": "C001", "name": "엘리사"}}
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")
    assert canon["tokenNames"] == {}
    # A plain name (no glossary token layer) still resolves directly.
    resolved = cc.resolve_characters_featured(canon, ["엘리사"])
    assert [r["characterId"] for r in resolved] == ["C001"]


def test_resolve_characters_featured_drops_empty_and_unmatched_entries() -> None:
    canon = {
        "characters": {"C001": {"characterId": "C001", "characterName": "Leon", "aliases": []}},
        "tokenNames": {},
    }
    resolved = cc.resolve_characters_featured(canon, ["", "Nobody", "Leon"])
    assert [r["characterId"] for r in resolved] == ["C001"]


# ---------------------------------------------------------------------------
# Regression: one bad layer must not cost all canon
#
# The outer `except` in `load_character_canon` is for the master read. Each of the
# three tests below drives a layer *above* it into failure and asserts the loader
# still returns the masters. All three would have returned None before the fix, and
# `a287ad05` had already shipped this same failure once for an empty project_id.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_null_attributes_on_an_override_does_not_drop_all_canon(monkeypatch) -> None:
    """`attributes: null` is a present-but-empty field, not an absent one.

    `.get("attributes", [])` returns None for it, iterating None raises, the outer
    handler swallows it, and one null field costs every character's canon.
    """
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"C001": {"id": "C001", "name": "Elisa", "role": "lead"}}
    db = _build_db(masters, {"C001": {"project-1": {"value": "placeholder"}}})
    override_doc = (
        db._series_doc._subcollections["characters"]
        ._docs["C001"]
        ._subcollections["episodeOverrides"]
        ._docs["project-1"]
    )
    override_doc._data = {"attributes": None}
    monkeypatch.setattr(cc, "get_db", lambda: db)

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    assert canon is not None, "a null attributes field dropped all canon"
    assert canon["characters"]["C001"]["episodeDeltas"] == []
    assert canon["characters"]["C001"]["role"] == "lead"


@pytest.mark.asyncio
async def test_glossary_read_error_degrades_to_master_only(monkeypatch) -> None:
    """The token layer is an enhancement; losing it must not lose the masters.

    Without the glossary a plain name still resolves — which is the whole point of
    degrading rather than failing.
    """
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {"C001": {"id": "C001", "name": "Elisa"}}
    db = _build_db(masters, {})

    class _UnreachableProjects:
        def document(self, *args):
            return self

        def collection(self, *args):
            return self

        async def get(self):
            raise RuntimeError("firestore unavailable")

    real_collection = db.collection

    def _collection(name: str):
        return _UnreachableProjects() if name == "projects" else real_collection(name)

    monkeypatch.setattr(db, "collection", _collection)
    monkeypatch.setattr(cc, "get_db", lambda: db)

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")

    assert canon is not None, "an unreachable glossary dropped all canon"
    assert canon["tokenNames"] == {}
    assert [r["characterId"] for r in cc.resolve_characters_featured(canon, ["Elisa"])] == ["C001"]


@pytest.mark.asyncio
async def test_two_variants_of_one_character_resolve_once(monkeypatch) -> None:
    """token -> master is many-to-one by design: both Elisa variants are `C001`.

    Undeduplicated, a scene naming both hands the consumer that character's canon
    twice, and #829 caps its block by `charactersFeatured` — so the duplicate
    silently doubles one character's share of the prompt.
    """
    monkeypatch.setattr(cc.settings, "character_canon_enabled", True)
    masters = {
        "C001": {"id": "C001", "name": "엘리사"},
        "C002": {"id": "C002", "name": "레온"},
    }
    glossary = {
        "project-1": [
            {
                "name": "엘리사",
                "type": "CHARACTER",
                "variants": [{"id": "C_ELISA_PRESENT"}, {"id": "C_ELISA_FIRST_LIFE"}],
            },
            {"name": "레온", "type": "CHARACTER", "variants": [{"id": "C_LEON_TEEN"}]},
        ]
    }
    monkeypatch.setattr(cc, "get_db", lambda: _build_db(masters, {}, glossary))

    canon = await cc.load_character_canon("series-1", "project-1", "[TEST]")
    resolved = cc.resolve_characters_featured(
        canon, ["C_ELISA_PRESENT", "C_LEON_TEEN", "C_ELISA_FIRST_LIFE"]
    )

    # First mention wins, and the other characters keep their order.
    assert [r["characterId"] for r in resolved] == ["C001", "C002"]


def test_dedup_does_not_understate_the_logged_join_coverage(monkeypatch, caplog) -> None:
    """A duplicate is already counted once as exact/partial in the coverage
    denominator. Counting it again there would report 2/3 for a scene where every
    mention resolved."""
    canon = {
        "characters": {"C001": {"characterId": "C001", "characterName": "Elisa", "aliases": []}},
        "tokenNames": {"C_ELISA_PRESENT": "Elisa", "C_ELISA_FIRST_LIFE": "Elisa"},
    }
    with caplog.at_level("INFO"):
        resolved = cc.resolve_characters_featured(
            canon, ["C_ELISA_PRESENT", "C_ELISA_FIRST_LIFE"], "[TEST]"
        )

    assert [r["characterId"] for r in resolved] == ["C001"]
    assert "2/2 charactersFeatured resolved (100%)" in caplog.text
    assert "duplicate=1" in caplog.text


def test_entries_without_a_character_id_are_not_collapsed_into_one() -> None:
    """Dedup keys on `characterId`; a malformed entry missing it must degrade to
    'not deduplicated' rather than swallowing every such entry after the first."""
    canon = {
        "characters": {
            "a": {"characterName": "Elisa", "aliases": []},
            "b": {"characterName": "Leon", "aliases": []},
        },
        "tokenNames": {},
    }
    resolved = cc.resolve_characters_featured(canon, ["Elisa", "Leon"])
    assert [r["characterName"] for r in resolved] == ["Elisa", "Leon"]


# ---------------------------------------------------------------------------
# #836 -- timeline variants: scene-time context (A) + marked-fact annotation (C)
# ---------------------------------------------------------------------------


def test_strip_timeline_marker_splits_trailing_parenthetical() -> None:
    assert cc._strip_timeline_marker("성격(회귀 전 성인 시점, 회상)") == (
        "성격", "회귀 전 성인 시점, 회상",
    )


def test_strip_timeline_marker_leaves_unmarked_text_alone() -> None:
    assert cc._strip_timeline_marker("hair color") == ("hair color", "")


@pytest.mark.parametrize(
    "label",
    [
        "정치적 수완(고급)",            # a grade
        "리더십(부하 대우)",            # a scope
        "희생적 결단력(자신을 미끼로)",  # a manner
        "유머/상상력(신규 발견)",        # a PD authoring note
        "감정 표현이 적은 성격(재확인)",  # a PD authoring note
        "결단력(신뢰 선언)",            # an event
    ],
)
def test_strip_timeline_marker_ignores_parentheticals_that_are_not_times(label: str) -> None:
    """19 of 59 live `this-life` labels end in `(...)`; only 11 name a time. The
    other 8 are grades, scopes and notes-to-self, and prefixing a fact with
    `[재확인]` tells the model it is conditional on a scope that is not one."""
    assert cc._strip_timeline_marker(label) == (label, "")


@pytest.mark.parametrize(
    "label,expected_marker",
    [
        ("성격(회귀 전 성인 시점, 회상)", "회귀 전 성인 시점, 회상"),
        ("가치관 변화(회귀 후)", "회귀 후"),
        ("얼굴형(회귀 후 현재 시점)", "회귀 후 현재 시점"),
        ("성격(회귀 전, 26~32세 시점 회상)", "회귀 전, 26~32세 시점 회상"),
        ("모습(첫 번째 생)", "첫 번째 생"),
        ("키(19세)", "19세"),  # an age alone is a time; bare `세` is not
    ],
)
def test_strip_timeline_marker_accepts_real_timeline_phrasings(
    label: str, expected_marker: str
) -> None:
    assert cc._strip_timeline_marker(label)[1] == expected_marker
