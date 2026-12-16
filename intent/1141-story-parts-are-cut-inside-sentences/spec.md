# Spec: A story part ends after a whole sentence

- **Issue:** #1141
- **Intent:** [intent.md](intent.md)
- **Author:** rafiisakh-io
- **Status:** draft
- **Date:** 2026-12-16

Covers the intent's outcomes 1 to 3 (the bug). Outcomes 4 and 5 (warnings for thin parts and nearby scene breaks) wait for
the PD's answers to the intent's open questions, and get their own spec.

Backend only. No change to prompts, the model, how cliffhangers are scored or chosen, stored data or the frontend.

## 1. Summary

The splitter finds each cliffhanger sentence in the source and cuts after it. When the source has line breaks inside words,
the sentence is found by an approximate match that ends too early. This adds a match that ignores whitespace before the
approximate one, and makes every cut include the sentence's closing punctuation and quotes.

## 2. Facts (from code and sandbox, 2026-12-16)

1. `find_split_point(sentence, text)` (`story_splitter_generation.py:1147`) tries an exact match, then a normalized match,
   then a fuzzy one. It returns the end offset, or -1.
2. Normalizing turns a line break into a space and curly quotes into straight ones. It removes neither, so `우습구\n나`
   becomes `우습구 나` and does not match `우습구나`.
3. The fuzzy step returns `window start + sentence length`. Every extra character in the source makes the end one too early.
4. It has two callers: `_derive_char_ends` (`:551`, parts) and `resolve_episodes` (`:877`, episode mode). Both drop a sentence
   that returns -1.
5. Parts are cut at the offset and stripped of outer whitespace (`:494-500`). Nothing checks where a cut lands.
6. `episode_slicing.py` already defines the sentence terminators and closing marks.
7. `evaluate_cliffhanger_verbatim_qa` compares the model's sentence with the source text just before the cut. A test says a
   quote with its final period missing must fail.
8. **Baseline:** on 27 stored cliffhanger sentences from two projects, 16 ends are wrong (14 early, 2 not found). A prototype
   of D1 and D2 gets all 27 right. Both projects hold the same chapter, so this is one source file, not a broad sample.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | New match step | After the normalized match and before the fuzzy one: compare both texts with all whitespace removed, and map the end back to the source. Only for sentences of at least 6 characters without whitespace. | Fact 2. Exact on every character except whitespace, so no guessing. Very short text could match across two words. |
| D2 | Include the ending | Every match is extended over any terminators and closing marks directly after it (fact 6). | Covers a model that leaves out the final `.` or `”`. |
| D3 | Fuzzy results | After D2, a fuzzy end that is still inside a sentence moves to the nearest sentence end within 20 characters, either side; on a tie, the later one. With none in range it stays. | The fuzzy step stays for sentences the model reworded, where its end is only an estimate. |
| D4 | What "whole" means | A cut is whole when it is at the end of the text, or the text before it ends with a terminator or closing mark and the next character is whitespace. | Stricter than `ends_at_sentence_boundary`, which accepts a cut with `”` left behind. That function is unchanged: reading batches use it. |
| D5 | A cut that is not whole | Kept, with one WARNING giving the job, the offset and 10 characters on each side. Never dropped or failed. | Scripts and lists have lines with no final punctuation, and those cuts are valid. |
| D6 | Order | Exact and normalized matches still come first. | A source without breaks inside words takes the same path as today; only D2 can change its result. |
| D7 | Both callers | Parts and episode mode both get the fix, through the shared function. | Fact 4: same bug. |
| D8 | No switch | Ships on. Rollback is reverting the commit. | It corrects an offset, runs only on a new split, and keeping the faulty path selectable has no use. **For the reviewer to confirm:** new behaviour here usually has a gate. |
| D9 | Existing splits | Not changed. | Runs are tied to the text they were made from. |

## 4. Effects to know about

- **The chosen cuts can differ on a re-split.** Sentences that were lost are now found, so the selector has more choices.
  Its rules are unchanged.
- **The episode check gets stricter in one case.** When the model leaves out the final punctuation, D2 includes it, so the
  quote no longer equals the source and `episode_cliffhanger_verbatim` fails. Fact 7 says that is the intended verdict.
- **Known limit:** a straight `"` directly after a sentence, with no space, is taken as closing. If it opens the next line of
  dialogue, it stays with the earlier part.

## 5. Requirements

- R1. `우습구\n나.”` and the sentence `“하……. 내 꼴이 정말 우습구나.”`: the cut is after `”`.
- R2. One, two and three breaks inside words: the cut is after the final `.` each time.
- R3. A sentence today's code cannot find because of such breaks is found.
- R4. A sentence given without its final `.` or `.”`: the cut includes them.
- R5. A source without breaks inside words: the same offsets as today for complete quotes.
- R6. A repeated sentence in `_derive_char_ends` still resolves to successive occurrences, in increasing order.
- R7. A reworded sentence: the fuzzy end lands on a sentence end when one is within 20 characters, and stays otherwise.
- R8. Text that is not in the source still returns -1.
- R9. A sentence under 6 characters does not use the whitespace-free match.
- R10. A line with no final punctuation is still a valid cut, and logs one WARNING.
- R11. The parts joined together equal the source once whitespace is removed.
- R12. Existing splitter and episode tests pass unchanged.

## 6. Verification

1. **Stored sentences:** rerun the 27; none may be wrong.
2. **Wider baseline, read only:** the same count over all sandbox splits, before and after, with sources that have breaks
   inside words counted separately. Any offset that changes on a source without them is checked by hand.
3. **Live check:** re-split `Ti6STiVFalJJxwo7mErx` on sandbox. No part starts with punctuation or ends inside a sentence.

## 7. Out of scope

- Warnings for thin parts and scene breaks (a later spec).
- Removing line breaks at upload.
- Repairing stored splits.
