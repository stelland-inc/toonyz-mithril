"""Step 3 M4 (S3-301, S3-304): ``rc4_room_records_enabled`` off sends byte-identical requests.

Two proofs. Here, statically: no module of the application but the room-record modules themselves imports them, and
nothing but the store reads the switch. The two callers outside them are named: the room page's routes, and C-05's
resolver seam (``app.services.rc3_approved_rooms``, CD-36), which imports only K-4b's read and reaches a room record
only with its own switch on, the project opted in and this switch on (the store reads it), so with this switch off no
request builder reaches a room record. And
the switch matrix (``tests/test_rc3_switch_matrix.py``, Stream D, not yet on this branch): with this switch's line in
``tests/contracts/switch_matrix/registry.py`` every baseline request is unchanged and its flip changes none (the B-01
review packet has the run and the registry lines to add at merge). Offline, $0.
"""

from __future__ import annotations

import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
ROOM_MODULES = {"app.core.rc3_bible_room_records", "app.core.rc3_bible_room_import",
                "app.services.rc3_bible_room_store", "app.core.rc4_room_page",
                # K-4b (CD-36): the approved room for a background, read through the store (its switch)
                "app.core.rc4_room_background", "app.services.rc4_room_background"}
# S3-302: the room page's routes are the one caller outside the room modules.
ROUTE = "app.api.routes.rc4_room_records"
# C-05 (CD-36): the render path's resolver seam, which imports K-4b's service and nothing else of the room modules.
SEAM = "app.services.rc3_approved_rooms"
# Fact authority, Slice 2 (D4): the fact gate's reader of the approved place records (their place packs), through the
# store (its switch); it imports the store and nothing else of the room modules.
FACT_GATE = "app.services.rc4_fact_gate"
SWITCH = "rc4_room_records_enabled"


def _module(path: pathlib.Path) -> str:
    return ".".join(("app", *path.relative_to(APP).with_suffix("").parts))


def _imports(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update(f"{node.module}.{alias.name}" for alias in node.names)
    return out


def test_no_module_but_the_room_modules_imports_them():
    importers = {}
    for path in APP.rglob("*.py"):
        found = _imports(ast.parse(path.read_text(encoding="utf-8"))) & ROOM_MODULES
        if found:
            importers[_module(path)] = found
    assert set(importers) <= ROOM_MODULES | {ROUTE, SEAM, FACT_GATE}, importers
    assert importers == {"app.core.rc3_bible_room_import": {"app.core.rc3_bible_room_records"},
                         "app.services.rc3_bible_room_store": {"app.core.rc3_bible_room_import",
                                                               "app.core.rc3_bible_room_records"},
                         "app.core.rc4_room_page": {"app.core.rc3_bible_room_records"},
                         ROUTE: {"app.core.rc3_bible_room_import", "app.core.rc3_bible_room_records",
                                 "app.core.rc4_room_page", "app.services.rc3_bible_room_store"},
                         "app.core.rc4_room_background": {"app.core.rc3_bible_room_records"},
                         "app.services.rc4_room_background": {"app.core.rc3_bible_room_records",
                                                              "app.core.rc4_room_background",
                                                              "app.services.rc3_bible_room_store"},
                         SEAM: {"app.services.rc4_room_background"},
                         FACT_GATE: {"app.services.rc3_bible_room_store"}}


def test_only_the_store_reads_the_switch_and_it_is_off_by_default():
    readers = sorted(_module(p) for p in APP.rglob("*.py") if SWITCH in p.read_text(encoding="utf-8"))
    # the page's config (``roomRecords``) tells the page to show the room page; the route and the store refuse with it off
    assert readers == ["app.api.routes.rc3_approvals", ROUTE, "app.config", "app.services.rc3_bible_room_store"]
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert SWITCH not in pathlib.Path(rc3_profiles.__file__).read_text(encoding="utf-8")


def test_the_room_record_modules_send_nothing():
    """They import no provider, no HTTP client and no request builder."""
    forbidden = ("httpx", "requests", "aiohttp", "google.genai", "app.workers", "app.prompts", "app.providers",
                 "app.api")
    for name in ROOM_MODULES:
        path = APP / pathlib.Path(*name.split(".")[1:]).with_suffix(".py")
        bad = [m for m in _imports(ast.parse(path.read_text(encoding="utf-8")))
               if any(m == f or m.startswith(f + ".") for f in forbidden)]
        assert bad == [], (name, bad)
