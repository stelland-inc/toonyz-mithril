"""D-02 (master plan M10, contract K-8): the same-script benchmark harness, offline.

It scores a **recorded pass** of the D11 QA-S1 slice (E1 S01 kitchen morning, E1 S04 forest with the scarred enemy,
E1 S05 kitchen night, about 12 shots): it reads exported frame and clip documents from a folder and writes a scoring
sheet that keeps measurable and not-measurable items apart (D11 condition 2).

Rules this package keeps, and its tests check:
- **It never makes a provider call.** It imports only the standard library (no ``app`` module, no SDK, no network
  library) and reads files only. There is no paid mode: a paid pass is produced elsewhere, on its own D2 run card
  (``run-card`` writes the template, never an approval).
- **Authorized material only:** a pass whose manifest does not name QA-S1 is refused.
- **The kitchen must-stay list is an input marked draft:** until the owner approves it (D11 condition 3), the measures
  that need it are reported as blocked, never scored, and the list is never used as an oracle.
- **Repeatable:** the same inputs give byte-identical outputs; every output names the digests of its inputs.
"""

SCHEMA = "mithril-benchmark-pass/v1"
