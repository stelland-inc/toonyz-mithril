# Spec: The Comic step, so a manga or webtoon can enter RC3

- **Issue:** none yet
- **Intent:** [intent.md](intent.md), part 1 only
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-23

One new step for new RC3 comic projects. No change to the RC3 steps after Story setup, their prompts, or novel
projects.

---

## 1. Summary

The Comic step comes before Story setup. A person uploads the pages, the panels are found and read, and a person checks
what happens in each panel and who speaks. Pressing **Use as story** turns the panels into text, one paragraph per
panel, and applies it as the project's story. From there RC3 runs as it does for a novel.

A saved panel list says which panel each paragraph came from.

## 2. Facts (from code on `sandbox`, 2026-12-23)

1. **RC3 reads text only.** The script job fails with no source text. `split_paragraphs` (`core/rc3_script.py`) numbers
   paragraphs `P0001`…; it cuts at blank lines, or at every line break when `rc3_line_paragraphs_enabled` is on.
2. **The link exists.** A beat has `source_refs` (paragraph IDs) and a shot has `primary_beat_ids`.
3. **Applying a story** is `applyStoryText` in `IdConverter.tsx`. It saves the text, stamps `sourceRevision` (its
   SHA-256), clears the old split and starts the glossary. If a story is already applied, `submitStoryText` keeps the
   new one as a draft until the person applies it. A run records the `sourceRevision` it was written from.
4. **Tagging.** With `rc3_span_tagging_enabled`, names outside quotation marks become IDs and the text otherwise stays
   the same. Text inside quotation marks is never tagged. With the switch off, a model rewrites the text and may change
   words or line breaks.
5. **Parts.** The story splitter cuts at sentences, so it could cut inside a panel. The single-chapter mode does not
   split.
6. **Panels are already found and read.** `ImageSplitter` finds panels in reading order. `/api/manga/analyze-storyboard`
   returns one block of text per panel (`VISUAL`, `DIALOGUE`, `NARRATION`, `SFX`) and a structured camera composition.
   It copies the words literally, but names a speaker by looks ("Man with scar").
7. **Characters are already listed.** `/api/manga/extract-characters` makes a roster with names and descriptions, and
   says who appears in each panel. It does not say who speaks each line.
8. **A panel's text cannot be corrected today.** `updatePanelStoryboard` changes the page only and is not saved.
9. **Panels move.** Panel documents are named by position (`page_0/panels/panel_3`) and are replaced when panels are
   added, removed or found again. Crops made by the splitter job have the job ID in their file name; whether a crop made
   by hand replaces an older file has not been checked.
10. **Stage 1 is shared.** `useImageSplitter` stores its result with `setStageResult(1, …)`. In RC3, stage 1 is Story
    setup.
11. **RC3 types are listed by name** in `isRc3ProjectType`, `toRc3ProjectType`, `fromRc3ProjectType`,
    `TYPE_CATEGORY_MAP` (`ProjectListPage.tsx`) and, on the backend, `RC3_PROJECT_TYPES`
    (`id_converter_generation.py`).
12. **Exact dialogue is already supported.** The fidelity contract (`core/rc3_fidelity.py`) can require lines quoted in
    the source to stay word for word (`verbatim_default`). It finds them by their quotation marks.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Two new project types, `manga-to-video-rc3` and `webtoon-to-video-rc3`, treated as RC3 types everywhere in fact 11. | Later steps then work unchanged. Two types keep the project list's categories. |
| D2 | A switch, `RC3_COMIC_SOURCE_ENABLED`, off by default and sent in `/rc3-approvals/config`. It decides only whether a **new** manga or webtoon project is made as an RC3 project. | Production and existing projects stay as they are. A project already made keeps working if the switch is turned off. |
| D3 | Their steps are Comic (new stage 46), then today's `RC3_STAGES`. A new project opens on Comic. | One list to maintain. Story setup keeps the genre, language and glossary. |
| D4 | Comic has two views: **Pages**, today's `ImageSplitter`, and **Check**, a new page listing each panel's picture beside its text. | The splitter is large and works. The missing piece is checking and correcting. |
| D5 | `useImageSplitter` takes the stage its result is stored under; the default stays 1. | Fact 10. Otherwise the panels would overwrite Story setup's result. |
| D6 | One new prompt, **name the speakers**, runs after fact 6's reading and fact 7's roster. For each panel it returns one plain sentence of action, in the comic's language, and its lines in order: kind (`speech`, `thought`, `narration`, `sfx`), speaker (a roster ID or none) and words. | Neither existing call says who speaks each line. The existing prompts, shared with the old pipeline, are not changed. |
| D7 | The words must match fact 6's reading, ignoring spaces and line breaks. A line that does not match is marked **check**, and so is a speech or thought line with no speaker. | The model may assign words, not change them. |
| D8 | A person can edit the action, words, kind, speaker and order of lines, add or remove a line, rename a character, and leave out a panel (a title page or an advert). Edits are saved as they are made. | Fact 8. Reading and speaker mistakes are certain on real pages. |
| D9 | **Use as story** is off until every page is read and no line is marked **check**. A speaker can be a roster character or a typed name ("행인"). | An unnamed speaker causes trouble in the script step. A typed name covers people who appear once. |
| D10 | The text has one paragraph per panel, with a blank line between panels and no line break inside one. Section 4 gives the format. | Fact 1: both ways of cutting then give the same result, and paragraph *n* is the *n*-th panel used. |
| D11 | Speaker names stand outside the quotation marks, words inside. | Fact 4: the name is tagged and the words stay as printed. Fact 12 can find the lines. |
| D12 | Camera framing and sound effects are not written into the text. They are kept in the panel list. | Written as story, they would be read as events. Parts 2 and 3 use them. |
| D13 | The text goes through the existing `submitStoryText`: applied at once the first time, a draft afterwards. | Fact 3. The language question, glossary, revision and "written from an earlier story" marks all work as they do now. |
| D14 | The panel list is saved when the text is submitted, before the story is applied, under the text's `sourceRevision`. It is a copy and does not change afterwards. | Fact 9. An old script still finds its own panels after the pages are edited. |
| D15 | One episode per project. Comic projects always use the single-chapter mode; the number of episodes is not offered. | Fact 5: a cut inside a panel would shift every panel after it. |
| D16 | Comic projects always use span tagging, whatever `rc3_span_tagging_enabled` says. | Fact 4. A rewritten text breaks the link between paragraphs and panels. |
| D17 | A run's panels are shown only if its paragraph count equals the panel list's. Otherwise the panels are treated as unknown. | A missing link is better than a wrong one. |

