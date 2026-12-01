"""M1 U3, the downstream contract: what a stored binding means to the code that reads it (``binding_trust``).

A reader (U4, U5 or any later one) learns a binding's meaning from ``binding_trust`` only, never from the document's
existence nor from its ``status`` field. ``verified`` needs a whole, well-formed, verified binding of this writer and
schema for the project asked about, and ``BINDINGS_TRUSTED``, which stays off until the owner confirms on the deployed
projects that clients cannot write bindings, identities cannot be forged, and conversion artifacts come only from the
backend. Everything else is ``unknown``. The bindings here are written by U3 itself, from the fakes of
``tests/test_rc3_source_binding.py``.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_step3_text_context as tc
from app.services import rc3_source_binding as sb
from tests.test_rc3_source_binding import PROJECT, chunk_key, fresh_pool, world  # noqa: F401

BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "src"


async def stored(monkeypatch, **kwargs: Any) -> dict[str, Any]:
    """The binding U3 stores for a world, exactly as Firestore holds it (``writtenAt`` included)."""
    w = world(monkeypatch, **kwargs)
    assert await w.bind() == sb.WRITTEN
    return copy.deepcopy(w.stored())


@pytest.fixture
def trusted(monkeypatch):
    monkeypatch.setattr(sb, "BINDINGS_TRUSTED", True)


def test_the_contract_is_off_and_its_words_are_fixed():
    assert sb.BINDINGS_TRUSTED is False
    assert (sb.TRUSTED, sb.UNKNOWN) == ("verified", "unknown")


@pytest.mark.asyncio
async def test_while_bindings_cannot_be_trusted_every_binding_is_unknown(monkeypatch):
    verified = await stored(monkeypatch)
    assert verified["status"] == tc.VERIFIED  # a real verified binding, and still unknown
    for document in (verified, {k: v for k, v in verified.items() if k != "writtenAt"}, None, {}):
        assert sb.binding_trust(document, project_id=PROJECT) == sb.UNKNOWN


@pytest.mark.asyncio
async def test_once_trusted_a_whole_verified_binding_of_this_project_is_verified(monkeypatch, trusted):
    verified = await stored(monkeypatch)
    assert sb.binding_trust(verified, project_id=PROJECT) == sb.TRUSTED
    without_time = {k: v for k, v in verified.items() if k != "writtenAt"}
    assert sb.binding_trust(without_time, project_id=PROJECT) == sb.TRUSTED


@pytest.mark.asyncio
async def test_once_trusted_a_chapters_binding_is_verified_too(monkeypatch, trusted):
    from tests.test_rc3_step3_text_context import WORDS, tag

    one = "나린은 웃었다.\n그녀는 걸었다.\n"
    tagged, spans = tag(one, WORDS)
    verified = await stored(monkeypatch, chapters=[("c1", one, spans)], text=tagged)
    assert verified["origin"]["kind"] == tc.CHAPTERS
    assert sb.binding_trust(verified, project_id=PROJECT) == sb.TRUSTED


@pytest.mark.asyncio
async def test_once_trusted_a_one_paragraph_binding_is_verified(monkeypatch, trusted):
    from tests.test_rc3_step3_text_context import WORDS, tag

    original = "나린은 웃었다."
    _, spans = tag(original, WORDS)
    verified = await stored(monkeypatch, original=original, spans=spans)
    assert verified["status"] == tc.VERIFIED and verified["paragraphs"] == 1
    assert sb.binding_trust(verified, project_id=PROJECT) == sb.TRUSTED


@pytest.mark.asyncio
@pytest.mark.parametrize("refusal", ["report_missing", "repair_mode", "too_large"])
async def test_once_trusted_what_u3_writes_as_a_refusal_is_unknown(monkeypatch, trusted, refusal):
    if refusal == "report_missing":
        w = world(monkeypatch)
        del w.s3.objects[chunk_key(2).rsplit(".", 1)[0] + ".tags.json"]
    elif refusal == "repair_mode":
        w = world(monkeypatch, mode="repair")
    else:
        w = world(monkeypatch)
        monkeypatch.setattr(sb, "MAX_BYTES", 10)
    assert await w.bind() == sb.WRITTEN
    document = w.stored()
    assert document["status"] == tc.UNVERIFIED
    assert sb.binding_trust(document, project_id=PROJECT) == sb.UNKNOWN


def _set(path: str, value: Any):
    def change(document: dict[str, Any]) -> None:
        *parents, last = path.split(".")
        target = document
        for key in parents:
            target = target[key]
        target[last] = value
    return change


def _drop(path: str):
    def change(document: dict[str, Any]) -> None:
        *parents, last = path.split(".")
        target = document
        for key in parents:
            target = target[key]
        del target[last]
    return change


TAMPERED = {
    "status unverified": _set("status", tc.UNVERIFIED),
    "status missing": _drop("status"),
    "a reason": _set("reason", "PART_NOT_FOUND"),
    "another writer": _set("writer", "browser"),
    "no writer": _drop("writer"),
    "another schema": _set("schema", "rc3.source.binding.v2"),
    "no schema": _drop("schema"),
    "context changed": _set("context", "tx-l-" + "0" * 64 + "-" + PROJECT),
    "no context": _drop("context"),
    "split unknown": _set("split", "paragraph"),
    "digest not hex": _set("digest", "x" * 64),
    "digest missing": _drop("digest"),
    "no conversion": _drop("conversion"),
    "conversion not a map": _set("conversion", "conv-1"),
    "conversion in repair mode": _set("conversion.mode", tc.REPAIR),
    "conversion without a mode": _drop("conversion.mode"),
    "conversion job empty": _set("conversion.jobId", ""),
    "conversion job not text": _set("conversion.jobId", 7),
    "conversion job missing": _drop("conversion.jobId"),
    "no paragraphs": _set("paragraphs", 0),
    "paragraphs as text": _set("paragraphs", "88"),
    "paragraphs as true": _set("paragraphs", True),
    "fingerprints short": lambda d: d["fingerprints"].pop(),
    "fingerprints not a list": _set("fingerprints", "x"),
    "fingerprints as text of the right length": lambda d: d.__setitem__("fingerprints", "x" * d["paragraphs"]),
    "no paragraphs and no fingerprints": lambda d: d.update(paragraphs=0, fingerprints=[]),
    "map not a list": _set("map", {}),
    "map missing": _drop("map"),
    "origin missing": _drop("origin"),
    "origin of another kind": _set("origin.kind", "url"),
    "tagged missing": _drop("tagged"),
    "tagged digest bad": _set("tagged.digest", "0" * 63),
    "tagged digest missing": _drop("tagged.digest"),
    "no tagged chunks": _set("tagged.chunks", 0),
    "tagged chunks as text": _set("tagged.chunks", "3"),
    "tagged chunks as true": _set("tagged.chunks", True),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", sorted(TAMPERED))
async def test_once_trusted_anything_but_a_whole_verified_binding_is_unknown(monkeypatch, trusted, change):
    document = await stored(monkeypatch)
    TAMPERED[change](document)
    assert sb.binding_trust(document, project_id=PROJECT) == sb.UNKNOWN


@pytest.mark.asyncio
@pytest.mark.parametrize("document", [None, [], "verified", 1, {}, {"status": "verified"},
                                      {"status": "verified", "schema": tc.SCHEMA, "writer": sb.WRITER}],
                         ids=["missing", "a list", "a string", "a number", "empty", "a status alone", "a header alone"])
async def test_once_trusted_a_document_existing_is_never_verification(trusted, document):
    assert sb.binding_trust(document, project_id=PROJECT) == sb.UNKNOWN


@pytest.mark.asyncio
@pytest.mark.parametrize("project", ["p2", "", None, "p1/x", 1], ids=["another", "empty", "none", "a path", "a number"])
async def test_once_trusted_a_binding_asked_for_another_project_is_unknown(monkeypatch, trusted, project):
    document = await stored(monkeypatch)
    assert sb.binding_trust(document, project_id=project) == sb.UNKNOWN


def _code_lines(path: Path) -> list[str]:
    comment = re.compile(r"^\s*(#|//|\*|/\*)")
    return [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if not comment.match(line)]


MODULE = BACKEND / "app" / "services" / "rc3_source_binding.py"
FRONTEND_FILES = ("*.ts", "*.tsx", "*.js", "*.jsx", "*.mjs", "*.cjs")


def _touches_a_binding(lines: list[str]) -> bool:
    """Whether code reaches the binding's place in Firestore itself: by its name, through U3's own reference, or with
    U3's constants for it. Only U3's module may: a consumer asks ``read_binding``."""
    code = "\n".join(lines)
    if "textBinding" in code or "binding_ref" in code:
        return True
    uses_u3 = "rc3_source_binding" in code
    return uses_u3 and bool(re.search(r"\b(COLLECTION|DOCUMENT)\b", code))  # any use, a multi-line import included


def test_no_backend_code_touches_a_binding_but_u3():
    """A tripwire against accidents (not against someone set on hiding a read): code under ``app/`` and ``scripts/``,
    other than U3's own module, never names the binding sub-collection, never uses ``binding_ref`` and never uses U3's
    ``COLLECTION`` and ``DOCUMENT``. A consumer asks ``read_binding``, which applies the contract."""
    found = [str(path.relative_to(BACKEND)) for root in ("app", "scripts") if (BACKEND / root).is_dir()
             for path in sorted((BACKEND / root).rglob("*.py"))
             if path.resolve() != MODULE.resolve() and _touches_a_binding(_code_lines(path))]
    assert found == []


def test_no_frontend_code_touches_a_binding():
    """The frontend never reads bindings itself: a page asks a backend route, which applies the contract."""
    if not (FRONTEND.is_dir() and (FRONTEND.parent / "package.json").is_file() and FRONTEND.resolve() != BACKEND.resolve()):
        pytest.skip("the frontend tree is not here (the backend alone is mounted)")
    found = [str(path.relative_to(FRONTEND.parent)) for pattern in FRONTEND_FILES for path in sorted(FRONTEND.rglob(pattern))
             if "textBinding" in "\n".join(_code_lines(path))]
    assert found == []


@pytest.mark.parametrize("code,touches", [
    ('doc = db.document("projects/p/rc3Runs/r/textBinding/v1").get()', True),
    ("snapshot = await sb.binding_ref(db, project_id, run_id).get()", True),
    ("from app.services import rc3_source_binding as sb\nref = run.collection(sb.COLLECTION).document(sb.DOCUMENT)", True),
    ("from app.services import rc3_source_binding as sb\nq = db.collection_group(sb.COLLECTION)", True),
    ("from app.services.rc3_source_binding import COLLECTION, binding_trust", True),
    ("from app.services.rc3_source_binding import (\n    binding_trust,\n    COLLECTION,\n)", True),
    ("from app.services import rc3_source_binding as sb\nverdict = await sb.read_binding(db, p, r)", False),
    ("# keeps the result in the run's textBinding/v1 sub-document", False),
    ("COLLECTION = 'projects'  # another module's own constant", False),
], ids=["by name", "through binding_ref", "with U3's constants", "a collection group", "importing a constant",
        "importing a constant over several lines",
        "through the reader", "in a comment", "another module's constant"])
def test_the_tripwire_sees_a_reader_that_skips_the_contract(tmp_path, code, touches):
    path = tmp_path / "reader.py"
    path.write_text(code + "\n", encoding="utf-8")
    assert _touches_a_binding(_code_lines(path)) is touches


# --- the reader --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_read_binding_applies_the_contract_to_the_stored_binding(monkeypatch):
    w = world(monkeypatch)
    assert await w.bind() == sb.WRITTEN
    assert await sb.read_binding(w.db, PROJECT, w.job.id) == sb.UNKNOWN  # the gate is off
    monkeypatch.setattr(sb, "BINDINGS_TRUSTED", True)
    assert await sb.read_binding(w.db, PROJECT, w.job.id) == sb.TRUSTED
    assert await sb.read_binding(w.db, PROJECT, "another-run") == sb.UNKNOWN  # no binding there
    assert await sb.read_binding(w.db, "p2", w.job.id) == sb.UNKNOWN  # another project's path
    deeper = f"{w.job.id}/textBinding/v1/x/y"
    planted = f"projects/{PROJECT}/rc3Runs/{deeper}/textBinding/v1"  # a verified document where a slash would lead
    w.db.docs[planted] = copy.deepcopy(w.db.docs[f"projects/{PROJECT}/rc3Runs/{w.job.id}/textBinding/v1"])
    w.db.docs[f"projects/{PROJECT}/x/rc3Runs/r/textBinding/v1"] = copy.deepcopy(w.db.docs[planted])
    for project, run in ((PROJECT, deeper), (PROJECT, ""), (PROJECT, None), (f"{PROJECT}/x", "r")):
        assert await sb.read_binding(w.db, project, run) == sb.UNKNOWN  # never a path built from a slash or nothing


@pytest.mark.asyncio
async def test_read_binding_counts_an_error_as_unknown_and_lets_cancellation_through(monkeypatch, caplog):
    import asyncio

    monkeypatch.setattr(sb, "BINDINGS_TRUSTED", True)

    class Broken:
        def collection(self, *_):
            raise RuntimeError("firestore down")

    assert await sb.read_binding(Broken(), PROJECT, "run-1") == sb.UNKNOWN
    assert "could not be read; it counts as unknown" in caplog.text

    class Cancelled:
        def collection(self, *_):
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await sb.read_binding(Cancelled(), PROJECT, "run-1")
