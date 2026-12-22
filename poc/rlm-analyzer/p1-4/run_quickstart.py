"""RLM PoC P1-4: the pinned RLM quickstart, run in the isolated runner (P1-3) on Gemini.

Same task as rlm/examples/quickstart.py (find SECRET_NUMBER in ~50k lines of random text: synthetic data only), changed:
environment "docker" with the rlm-runner image instead of "local", Gemini instead of OpenAI, max_depth=1, a fixed seed.
The key is read from GEMINI_API_KEY in this (host) process; the container gets none.

Run from the repo root:
  PATH="$PWD/poc/rlm-analyzer/runner:$HOME/.docker/bin:$PATH" GEMINI_API_KEY=... python poc/rlm-analyzer/p1-4/run_quickstart.py
"""

import json
import os
import random
import shutil
import string
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from rlm import RLM
from rlm.logger import RLMLogger

HERE = Path(__file__).resolve().parent
SHIM = HERE.parent / "runner" / "docker"
OUT = HERE / "out"
MODEL = "gemini-3.8-flash"
# --subcall: also make the model call llm_query, so a sub-call goes container -> host proxy -> Gemini (the gateway path).
SUBCALL = "--subcall" in sys.argv
CONFIRM = (" Before answering, you must call llm_query once with the line you found and ask it to repeat only the digits;"
           " answer with what it returns.") if SUBCALL else ""
SEED = 20261222

# Never start an unshimmed container: the shim is what adds the isolation flags.
found = shutil.which("docker")
if found is None or Path(found).resolve() != SHIM.resolve():
    raise SystemExit(f"docker on PATH is {found!r}, not the runner shim {SHIM}; put poc/rlm-analyzer/runner first on PATH")
if not os.environ.get("GEMINI_API_KEY"):
    raise SystemExit("GEMINI_API_KEY is not set")

rng = random.Random(SEED)
secret_number = rng.randint(100_000_000, 999_999_999)
filler = ["".join(rng.choices(string.ascii_lowercase + " ", k=120)) for _ in range(50_000)]
filler.insert(rng.randint(len(filler) // 3, 2 * len(filler) // 3), f"SECRET_NUMBER={secret_number}")
haystack = "\n".join(filler)

OUT.mkdir(exist_ok=True)
rlm = RLM(
    backend="gemini",
    backend_kwargs={"model_name": MODEL, "api_key": os.environ["GEMINI_API_KEY"]},
    environment="docker",
    environment_kwargs={"image": "rlm-runner"},
    max_depth=1,
    max_iterations=10,
    logger=RLMLogger(log_dir=str(OUT)),
    verbose=True,
)

started = datetime.now(timezone.utc)
t0 = time.perf_counter()
result = rlm.completion(
    "The context contains ~50k lines of random text with a single line "
    "matching the pattern SECRET_NUMBER=<digits>. Find and return ONLY the "
    f"numeric value.{CONFIRM}\n\n{haystack}"
)
seconds = time.perf_counter() - t0
finished = datetime.now(timezone.utc)

summary = {
    "task": "P1-4", "model": MODEL, "environment": "docker (rlm-runner, via runner/docker shim)", "max_depth": 1,
    "seed": SEED, "started_utc": started.isoformat(), "finished_utc": finished.isoformat(), "seconds": round(seconds, 2),
    "response": result.response, "secret_number": secret_number, "correct": str(secret_number) in result.response,
    "usage": result.usage_summary.to_dict(), "total_cost": result.usage_summary.total_cost,
    "subcall_mode": SUBCALL, "log": Path(rlm.logger.log_file_path).name,
}
# Iterations and sub-calls from RLM's own log. At the pinned SHA the on_iteration_* hooks are never called and the
# on_subcall_* hooks fire only for child RLMs (max_depth > 1); llm_query calls are recorded only here, as rlm_calls.
# The log also holds the REPL's locals (the whole context) on every iteration, so it is never committed (.gitignore).
iterations = []
for line in open(rlm.logger.log_file_path, encoding="utf-8"):
    entry = json.loads(line)
    if entry.get("type") != "iteration":
        continue
    calls = [c for block in entry["code_blocks"] for c in (block["result"].get("rlm_calls") or [])]
    iterations.append({
        "iteration": entry["iteration"], "logged_at_local": entry["timestamp"], "seconds": round(entry["iteration_time"], 2),
        "final_answer": entry["final_answer"],
        "subcalls": [{"model": c.get("root_model"), "seconds": round(c.get("execution_time") or 0, 2),
                      "prompt": str(c.get("prompt"))[:200], "response": str(c.get("response"))[:200],
                      "usage": c.get("usage_summary"), "error": c.get("error")} for c in calls],
    })
summary["iterations"] = iterations
summary["subcalls"] = sum(len(i["subcalls"]) for i in iterations)
(OUT / ("summary_subcall.json" if SUBCALL else "summary.json")).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2, ensure_ascii=False))
