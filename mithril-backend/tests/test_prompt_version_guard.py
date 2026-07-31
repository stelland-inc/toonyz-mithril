"""#717 — every LLM call through the provider abstraction must declare a
prompt_version, so this can't silently regress the next time someone adds a
handler.

Static (AST-based) rather than a runtime mock, so it also catches an LLM call
that's never exercised by an existing test.

Allowlist is intentionally EMPTY (see #717 acceptance criteria) — every real
call site was migrated. If this test fails on a call site you just added,
either pass `meta={"stage": ..., "prompt_version": <template>.version}` (the
established convention; see any handler in app/workers/handlers/ for the
pattern), or add a narrowly-scoped, commented entry to `ALLOWLIST` below with a
tracking issue — do not widen the AST matching to make the check quieter.
"""

import ast
from pathlib import Path

HANDLERS_DIR = Path(__file__).resolve().parent.parent / "app" / "workers" / "handlers"

# LLMProvider methods that accept `meta=` (app/providers/llm/base.py).
_GUARDED_METHODS = {"generate_structured", "generate_text"}

# Bare-name calls (not `provider.method(...)`) that also accept `meta=`.
# `call_gemini` (app/services/gemini.py) is a legacy shim some judge handlers
# call directly instead of going through get_llm_provider().
_GUARDED_BARE_NAMES = {"call_gemini"}

# (filename, line number of the `def`/call) pairs explicitly exempted, with why.
# Empty by design — see module docstring.
ALLOWLIST: set[tuple[str, int]] = set()


def _find_violations_in_file(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in _GUARDED_METHODS:
            call_label = f".{func.attr}(...)"
        elif isinstance(func, ast.Name) and func.id in _GUARDED_BARE_NAMES:
            call_label = f"{func.id}(...)"
        else:
            continue

        if (path.name, node.lineno) in ALLOWLIST:
            continue

        meta_kw = next((kw for kw in node.keywords if kw.arg == "meta"), None)
        if meta_kw is None:
            violations.append(
                f"{path.name}:{node.lineno} — {call_label} call has no `meta=` kwarg"
            )
            continue

        if not isinstance(meta_kw.value, ast.Dict):
            # meta built from a variable/call rather than a literal — can't statically
            # verify its keys. Every current call site uses a literal; a new
            # non-literal call site should get a literal or an ALLOWLIST entry.
            violations.append(
                f"{path.name}:{node.lineno} — {call_label} `meta=` is not a dict "
                f"literal, cannot verify `prompt_version` statically"
            )
            continue

        has_prompt_version = any(
            isinstance(k, ast.Constant) and k.value == "prompt_version"
            for k in meta_kw.value.keys
            if k is not None
        )
        if not has_prompt_version:
            violations.append(
                f"{path.name}:{node.lineno} — {call_label} `meta=` is missing "
                f"a \"prompt_version\" key"
            )

    return violations


def test_every_llm_call_declares_prompt_version():
    all_violations: list[str] = []
    for path in sorted(HANDLERS_DIR.glob("*.py")):
        all_violations.extend(_find_violations_in_file(path))

    assert not all_violations, (
        "LLM call(s) missing prompt_version in meta (#717 guard):\n  "
        + "\n  ".join(all_violations)
        + "\n\nFix: pass meta={\"stage\": ..., \"prompt_version\": ACTIVE_X_PROMPT.version} "
        "sourced from a real app/prompts/ PromptTemplate."
    )


def test_allowlist_is_empty():
    """#717 acceptance criterion: allowlist (if used) empty. If this starts
    failing because you added an entry, that's a deliberate scope decision —
    update this test alongside it, don't just delete it."""
    assert ALLOWLIST == set()
