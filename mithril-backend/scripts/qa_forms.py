"""PD review forms for QA (master QA plan INF-4). Free.

    python scripts/qa_forms.py make spec.json --out docs/test-runs/<run>/form.html --key key.json
    python scripts/qa_forms.py score answers.json key.json --out scores.json

``make`` writes the HTML form (no expected answers in it) and the answer key, separately; keep the
key away from the reviewer. The reviewer opens the HTML locally (media paths are relative to it),
answers, and clicks "Download answers". ``score`` compares the answers with the key, per item and
per catalog test. The format is in ``app/core/qa_forms.py``.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core import qa_forms


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("make")
    make.add_argument("spec")
    make.add_argument("--out", required=True)
    make.add_argument("--key", required=True)
    make.add_argument("--seed", type=int)
    scored = sub.add_parser("score")
    scored.add_argument("answers")
    scored.add_argument("key")
    scored.add_argument("--out")
    args = parser.parse_args(argv)

    if args.command == "make":
        with open(args.spec, encoding="utf-8") as handle:
            spec = json.load(handle)
        form, key = qa_forms.split(spec, args.seed)
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(qa_forms.render(form))
        with open(args.key, "w", encoding="utf-8") as handle:
            json.dump(key, handle, ensure_ascii=False, indent=1)
        print(f"form {args.out} ({len(form['items'])} items), key {args.key}")
        return 0

    with open(args.answers, encoding="utf-8") as handle:
        answers = json.load(handle)
    with open(args.key, encoding="utf-8") as handle:
        key = json.load(handle)
    result = qa_forms.score(key, answers)
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
    print(json.dumps(result["tests"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
