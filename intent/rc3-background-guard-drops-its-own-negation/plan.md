# Plan: Let the background person guard read negated lists and plural person words

Source: intent/rc3-background-guard-drops-its-own-negation/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Frontend

| File | Change |
|------|--------|
| src/lib/ai/personExclusion.ts | `NEGATION_RE` matches a list after "no / without / free of / devoid of", continued by ",", "or", "nor" (not "and"); `PERSON_ASSOC_KEYWORDS` adds plurals |
| src/lib/ai/__tests__/personExclusion.test.ts | the template's "no characters or people" passes; lists and "without" pass; an affirmative after a negation is caught; plurals are caught, look-alikes are not; stripping keeps the template's negation sentence |

## Measurement

The next background draws of the batch 1 episode (the dream field) should come out empty on the first draw. ModelsLab draws are paid; this runs with the next episode rerun the PD approves.

## Verification

- Guard tests: 15 passed.
- Background sheet route, background generator, RC3 sheet hooks and `src/lib/ai`: 30 files, 401 tests passed.
