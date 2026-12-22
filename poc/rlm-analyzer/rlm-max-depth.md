# What `max_depth` means at the pinned SHA (task P1-5)

Read from `rlm/core/rlm.py` and `rlm/environments/local_repl.py` at `11bca9a7` (v0.1.4). Not run yet.

- `depth` starts at 0 (the root RLM); `max_depth` defaults to **1**.
- The root RLM has the REPL. An RLM with `depth >= max_depth` is no RLM: it answers with one plain model call (`_fallback_answer`).
- Inside the REPL, `llm_query` is always one plain model call, whatever the depth.
- `rlm_query` asks `_subcall` for a child RLM. The child gets its own REPL only if `depth + 1 < max_depth`. With the default `max_depth = 1`, `depth + 1 = 1` is not below 1, so `rlm_query` is also one plain model call.
- `subcall_fn` is passed to the REPL only when `max_depth > 1` (local, ipython, docker). With `max_depth = 1` it is absent, and `rlm_query` falls back to `llm_query`.

So the PoC's "bounded one-level" setting is **`max_depth = 1`** (the default): one root with a REPL that fans out to plain sub-calls. No nested REPLs. Setting 2 would let each sub-call run its own REPL loop, with cost multiplied by up to `max_iterations` per sub-call. Do not use it in the PoC.

Caps the same class offers, to map onto the shared budget (P0-4):

| PoC cap | RLM argument | Note |
|---|---|---|
| USD per episode | `max_budget` | "Requires cost-tracking backend (e.g., OpenRouter)": check that ours reports cost, or count it ourselves |
| seconds per episode | `max_timeout` | stops and returns the best answer so far if there is one |
| max model calls | none | only `max_iterations` (default 30) caps root turns; sub-calls inside the REPL are not counted by it. Needs our own counter in the gateway (P1-3) |
| tokens | `max_tokens` | input + output |

Open points to verify when P1-4 runs: that a stopped run returns a "best answer" we must discard (the PoC wants STOPPED with no candidates, T11), and that the sub-call count in the run log matches the gateway's count.
