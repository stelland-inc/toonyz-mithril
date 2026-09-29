"""Parity tests for the ID converter chunking logic.

`create_chunks` must stay byte-for-byte identical to the frontend
`createChunks` in src/components/Mithril/IdConverter/idConverterChunks.ts
(CHUNK_SIZE=20000, break on nearest preceding newline).
"""

from app.workers.handlers.id_converter_generation import CHUNK_SIZE, create_chunks


def _joined(chunks: list[dict]) -> str:
    return "".join(c["originalText"] for c in chunks)


def test_chunk_size_constant() -> None:
    assert CHUNK_SIZE == 20000


def test_empty_string() -> None:
    assert create_chunks("") == []


def test_short_text_single_chunk() -> None:
    text = "Hello, world.\nThis is short."
    chunks = create_chunks(text)
    assert len(chunks) == 1
    assert chunks[0] == {"originalIndex": 0, "originalText": text}


def test_no_newline_hard_split() -> None:
    # No newlines at all -> hard splits at exactly CHUNK_SIZE boundaries.
    text = "a" * (CHUNK_SIZE * 2 + 123)
    chunks = create_chunks(text)
    assert len(chunks) == 3
    assert len(chunks[0]["originalText"]) == CHUNK_SIZE
    assert len(chunks[1]["originalText"]) == CHUNK_SIZE
    assert len(chunks[2]["originalText"]) == 123
    # No text lost or duplicated, indices sequential.
    assert _joined(chunks) == text
    assert [c["originalIndex"] for c in chunks] == [0, 1, 2]


def test_breaks_at_newline_near_boundary() -> None:
    # A newline sits shortly before the 5000 boundary; the first chunk must end
    # right after that newline (inclusive), not at the hard 5000 cut.
    newline_pos = CHUNK_SIZE - 10  # index of "\n"
    text = ("a" * newline_pos) + "\n" + ("b" * (CHUNK_SIZE * 2))
    chunks = create_chunks(text)
    # First chunk ends at newline_pos + 1 (the "\n" is included).
    assert len(chunks[0]["originalText"]) == newline_pos + 1
    assert chunks[0]["originalText"].endswith("\n")
    # Second chunk starts with the "b" run.
    assert chunks[1]["originalText"].startswith("b")
    assert _joined(chunks) == text


def test_newline_exactly_at_boundary_is_included() -> None:
    # JS lastIndexOf allows a match starting AT `end`; a "\n" exactly at index
    # CHUNK_SIZE must be included in the first chunk (parity with rfind stop=end+1).
    text = ("a" * CHUNK_SIZE) + "\n" + ("b" * 50)
    chunks = create_chunks(text)
    # end starts as CHUNK_SIZE; newline at index CHUNK_SIZE is found -> end = CHUNK_SIZE + 1.
    assert len(chunks[0]["originalText"]) == CHUNK_SIZE + 1
    assert chunks[0]["originalText"].endswith("\n")
    assert _joined(chunks) == text


def test_no_preceding_newline_falls_back_to_hard_split() -> None:
    # Newline only at the very start (<= currentIndex) -> lastNewLine not > currentIndex,
    # so it must NOT break early; hard split at CHUNK_SIZE.
    text = "\n" + ("a" * (CHUNK_SIZE * 2))
    chunks = create_chunks(text)
    assert len(chunks[0]["originalText"]) == CHUNK_SIZE
    assert _joined(chunks) == text


def test_korean_text_parity() -> None:
    # BMP Korean text: len() over code points matches JS .length semantics here.
    text = ("가" * (CHUNK_SIZE - 5)) + "\n" + ("나" * 100)
    chunks = create_chunks(text)
    assert chunks[0]["originalText"].endswith("\n")
    assert len(chunks[0]["originalText"]) == CHUNK_SIZE - 4
    assert _joined(chunks) == text
