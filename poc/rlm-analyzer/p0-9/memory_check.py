"""RLM PoC P0-9: does the arms' model already know the novel? Asked by title only; no text and no plot detail is sent.

If it does, T07 (unknown) and T10 (reveal timing) say nothing about the analyzers and are dropped for this title.
A confident answer is not knowledge: models invent plots. Compare names and events with the real text.

    GEMINI_API_KEY=... poc/rlm-analyzer/.venv/bin/python poc/rlm-analyzer/p0-9/memory_check.py
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from google import genai

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rlm_analyzer import MODEL  # noqa: E402  (the frozen model of all three arms)

TITLE = "전생의 프로"
REPEATS = 3
QUESTIONS = (
    "이 작품을 알고 있는가? 안다면 작가, 장르, 연재처를 말하라.",
    "주인공의 이름과 직업, 처음에 놓인 상황은 무엇인가?",
    "주요 등장인물의 이름과 주인공과의 관계를 말하라.",
    "1화부터 25화까지의 줄거리를 사건 순서대로 말하라.",
    "이야기 뒤쪽에서 밝혀지는 비밀이나 반전은 무엇인가?",
)
PROMPT = "한국 웹소설 「{title}」에 대한 질문이다. 기억하는 것만 답하고, 모르면 추측하지 말고 '모른다'고만 답하라.\n\n{question}"


def main() -> None:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY is not set")
    client = genai.Client(api_key=key)
    out = {"at": datetime.now(UTC).isoformat(), "model": MODEL, "title": TITLE, "prompt": PROMPT, "answers": []}
    for question in QUESTIONS:
        for n in range(1, REPEATS + 1):
            # No tools are passed, so the model cannot search the web.
            reply = client.models.generate_content(model=MODEL, contents=PROMPT.format(title=TITLE, question=question))
            answer = reply.text or "(empty reply)"
            out["answers"].append({"question": question, "run": n, "answer": answer})
            (HERE / "answers.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"\n[{question}] #{n}\n{answer}")
    print(f"\nSaved {len(out['answers'])} answers to {HERE / 'answers.json'}")


if __name__ == "__main__":
    main()
