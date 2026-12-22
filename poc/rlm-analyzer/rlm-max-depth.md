# What `max_depth` means at the pinned SHA (task P1-5)

Read from `rlm/core/rlm.py` and `rlm/environments/local_repl.py` at `11bca9a7` (v0.1.4). Run in P1-4 (2026-12-22, `p1-4/`): `max_depth = 1` behaved as below, with one `llm_query` sub-call as a plain model call.

- `depth` starts at 0 (the root RLM); `max_depth` defaults to **1**.
- The root RLM has the REPL. An RLM with `depth >= max_depth` is no RLM: it answers with one plain model call (`_fallback_answer`).
- Inside the REPL, `llm_query` is always one plain model call, whatever the depth.
- `rlm_query` asks `_subcall` for a child RLM. The child gets its own REPL only if `depth + 1 < max_depth`. With the default `max_depth = 1`, `depth + 1 = 1` is not below 1, so `rlm_query` is also one plain model call.
- `subcall_fn` is passed to the REPL only when `max_depth > 1` (local, ipython, docker). With `max_depth = 1` it is absent, and `rlm_query` falls back to `llm_query`.

So the PoC's "bounded one-level" setting is **`max_depth = 1`** (the default): one root with a REPL that fans out to plain sub-calls. No nested REPLs. Setting 2 would let each sub-call run its own REPL loop, with cost multiplied by up to `max_iterations` per sub-call. Do not use it in the PoC.

Caps the same class offers, to map onto the shared budget (P0-4):

| PoC cap | RLM argument | Note |
|---|---|---|
| USD per episode | `max_budget` | "Requires cost-tracking backend (e.g., OpenRouter)". **Gemini reports none** (P1-4: `total_cost` null; the client counts tokens only), so `max_budget` cannot stop a Gemini run. Count USD ourselves from tokens |
| seconds per episode | `max_timeout` | stops and returns the best answer so far if there is one |
| max model calls | none | only `max_iterations` (default 30) caps root turns; sub-calls inside the REPL are not counted by it. RLM's usage summary does count sub-calls (P1-4 `--subcall`: 3 calls = 2 root turns + 1 `llm_query`), but nothing stops a run on it. Needs our own counter in the gateway (P1-9) |
| tokens | `max_tokens` | input + output |

Open points after P1-4:
- Whether a stopped run returns a "best answer" we must discard (the PoC wants STOPPED with no candidates, T11): not covered by P1-4, no run hit a cap. Test in P1-12.
- Whether the run log's sub-call count matches the gateway's: half answered. RLM's usage total and the log's `rlm_calls` agree (1 sub-call), but there is no independent gateway counter yet to compare with (P1-9).

Also found in P1-4, for the analyzer (P1-9):
- Sub-calls are visible only in RLM's log (`rlm_calls` per step). The `on_iteration_*` hooks are never called at this SHA, and `on_subcall_*` fire only for child RLMs, which `max_depth = 1` never makes.
- The log stores the REPL's locals on every step, so the whole context (the source text) is written once per step. With licensed text, logs must stay out of the repo and need a deletion rule (P2-1b).
