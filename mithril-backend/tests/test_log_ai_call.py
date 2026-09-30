"""#896: ai_call log lines carry job_id and token counts."""

import json
from types import SimpleNamespace

from app.observability import job_context_var
from app.providers.llm.gemini import log_ai_call


def _log(capsys, **kwargs) -> dict:
    log_ai_call(
        stage="id_converter_chunk",
        prompt_version="v1",
        model="gemini-2.5-flash",
        latency_ms=1234.56,
        status="success",
        **kwargs,
    )
    return json.loads(capsys.readouterr().out.strip())


def test_job_id_and_tokens_logged(capsys):
    token = job_context_var.set({"job_id": "job-abc"})
    try:
        usage = SimpleNamespace(
            prompt_token_count=900, candidates_token_count=300, thoughts_token_count=2100
        )
        record = _log(capsys, usage_metadata=usage)
    finally:
        job_context_var.reset(token)

    assert record["job_id"] == "job-abc"
    assert record["prompt_tokens"] == 900
    assert record["output_tokens"] == 300
    assert record["thinking_tokens"] == 2100


def test_no_context_no_usage(capsys):
    record = _log(capsys)
    assert record["job_id"] is None
    assert "thinking_tokens" not in record
