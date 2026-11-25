"""#1059 step 0: does the provider accept review.schema.json for RC3 prompt 07, and at what cost?

Reads one existing run (Firestore) and its source (S3), makes a PAID model call with ``--pay``, and writes the request
and reply to a local folder. Nothing is written to Firestore or S3 and nothing is booked on the credits ledger.
The provider may repeat the request (transient error, empty or unparsable reply), so ``--pay`` can cost more than one.

Usage (from mithril-backend/):
    python -m scripts.probe_rc3_semantic_review PROJECT_ID RUN_ID --out DIR          # request only, free
    python -m scripts.probe_rc3_semantic_review PROJECT_ID RUN_ID --out DIR --pay    # paid
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any


async def probe(project_id: str, run_id: str, out: Path, pay: bool) -> int:
    from app.config import get_settings
    from app.core import rc3_fidelity, rc3_script
    from app.core import rc3_semantic_review as core
    from app.prompts.rc3_templates import ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT as PROMPT
    from app.providers.llm import get_llm_provider
    from app.services.credits import get_text_cost
    from app.services.firestore import get_rc3_run_service
    from app.services.s3 import download_text_object
    from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, call_stage

    settings = get_settings()
    runs = get_rc3_run_service()
    run = await runs.get_run(project_id, run_id)
    if not run or run.get("status") != "ready":
        print("The run is missing or not ready", file=sys.stderr)
        return 1
    text = await download_text_object(run["source"]["s3Key"])
    paragraphs = rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))
    stored = await runs.get_fidelity_contract(project_id, run["source"].get("partIndex") or 0)
    contract, skipped = rc3_fidelity.select_contract(stored, rc3_fidelity.run_story(run, text))
    payload = core.build_payload(run, paragraphs, contract, None)

    out.mkdir(parents=True, exist_ok=True)

    def save(name: str, data: Any) -> None:
        (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    save("request.json", payload)
    print(f"paragraphs={len(paragraphs)} contract={(contract or {}).get('digest')} skipped={skipped}")
    if not pay:
        print("No call made (pass --pay for a paid call)")
        return 0

    class LocalRecorder(CallRecorder):
        async def record_call(self, **call: Any) -> None:
            save("call.json", call)
            self.calls.append(call)

    async def no_write(fields: dict[str, Any]) -> None:
        return None

    provider_id, model = settings.rc3_semantic_review_llm_provider, settings.rc3_semantic_review_llm_model
    recorder = LocalRecorder("", no_write, job=None)
    failed = None
    try:
        await call_stage(
            recorder,
            provider=get_llm_provider(provider_id),
            provider_id=provider_id,
            model=model,
            api_key=settings.gemini_api_key or "",
            template=PROMPT,
            stage="rc3_semantic_review",
            schema_name="review",
            file_name="07.json",
            payload=payload,
            validator=core.reply_errors,
        )
    except RunStoppedError as stop:
        failed = str(stop)
    call = recorder.calls[0]
    usage = call["usage"]
    cost = get_text_cost(model, usage["inputTokens"], usage["outputTokens"], usage["thinkingTokens"]) if usage else None
    result = {"accepted": failed is None, "error": failed, "model": model, "usage": usage,
              "latencyMs": call["latency_ms"], "costUsd": cost}
    save("result.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if failed is None else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project_id")
    parser.add_argument("run_id")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pay", action="store_true", help="make the paid call")
    args = parser.parse_args()
    return asyncio.run(probe(args.project_id, args.run_id, args.out, args.pay))


if __name__ == "__main__":
    raise SystemExit(main())
