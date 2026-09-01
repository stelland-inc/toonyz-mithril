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
        return self._subcollections[name]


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
    def __init__(self, characters: _FakeCollection) -> None:
        self._series_doc = _FakeDocRef("series", None, {"characters": characters})

    def collection(self, name: str) -> "_FakeCollection":
        assert name == "characterMasters"

        class _Root:
            def __init__(self, series_doc: _FakeDocRef) -> None:
                self._series_doc = series_doc

            def document(self, series_id: str) -> _FakeDocRef:
                return self._series_doc

        return _Root(self._series_doc)


def _build_db(masters: dict[str, dict], overrides: dict[str, dict[str, dict]]) -> _FakeDb:
    """`overrides` maps character_id -> {project_id: attribute_dict}."""
    character_docs: dict[str, _FakeDocRef] = {}
    for character_id, master_data in masters.items():
        override_docs = {
            project_id: _FakeDocRef(project_id, override_data)
            for project_id, override_data in overrides.get(character_id, {}).items()
        }
        character_docs[character_id] = _FakeDocRef(
            character_id, master_data, {"episodeOverrides": _FakeCollection(override_docs)}
        )
    return _FakeDb(_FakeCollection(character_docs))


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
