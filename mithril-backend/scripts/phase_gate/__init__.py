"""The local pre-push phase-gate runner (X-D D3), its failing-ID comparator (shared later with CI's D1), and the
shared heavy-test lock tool (TH-1 (b)). See ``README.md``. Run from ``mithril-backend``: ``python -B -m
scripts.phase_gate.runner --help``."""

GATE_VERSION = "1.2.0"
EVIDENCE_SCHEMA = "phase-gate-evidence/v2"  # v2: "verdict" is the gate result (pass | partial | fail | error)
