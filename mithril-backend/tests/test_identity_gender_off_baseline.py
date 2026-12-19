"""Identity gender (coordinator decision C4), off-baseline: what C-06, C-12, E-04's storyboard look, D-04 and the Step 3
record, Store and package make from records **with no gender fact**, recorded on the **base** before any code of the
gender field exists.

The gender field adds an optional fact to a Step 3 character record (``shared.gender``, ``states.<key>.gender``),
stated in C-06's LOOK line (``rc4_approved_look``, behind ``rc4_approved_look_text_enabled``) and in C-12's sheet look
(``rc4_sheet_from_record``, behind ``rc4_sheet_from_record_enabled``). A record without one must give exactly the base's
output, with those switches on; with them off nothing reads a record at all.
``fixtures/identity_gender_off_baseline.json`` holds, per scenario, the SHA-256 of:

- ``c12``: C-12's answer (``looks_of`` then ``answer``) for every script ID of the package, the face hidden by the source
  or not;
- ``c06``: C-06's looks (``looks_of``: looks, sources, fallback) for the scene's IDs, every look's LOOK line with and
  without the costume, and the ``approvedLook`` record;
- ``planning``: E-04's three blocks (``storyboard_block``, with the face hidden by the source or not;
  ``outfits_block``; ``direction_block``) for the scene;
- ``d04``: D-04's record questions for every C-06 look, across clip, costume, face asked and the structured report;
- ``package``: the package itself (``K.build``) and, for each record it was built from (read from the store, since a
  package entry holds no content: review GEN-R-L1), its content as it stands now and as approved, with the record
  shape check (``record_errors``) of each;
- ``settings``: every setting at its own default (E-04c's ``_defaults``): the two switches and the Step 3 switches, and
  C-12's service answer with them (refused before anything is read).

The records are QA-S1 episode 1's (A-19's store), changed and approved through the store, as C-06's and C-12's own tests
make them (their ``episode`` helpers, reused): every episode those two files define. Written with
``IDENTITY_GENDER_BASELINE_WRITE=<path>`` on a ``git archive`` of the base (only this file added). Offline and $0.

Recorded again on 2026-12-19 on a ``git archive`` of 4f458e939 (where the writer first gave the old file byte for byte)
with only two deliberate changes copied in: ``model_text`` sends a Korean-only value as typed (owner decision), and the
planning record's ``sent`` is a list of maps (Firestore refuses a list inside a list).
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_step3_package as K
from app.core import rc3_step3_planning as P
from app.core import rc3_step3_records as records
from app.core import rc3_step3_versions as versions
from app.core import rc4_approved_look as L
from app.core import rc4_record_check_questions as Q
from app.core import rc4_sheet_from_record as S
from tests import test_rc4_render_c06_approved_look as c06
from tests import test_rc4_sheet_from_record as c12
from tests.test_rc4_e04c_off_baseline import _defaults
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "identity_gender_off_baseline.json"
WRITE = os.environ.get("IDENTITY_GENDER_BASELINE_WRITE")
# PV12-F3 (2026-12-06): re-recorded on the slice base 44f79e546 with only the marks wording changed ("a scar", never
# "marks a scar"); HEAD writes the same bytes, so nothing else moved. The base alone still writes the earlier file.
BASE = "3a4a9b931+pv12-f3"
OUT: dict[str, dict[str, str]] = {}

C06_EPISODES = ("approved", "ko_only", "rain", "rain_twice", "veiled", "none")
C12_EPISODES = ("approved", "noise", "veiled", "veiled_moments", "face_only", "ko_only", "none", "blind")
REFS = (("P0001",), ("P0001", "P0002"))
SWITCHES = ("rc4_approved_look_text_enabled", "rc4_sheet_from_record_enabled", "rc3_step3_foundation_enabled",
            "rc3_step3_records_enabled",
            "rc3_step3_planning_enabled", "rc4_record_check_questions_enabled")


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, part: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT.setdefault(key, {})[part] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["scenarios"][key][part], (key, part)


def _ids(built) -> list[str]:
    return sorted(i for i in built.get("lookup") or {} if isinstance(i, str))


def _built(module, name, refs):
    return module.package(name, *refs)


def _cases():
    for module, names in (("c06", C06_EPISODES), ("c12", C12_EPISODES)):
        for name, refs in itertools.product(names, REFS):
            yield module, name, refs


CASES = list(_cases())


@pytest.mark.parametrize("module,name,refs", CASES)
def test_no_gender_fact_gives_the_base_s_looks(module, name, refs):
    built = _built(c06 if module == "c06" else c12, name, refs)
    key = f"{module}:{name}:{'+'.join(refs)}"
    ids = _ids(built)
    out_c12 = {}
    for hidden in ((), ("C_HAYUN",)):
        found, fallback = S.looks_of(built, hidden)
        out_c12["+".join(hidden) or "-"] = S.answer(found=found, fallback=fallback)
    _check(key, "c12", out_c12)
    out_c06, out_d04 = {}, {}
    for hidden in ((), ("C_HAYUN",)):
        looks, sources, fallback = L.looks_of(built, ids, "SC1", hidden)
        lines = {i: [L.line(i, look, True), L.line(i, look, False)] for i, look in looks.items()}
        rec = L.record(image_key="k", job_id="j", sources=sources, fallback=fallback,
                       sent=L.sent_ids("\n".join(x for ls in lines.values() for x in ls), looks))
        out_c06["+".join(hidden) or "-"] = {"looks": looks, "sources": sources, "fallback": fallback, "lines": lines,
                                            "record": rec}
        out_d04["+".join(hidden) or "-"] = {
            i: [Q.items(i, i, look, clip=clip, costume=costume, face_asked=asked, structured=structured)
                for clip, costume, asked, structured in itertools.product([False, True], repeat=4)]
            for i, look in looks.items()}
    _check(key, "c06", out_c06)
    _check(key, "d04", out_d04)
    story = c06.script(*refs)
    out_planning = {"+".join(hidden) or "-": {"storyboard": P.storyboard_block(built, story, hidden),
                                               "outfits": P.outfits_block(built, story),
                                               "direction": P.direction_block(built, story)}
                    for hidden in ((), ("C_HAYUN",))}
    _check(key, "planning", out_planning)
    # Review GEN-R-L1: a package entry holds no content, so the records are read from the store the package was built
    # from: each linked record's content as it stands now and as approved, and the record shape check of each.
    read = (c06 if module == "c06" else c12).episode(name).read()
    shapes = {}
    for record_key, history in sorted(read.histories.items()):
        if history is None:
            shapes[record_key] = None
            continue
        number = history["head"]["approvedVersion"]
        current = versions.current(history)
        approved = versions.approved(history, number)["content"] if number else None
        shapes[record_key] = {"current": current, "currentErrors": records.record_errors(current),
                              "approved": approved,
                              "approvedErrors": None if approved is None else records.record_errors(approved)}
    _check(key, "package", {"package": built, "shapes": shapes})


def test_every_setting_at_its_default_reads_no_record(monkeypatch):
    settings = _defaults(monkeypatch)
    from app.services import rc4_sheet_from_record as svc

    answer = asyncio.run(svc.sheet_looks(None, "p1", "r1"))
    _check("settings", "defaults", {"switches": {name: getattr(settings, name) for name in SWITCHES},
                                    "c12_service": answer})


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"{m}:{n}:{'+'.join(r)}" for m, n, r in CASES} | {"settings"}
    if WRITE:
        Path(WRITE).write_text(json.dumps({"base": BASE, "scenarios": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE
    assert set(golden["scenarios"]) == keys
