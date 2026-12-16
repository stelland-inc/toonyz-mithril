"""#1120 step 5: every caller of the keyframe gate passes ``doubles_only``.

A caller that leaves it out fails closed (a frame the page shows as fine is held), so this guards the agreement between
the page and the gate.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
GATE_MODULE = APP / "core" / "rc3_video.py"
GATE_FUNCTIONS = {
    "keyframe_blockers", "frame_approved", "storyboard_approved", "storyboard_not_ready", "storyboard_review_summary",
    "approved_keyframes", "clip_is_current",
}


def _calls(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in GATE_FUNCTIONS:
                yield name, node


def _passes(node: ast.Call, name: str) -> bool:
    # keyframe_blockers is called only inside the gate module, where the set is forwarded positionally.
    if any(k.arg == "doubles_only" for k in node.keywords):
        return True
    return name == "keyframe_blockers" and len(node.args) == 3


def test_every_call_to_a_gate_function_passes_doubles_only():
    seen, missing = set(), []
    for path in sorted(APP.rglob("*.py")):
        for name, node in _calls(path):
            seen.add(name)
            if not _passes(node, name):
                missing.append(f"{path.relative_to(APP)}:{node.lineno} {name}")
    assert missing == []
    assert seen == GATE_FUNCTIONS, "a gate function has no caller: update this list"
    assert GATE_MODULE.exists()
