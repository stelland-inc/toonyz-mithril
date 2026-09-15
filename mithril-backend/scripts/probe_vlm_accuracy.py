"""#875 (WP3) — does 32B actually beat 7B? The measurement the timing probe could not make.

`probe_vlm_candidates.py` answered "can we afford it": on one RTX PRO 6000 Blackwell the
worst configuration in the table (32B, 32 frames, 3x voting) still clears the entire
592-render corpus in under seven GPU-hours, and 32B costs ~2.4x of 7B rather than the 4.5x
its parameter count suggests. So cost has no vote in the model pick. Accuracy does, and
that probe measured none of it — it ran on synthetic noise, which tokenizes like a real
frame and therefore yields valid timings and worthless answers.

This script runs the candidates over the real pair set built by
`build_shotspec_eval_set.py` and reports per-field agreement with the `ShotSpec` each clip
was rendered from.

    python -m scripts.probe_vlm_accuracy --set outputs/shotspec_eval_set \
        --models qwen7b,qwen32b --frame-counts 8,16

Run it inside the GPU image with the device overlay, same as the timing probe, and bind
`outputs/` — `run --rm` deletes the container and the grant account is torn down Nov 1.

WHAT "AGREEMENT" MEANS HERE, AND WHAT IT DOES NOT
-------------------------------------------------
The ground truth is not a human label. It is parsed out of the clip's `dynamicDescription`
prose by `shot_prose.parse_shot_prose` — the field the video prompt is actually built from,
so it is what the render reflects.

It is deliberately NOT `ShotSpec.shot_type` / `.camera_movement`. Those are
`select_shot_and_camera`'s *instruction*, written into the storyboard prompt as a
"Shot: close_up / static" line at `storyboard_generation.py:500`; the storyboard model
overrides that line and its answer is what ships. On the corpus this was built against the
two disagreed on 9/9 clips for shot size and 6/9 for movement, so scoring against the enums
would have measured that override rather than the VLM. Both are kept in the manifest and in
`disagreements.jsonl` so the #655 question — should the instruction win? — stays askable.

A disagreement is still ambiguous between two causes:

    (a) the VLM misread the frames, or
    (b) the render did not follow the intent.

(b) is the thing WP5 exists to catch, which means a perfect score here would be bad news —
it would say the evaluator can never fire. **Absolute agreement is therefore not an
accuracy number and must not be quoted as one.**

What survives the ambiguity is the *relative* comparison. Both models see identical frames
and identical specs, so (b) is held constant across them: if 32B agrees with intent more
often than 7B, 32B is reading frames better. That comparison is all #875 needs to pick a
model, and it is the only claim this script makes. Turning agreement into an accuracy
number, and then into #870's false-positive rate, needs PD to adjudicate disagreements —
which is why every disagreement is written to `disagreements.jsonl` in a form a human can
rule on directly.

TWO THINGS DELIBERATELY NOT ASKED
----------------------------------
* **Duration.** ffprobe owns it (#869). Spending VLM seconds on a subtraction is waste.
* **Character identity.** "Is AREL in this frame" is unanswerable without a reference
  image; that is WP4's embedding job, not the VLM's. What is asked instead is the countable
  proxy — how many distinct people are visible — against `len(ShotSpec.characters)`.

`style_mood` and `archetype` are taste, excluded by `shot_spec.py`'s design rule 1. They
are passed as context in the prompt and never scored.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import re
import statistics
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from scripts.probe_vlm_candidates import CANDIDATES

# Kept in sync with `app/core/shot_camera.py` by `tests/test_probe_vlm_accuracy.py`.
# Imported rather than re-typed would be better, but this script also has to run inside
# the GPU image against a checked-out tree, and the import already works there — so it
# is imported, and the literal below exists only as the ORDERED ladder, which the enum
# in shot_camera.py is not documented to guarantee.
from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES

# Framing ladder, tightest to widest. `over_shoulder` and `pov` are camera positions
# rather than sizes and sit off the ladder, so adjacency is undefined for them.
_SHOT_LADDER = (
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide",
    "wide", "extreme_wide",
)


def _prompt_shot_type() -> str:
    return (
        "These frames are sampled in order from one video clip.\n"
        "Classify the shot size of the clip as a whole. Answer with exactly one value "
        "from this list and nothing else:\n" + ", ".join(VALID_SHOT_TYPES)
    )


def _prompt_camera_movement() -> str:
    return (
        "These frames are sampled in order from one video clip.\n"
        "Classify the dominant camera movement across the clip. Answer with exactly one "
        "value from this list and nothing else:\n" + ", ".join(VALID_CAMERA_MOVEMENTS)
    )


def _prompt_character_count() -> str:
    return (
        "These frames are sampled in order from one video clip.\n"
        "How many distinct people are visible in the clip? Count each person once even "
        "if they appear in several frames. Answer with a single integer and nothing else."
    )


def _parse_enum(raw: str, allowed: tuple[str, ...]) -> str | None:
    """Normalize a model answer to one enum value, or None if it is not one.

    Unparseable is tracked separately from wrong on purpose: a model that cannot follow a
    closed-enum instruction has a prompt problem, not an accuracy problem, and merging the
    two would hide a fixable failure inside a model-quality number.
    """
    text = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if text in allowed:
        return text
    # A model that answers in a sentence still usually names exactly one legal value.
    # `\b` is useless here: every separator has been normalized to `_`, which is a word
    # character, so `\bwide\b` never matches inside "a_wide_shot". Treat `_` as a
    # boundary instead, then drop any hit contained in a longer hit — otherwise
    # "medium_wide" reads as the three-way ambiguity {medium, wide, medium_wide}.
    hits = [
        value for value in allowed
        if re.search(rf"(?<![a-z0-9]){value}(?![a-z0-9])", text)
    ]
    hits = [v for v in hits if not any(v != other and v in other for other in hits)]
    return hits[0] if len(hits) == 1 else None


def _parse_int(raw: str) -> int | None:
    match = re.search(r"-?\d+", raw)
    return int(match.group()) if match else None


def _shot_distance(predicted: str, expected: str) -> int | None:
    """Rungs apart on the framing ladder, or None if either value is off it.

    A `medium` read as `medium_wide` is a different failure from a `close_up` read as
    `extreme_wide`, and a single agreement percentage cannot tell them apart. Near-miss
    rate is what says whether a shot-size gate would be usable at all.
    """
    if predicted not in _SHOT_LADDER or expected not in _SHOT_LADDER:
        return None
    return abs(_SHOT_LADDER.index(predicted) - _SHOT_LADDER.index(expected))


FIELDS = {
    "shot_type": {
        "prompt": _prompt_shot_type,
        "enum": VALID_SHOT_TYPES,
        "kind": "enum",
    },
    "camera_movement": {
        "prompt": _prompt_camera_movement,
        "enum": VALID_CAMERA_MOVEMENTS,
        "kind": "enum",
    },
    "character_count": {
        "prompt": _prompt_character_count,
        "enum": None,
        "kind": "int",
    },
}


@dataclass
class FieldScore:
    field_name: str
    scored: int = 0
    agreed: int = 0
    unparseable: int = 0
    near_miss: int = 0          # one rung off the framing ladder; shot_type only
    confusions: list[str] = field(default_factory=list)

    @property
    def agreement(self) -> float | None:
        return round(self.agreed / self.scored, 3) if self.scored else None

    @property
    def within_one(self) -> float | None:
        if self.field_name != "shot_type" or not self.scored:
            return None
        return round((self.agreed + self.near_miss) / self.scored, 3)


@dataclass
class CellResult:
    """One (model, frame count) cell."""

    model_key: str
    repo: str
    params_b: int
    frames: int
    seconds_per_question: float | None = None
    fields: dict[str, FieldScore] = field(default_factory=dict)
    # job_id -> field -> bool, for the paired model-vs-model comparison below.
    per_item: dict[str, dict[str, bool]] = field(default_factory=dict)
    error: str | None = None


def _load_set(set_dir: Path) -> tuple[list[dict], int]:
    manifest = json.loads((set_dir / "manifest.json").read_text(encoding="utf-8"))
    pairs = manifest.get("pairs", [])
    if not pairs:
        raise SystemExit(f"{set_dir}/manifest.json has no pairs — run build_shotspec_eval_set first")
    return pairs, int(manifest.get("frames_per_clip", len(pairs[0]["frames"])))


def _subsample(frames: list[str], count: int) -> list[str]:
    """Evenly spaced subset of the extracted frames.

    The set is built once at the highest frame count and subsampled here so every cell
    sees the same underlying clip coverage — re-extracting per frame count would confound
    the frame-count comparison with different sample points.
    """
    if count >= len(frames):
        return frames
    if count == 1:
        return [frames[len(frames) // 2]]
    step = (len(frames) - 1) / (count - 1)
    return [frames[round(i * step)] for i in range(count)]


def _expected(pair: dict, field_name: str):
    """Ground truth for one scored field, or None when the pair carries no label for it.

    `shot_type` and `camera_movement` come from `prose_label`, NOT from `spec`. The `spec`
    enums are `select_shot_and_camera`'s instruction to the storyboard model, which the
    model overrides — 9/9 on shot size, 6/9 on movement, on the corpus this was built
    against — and its override is what the video prompt was written from. Scoring against
    the enums would measure that override, not the VLM. See `build_shotspec_eval_set.py`.

    A two-stage clip is scored on its OPENING framing. There is no single correct answer
    for "ECU ... then pulls out to a CU", so the close is carried in the manifest for
    attribution and never silently credited as a second right answer.
    """
    spec = pair["spec"]
    if field_name == "character_count":
        characters = spec.get("characters") or []
        return len(characters) if characters else None

    label = pair.get("prose_label") or {}
    if field_name == "shot_type":
        return label.get("opening_shot")
    if field_name == "camera_movement":
        return label.get("primary_move")
    return spec.get(field_name)


def measure_cell(
    model_key: str,
    spec: dict,
    pairs: list[dict],
    set_dir: Path,
    frames: int,
    max_new_tokens: int,
) -> CellResult:
    import torch
    from PIL import Image
    from transformers import AutoModelForImageTextToText, AutoProcessor

    result = CellResult(
        model_key=model_key, repo=spec["repo"], params_b=spec["params_b"], frames=frames
    )
    kwargs = {"trust_remote_code": True} if spec.get("trust_remote_code") else {}

    print(f"\n=== {model_key} @ {frames} frames  ({spec['repo']})", flush=True)
    try:
        processor = AutoProcessor.from_pretrained(spec["repo"], **kwargs)
        model = AutoModelForImageTextToText.from_pretrained(
            spec["repo"], dtype=torch.bfloat16, device_map="cuda:0", **kwargs
        )
        model.eval()
    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"
        print(f"  LOAD FAILED: {result.error}", flush=True)
        return result

    for name in FIELDS:
        result.fields[name] = FieldScore(field_name=name)
    timings: list[float] = []
    disagreements: list[dict] = []

    for pair in pairs:
        images = [
            Image.open(set_dir / rel).convert("RGB")
            for rel in _subsample(pair["frames"], frames)
        ]
        result.per_item.setdefault(pair["job_id"], {})

        for name, cfg in FIELDS.items():
            expected = _expected(pair, name)
            if expected is None:
                continue  # design rule 3: no intent recorded, nothing to score
            score = result.fields[name]
            score.scored += 1

            messages = [{
                "role": "user",
                "content": [{"type": "image", "image": im} for im in images]
                           + [{"type": "text", "text": cfg["prompt"]()}],
            }]
            inputs = processor.apply_chat_template(
                messages,
                add_generation_prompt=True,
                tokenize=True,
                return_dict=True,
                return_tensors="pt",
            ).to("cuda:0")

            t0 = time.time()
            with torch.inference_mode():
                out_ids = model.generate(
                    **inputs, max_new_tokens=max_new_tokens, do_sample=False
                )
            torch.cuda.synchronize()
            timings.append(time.time() - t0)

            raw = processor.batch_decode(
                out_ids[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True
            )[0]
            predicted = (
                _parse_int(raw) if cfg["kind"] == "int" else _parse_enum(raw, cfg["enum"])
            )

            if predicted is None:
                score.unparseable += 1
                result.per_item[pair["job_id"]][name] = False
                continue

            agreed = predicted == expected
            result.per_item[pair["job_id"]][name] = agreed
            if agreed:
                score.agreed += 1
                continue

            score.confusions.append(f"{expected}->{predicted}")
            if name == "shot_type" and _shot_distance(str(predicted), str(expected)) == 1:
                score.near_miss += 1
            disagreements.append({
                "job_id": pair["job_id"],
                "video_url": pair["video_url"],
                "field": name,
                "expected": expected,
                "predicted": predicted,
                "raw": raw.strip()[:200],
                "model": model_key,
                "frames": frames,
                "adaptation_join": pair["adaptation_join"],
                # Everything a human needs to rule "VLM wrong" vs "render ignored intent"
                # without opening Firestore. This file is the input to #870.
                "action": pair["spec"].get("action"),
                "static_description": pair["spec"].get("static_description"),
                # The prose the label was parsed out of, so an adjudicator can check the
                # parse itself rather than trusting it — and the closing framing, which is
                # the most likely innocent explanation for a shot_type miss.
                "label_source_text": (pair.get("prose_label") or {}).get("source_text"),
                "closing_shot": (pair.get("prose_label") or {}).get("closing_shot"),
                "is_multi_stage": (pair.get("prose_label") or {}).get("is_multi_stage"),
                # What the enums asked for. A disagreement that matches this is the VLM
                # siding with the instruction the render ignored.
                "enum_shot_type": pair["spec"].get("shot_type"),
                "enum_camera_movement": pair["spec"].get("camera_movement"),
            })

    result.seconds_per_question = (
        round(statistics.mean(timings), 3) if timings else None
    )
    for name, score in result.fields.items():
        print(
            f"  {name:>17}: {score.agreed}/{score.scored} = {score.agreement} "
            f"(unparseable {score.unparseable}"
            + (f", within-one {score.within_one}" if score.within_one is not None else "")
            + ")",
            flush=True,
        )

    if disagreements:
        out = set_dir / "disagreements.jsonl"
        with out.open("a", encoding="utf-8") as fh:
            for row in disagreements:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    del model, processor
    gc.collect()
    torch.cuda.empty_cache()
    return result


def _binomial_two_sided(b: int, c: int) -> float | None:
    """Exact two-sided binomial p for McNemar's discordant counts, p=0.5.

    Hand-rolled because scipy is not in `requirements-gpu.txt` and adding a dependency to
    the GPU image for one p-value is not worth the rebuild. Returns None when there are
    too few discordant pairs for the test to mean anything — which, on a set this size,
    is the expected outcome and should be reported as such rather than dressed up.
    """
    n = b + c
    if n == 0:
        return None
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2 * tail), 4)


def compare_models(cells: list[CellResult], frames: int) -> list[str]:
    """Paired comparison between every pair of models at one frame count.

    Paired, not two independent rates: both models answered the same questions about the
    same clips, so the discordant items are the whole signal and an unpaired comparison
    would throw away most of the power on a set of this size.
    """
    lines: list[str] = []
    at_frames = [c for c in cells if c.frames == frames and not c.error]
    for i, left in enumerate(at_frames):
        for right in at_frames[i + 1:]:
            for name in FIELDS:
                b = c = 0
                for job_id, fields in left.per_item.items():
                    if name not in fields or name not in right.per_item.get(job_id, {}):
                        continue
                    lhs, rhs = fields[name], right.per_item[job_id][name]
                    b += lhs and not rhs
                    c += rhs and not lhs
                if b == c == 0:
                    lines.append(
                        f"- `{name}` @ {frames} frames: {left.model_key} and "
                        f"{right.model_key} answered identically on every item."
                    )
                    continue
                p = _binomial_two_sided(b, c)
                verdict = (
                    "not separable at this sample size"
                    if p is None or p > 0.05
                    else f"separable (p={p})"
                )
                lines.append(
                    f"- `{name}` @ {frames} frames: {left.model_key} only {b}, "
                    f"{right.model_key} only {c} — {verdict}."
                )
    return lines


def render_markdown(cells: list[CellResult], args, pair_count: int) -> str:
    lines = [
        "# #875 (WP3) VLM accuracy — agreement with ShotSpec intent",
        "",
        f"- Pair set: `{args.set}` ({pair_count} clips)",
        f"- Hardware: {args.hardware}",
        f"- Greedy decode, `max_new_tokens={args.max_new_tokens}`, single pass (no voting)",
        "",
        "**This is not an accuracy number.** Ground truth is parsed from the clip's",
        "`dynamicDescription` prose, which is what the video prompt was built from — so a",
        "disagreement is ambiguous between a VLM misread, a render that ignored its own",
        "prompt (what WP5 exists to catch), and a bad parse of the prose itself.",
        "Only the model-vs-model comparison below is a claim; see `disagreements.jsonl`",
        "for the rows a human has to adjudicate before any of this becomes an FP rate.",
        "",
        "| Model | Params | Frames | Field | Agreement | Within one rung | Unparseable | Sec/question |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for cell in cells:
        if cell.error:
            lines.append(
                f"| {cell.repo} | {cell.params_b}B | {cell.frames} | — | FAILED | — | — | — |"
            )
            lines.append(f"| | | | `{cell.error[:70]}` | | | | |")
            continue
        for name, score in cell.fields.items():
            lines.append(
                f"| {cell.repo} | {cell.params_b}B | {cell.frames} | {name} | "
                f"{score.agreement if score.agreement is not None else '—'} "
                f"({score.agreed}/{score.scored}) | "
                f"{score.within_one if score.within_one is not None else '—'} | "
                f"{score.unparseable} | {cell.seconds_per_question} |"
            )

    lines += ["", "## Paired model comparison", ""]
    for frames in sorted({c.frames for c in cells}):
        lines += compare_models(cells, frames)

    lines += ["", "## Most common confusions", ""]
    for cell in cells:
        if cell.error:
            continue
        for name, score in cell.fields.items():
            if not score.confusions:
                continue
            top = ", ".join(
                f"`{k}` ×{v}" for k, v in Counter(score.confusions).most_common(5)
            )
            lines.append(f"- {cell.model_key} @ {cell.frames}f, {name}: {top}")

    lines += [
        "",
        "## Reading this",
        "",
        "- **Cost has no vote.** The timing probe put a full-corpus pass at under seven",
        "  GPU-hours at the most expensive setting, so pick on agreement and ignore",
        "  seconds/question except as a tie-break.",
        "- **`within one rung` is the usable-gate number for shot size.** A `medium` read",
        "  as `medium_wide` would fire a strict gate on nearly every clip; if exact",
        "  agreement is low but within-one is high, the field is gateable only with a",
        "  tolerance, and that tolerance belongs in WP5's verdict logic.",
        "- **`unparseable` is a prompt bug, not a model verdict.** A nonzero count here",
        "  means fix the prompt and rerun before comparing models.",
        "- **Nothing here licenses blocking authority.** #870 stands: FP rate first,",
        "  measured against human adjudication, threshold committed in advance.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", dest="set", type=Path, default=Path("outputs/shotspec_eval_set"))
    ap.add_argument("--models", default="qwen7b,qwen32b",
                    help=f"comma-separated keys from: {', '.join(CANDIDATES)}")
    ap.add_argument("--frame-counts", default="8,16")
    ap.add_argument("--max-new-tokens", type=int, default=16)
    ap.add_argument("--hardware", default="RTX PRO 6000 Blackwell 96GB (g7e.12xlarge)")
    ap.add_argument("--out", type=Path, default=Path("outputs/vlm_accuracy"))
    args = ap.parse_args()

    keys = [k.strip() for k in args.models.split(",") if k.strip()]
    unknown = [k for k in keys if k not in CANDIDATES]
    if unknown:
        raise SystemExit(f"unknown model keys {unknown}; known: {list(CANDIDATES)}")
    frame_counts = [int(n) for n in args.frame_counts.split(",")]

    pairs, extracted = _load_set(args.set)
    over = [n for n in frame_counts if n > extracted]
    if over:
        raise SystemExit(
            f"the set holds {extracted} frames per clip; cannot ask for {over}. "
            "Rebuild with `build_shotspec_eval_set.py --frames N` at the higher count — "
            "subsampling down is honest, interpolating up is not."
        )

    import torch
    if not torch.cuda.is_available():
        raise SystemExit(
            "no CUDA device visible — run this inside the GPU container with the device "
            "overlay applied, not on the host"
        )
    major, minor = torch.cuda.get_device_capability()
    if not any(a.startswith(f"sm_{major}{minor}") for a in torch.cuda.get_arch_list()):
        raise SystemExit(
            f"torch {torch.__version__} has no kernels for sm_{major}{minor} "
            f"({torch.cuda.get_device_name(0)}). Every forward pass would fail after a "
            "clean-looking load — same trap #875's first run hit on a cu124 wheel."
        )

    print(f"{len(pairs)} pairs, {extracted} frames each")
    if len(pairs) < 30:
        print(
            "WARNING: fewer than 30 pairs. Rankings off a set this small are indicative "
            "only; report the discordant counts, not the percentages."
        )

    # Outer loop is the model, not the frame count: a 32B load is 56s and reloading it
    # per frame count would cost more than every generate() in the run.
    cells: list[CellResult] = []
    for key in keys:
        for frames in frame_counts:
            cells.append(
                measure_cell(key, CANDIDATES[key], pairs, args.set, frames, args.max_new_tokens)
            )

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "accuracy.json").write_text(
        json.dumps([asdict(c) for c in cells], indent=2), encoding="utf-8"
    )
    report = render_markdown(cells, args, len(pairs))
    (args.out / "accuracy.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"wrote {args.out / 'accuracy.md'} and {args.set / 'disagreements.jsonl'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
