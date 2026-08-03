"""Prompt provenance stamping on Firestore job docs (#716).

Same field family as the #566 artifact-provenance work — camelCase, additive,
optional — even though `JobDocument`'s other top-level fields are snake_case.
Provenance is consumed by the frontend (#712) alongside other camelCase
`result` fields, so it follows that convention rather than the job doc's.

Call `record_prompt_call` once per LLM call, right where the resolved model
is known (the local variable already passed into `provider.generate_structured`
/ `provider.generate` — NOT `PromptTemplate.model`, which is only the
declared default and is silently bypassed by `{STAGE}_LLM_MODEL` overrides).
"""

from app.prompts.base import PromptTemplate
from app.services.firestore import JobQueueService


async def record_prompt_call(
    job_queue_service: JobQueueService,
    job_id: str,
    template: PromptTemplate,
    resolved_model: str,
) -> None:
    await job_queue_service.append_prompt_provenance(
        job_id,
        prompt_id=template.id,
        prompt_version=template.version,
        prompt_hash=template.content_hash,
        prompt_model=resolved_model,
    )
