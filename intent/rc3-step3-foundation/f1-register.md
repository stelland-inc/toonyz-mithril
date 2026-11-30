# Stream F1 (CEO Feature 1, adaptation fidelity): switch and activation register

Stream F1's own register (master plan §3: each stream keeps its own register file; the integrator links it from
`activation-register.md`). Contract K-9: every switch here is new, off by default, and in no quality profile. The
statuses are the ones defined in `activation-register.md`, kept apart. A status is never inferred from a passing test.

## Switches (wave 0, branch `claude/rc4-fidelity-f1-02-afc17f`)

| Switch | Item | Default | What it turns on | Read by | Status |
|---|---|---|---|---|---|
| `rc4_adaptation_rules_enabled` | F1-02 (1b, deterministic layer) | off | With `rc3_source_checks_enabled` also on: five warn-only finding codes (coverage per target length, knowledge timeline) and an `adaptation` record in the run's `sourceChecks` | `rc3_script_generation.py` (`_source_checks`), `rc3_script_jobs.py` (`_recheck_sources`) | Implementation complete on the branch; free validation complete (step reports in `docs/audit/fidelity-f1-02-2026-11-29/`); independent review round 1 READY WITH CONDITIONS (M-1 fixed, awaiting spot-check); precision not measured |

## Activation preconditions

None of these is met yet. Each must be done before the switch is turned on in any environment.

| # | Precondition | Source |
|---|---|---|
| AP-F1-1 | Only where `rc3_source_checks_enabled` is on, which D12 allows in the local Docker stack only; any other environment needs its own decision (D12 conditions 1, 9) | D12 |
| AP-F1-2 | Precision measured per finding code on authorized material only (QA-S1 for now), before any code is shown to the PD as more than a note or becomes blocking; none ever joins `checkErrors` without the owner's explicit approval | D12 conditions 4, 5 |
| AP-F1-3 | Step 2 page wording (KO + EN) for the five codes, if the PD is to see them. Today the page lists only codes it has wording for, so the findings are stored but not shown; the review summary counts are unaffected. A finding-less run with only these codes does flip `RunDetail`'s "has source checks" test (`findings.length > 0`) | page read 2026-11-29 |
| AP-F1-4 | `EVENT_MIN_SEC` (8 s per event) and `NEAR` (a beat citing the paragraph right before a knowledge point carries it: one paragraph) are assumptions, not measurements; calibrate them against approved scripts before `LENGTH_COVERAGE_SHORT` and the `KNOWLEDGE_*` codes are trusted | F1-02 step report; review L-5 |
| AP-F1-5 | The answer key (E9b) and the per-work criteria (F1-03) do not exist yet; nothing here is measured against them | E9 |

## Configuration records

The switch is **not** in `rc3_env_config.EXTRA_KEYS`: adding it would add a key to every stage's `envConfig` even with
the switch off. A run made with the rules on says so in `sourceChecks.adaptation.rules` (`f1-02.2`; `f1-02.1` before the M-1 fix). Whether to record
it in `envConfig` too is the integrator's decision (Stream C's switches were added there by the integrator's decision
of 2026-11-29, review M-4).
