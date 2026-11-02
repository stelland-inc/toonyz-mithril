# Intent: The same prompt rules are written differently, or contradict each other, across stages

- **Author:** Rafi Ramadhan
- **Issue:** #977
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-27

## Problem
The text-to-video prompts for Story Adaptation, Storyboard and Direction Analysis each
carry their own copy of rules that are meant to be the same everywhere: don't invent
events, keep source dialogue verbatim, how to refer to characters, which language to write
in, banned age words and filler adjectives, and "describe the body, not the emotion".
The copies are worded differently, sit in different places, and some contradict each other:

- **Character reference.** Storyboard requires a character ID and bans vague terms
  ("two people", "a man"; `storyboard.py:253`, `:499`, `:672`). Direction Analysis bans
  character names and asks for appearance or role instead (`direction_analysis.py:165`,
  `:456`, repeated at `:396`, `:640`, `:667`). Since #965, the beats roster block then asks
  for `{C_ID}` placeholders after the appearance text.
- **Duplicates.** Direction Analysis has the expression rule, the Age-Blind list and the
  Antislop list in full in both its story pass (`:163–215`) and its video pass
  (`:454–470`), plus three back-references inside the video pass.
- **Stage 4 contradicts the video stage.** Story Adaptation tells the model to compress
  filler "자막 한 줄로" (into one subtitle line; `story_adaptation.py:775`, `:921`). The
  video has no subtitles.
- **Gaps.** Storyboard image prompts have no age-word or filler-adjective ban and no
  "describe the body, not the emotion" rule, though they go straight to the image model.

Source: CEO decision 10/27, "Common Required Rules" (`basic-prompt-setting.txt`, not in
the repo), written against `docs/prompt-samples-text-to-video-unnie.md`. Scope was then
narrowed with the CEO's stage mapping and in review on 2026-10-27 (see Constraints).

## Proposed outcome
1. One set of common rules, defined once, reaches each of the four stages below with only
   the rules that apply to it. No stage prompt carries its own copy of a common rule, so no
   rule appears twice or in two wordings in any rendered prompt.

   | Rule | story-adaptation | storyboard | direction-analysis (story pass) | direction-analysis (video pass) |
   |---|---|---|---|---|
   | 1 Don't invent events, characters, settings, looks or relationships | ✓ | ✓ | ✓ | ✓ |
   | 2 Source dialogue verbatim; no IDs or speaker prefix in dialogue, narration or their translations | ✓ | ✓ | | |
   | 3 Character reference (base + model-facing slot, below) | ✓ | ✓ | ✓ | ✓ |
   | 4 Language: follow a field's stated language; otherwise the source's language | ✓ | ✓ | ✓ | ✓ |
   | 5 No age words (EN/KO list) | | ✓ | ✓ | ✓ |
   | 6 No filler adjectives (EN/KO list) | | ✓ | ✓ | ✓ |
   | 7 Visible body change, not an emotion word ("clenches jaw" O, "angry expression" X) | | ✓ | ✓ | ✓ |

   Rules 5 and 6 do not apply to text copied verbatim from the source (dialogue,
   narration quoted from the source) or its translation.
   If a stage instruction conflicts with a common rule, the common rule wins.
2. Stage 4 no longer asks for subtitle lines.
3. Rule 3 has two parts:
   - a **base**, the same everywhere: identifier fields (`charactersFeatured`, `speaker`,
     `characterEmotions.character`, …) hold the ID only; narrative fields refer to
     characters by ID, never vaguely ("two people", "그 남자"); pick the time-period variant
     that fits the scene; inside dialogue, use the source's forms of address (rule 2).
   - a **model-facing slot** for the fields that reach the image or video model
     (Storyboard `imagePrompt*`, Direction Analysis `beats[].action` /
     `narrative_action`), filled with today's formats: bare `C_X` in image prompts, and
     short appearance + `{C_X}` in DA beats (#965). The slot is what the character-reference
     A/B (#978) swaps; this issue does not change what goes in it.
4. Nothing that already works gets worse: dialogue stays verbatim, the `{C_ID}` →
   "Image N" binding at video submit still resolves, the Direction Analysis QA linter
   still runs.

## Affected users and systems
- Users: PD (reviews stage output), creators (see the video)
- Pipelines and project types: text-to-video; `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer`, `webnovel-trailer-nsfw` (anime-bg variants are deprecating)
- Stages: `story-adaptation`, `storyboard`, `direction-analysis`. Indirectly
  `image-gen` and `video-gen`, which receive storyboard and direction text.
- Backend: story adaptation, storyboard and direction analysis handlers and prompts;
  Direction Analysis QA linter (`core/direction_analysis_qa.py`), which reads the
  age/filler lists
- Data: none expected
- Prompts: `story_adaptation`, the storyboard templates, `direction_analysis` (story and
  video). All need a version bump and relock.

## Constraints
- Stages 1–3 (IdConverter, StorySplitter, CharacterLabeling), 7 (PropDesigner) and 8
  (BgSheetGenerator) keep their own rules and don't get the common rules. Stage 1a must
  still write age brackets, `ageCategory` and `_TEEN` / `_YOUNG` suffixes; 8b keeps its
  person-exclusion rule; 1b keeps dialogue protection.
- The image and video model prompts (stages 9 and 10) get no rules text.
- Stays stage-specific: the video pass's stillness ban ("still shot", "정지 화면" …) with
  its intentional-hold exception; Storyboard's expression dictionary; the Stage 10
  `Avoid:` line.
- The age and filler word lists remain the single source the QA linter reads.
- "No on-screen text or manga symbols" (pilot R9) is not part of this; it belongs to #973.
- Prompt lockfile rules apply: version bump with every text change, never relock without
  one.
- Dialogue verbatim behaviour from #899 / #938 must not regress.

## Out of scope
- The Test A / Test B character-reference comparison: #978 (per-project arm switch,
  copy-project fix, binder change, test protocol). This issue only leaves the slot it swaps.
- Rule 8 (on-screen text, manga symbols): #973.
- New linters for Story Adaptation or Storyboard output.
- Prompts outside the four stages above.

## Measurement
Partial baseline:
- Age/filler words: the Direction Analysis QA linter already reports violations per job
  (warn-only). Baseline = its current rate on sandbox jobs. Storyboard image prompts have
  no linter, so no baseline; one has to be taken by running the same word lists over
  existing storyboard output.
- Duplication and contradictions: checkable by reading the rendered prompts. After the
  change, each rendered prompt contains each applicable rule exactly once, and none
  contains "캐릭터 이름 사용 금지" (no character names) or the subtitle line.
- No regression: on a fixed set of parts, dialogue verbatim rate and `{C_ID}` binding are
  unchanged before vs after.

## Open questions
- Which templates count as each stage: Story Adaptation has several sub-prompts (main,
  reasoning, action script, direction / shot plan, global context); Storyboard has
  free-form, trailer, slot, clip-spec and derive. Does every one get the rules, or only
  those that write the fields the rules cover? (Rafi, in spec)
- Gate: default-OFF flag, like other prompt changes, or ship directly? Originator suggests
  a deploy-wide flag, default OFF, so the new wording is checked on sandbox before prod.
  (Rafi)
- The CEO wrote rule 1 as also banning invented "looks". Storyboard image prompts often
  add outfit and composition detail the source doesn't state. Is that "inventing looks",
  or does the rule mean "don't contradict the source"? Spec assumes the latter. (CEO)
