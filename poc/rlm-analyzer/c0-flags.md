# C0: production values of the 7 RC3/RC4 flags (task P0-1)

C0 is today's production pipeline. These 7 flags decide which source-analysis layers it runs.

Status: **production values pending**. The backend reads them from `.env` on the EC2 host
(`mithril-backend/DEPLOYMENT.md`), and that file is not in the repo.

| Flag | Code default | Set by a quality profile | What it does | Production |
|---|---|---|---|---|
| `rc3_series_canon_enabled` | off | on in `rc3.v4` | Sends each recurring character's fixed facts and relationships (`characterMasters`) to 01 and 02 | ? |
| `rc3_world_state_enabled` | off | no | Ledger of lasting states (validFrom / validUntil), the resolved state from earlier episodes to 01 and staging | ? |
| `rc3_carry_forward_enabled` | off | no | A finished cut stores the episode's end state; the next episode's 01 gets it as `previous_state` (needs the scene graph flag) | ? |
| `rc4_fact_gate_enabled` | off | no | Holds a shot until the facts it needs are approved by the owner (needs Step 3 records) | ? |
| `rc4_narrative_plan_enabled` | off | no | Plans the narrative before 02, then checks the script against it (warn-only) | ? |
| `rc3_story_reasoning_enabled` | off | no | Reviews the story's reasoning at Direction (warn-only, review only) | ? |
| `rc3_source_checks_enabled` | off | no | Compares the StoryPack and script with the source paragraphs (warn-only, no model call) | ? |

Also needed: `rc3_quality_profile` (default `legacy`, which sets nothing). Only `rc3.v4` turns on any of the 7.

Also recorded: `rc3_continuity_fixes_enabled` (code default off, on in `rc3.v4`). It is **on in every arm**, whatever
production has (decision 2026-12-22, P2-8): off, script generation reads the whole series ledger, so a later
episode's facts reach an earlier episode's script and T10 cannot pass. If production has it off, C0 differs from
production in this one flag, and that is recorded with the run.

Also recorded: `rc3_line_paragraphs_enabled` (code default off, on in `rc3.v4`). It is **on in every arm**, whatever
production has (decision 2026-12-22, P2-1): the corpus (`app/services/source_corpus.py`), the fixture and the RLM
analyzer number paragraphs by line, and off, the pipeline numbers them by blank line, so an analyzer's `P0042` would
be another paragraph to Step 3 and Direction while its quote still checks out. If production has it off, C0 differs
from production in this flag too.

Defaults are from `mithril-backend/app/config.py`, and the profiles are from `app/core/rc3_profiles.py` (as of commit 4bf4ddaca).
Note: `intent/rc3-step3-foundation/f1-register.md` (D12) allows `rc3_source_checks_enabled` in the local Docker stack only,
so it is probably off in production.

## How to fill in the Production column

Run this on the production host. It prints the effective value after the profile is applied, plus where it came from
(`env`, `profile` or `default`). It prints only these flags, never secrets. Run it in both `api` and `worker`,
because the worker runs the pipeline.

```sh
for svc in api worker; do echo "== $svc"; docker compose -p mithril -f docker-compose.yml -f docker-compose.prod.yml exec -T $svc python -c "
from app.config import get_settings; from app.core.rc3_env_config import source_of
s = get_settings(); print('rc3_quality_profile', s.rc3_quality_profile)
for k in ('rc3_series_canon_enabled','rc3_world_state_enabled','rc3_carry_forward_enabled','rc4_fact_gate_enabled',
          'rc4_narrative_plan_enabled','rc3_story_reasoning_enabled','rc3_source_checks_enabled','rc3_continuity_fixes_enabled',
          'rc3_line_paragraphs_enabled'):
    print(k, getattr(s, k), source_of(s, k))"; done
```

Cross-check (5 of 7 only): every production run stores `envConfig` on its stage docs. It covers the `rc3_*` flags,
but not the two `rc4_*` ones.

Recorded by: ______  Date: ______
