# Adaptation Review Rubric (#312)

Score each item **1–5**. Every item lists "anchor sentences" for 5 / 3 / 1 so two
reviewers read the same adaptation and land on the same number. If you can't
decide between two scores, pick the lower one and add a note.

Score one **item_id** at a time (an item = one adapted scene, e.g. `EP_001_SC_003`).
Put your scores in `rubric_scores.csv`.

---

## Item A — Event selection
*Did Mithril keep the moments that actually matter?*
- **5** — Kept every story-critical beat; nothing important was dropped.
- **3** — Kept the main beats but dropped one meaningful moment.
- **1** — Missed the central event of the scene.

## Item B — Emotion preservation
*Does the adaptation still hit the same feeling as the original?*
- **5** — The emotional punch of the original is fully intact.
- **3** — Emotion is present but flattened / muted.
- **1** — The emotion is lost or changed into the wrong one.

## Item C — Causality
*Do events still follow from each other (cause → effect)?*
- **5** — Every beat clearly follows from the one before it.
- **3** — Mostly coherent, but one jump feels unexplained.
- **1** — Events feel random or out of order.

## Item D — Visualization suitability
*Is this adaptation easy to turn into short-form video?*
- **5** — Reads as clear, filmable shots; obvious how to storyboard it.
- **3** — Workable but vague in places; needs interpretation.
- **1** — Abstract / internal; hard to show on screen.

---

### Agreement check (engineer runs this after the sheet is filled)
Three reviewers score the same items, then we compute **Krippendorff's alpha**:
- **≥ 0.80** — reliable, keep going.
- **0.667 – 0.80** — tentative; usable but watch it.
- **< 0.667** — unreliable → revise the anchor sentences above, re-brief
  reviewers, and score again.
