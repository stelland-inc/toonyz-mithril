"""The shared, guarded mutation tool (X-E, stage 1: the Python engine).

Owner decision X-E (2026-11-27, ``docs/audit/DEVELOPMENT_ACCELERATION_DECISIONS_2026-11-27.md``): one tool in place of
about 20 one-off scripts. It always mutates a ``git archive`` copy checked by SHA-256, never the active worktree; every
test run is guarded (own process group, memory cap, timeout, reason recorded); it respects the heavy-test lock; it never
classifies a surviving mutant as equivalent; cached results are used only under cache policy (i). See ``README.md``.

Run from ``mithril-backend``: ``python -m scripts.mutation --help``.
"""

TOOL_VERSION = "1.1.1"  # 1.1.0: review remediation (H-1, H-2, M-1 to M-3, L-1 to L-5, L-7); 1.1.1: re-review C-1, C-2
EVIDENCE_SCHEMA = "mithril-mutation-evidence/v1"
