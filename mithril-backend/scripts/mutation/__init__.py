"""The shared, guarded mutation tool (X-E, stage 1: the Python engine; stage 2: the TypeScript engine).

Owner decision X-E (2026-11-27, ``docs/audit/DEVELOPMENT_ACCELERATION_DECISIONS_2026-11-27.md``): one tool in place of
about 20 one-off scripts. It always mutates a ``git archive`` copy checked by SHA-256, never the active worktree; every
test run is guarded (own process group, memory cap, timeout, reason recorded); it respects the heavy-test lock; it never
classifies a surviving mutant as equivalent; cached results are used only under cache policy (i). See ``README.md``.

Run from ``mithril-backend``: ``python -m scripts.mutation --help``.
"""

TOOL_VERSION = "1.3.0"  # 1.1.0: review remediation; 1.1.1: re-review C-1, C-2; 1.2.0: TypeScript engine (X-E stage 2);
# 1.3.0: diff scope by class member (diff_granularity), and exit 4 on a conftest import error is a kill
EVIDENCE_SCHEMA = "mithril-mutation-evidence/v1"
