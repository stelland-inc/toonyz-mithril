"""Manual verification harness for the Video Prompt-Engine QA epic (#276-#281).

Run from mithril-backend/:  python scripts/verify_video_qa_276_281.py

Exercises the *deterministic* parts (detection, distribution, QA harness,
version stamp, prompt injection) with no Gemini call needed. The generation
output checks (#276/#277/#279 actual model output) still require a real run —
see the printed notes at the end.
"""

from app.prompts.expression_dictionary import (
    EXPRESSION_DICTIONARY,
    format_expression_dictionary_block,
)
from app.prompts.scene_redirection import detect_hard_categories, format_redirection_block
from app.prompts.storyboard import STORYBOARD_PROMPT_ENGINE_VERSION, _render_free_form
from app.core.camera_choreography import evaluate_camera_distribution
from app.core.storyboard_qa import build_storyboard_qa_report

import inspect
import sys

# Windows consoles default to cp1252; force UTF-8 so Korean sample text prints.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def banner(text):
    print("\n" + "=" * 70 + f"\n{text}\n" + "=" * 70)


# ---- #276: expression dictionary -------------------------------------------
banner("#276  Expression dictionary")
print(f"Dictionary entries: {len(EXPRESSION_DICTIONARY)} "
      f"(ids: {[e['id'] for e in EXPRESSION_DICTIONARY]})")
block = format_expression_dictionary_block()
print("Block injected into prompts contains 'furrowed' descriptor:",
      "furrowed" in block)
# Confirm it is actually wired into the free-form renderer template.
src = inspect.getsource(_render_free_form)
print("_render_free_form references expression block:",
      "expression" in src.lower())


# ---- #277: prohibited/difficult scene redirection --------------------------
banner("#277  Scene redirection detection")
samples = {
    "battlefield": "수천 명의 병사가 전장에서 칼을 들고 싸우는 대규모 전투",
    "sacrifice":   "그는 동료를 위해 스스로를 희생하며 죽음을 맞이했다",
    "sexual":      "두 사람은 침대 위에서 격렬한 정사를 나눴다",
    "clean":       "주인공이 창가에 앉아 따뜻한 커피를 마신다",
}
for name, text in samples.items():
    print(f"  {name:12s} -> {detect_hard_categories(text)}")
print("Redirection block mentions 'reflection/shadow':",
      any(w in format_redirection_block().lower() for w in ("reflection", "shadow", "그림자", "반사")))


# ---- #278: camera distribution validation ----------------------------------
banner("#278  Camera distribution (>30% rebalance / >50% hard-fail / >=3 types)")
def clips_with(techs):
    return [{"cameraTechnique": t} for t in techs]

cases = {
    "balanced (6 types)": ["push_in", "pull_out", "tracking", "fixed", "dutch_angle", "handheld"],
    "all fixed (hard fail)": ["fixed"] * 6,
    "over 30% one type": ["push_in", "push_in", "push_in", "tracking", "fixed", "pull_out"],
}
for name, techs in cases.items():
    r = evaluate_camera_distribution(clips_with(techs))
    print(f"  {name:24s} ok={r.is_ok!s:5s}  distinct={r.distinct_count}  "
          f"max_share={r.max_share:.0%}  >30%={r.exceeds_target!s:5s}  >50%={r.exceeds_hard_limit}")


# ---- #280: automated sequence-QA harness -----------------------------------
banner("#280  QA harness report (also covers #276 linter / #277 linter / #278 hist)")
sample_storyboard = {
    "scenes": [{
        "sceneTitle": "S1",
        "clips": [
            {"backgroundId": "1-1", "cameraTechnique": "push_in",
             "imagePromptC": "slow push-in, furrowed brows, tear-filled eyes",
             "videoPrompt": "BG[cold, modern, blue, LED, tense] + AGENT waits, camera slow push-in"},
            {"backgroundId": "1-2", "cameraTechnique": "tracking",
             "imagePromptC": "sad face",  # bare emotion -> should fail linter
             "videoPrompt": "BG[warm, dusk, amber, window, calm] + AGENT walks, camera tracking shot"},
        ],
    }]
}
report = build_storyboard_qa_report("verify-job", sample_storyboard, exact_clip_count=2)
print(f"overall_pass = {report['overall_pass']}")
for item in report["items"]:
    print(f"  [{item['status']:14s}] {item['item']}: {item['detail'][:70]}")


# ---- #281: prompt-engine version stamp -------------------------------------
banner("#281  Prompt-engine version stamp")
print(f"STORYBOARD_PROMPT_ENGINE_VERSION = {STORYBOARD_PROMPT_ENGINE_VERSION!r}")
from app.services import firestore as fs
fs_src = inspect.getsource(fs)
print("firestore create stamps prompt_engine_version:",
      "prompt_engine_version=STORYBOARD_PROMPT_ENGINE_VERSION" in fs_src)


# ---- #279: cross-clip continuity (palette + emotion arc) -------------------
banner("#279  Cross-clip continuity wiring")
print("_render_free_form accepts cinematic_palette_block param:",
      "cinematic_palette_block" in inspect.signature(_render_free_form).parameters)
print("_render_free_form template mentions emotionIntensity arc:",
      "emotionIntensity" in src)


banner("Still requires a REAL generation run to confirm model OUTPUT")
print("""\
 - #276: generate a storyboard and confirm imagePromptC/videoPrompt contain
         concrete descriptors, not bare 'sad face' / '슬픈 표정'.
 - #277: feed a battlefield/sacrifice/sexual source and confirm staging is
         redirected (reflection/shadow/ECU) and the QA prohibited linter is green.
 - #279: confirm adjacent clips share a palette and emotionIntensity steps
         smoothly rather than jumping.
 Trigger via POST /api/v1/storyboard-jobs/submit, then read the job doc's
 qaReport + prompt_engine_version fields in Firestore.""")
