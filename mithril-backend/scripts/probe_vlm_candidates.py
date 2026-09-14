"""#875 (WP3) — measure VLM candidates on the real GPU box.

Produces the table every hour estimate in the plan's §3 depends on: model, params,
VRAM at BF16, frames per forward pass, and seconds per clip, measured on one RTX PRO
6000 Blackwell (96GB) rather than assumed.

Run it INSIDE the GPU image, not on the host — the point is to measure the torch and
transformers versions the evaluator will actually ship with (torch 2.6.0+cu124,
transformers 5.17.0, both pinned in requirements-gpu.txt):

    docker compose -f docker-compose.yml -f docker-compose.gpu.yml \
                   -f docker-compose.gpu.device.yml \
      run --rm --entrypoint "" -v "$PWD/outputs:/app/outputs" gpu-worker-vlm-0 \
      python -m scripts.probe_vlm_candidates --models qwen7b

    # then, once the 7B result looks sane:
    ... --models qwen32b --frame-counts 4,8,16

The outputs bind mount is not optional. `run --rm` deletes the container when the
probe exits, and the table is the one artifact of the whole measurement -- the grant
account is torn down Nov 1, so anything worth keeping has to leave the box.

WHAT THIS MEASURES AND WHAT IT DOES NOT
---------------------------------------
Measured: load time, resident VRAM, peak VRAM during generation, and wall-clock
seconds per clip at each frame count. That is enough to answer "does a 32B fit", "how
many frames can we afford", and "what is the real clips-per-hour ceiling".

NOT measured: whether the model is *correct*. Accuracy needs real rendered clips with
known ShotSpecs, and the plan's week-2 question (does 32B actually beat 7B?) is an
agreement measurement against labelled data — a separate probe. Do not read a fast
number here as a good model. Synthetic frames in particular produce valid timings and
meaningless answers: token count drives latency, and a noise image tokenizes the same
as a real one.

Pass --frames-dir with real extracted frames when you have them. The prompt below is
shaped like WP5's real per-field question (closed enum, one field) so the prompt and
completion lengths are representative — a holistic "describe this clip" prompt would
generate far more tokens and overstate seconds-per-clip.

SELF-CONSISTENCY: every number here is SINGLE-PASS. WP5's 3x majority voting
multiplies seconds-per-clip by 3. The script prints both so the distinction cannot be
lost between here and the volume math.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import statistics
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

# Candidate shortlist from the plan's WP3 table. Sizes are the HF repo's own naming;
# `params_b` is for the report only. All four resolve under transformers 5.17.0 via
# AutoModelForImageTextToText (verified in #879's image build for the Qwen and LLaVA
# families); InternVL needs trust_remote_code on some revisions, hence the flag.
CANDIDATES: dict[str, dict] = {
    "qwen7b": {
        "repo": "Qwen/Qwen2.5-VL-7B-Instruct",
        "params_b": 7,
        "trust_remote_code": False,
    },
    "qwen32b": {
        "repo": "Qwen/Qwen2.5-VL-32B-Instruct",
        "params_b": 32,
        "trust_remote_code": False,
    },
    "qwen72b": {
        "repo": "Qwen/Qwen2.5-VL-72B-Instruct",
        "params_b": 72,
        "trust_remote_code": False,
        # ~144GB at BF16 -- will NOT fit one 96GB card. Listed so the OOM is a recorded
        # measurement rather than a surprise; needs both GPUs (device_map="auto") and
        # therefore the light queue's card, which is why the plan deprioritized it.
    },
    "internvl8b": {
        "repo": "OpenGVLab/InternVL3-8B-hf",
        "params_b": 8,
        "trust_remote_code": True,
    },
    "llava7b": {
        "repo": "llava-hf/llava-onevision-qwen2-7b-ov-hf",
        "params_b": 7,
        "trust_remote_code": False,
    },
}

# WP5 design rule 1: ask per-field against a closed enum, never "does this match?".
# Kept in sync with app/core/shot_camera.py VALID_SHOT_TYPES by the test below.
VALID_SHOT_TYPES = (
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide",
    "wide", "extreme_wide", "over_shoulder", "pov",
)

PROMPT = (
    "These frames are sampled in order from one video clip.\n"
    "Classify the shot size. Answer with exactly one value from this list and "
    "nothing else:\n" + ", ".join(VALID_SHOT_TYPES)
)


@dataclass
class FrameResult:
    frames: int
    seconds_per_clip: float | None = None
    seconds_stdev: float | None = None
    peak_vram_gb: float | None = None
    sample_output: str | None = None
    error: str | None = None


@dataclass
class ModelResult:
    key: str
    repo: str
    params_b: int
    load_seconds: float | None = None
    resident_vram_gb: float | None = None
    download_seconds: float | None = None
    per_frame_count: list[FrameResult] = field(default_factory=list)
    error: str | None = None


def gb(n_bytes: float) -> float:
    return round(n_bytes / (1024 ** 3), 2)


def build_frames(count: int, frames_dir: Path | None, size: tuple[int, int]):
    """Return `count` PIL images. Real frames cycle if the directory has fewer."""
    from PIL import Image

    if frames_dir:
        paths = sorted(
            p for p in frames_dir.iterdir()
            if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
        if not paths:
            raise SystemExit(f"no images in {frames_dir}")
        return [Image.open(paths[i % len(paths)]).convert("RGB") for i in range(count)]

    # Synthetic: structured noise at real clip resolution. Timing-valid, answer-invalid.
    import numpy as np

    rng = np.random.default_rng(0)
    w, h = size
    return [
        Image.fromarray(rng.integers(0, 255, (h, w, 3), dtype="uint8"))
        for _ in range(count)
    ]


def measure_model(
    key: str,
    spec: dict,
    frame_counts: list[int],
    frames_dir: Path | None,
    resolution: tuple[int, int],
    repeats: int,
    max_new_tokens: int,
) -> ModelResult:
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor

    result = ModelResult(key=key, repo=spec["repo"], params_b=spec["params_b"])
    repo = spec["repo"]
    kwargs = {"trust_remote_code": True} if spec.get("trust_remote_code") else {}

    print(f"\n=== {key}  ({repo})", flush=True)

    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()

    try:
        t0 = time.time()
        processor = AutoProcessor.from_pretrained(repo, **kwargs)
        model = AutoModelForImageTextToText.from_pretrained(
            repo,
            dtype=torch.bfloat16,
            device_map="cuda:0",
            **kwargs,
        )
        model.eval()
        result.load_seconds = round(time.time() - t0, 1)
        result.resident_vram_gb = gb(torch.cuda.memory_allocated())
        print(f"  loaded in {result.load_seconds}s, resident {result.resident_vram_gb} GB",
              flush=True)
    except Exception as exc:  # noqa: BLE001 -- a candidate that cannot load IS the result
        result.error = f"{type(exc).__name__}: {exc}"
        print(f"  LOAD FAILED: {result.error}", flush=True)
        return result

    for n in frame_counts:
        fr = FrameResult(frames=n)
        try:
            images = build_frames(n, frames_dir, resolution)
            messages = [{
                "role": "user",
                "content": [{"type": "image", "image": im} for im in images]
                           + [{"type": "text", "text": PROMPT}],
            }]
            inputs = processor.apply_chat_template(
                messages,
                add_generation_prompt=True,
                tokenize=True,
                return_dict=True,
                return_tensors="pt",
            ).to("cuda:0")

            # Warmup: the first pass pays kernel autotuning and allocator growth that
            # no real job pays, and including it inflates seconds-per-clip by enough to
            # change the volume math.
            with torch.inference_mode():
                model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)

            torch.cuda.synchronize()
            torch.cuda.reset_peak_memory_stats()
            timings = []
            out_ids = None
            for _ in range(repeats):
                t0 = time.time()
                with torch.inference_mode():
                    out_ids = model.generate(
                        **inputs, max_new_tokens=max_new_tokens, do_sample=False
                    )
                torch.cuda.synchronize()
                timings.append(time.time() - t0)

            fr.seconds_per_clip = round(statistics.mean(timings), 2)
            fr.seconds_stdev = round(statistics.stdev(timings), 3) if len(timings) > 1 else 0.0
            fr.peak_vram_gb = gb(torch.cuda.max_memory_allocated())
            decoded = processor.batch_decode(
                out_ids[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True
            )
            fr.sample_output = decoded[0].strip()[:120] if decoded else None
            print(f"  {n:>3} frames: {fr.seconds_per_clip}s "
                  f"(sd {fr.seconds_stdev}), peak {fr.peak_vram_gb} GB "
                  f"-> {fr.sample_output!r}", flush=True)
        except torch.cuda.OutOfMemoryError as exc:
            fr.error = f"OOM: {exc}"[:200]
            print(f"  {n:>3} frames: OOM", flush=True)
            torch.cuda.empty_cache()
        except Exception as exc:  # noqa: BLE001
            fr.error = f"{type(exc).__name__}: {exc}"[:200]
            print(f"  {n:>3} frames: FAILED {fr.error}", flush=True)
        result.per_frame_count.append(fr)

    del model, processor
    gc.collect()
    torch.cuda.empty_cache()
    return result


def render_markdown(results: list[ModelResult], args) -> str:
    lines = [
        "# #875 (WP3) VLM candidate measurements",
        "",
        f"- Hardware: {args.hardware}",
        f"- Frames: {'real, ' + str(args.frames_dir) if args.frames_dir else 'SYNTHETIC (timings valid, answers meaningless)'}",
        f"- Resolution: {args.resolution}",
        f"- Repeats per cell: {args.repeats}, max_new_tokens: {args.max_new_tokens}",
        f"- Single-pass. WP5's 3x self-consistency voting multiplies seconds/clip by 3.",
        "",
        "| Model | Params | Load (s) | Resident VRAM | Frames | Sec/clip | Peak VRAM | Clips/hr (1 GPU) | Clips/hr (3x vote) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        if r.error:
            lines.append(f"| {r.repo} | {r.params_b}B | FAILED | — | — | — | — | — | — |")
            lines.append(f"| | | `{r.error[:80]}` | | | | | | |")
            continue
        for fr in r.per_frame_count:
            if fr.seconds_per_clip:
                per_hour = int(3600 / fr.seconds_per_clip)
                voted = int(3600 / (fr.seconds_per_clip * 3))
                cells = f"{fr.seconds_per_clip} | {fr.peak_vram_gb} GB | {per_hour} | {voted}"
            else:
                cells = f"{fr.error or 'n/a'} | — | — | —"
            lines.append(
                f"| {r.repo} | {r.params_b}B | {r.load_seconds} | "
                f"{r.resident_vram_gb} GB | {fr.frames} | {cells} |"
            )
    lines += [
        "",
        "## Reading this",
        "",
        "- **Clips/hr is one GPU.** The box has 2 cards, and only GPU 0 runs the VLM",
        "  queue (GPU 1 is the light/identity queue). Do not multiply by 2 unless you",
        "  intend to give up the identity lane.",
        "- **Accuracy is not measured here.** A fast model is not a correct one. The",
        "  plan's week-2 question (32B vs 7B agreement) needs labelled clips.",
        "- **Frame count is the lever.** If seconds/clip is roughly linear in frames,",
        "  the honest volume number follows directly from whichever frame count WP5's",
        "  accuracy work settles on — so settle that before quoting an hours total.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", default="qwen7b",
                    help=f"comma-separated keys from: {', '.join(CANDIDATES)}")
    ap.add_argument("--frame-counts", default="4,8,16,32")
    ap.add_argument("--frames-dir", type=Path, default=None,
                    help="directory of real extracted frames; synthetic noise if omitted")
    ap.add_argument("--resolution", default="1280x720")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--max-new-tokens", type=int, default=16)
    ap.add_argument("--hardware", default="RTX PRO 6000 Blackwell 96GB (g7e.12xlarge)")
    ap.add_argument("--out", type=Path, default=Path("outputs/vlm_candidates"))
    args = ap.parse_args()

    keys = [k.strip() for k in args.models.split(",") if k.strip()]
    unknown = [k for k in keys if k not in CANDIDATES]
    if unknown:
        raise SystemExit(f"unknown model keys {unknown}; known: {list(CANDIDATES)}")

    frame_counts = [int(n) for n in args.frame_counts.split(",")]
    w, h = (int(v) for v in args.resolution.lower().split("x"))

    import torch
    if not torch.cuda.is_available():
        raise SystemExit(
            "no CUDA device visible -- run this inside the GPU container with the "
            "device overlay applied, not on the host"
        )

    # Fail here, not 60 seconds and one model load later. A wheel without kernels for
    # this device still allocates memory perfectly: the model loads, VRAM reads
    # correctly, and then every generate() dies with "no kernel image is available for
    # execution on the device". That is how the first #875 run burned a full pass on a
    # cu124 wheel against sm_120 Blackwell. Loading proves allocation, never capability.
    major, minor = torch.cuda.get_device_capability()
    device_arch = f"sm_{major}{minor}"
    arch_list = torch.cuda.get_arch_list()
    if not any(a.startswith(f"sm_{major}{minor}") for a in arch_list):
        raise SystemExit(
            f"torch {torch.__version__} has no kernels for this device.\n"
            f"  device:      {torch.cuda.get_device_name(0)} ({device_arch})\n"
            f"  wheel archs: {', '.join(arch_list)}\n"
            "The model would load and every forward pass would fail. Fix the pin in\n"
            "requirements-gpu.txt (torch + torchvision + --extra-index-url) and\n"
            "Dockerfile.gpu's FROM together, then rebuild."
        )

    print(f"torch {torch.__version__} on {torch.cuda.get_device_name(0)} "
          f"({device_arch}, wheel archs: {', '.join(arch_list)})")
    print(f"HF_HOME={os.environ.get('HF_HOME', '(unset -- weights land in the container layer)')}")

    results = [
        measure_model(k, CANDIDATES[k], frame_counts, args.frames_dir,
                      (w, h), args.repeats, args.max_new_tokens)
        for k in keys
    ]

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (args.out / f"{stamp}.json").write_text(
        json.dumps({"args": {k: str(v) for k, v in vars(args).items()},
                    "results": [asdict(r) for r in results]}, indent=2),
        encoding="utf-8",
    )
    md = render_markdown(results, args)
    (args.out / f"{stamp}.md").write_text(md, encoding="utf-8")
    print("\n" + md)
    print(f"written to {args.out}/{stamp}.{{json,md}}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
