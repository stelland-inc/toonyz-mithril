"""#886: RAG example lookups must not mix Korean queries against the English-embedded
`mithril_examples` corpus. `_collection_for` is the namespacing decision; pure, no chroma
or network needed."""

from app.services.examples import _collection_for, COLLECTION


def test_english_text_stays_on_the_base_collection() -> None:
    assert _collection_for("fantasy a hero draws a sword in the courtyard") == COLLECTION


def test_korean_text_routes_to_the_ko_collection() -> None:
    assert _collection_for("판타지 그는 마당에서 검을 뽑는다") == f"{COLLECTION}_ko"


def test_mixed_text_with_any_hangul_routes_to_ko() -> None:
    assert _collection_for("fantasy 그는 검을 뽑는다") == f"{COLLECTION}_ko"
