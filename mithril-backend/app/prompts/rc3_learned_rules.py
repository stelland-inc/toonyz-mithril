"""Mithril-owned 02 block (#1077 S2): rules learned from PD corrections, each tied to an accepted rule and a kept trial.

``LEARNED_RULES`` is empty until a trial keeps a line, and then nothing is appended to 02, so 02's text and hash are
unchanged. The package authors review every line before it ships and may reword it; a reworded line is tried again.
Shipping a line bumps the 02 template versions and relocks (``guides/prompt-management.md``).
"""

from __future__ import annotations

# At most this many lines, and this many characters in the rendered block (a unit test enforces both).
MAX_LINES = 15
MAX_CHARS = 2000

HEADING = "LEARNED RULES (each line comes from an accepted rule; the ID after it names the rule):"

# (rule_id, text), e.g. ("R001", "Keep a character's speech level the same within a scene.")
LEARNED_RULES: tuple[tuple[str, str], ...] = ()


def render_block(lines: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> str:
    """The numbered block for ``lines`` (each ending with its rule ID); empty when there are no lines."""
    if not lines:
        return ""
    body = "\n".join(f"{number}. {text.strip()} [{rule_id}]" for number, (rule_id, text) in enumerate(lines, start=1))
    return f"{HEADING}\n{body}"


def block_problems(lines: tuple[tuple[str, str], ...] | list[tuple[str, str]]) -> list[str]:
    """What is wrong with ``lines`` as a block: too many lines, too long, or a line without a rule ID or text."""
    problems = []
    if len(lines) > MAX_LINES:
        problems.append(f"{len(lines)} lines, at most {MAX_LINES}")
    if len(render_block(lines)) > MAX_CHARS:
        problems.append(f"{len(render_block(lines))} characters, at most {MAX_CHARS}")
    for rule_id, text in lines:
        if not rule_id.strip() or not text.strip():
            problems.append(f"a line needs both a rule ID and text: {(rule_id, text)!r}")
    return problems
