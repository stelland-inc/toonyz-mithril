# RLM environment record (tasks P1-1, P1-2)

- Repo: https://github.com/alexzhang13/rlm, local clone `/Users/stella/Documents/GitHub/rlm` (outside this repo, not vendored)
- Pinned SHA: `11bca9a755ab7ec62fde89481ca118d3046cea56` ("release v0.1.4, with spec-ptc", 2026-12-06); working tree clean
- Lockfile: `uv.lock` in that clone is the lock; install with `uv sync` at the pinned SHA. Needs Python >= 3.11 (3.12 is at /opt/homebrew/bin/python3.12; system python3 is 3.9)
- Core deps: anthropic, google-genai, openai, portkey-ai, python-dotenv, requests, rich (pytest is also listed as a runtime dependency)
- Optional extras (not used until P1-3 decides the runner): ipython, modal, e2b, daytona, prime, spec-ptc
- License: MIT, "Copyright (c) 2026 Alex Zhang". Keep the notice with anything copied; we import it as a dependency, so no copy is planned.
