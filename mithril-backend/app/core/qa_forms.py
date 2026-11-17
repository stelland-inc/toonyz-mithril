"""PD review forms for QA (master QA plan INF-4, intent rc3-qa-has-no-known-answer).

About 66 of the QA catalog's tests are judged by a person: is this the same face, which take is calm,
does the mouth stop with the line, when does the sword hit the ground. This module turns a form spec
into a self-contained HTML page (the expected answers are kept out of it, in a separate key) and
scores the saved answers against the key, per item and per catalog test.

Item types: ``yesno``, ``choice``, ``abx`` (which of A or B is X), ``order`` (put the clips in
order), ``rating`` (1..scale, no key), ``mark`` (press Mark at a moment of a video; scored within a
tolerance) and ``text`` (a note). Pure: no I/O.
"""

from __future__ import annotations

import html
import json
import random
from typing import Any

TYPES = ("yesno", "choice", "abx", "order", "rating", "mark", "text")
KEYED = ("yesno", "choice", "abx", "order", "mark")
DEFAULT_MARK_TOLERANCE = 0.25


def split(spec: dict[str, Any], seed: int | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(form, key)``. The form has no expected answers; items and options are shuffled with
    ``seed`` (or the spec's ``seed``) unless ``shuffle`` is false."""
    rng = random.Random(seed if seed is not None else spec.get("seed", 0))
    items, key = [], {}
    for raw in spec.get("items") or []:
        kind = raw.get("type")
        if kind not in TYPES:
            raise ValueError(f"item {raw.get('id')}: unknown type {kind!r}")
        item = {k: v for k, v in raw.items() if k not in ("expected", "tolerance")}
        if kind == "yesno":
            item["options"] = ["yes", "no", "unsure"]
        if kind in ("choice", "order") and spec.get("shuffle", True):
            item["options"] = rng.sample(list(raw.get("options") or []), len(raw.get("options") or []))
        if kind == "order" and spec.get("shuffle", True):
            item["media"] = rng.sample(list(raw.get("media") or []), len(raw.get("media") or []))
        items.append(item)
        key[raw["id"]] = {"type": kind, "test": raw.get("test"), "expected": raw.get("expected"),
                          "tolerance": raw.get("tolerance", DEFAULT_MARK_TOLERANCE)}
    if spec.get("shuffle", True):
        rng.shuffle(items)
    form = {k: v for k, v in spec.items() if k not in ("items", "seed")}
    form["items"] = items
    return form, {"formId": spec.get("formId"), "items": key}


def _media(entry: dict[str, Any]) -> str:
    src = html.escape(str(entry.get("src") or ""), quote=True)
    label = html.escape(str(entry.get("label") or ""))
    kind = entry.get("kind")
    tag = (f'<video src="{src}" controls preload="metadata" playsinline></video>' if kind == "video" else
           f'<audio src="{src}" controls preload="metadata"></audio>' if kind == "audio" else
           f'<img src="{src}" alt="{label}" loading="lazy">')
    return f'<figure>{tag}<figcaption>{label}</figcaption></figure>' if label else f"<figure>{tag}</figure>"


def _controls(item: dict[str, Any]) -> str:
    name = html.escape(item["id"], quote=True)
    kind = item["type"]
    if kind in ("yesno", "choice", "abx"):
        options = item.get("options") or (["A", "B"] if kind == "abx" else [])
        return "".join(f'<label class="opt"><input type="radio" name="{name}" value="{html.escape(str(o), quote=True)}">'
                       f"{html.escape(str(o))}</label>" for o in options)
    if kind == "rating":
        scale = int(item.get("scale") or 5)
        return "".join(f'<label class="opt"><input type="radio" name="{name}" value="{n}">{n}</label>'
                       for n in range(1, scale + 1))
    if kind == "order":
        labels = [str(m.get("label") or i + 1) for i, m in enumerate(item.get("media") or [])]
        count = len(item.get("options") or labels)
        options = "".join(f'<option value="{html.escape(o, quote=True)}">{html.escape(o)}</option>'
                          for o in item.get("options") or labels)
        return "".join(f'<label class="opt">{html.escape(labels[i] if i < len(labels) else str(i + 1))}: '
                       f'<select data-order="{name}" data-pos="{i}"><option value=""></option>{options}</select></label>'
                       for i in range(count))
    if kind == "mark":
        return (f'<button type="button" data-mark="{name}">Mark</button> '
                f'<output data-mark-out="{name}">not marked</output>')
    return f'<textarea name="{name}" rows="2"></textarea>'


_STYLE = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6b66;--line:#ddd9cf;--accent:#2f5d8a}
@media (prefers-color-scheme:dark){:root{--bg:#18181a;--fg:#ececea;--muted:#a3a39d;--line:#34343a;--accent:#8fb6e0}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0;padding:16px;max-width:980px;margin:auto}
h1{font-size:20px}.muted{color:var(--muted)}section{border-top:1px solid var(--line);padding:14px 0}
figure{display:inline-block;margin:4px 8px 4px 0;max-width:100%}img,video{max-width:100%;max-height:420px;display:block}
figcaption{font-size:12px;color:var(--muted)}.opt{display:inline-block;margin:6px 14px 6px 0}
button{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:8px 14px;font:inherit;cursor:pointer}
textarea,input[type=text]{width:100%;box-sizing:border-box;background:transparent;color:inherit;border:1px solid var(--line);border-radius:6px;padding:6px}
.q{font-weight:600}.test{font-size:12px;color:var(--muted)}
"""

_SCRIPT = """
const FORM = JSON.parse(document.getElementById('form-data').textContent);
const KEY = 'qa-form-' + FORM.formId;
const marks = {};
function collect(){
  const answers = {};
  for (const item of FORM.items){
    if (item.type === 'mark'){ if (item.id in marks) answers[item.id] = marks[item.id]; continue; }
    if (item.type === 'order'){
      const picks = [...document.querySelectorAll('select[data-order="'+CSS.escape(item.id)+'"]')].map(s => s.value);
      if (picks.some(Boolean)) answers[item.id] = picks; continue;
    }
    if (item.type === 'text'){ const t = document.querySelector('textarea[name="'+CSS.escape(item.id)+'"]'); if (t && t.value) answers[item.id] = t.value; continue; }
    const c = document.querySelector('input[name="'+CSS.escape(item.id)+'"]:checked');
    if (c) answers[item.id] = item.type === 'rating' ? Number(c.value) : c.value;
  }
  return answers;
}
function save(){ try { localStorage.setItem(KEY, JSON.stringify({answers: collect(), reviewer: document.getElementById('reviewer').value})); } catch (e) {} }
document.addEventListener('change', save);
for (const b of document.querySelectorAll('button[data-mark]')){
  b.addEventListener('click', () => {
    const v = b.closest('section').querySelector('video');
    if (!v) return;
    marks[b.dataset.mark] = Math.round(v.currentTime * 1000) / 1000;
    document.querySelector('output[data-mark-out="'+CSS.escape(b.dataset.mark)+'"]').textContent = marks[b.dataset.mark].toFixed(2) + ' s';
    save();
  });
}
document.getElementById('download').addEventListener('click', () => {
  const answers = collect();
  const missing = FORM.items.filter(i => i.type !== 'text' && !(i.id in answers)).length;
  if (missing && !confirm(missing + ' item(s) unanswered. Download anyway?')) return;
  const out = {formId: FORM.formId, reviewer: document.getElementById('reviewer').value, submittedAt: new Date().toISOString(), answers};
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {type: 'application/json'}));
  a.download = FORM.formId + '.answers.json';
  a.click();
});
try {
  const saved = JSON.parse(localStorage.getItem(KEY) || 'null');
  if (saved){
    document.getElementById('reviewer').value = saved.reviewer || '';
    for (const [id, v] of Object.entries(saved.answers || {})){
      if (Array.isArray(v)) v.forEach((x, i) => { const s = document.querySelector('select[data-order="'+CSS.escape(id)+'"][data-pos="'+i+'"]'); if (s) s.value = x; });
      else if (typeof v === 'number' && document.querySelector('button[data-mark="'+CSS.escape(id)+'"]')){ marks[id] = v; document.querySelector('output[data-mark-out="'+CSS.escape(id)+'"]').textContent = v.toFixed(2) + ' s'; }
      else { const r = document.querySelector('input[name="'+CSS.escape(id)+'"][value="'+CSS.escape(String(v))+'"]'); if (r) r.checked = true;
             const t = document.querySelector('textarea[name="'+CSS.escape(id)+'"]'); if (t) t.value = v; }
    }
  }
} catch (e) {}
"""


def render(form: dict[str, Any]) -> str:
    """The self-contained HTML page for a form from ``split`` (never the spec: it holds the answers)."""
    for item in form.get("items") or []:
        if "expected" in item:
            raise ValueError("render() takes the form from split(), not the spec")
    sections = []
    for n, item in enumerate(form.get("items") or [], start=1):
        media = "".join(_media(m) for m in item.get("media") or [])
        test = f'<div class="test">{html.escape(str(item.get("test") or ""))}</div>' if item.get("test") else ""
        sections.append(f'<section id="{html.escape(item["id"], quote=True)}"><div class="q">{n}. '
                        f'{html.escape(str(item.get("question") or ""))}</div>{test}<div>{media}</div>'
                        f"<div>{_controls(item)}</div></section>")
    data = json.dumps(form, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(str(form.get("title") or form.get("formId") or "QA form"))
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>'
            f"<style>{_STYLE}</style></head><body><h1>{title}</h1>"
            f'<p class="muted">{html.escape(str(form.get("instructions") or "Answer each item; do not look up the plan."))}</p>'
            f'<p><label>Reviewer <input type="text" id="reviewer"></label></p>{"".join(sections)}'
            f'<p><button type="button" id="download">Download answers</button></p>'
            f'<script type="application/json" id="form-data">{data}</script><script>{_SCRIPT}</script></body></html>')


def _correct(entry: dict[str, Any], answer: Any) -> bool | None:
    kind, expected = entry["type"], entry.get("expected")
    if expected is None or answer is None or kind not in KEYED:
        return None
    if kind == "order":
        return list(answer) == list(expected)
    if kind == "mark":
        try:
            return abs(float(answer) - float(expected)) <= float(entry.get("tolerance") or DEFAULT_MARK_TOLERANCE)
        except (TypeError, ValueError):
            return False
    if kind == "yesno" and answer == "unsure":
        return None
    return str(answer) == str(expected)


def score(key: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    """Per item and per catalog test: keyed items as correct/answered, ratings as a mean, yes/no without
    a key as a share of yes, notes collected."""
    given = answers.get("answers") or {}
    items, tests = [], {}
    for item_id, entry in (key.get("items") or {}).items():
        answer = given.get(item_id)
        ok = _correct(entry, answer)
        items.append({"id": item_id, "test": entry.get("test"), "type": entry["type"], "answer": answer,
                      "expected": entry.get("expected"), "correct": ok})
        bucket = tests.setdefault(entry.get("test") or "-", {"items": 0, "answered": 0, "correct": 0, "keyed": 0,
                                                             "ratings": [], "yes": 0, "yesNo": 0, "notes": []})
        bucket["items"] += 1
        if answer is None:
            continue
        bucket["answered"] += 1
        if ok is not None:
            bucket["keyed"] += 1
            bucket["correct"] += int(ok)
        if entry["type"] == "rating":
            bucket["ratings"].append(answer)
        if entry["type"] == "yesno" and entry.get("expected") is None and answer in ("yes", "no"):
            bucket["yesNo"] += 1
            bucket["yes"] += int(answer == "yes")
        if entry["type"] == "text":
            bucket["notes"].append(answer)
    summary = {}
    for test, b in tests.items():
        out = {"items": b["items"], "answered": b["answered"]}
        if b["keyed"]:
            out["accuracy"] = round(b["correct"] / b["keyed"], 3)
            out["correct"] = f"{b['correct']}/{b['keyed']}"
        if b["ratings"]:
            out["meanRating"] = round(sum(b["ratings"]) / len(b["ratings"]), 2)
            out["minRating"] = min(b["ratings"])
        if b["yesNo"]:
            out["yesShare"] = round(b["yes"] / b["yesNo"], 3)
        if b["notes"]:
            out["notes"] = b["notes"]
        summary[test] = out
    return {"formId": key.get("formId"), "reviewer": answers.get("reviewer"), "submittedAt": answers.get("submittedAt"),
            "items": items, "tests": summary}
