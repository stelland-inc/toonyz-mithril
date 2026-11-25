"""RC4 SA-P4 P4-F closure: the AST inventory of every function in ``app`` that reads scene-graph state.

Discovery is automatic, never a list of file names. A function is in the inventory when it, or any function it calls
(in its own module, or an inventory function of another ``app`` module, through any import alias), does one of:
- ``sg``: references ``app.core.rc3_scene_graph`` (``import ... as X``, ``from app.core import rc3_scene_graph [as X]``,
  ``from app.core.rc3_scene_graph import name``);
- ``raw``: reads a scene-graph key directly (``x["sceneGraphs"]``, ``x.get("graph")``, ``events``, ``entry``,
  ``in_frame``, ``performances``, ``reacts_to``).
The engine itself (``rc3_scene_graph``, ``rc3_state_v2``) is the dispatcher, not a reader, and is left out.
``python -m tests.rc4_p4f_inventory`` prints the inventory. Pure and offline."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
SG = "app.core.rc3_scene_graph"
ENGINE = {"app/core/rc3_scene_graph.py", "app/core/rc3_state_v2.py"}
RAW_KEYS = frozenset({"sceneGraphs", "graph", "events", "entry", "in_frame", "performances", "reacts_to"})

# The ten state-reading functions and their two wrappers: each sends a stamped graph to its v2 reader itself.
DISPATCHED = frozenset({"initial_state", "walk", "check", "end_state", "places_for_shot", "compile_staging",
                        "compile_performance", "look_for_shot", "names_for_shot", "condition_of", "staging_for_shot",
                        "performance_for_shot"})
# v1 state bodies' own helpers, which the v2 engine never calls: any of them on a stamped graph is a v1 walk.
V1_ONLY = frozenset({"apply_event", "_apply_world", "_drop_from_holders", "_entry_violations", "_event_sentence",
                     "changes_outfit_from_source", "check_performance", "check_transitions", "_sides", "errors",
                     "_violation", "_has_performances", "_kind"})


@dataclass
class Entry:
    key: str  # "app/core/module.py::function"
    sg: set[str] = field(default_factory=set)
    raw: set[str] = field(default_factory=set)
    calls_local: set[str] = field(default_factory=set)
    calls_other: set[str] = field(default_factory=set)  # keys of other modules' functions
    node: ast.AST | None = None

    @property
    def module(self) -> str:
        return self.key.split("::")[0]


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(BACKEND).with_suffix("").parts)


def _key_of(node: ast.AST) -> str | None:
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value in RAW_KEYS:
        return node.slice.value
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args
            and isinstance(node.args[0], ast.Constant) and node.args[0].value in RAW_KEYS):
        return node.args[0].value
    return None


def _aliases(tree: ast.AST) -> tuple[set[str], dict[str, str], dict[str, str], dict[str, tuple[str, str]]]:
    """``(names bound to rc3_scene_graph, names imported from it, names bound to other app modules -> module, names
    imported from other app modules -> (module, name))``. A ``from app.x import y`` name may be a module or a function:
    both are recorded and resolved against the modules found."""
    sg_mod: set[str] = set()
    sg_names: dict[str, str] = {}
    modules: dict[str, str] = {}
    funcs: dict[str, tuple[str, str]] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                full = f"{n.module}.{a.name}"
                if full == SG:
                    sg_mod.add(a.asname or a.name)
                elif n.module == SG:
                    sg_names[a.asname or a.name] = a.name
                elif full.startswith("app."):
                    modules[a.asname or a.name] = full
                    funcs[a.asname or a.name] = (n.module, a.name)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name == SG:
                    sg_mod.add(a.asname or a.name)
                elif a.name.startswith("app.") and a.asname:
                    modules[a.asname] = a.name
    return sg_mod, sg_names, modules, funcs


def inventory(app: Path = APP, opaque: frozenset[str] | set[str] = frozenset()) -> dict[str, Entry]:
    """Every top-level function of ``app`` (nested functions and methods count for their top-level function) that reads
    scene-graph state directly or through a call chain. ``opaque``: functions that touch a key of another namespace
    (a script's ``events``, a Bible store's ``entry``); they are listed when they touch it themselves, but their callers
    are not listed for calling them."""
    functions: dict[str, Entry] = {}
    by_module: dict[str, dict[str, str]] = {}  # module name -> {function name: key}
    pending: list[tuple[Entry, dict[str, str]]] = []
    for path in sorted(app.rglob("*.py")):
        rel = str(path.relative_to(BACKEND))
        if rel in ENGINE:
            continue
        tree = ast.parse(path.read_text())
        sg_mod, sg_names, modules, funcs = _aliases(tree)
        names = by_module.setdefault(_module_name(path), {})
        for top in tree.body:
            if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            entry = Entry(key=f"{rel}::{top.name}", node=top)
            for n in ast.walk(top):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in sg_mod:
                    entry.sg.add(n.attr)
                elif isinstance(n, ast.Name) and n.id in sg_names:
                    entry.sg.add(sg_names[n.id])
                key = _key_of(n)
                if key:
                    entry.raw.add(key)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                    entry.calls_local.add(n.func.id)
                    if n.func.id in funcs:
                        entry.calls_other.add("{}:{}".format(*funcs[n.func.id]))
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and isinstance(n.func.value, ast.Name) and n.func.value.id in modules):
                    entry.calls_other.add(f"{modules[n.func.value.id]}:{n.func.attr}")
            functions[entry.key] = entry
            names[top.name] = entry.key
            pending.append((entry, names))
    for entry, names in pending:
        entry.calls_local = {names[c] for c in entry.calls_local if c in names and names[c] != entry.key}
        resolved = set()
        for target in entry.calls_other:
            module, func = target.split(":")
            key = by_module.get(module, {}).get(func)
            if key:
                resolved.add(key)
        entry.calls_other = resolved
    touching = {k for k, e in functions.items() if e.sg or e.raw}
    changed = True
    while changed:
        changed = False
        for key, e in functions.items():
            if key not in touching and (e.calls_local | e.calls_other) & (touching - set(opaque)):
                touching.add(key)
                changed = True
    return {k: functions[k] for k in sorted(touching)}


def other_namespace(entry: Entry) -> bool:
    """Whether a function's only touches could be another namespace's: ``rc3_scene_graph`` constants and the keys
    ``events``, ``entry`` or ``performances``, never ``sceneGraphs`` or ``graph``. Only such a function may be classified
    as not reading scene-graph state."""
    return all(name.isupper() for name in entry.sg) and entry.raw <= {"events", "entry", "performances"}


if __name__ == "__main__":
    direct = inventory()
    found = inventory(opaque={k for k, e in direct.items() if (e.sg or e.raw) and other_namespace(e)
                              and not any(part in k for part in ("rc3_vocal", "rc3_sound", "rc3_ledger", "story_abilities",
                                                                  "rc3_episode", "rc3_visual", "rc3_shot", "rc3_scene_state",
                                                                  "rc3_voice", "rc3_dialogue", "story_"))})
    for key, e in found.items():
        reach = sorted((e.calls_local | e.calls_other) & set(found))
        print(f"{key}  sg={sorted(e.sg)} raw={sorted(e.raw)} via={reach}")
    print(len(found), "entries")
