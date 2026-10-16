#!/usr/bin/env python
"""
Per-step latency breakdown for Story Adaptation jobs, from worker `ai_call` log lines.

The Gemini provider prints one JSON line per LLM call (`log_ai_call` in
app/providers/llm/gemini.py). Collect Story Adaptation's lines on the worker host:

    docker logs -t mithril-worker-1 2>&1 | grep '"type": "ai_call"' \
        | grep '"stage": "story_adaptation' > sa_calls.jsonl

Add `-t` to `docker logs` so each line carries a timestamp; the script then also
reports each job's LLM span (first call start -> last call end), which is what
drops when calls run concurrently. Without `-t` only the summed latency is shown,
and that sum does not move when passes are parallelised.

then run:

    python scripts/analyze_story_adaptation_ai_calls.py sa_calls.jsonl

Reports, per job, the summed latency of each step and of all LLM calls, then the
p50/p90 per call, each step's share of LLM time, and the "action || direction"
saving: the post-hoc action-script and direction passes are independent, so
running them concurrently costs max(a, d) instead of a + d.

Only LLM time is visible here. Queue wait, RAG, and Firestore writes are not in
these lines; compare job created_at -> completed_at for wall-clock.
"""

import json
import sys
from collections import OrderedDict, defaultdict
from datetime import datetime

STAGES = [
    ("story_adaptation_global_context", "global"),
    ("story_adaptation", "main"),
    ("story_adaptation_reasoning", "reason"),
    ("story_adaptation_emotion_progression", "emotion"),
    ("story_adaptation_action_script", "action"),
    ("story_adaptation_direction", "direct"),
]


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(p / 100 * len(ordered)) - 1))
    return ordered[k]


def _parse_stamp(stamp: str) -> datetime | None:
    # Docker prints nanoseconds; fromisoformat takes at most microseconds.
    head, dot, frac = stamp.rstrip("Z").partition(".")
    try:
        return datetime.fromisoformat(f"{head}.{(frac + '000000')[:6]}" if dot else head)
    except ValueError:
        return None


def _span(records: list[dict]) -> float | None:
    """First call start -> last call end, in seconds, when every line is timestamped."""
    if any(r["_ended_at"] is None for r in records):
        return None
    starts = [r["_ended_at"].timestamp() - r["latency_ms"] / 1000 for r in records]
    ends = [r["_ended_at"].timestamp() for r in records]
    return max(ends) - min(starts)


def main(path: str) -> None:
    jobs: OrderedDict[str, list[dict]] = OrderedDict()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            ended_at = None
            if not line.startswith("{"):
                # `docker logs -t`: "<RFC3339 nanos> {json}"
                stamp, _, rest = line.partition(" ")
                if not rest.startswith("{"):
                    continue
                ended_at = _parse_stamp(stamp)
                line = rest
            record = json.loads(line)
            record["_ended_at"] = ended_at
            if record.get("type") == "ai_call":
                jobs.setdefault(record.get("job_id") or "?", []).append(record)

    per_job: list[dict[str, float]] = []
    main_calls: list[int] = []
    calls: dict[str, list[dict]] = defaultdict(list)

    header = " ".join(f"{short:>7}" for _, short in STAGES)
    print(f"{'job':8} {header}  llm_sum  llm_span  main_calls  fails")
    for job_id, records in jobs.items():
        seconds: dict[str, float] = defaultdict(float)
        for r in records:
            seconds[r["stage"]] += r["latency_ms"] / 1000
            calls[r["stage"]].append(r)
        total = sum(seconds.values())
        n_main = sum(1 for r in records if r["stage"] == "story_adaptation")
        fails = sum(1 for r in records if r.get("status") != "success")
        span = _span(records)
        per_job.append({**seconds, "_total": total, "_span": span})
        main_calls.append(n_main)
        row = " ".join(f"{seconds.get(stage, 0):7.1f}" for stage, _ in STAGES)
        span_col = f"{span:8.1f}" if span is not None else f"{'-':>8}"
        print(f"{job_id[:8]} {row}  {total:7.1f}  {span_col}  {n_main:10d}  {fails:5d}")

    if not per_job:
        print("no ai_call lines found")
        return

    totals = [j["_total"] for j in per_job]
    print(f"\njobs={len(per_job)}  llm_sum p50={pct(totals, 50):.0f}s p90={pct(totals, 90):.0f}s "
          f"min={min(totals):.0f}s max={max(totals):.0f}s")
    spans = [j["_span"] for j in per_job if j["_span"] is not None]
    if spans:
        print(f"llm_span p50={pct(spans, 50):.0f}s p90={pct(spans, 90):.0f}s (n={len(spans)}) "
              f"- includes gaps between calls (RAG, Firestore)")
    # Gate reruns make the distribution bimodal (one vs two main calls), so the overall
    # median flips between groups as the mix shifts. Compare within a group.
    for n in sorted(set(main_calls)):
        group = [j for j, m in zip(per_job, main_calls) if m == n]
        g_sum = [j["_total"] for j in group]
        g_span = [j["_span"] for j in group if j["_span"] is not None]
        span_txt = f"  llm_span p50={pct(g_span, 50):.0f}s" if g_span else ""
        print(f"  main_calls={n}: jobs={len(group)}  llm_sum p50={pct(g_sum, 50):.0f}s{span_txt}")
    rerun = sum(1 for n in main_calls if n > 1)
    print(f"main call ran more than once: {rerun}/{len(main_calls)} jobs")

    print("\nper call (p50/p90): latency_s  output_tok  thinking_tok  prompt_tok  n")
    grand = sum(totals)
    for stage, short in STAGES:
        rs = calls.get(stage, [])
        if not rs:
            continue

        def col(key: str, scale: float = 1) -> str:
            vals = [r[key] / scale for r in rs if r.get(key) is not None]
            return f"{pct(vals, 50):.0f}/{pct(vals, 90):.0f}" if vals else "-"

        share = 100 * sum(j.get(stage, 0) for j in per_job) / grand
        print(f"  {short:7} {col('latency_ms', 1000):>8} {col('output_tokens'):>11} "
              f"{col('thinking_tokens'):>12} {col('prompt_tokens'):>11}  n={len(rs):<3} {share:5.1f}% of LLM time")

    action, direct = "story_adaptation_action_script", "story_adaptation_direction"
    saving = [min(j.get(action, 0), j.get(direct, 0)) for j in per_job if action in j and direct in j]
    if saving:
        print(f"\naction || direction saving (min of the two): p50={pct(saving, 50):.0f}s "
              f"p90={pct(saving, 90):.0f}s")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: analyze_story_adaptation_ai_calls.py <sa_calls.jsonl>")
    main(sys.argv[1])