## 4. Data and text format

**Checked panel text**, on the existing panel document: `reading: { action, lines: [{ kind, speakerId?, speakerName?,
text, check }], leftOut }`. The existing `storyboard` field stays as the first reading.

**The panel list**, `projects/{p}/imageSplitter/source_{sourceRevision}`, one entry per paragraph in order:

| Field | Meaning |
|---|---|
| `page`, `panel` | Where it was on the page when saved |
| `imageUrl`, `box` | The crop, and its place on the page |
| `characterIds` | Roster characters in the panel |
| `camera` | The camera composition from the first reading |
| `sfx` | Sound effects |

It also holds the roster as it was: IDs, names, and reference pictures.

**The text of one panel:** the action, then its lines in order, separated by spaces.

| Kind | Written as |
|---|---|
| Speech | `민준: "어디 가?"` |
| Thought | `민준(생각): "늦었다."` |
| Narration | `내레이션: "그날 밤."` |

Two panels:

```
민준이 문을 열고 수아를 바라본다. 민준: "어디 가?" 수아: "잠깐 바람 좀 쐬려고."

수아가 고개를 돌린다. 수아(생각): "들켰나."
```

Quotation marks inside the words become single ones. English comics use `(thinking)` and `Narration`.

## 5. Requirements

**Projects**
- R1. With the switch off, new manga and webtoon projects are made exactly as today. Existing ones never change.
- R2. With it on, a new `manga-to-video` or `webtoon-to-video` project gets its RC3 type and opens on Comic. The adult
  types and `manga-to-webtoon` are made as today.
- R3. The project list shows the new types under their existing Manga and Webtoon categories.

**Reading**
- R4. After panels are found, one action runs the reading, the roster and the speakers, showing its progress. If one
  page fails, the others are kept and that page can be run again.
- R5. Running it again never overwrites a panel a person has edited, unless they ask for that panel.
- R6. Manga is read right to left and a webtoon top to bottom, unless the person changes it.

**Checking**
- R7. Check shows every panel in reading order with its picture, action and lines, how many lines still need checking,
  and a way to jump to the next one.
- R8. Every edit in D8 is still there after a reload. A failed save says so and keeps the edit on screen.
- R9. Renaming a character changes the name on all their lines.

**Applying**
- R10. Use as story shows why it is off (D9).
- R11. For any set of panels, the text has as many paragraphs as panels used, in order, under both ways of cutting
  (D10). A panel with no text at all is not used and is not in the list.
- R12. If the panel list cannot be saved, the story is not submitted.
- R13. Changing a panel after applying does not change the applied story. Comic then says the story is older than the
  panels, and Use as story makes a new draft.
- R14. Story setup shows the story read-only, with a link back to Comic. Pasting or uploading a text is not offered.

**After**
- R15. A comic goes through Script to Final cut, including the finished-video steps of #1186, with no change in those
  steps.
- R16. Given a run and a beat, the panels behind it can be looked up; D17 applies.
- R17. The step bar shows Comic as complete once a story made from it is applied. Story setup waits for it.
- R18. Novel projects send the same requests and prompts as before.
- R19. Every new text has Korean and English, and `npm run i18n:check` passes.

## 6. Risks

| Risk | Handling |
|---|---|
| Wrong speakers. A bubble's tail is small, and people often speak from outside the panel. | A person checks before applying. Count the mistakes on real pages first; if most lines need fixing, improve the prompt before building Check further. |
| RC3's script changes the comic's lines. | The fidelity contract can lock them (fact 12). This part does not turn it on by itself; the count in the intent decides whether comics should. |
| A long webtoon has hundreds of panels, so checking takes too long. | R7 leads the person to the marked lines only. |
| A quiet page of many small panels becomes a slow or repetitive script. | Direction may merge them (intent, open question 1). |
| Pages closed during reading. The reading calls run from the page, not as a job. | Each finished page is saved, so R4 continues from there. Moving it to a job is a later change if it matters. |

## 7. Out of scope

As in the intent. Also: panel pictures or colours in any later step (parts 2 and 3), several episodes in one project,
linking the comic's roster to RC3's characters (part 2), and showing panels on the Script or Direction pages.

## 8. To check before the plan

1. The database rules are not in this repository. Confirm that a page may read and write the new `imageSplitter`
   document.
2. Whether a hand-made crop replaces an older file (fact 9). If it does, saving the panel list must copy those files.
3. Whether the splitter's reading calls accept the new project types without treating them as adult or as old projects.
4. Whether copying a project should carry the panel list. Without it, a copied project's old scripts have no panels.

## 9. Open questions

1. Does the product owner agree to the new prompt (D6)?
2. Is the Korean format in section 4 right, especially `(생각)` and `내레이션`? (PD)
3. Is one episode per project enough to start (D15)? (PD)
