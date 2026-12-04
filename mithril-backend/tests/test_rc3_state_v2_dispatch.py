"""RC4 E1 P1: the stamp check in ``rc3_scene_graph``. A stamped (v2) graph never runs a v1 state-reading body; with no
v2 reader registered (P1 registers none) it fails closed. Unstamped graphs are covered byte for byte by
``test_rc3_state_v2_parity``. Also: no production code imports the v2 engine yet (P1 acceptance), and the engine has no
path that writes the character canon or relationships (S5 C7, M82)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s

APP = Path(__file__).resolve().parents[1] / "app"


def stamped_doc():
    g = v2.stamp(s.ref_s02())
    return g, {"sceneGraphs": {"S02_MEETING": {"graph": g}}, "sceneGraphDigest": "d", "directionDigest": "d"}


CALLS = {
    "initial_state": lambda g, d: sg.initial_state(g),
    "walk": lambda g, d: sg.walk(g),
    "end_state": lambda g, d: sg.end_state(g),
    "check": lambda g, d: sg.check(g, ["SH004"], []),
    "compile_staging": lambda g, d: sg.compile_staging(g, "SH004", {}),
    "compile_performance": lambda g, d: sg.compile_performance(g, "SH004", {}),
    "condition_of": lambda g, d: sg.condition_of(d, "SH004", s.HOST),
    "look_for_shot": lambda g, d: sg.look_for_shot(d, "SH004"),
    "names_for_shot": lambda g, d: sg.names_for_shot(d, "SH004"),
    "places_for_shot": lambda g, d: sg.places_for_shot(d, "SH004"),
}


@pytest.mark.parametrize("name", sorted(CALLS))
def test_every_state_reader_fails_closed_on_a_stamped_graph(name, monkeypatch):
    # If any v1 body ran, these would raise AssertionError instead of StampedGraphError.
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations", "_on_screen", "_split_place", "_event_sentence"):
        monkeypatch.setattr(sg, internal, forbidden)
    g, doc = stamped_doc()
    with pytest.raises(sg.StampedGraphError):
        CALLS[name](g, doc)


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_registered_v2_reader_receives_the_call(name, monkeypatch):
    seen = []
    monkeypatch.setattr(sg, "_V2_READERS", {name: lambda *a, **k: seen.append((a, k)) or "v2"})
    g, doc = stamped_doc()
    assert CALLS[name](g, doc) == "v2" and len(seen) == 1


def test_unstamped_graphs_never_consult_the_registry(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setattr(sg, "_v2", boom)
    g = s.ref_s02()
    sg.walk(g)
    sg.initial_state(g)
    sg.compile_staging(g, "SH005", {})


def test_the_stamp_is_engine_owned_and_only_a_state_model_counts():
    g = s.ref_s02()
    assert not sg._stamped(g) and not sg._stamped({**g, "stamp": {}}) and not sg._stamped(None)
    assert sg._stamped(v2.stamp(g)) and v2.stamp_of(v2.stamp(g)) == {"stateModel": "rc4.1", "doorModel": "v2"}
    assert "stamp" not in g  # stamp() copies


def test_no_production_module_imports_the_v2_engine_in_p1():
    # SA-P4 P4-C-1 (owner-approved amendment): one production import, inside the worker-startup hook. SA-P4 P4-C-7a
    # (owner-approved amendment, decision C7a-5): one more, inside the opt-in v4 branch of ``rc3_staging.stage_scenes``.
    # SA-P4 P4-C-7b (owner-approved amendment, decision B11): one more, inside the direction job's v4 branch, for
    # ``check_error_codes``. SA-P4 P4-D-0 (owner-approved amendment, decision D-12): one more, inside
    # ``rc3_state_review._engine``, the pure review module's only engine access. SA-P4 P4-D-1: the direction job's own
    # import is gone; it reaches the engine only through ``rc3_state_review``. Owner decision of 2026-11-25 (Step 4's
    # blocking plan is on in every environment, with nothing to configure): one more, inside ``rc3_blocking._engine``, for
    # a stamped graph only. Exactly these four, each inside its function, so no module import (the broker's included) ever
    # loads the engine.
    import os
    import subprocess
    import sys

    users = []
    for path in APP.rglob("*.py"):
        if path.name == "rc3_state_v2.py":
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n.endswith("rc3_state_v2") for n in names):
                users.append((str(path.relative_to(APP)), node, tree))
    assert sorted(path for path, _node, _tree in users) == [
        "core/rc3_blocking.py", "core/rc3_staging.py", "core/rc3_state_review.py", "workers/worker_startup.py"], users
    sites = {path: (node, tree) for path, node, tree in users}
    for module in ("core/rc3_state_review.py", "core/rc3_blocking.py"):
        node, tree = sites[module]
        access = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_engine")
        assert node in access.body  # directly in _engine
        assert node not in tree.body and not any(node in list(ast.walk(top)) for top in tree.body if top is not access)
    # The blocking plan's import is after the stamp check: an unstamped graph never loads the engine.
    guard = access.body[1]
    assert isinstance(guard, ast.If) and ast.unparse(guard.test) == "not sg._stamped(graph)"
    assert isinstance(guard.body[-1], ast.Return) and access.body.index(node) == 2
    node, tree = sites["workers/worker_startup.py"]
    hook = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "register_state_v2_readers")
    assert node in list(ast.walk(hook))  # inside the startup handler
    assert node not in tree.body and not any(node in list(ast.walk(top)) for top in tree.body if top is not hook)
    node, tree = sites["core/rc3_staging.py"]
    stage = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "stage_scenes")
    branch = next(n for n in ast.walk(stage) if isinstance(n, ast.If) and node in n.body)  # directly in the branch
    assert ast.unparse(branch.test) == "v4 is not None"  # the opt-in v4 branch, nowhere else
    assert node not in tree.body and not any(node in list(ast.walk(top)) for top in tree.body if top is not stage)
    code =("import sys, app.workers.broker, app.workers.tasks, app.core.rc3_staging, app.core.rc3_state_review, "
            "app.core.rc3_blocking, app.api.routes.rc3_blocking, app.workers.handlers.rc3_direction_generation; "
            "assert 'app.core.rc3_state_v2' not in sys.modules, 'importing the broker loaded the engine'; "
            "print('isolated')")
    done = subprocess.run([sys.executable, "-c", code], cwd=APP.parent, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "RC3_STATE_V2_READERS_ENABLED": "true"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", done.stderr


def test_the_v2_engine_cannot_write_canon_or_relationships_m82():
    tree = ast.parse((APP / "core" / "rc3_state_v2.py").read_text())
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    # SA-P4 B2-4 (owner decision Q-B2-6): the performance lexicon, pure data, imported lazily by compile_performance_v2.
    # SA-P4 P4-F.b (QFB-2, and the owner's decision on QFB-7): visual QA's building blocks, the place questions and the
    # Foley verbs, each imported lazily by the v2 checklists.
    assert imported <= {"__future__", "copy", "hashlib", "json", "re", "typing", "app.core", "app.core.rc3_bible_drafts",
                        "app.core.rc3_scene_state", "app.prompts.rc3_performance_lexicon", "app.core.rc3_visual_qa",
                        "app.core.rc3_places", "app.core.rc3_sound_plan"}, imported
    source = (APP / "core" / "rc3_state_v2.py").read_text()
    for forbidden in ("firestore", "story_relations", "character_canon", "set_relationship", "personality"):
        assert forbidden not in source, forbidden
