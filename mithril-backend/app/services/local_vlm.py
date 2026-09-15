"""The vision-language model behind WP5's output-vs-intent evaluator.

This is the seam `shot_intent.PredictFn` describes, on the production side. It owns one
thing — turning (frames, question) into a short answer — and nothing about what to ask or
how to score the reply, which live in `app/core/shot_intent.py` and are shared with
`scripts/probe_vlm_accuracy.py` so the probe's ranking transfers to what actually ships.

MODEL: Qwen/Qwen2.5-VL-32B-Instruct
--------------------------------------
Picked on the cost measurement plus a deliberate asymmetry, NOT on an accuracy comparison
— that comparison (`probe_vlm_accuracy.py`) needs a 30-50 clip labelled set that did not
exist when the pick had to be made. What was measured (#876, synthetic frames):

  * the worst configuration (32B, 32 frames, 3x voting) clears the whole 592-render
    corpus in under 7 GPU-hours, so throughput does not constrain the choice;
  * 32B costs ~2.4x of 7B, not the 4.5x its parameter count suggests;
  * 72B is ~144GB at BF16 and does not fit one 96GB card.

The asymmetry: the task is fine-grained visual discrimination (a 7-rung framing ladder,
8 camera movements, from 8-16 stills). A model that is too weak does not score slightly
lower — it produces an evaluator that cannot fire, which #870 would then be calibrating
against noise. Overspending GPU-hours we demonstrably have is the cheaper mistake.

SWAPPING IT IS ONE SETTING. `gpu_eval_vlm_model` overrides the repo, and everything else
here is model-agnostic. When the accuracy probe runs on a real set, a 7B that matches 32B
should be adopted and the speedup taken — picking early deferred that measurement, it did
not cancel it.

RESIDENCY. The checkpoint is ~64GB on disk and takes minutes to load, so it is process-
cached and never unloaded per job: `gpu_eval_generation.EVALUATOR_QUEUE` puts this
evaluator on the "vlm" queue precisely so one consumer holds one copy. Do not call this
from the CPU worker — the import of torch/transformers is deliberately function-local so
that importing this module stays free.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_VLM_REPO = "Qwen/Qwen2.5-VL-32B-Instruct"

# Answers are one enum value or one integer. 16 tokens is slack for a model that wraps it
# in a short sentence; `shot_intent.parse_enum` recovers the value from that. Anything
# longer is a model ignoring the instruction, and truncation makes it visible.
MAX_NEW_TOKENS = 16

# One process-wide handle. A lock rather than a bare module global because the Taskiq
# worker can dispatch concurrently and two threads racing a 64GB load would OOM the card.
_LOCK = threading.Lock()
_HANDLE: tuple[Any, Any] | None = None


def _load(repo: str) -> tuple[Any, Any]:
    """Load (processor, model) onto cuda:0. Torch imports stay in here on purpose."""
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor

    logger.info("[LOCAL-VLM] loading %s (first call blocks; ~64GB checkpoint)", repo)
    processor = AutoProcessor.from_pretrained(repo)
    model = AutoModelForImageTextToText.from_pretrained(
        repo, dtype=torch.bfloat16, device_map="cuda:0"
    )
    model.eval()
    logger.info("[LOCAL-VLM] loaded %s", repo)
    return processor, model


def get_handle(repo: str | None = None) -> tuple[Any, Any]:
    """Process-cached (processor, model), loading on first use."""
    global _HANDLE
    with _LOCK:
        if _HANDLE is None:
            from app.config import get_settings

            resolved = repo or getattr(get_settings(), "gpu_eval_vlm_model", None) or DEFAULT_VLM_REPO
            _HANDLE = _load(resolved)
        return _HANDLE


def is_available() -> bool:
    """Whether a CUDA device is present. Used to fail *open* rather than crash a worker
    that was scheduled onto the wrong queue — an evaluator that cannot run must return
    `not_applicable`, never a pass and never an exception that looks like a bug."""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001 — torch absent on the CPU image is not an error here
        return False


def predict(frame_paths: list[str], prompt: str, repo: str | None = None) -> str:
    """One VLM call: some frame image paths plus a question, one short answer.

    Matches `shot_intent.PredictFn`. Greedy decode (`do_sample=False`) because a verdict
    that changes between two runs of the same clip is not a measurement — the probe ranked
    models under greedy decode, so production must not quietly differ.
    """
    import torch
    from PIL import Image

    processor, model = get_handle(repo)
    images = [Image.open(path).convert("RGB") for path in frame_paths]
    messages = [{
        "role": "user",
        "content": [{"type": "image", "image": im} for im in images]
                   + [{"type": "text", "text": prompt}],
    }]
    inputs = processor.apply_chat_template(
        messages,
        add_generation_prompt=True,
        tokenize=True,
        return_dict=True,
        return_tensors="pt",
    ).to("cuda:0")

    with torch.inference_mode():
        out_ids = model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False)

    return processor.batch_decode(
        out_ids[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True
    )[0]
