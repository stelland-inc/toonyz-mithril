# Spec: The Comic step, so a manga or webtoon can enter RC3

- **Issue:** none yet
- **Intent:** [intent.md](intent.md), part 1 only
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-23, updated 2026-12-28 (several episodes in one project; facts 13–18)
- **Plan:** [plan.md](plan.md)

One new step for new RC3 comic projects. No change to the RC3 steps after Story setup, their prompts, or novel
projects.

---

## 1. Summary

The Comic step comes before Story setup. A project holds one or more **episodes**. For each, a person uploads the pages,
the panels are found and read, and a person checks what happens in each panel and who speaks. Pressing **Use as story**
turns that episode's panels into text, one paragraph per panel, and stores it as one of the project's chapter files.

Story setup then prepares the chapter files as it does for a novel today (작품분석), giving one story part per episode.
From there RC3 runs unchanged.

A panel list saved for each episode says which panel each paragraph came from.

## 2. Facts (from code on `sandbox`, 2026-12-23; 13–18 added 2026-12-28)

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
   added, removed or found again. Crops made by the splitter job have the job ID in their file name. A crop made by hand
   is always `{page}_{panel}.webp`, so it can replace the picture of another panel that held that position before.
   After a reload a panel's ID is only its position (`panel_3`), the same on every page.
10. **Stage 1 is shared.** `useImageSplitter` and `loadFromFirestore` in `MithrilContext.tsx` both store the panels as
    stage 1's result. In RC3, stage 1 is Story setup.
11. **RC3 types are listed by name** in `isRc3ProjectType`, `toRc3ProjectType`, `fromRc3ProjectType`,
    `TYPE_CATEGORY_MAP` (`ProjectListPage.tsx`) and, on the backend, `RC3_PROJECT_TYPES`
    (`id_converter_generation.py`).
12. **Exact dialogue is already supported.** The fidelity contract (`core/rc3_fidelity.py`) can require lines quoted in
    the source to stay word for word (`verbatim_default`). It finds them by their quotation marks.
13. **An episode is a story part, and several files already work.** Single Chapter (#1035) keeps an ordered list of files
    (`idConverter/data.chapters`). 작품분석 makes one glossary over all of them, converts each on its own, and writes one
    story part per file, so no cut falls inside a file. Uploading a file starts no job. The limit is 300,000 characters
    for all files together.
14. **Adding, replacing or removing a file affects every episode.** The result becomes stale until 작품분석 runs again
    over all files. That run stamps a new `sourceRevision` and makes a new glossary, so `runSourceMatch` marks **every
    earlier script in the project as out of date**, including those of episodes that did not change. The page asks first
    when scripts exist. Changing only the order needs no job, and does not change `sourceRevision`.
15. **A page can overwrite another page.** A new page's number is the count of pages (`startingIndex`), not one past the
    highest. After a page in the middle is deleted, the next upload takes a number still in use and replaces that page's
    document and picture. Fixed 2026-12-28 (D21).
16. **Two save calls replace the whole document.** `saveImageSplitterMeta` and `saveMangaPage` write without merging, and
    `replaceMangaPanels` keeps only the fields it knows. Anything new stored on those documents would be lost.
17. **The splitter's Clear all is for the whole project**, all pages and pictures.
18. **A script names the text it was written from.** `source.textDigest` is the SHA-256 of the story part's text.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Two new project types, `manga-to-video-rc3` and `webtoon-to-video-rc3`, treated as RC3 types everywhere in fact 11. | Later steps then work unchanged. Two types keep the project list's categories. |
| D2 | A switch, `NEXT_PUBLIC_RC3_COMIC_ENABLED`, off by default, that works only with RC3 on. It decides only whether a **new** manga or webtoon project is made as an RC3 project. | `createProject` decides the type in the page and already reads `NEXT_PUBLIC_RC3_ENABLED` there; no backend code needs the switch. A project already made keeps working if it is turned off. |
| D3 | Their steps are Comic (new stage 46), then today's `RC3_STAGES`. A new project opens on Comic. They count as image-to-video types, so series are not offered. | One list to maintain. Story setup keeps the genre, language and glossary. Series need their own check for comics. |
| D4 | Comic has a list of episodes. The open episode has two views: **Pages**, today's `ImageSplitter` showing only that episode's pages, and **Check**, a new page listing each panel's picture beside its text. Clear all is not offered. | The splitter is large and works. The missing piece is checking and correcting. Fact 17: Clear all would delete the other episodes. |
| D5 | The panels are stored as stage 46's result in a comic project and stage 1's elsewhere, in both places of fact 10. | Otherwise the panels would overwrite Story setup's result. |
| D6 | One new prompt, **name the speakers** (section 5), runs once per page after fact 6's reading and fact 7's roster. For each panel it returns one plain sentence of action, in the comic's language, and its lines in order: kind (`speech`, `thought`, `narration`, `sfx`), speaker (a roster ID or none) and words. | Neither existing call says who speaks each line. The existing prompts, shared with the old pipeline, are not changed. |
| D7 | The words must match fact 6's reading, ignoring spaces and line breaks. A line that does not match is marked **check**, and so is a speech or thought line with no speaker, a line with `[UNREADABLE]`, and read words that no line contains. | The model may assign words, not change or drop them. |
| D8 | A person can edit the action, words, kind, speaker and order of lines, add or remove a line, rename a character, and leave out a panel (a title page or an advert). Edits are saved as they are made. | Fact 8. Reading and speaker mistakes are certain on real pages. |
| D9 | **Use as story** is off until every page is read and no line is marked **check**. A speaker can be a roster character or a typed name ("행인"). | An unnamed speaker causes trouble in the script step. A typed name covers people who appear once. |
| D10 | The text has one paragraph per panel, with a blank line between panels and no line break inside one. Section 4 gives the format. | Fact 1: both ways of cutting then give the same result, and paragraph *n* is the *n*-th panel used. |
| D11 | Speaker names stand outside the quotation marks, words inside. | Fact 4: the name is tagged and the words stay as printed. Fact 12 can find the lines. |
| D12 | Camera framing and sound effects are not written into the text. They are kept in the panel list. | Written as story, they would be read as events. Parts 2 and 3 use them. |
| D13 | **Use as story** stores the episode's text as a new chapter file and puts it in the project's list: at the end the first time, in the same place afterwards. It starts no job. The person then presses 작품분석 in Story setup, as for a novel. | Fact 13. Language, glossary, one part per episode, the stale mark and the block on Next all work as they do now. Several episodes can be made ready before one 작품분석. |
| D14 | A panel list is saved for each chapter file, under the file's ID, before the file is put in the project's list. It is a copy and does not change, except for D18. | Fact 9. A file's ID is new for every text, so an old script still finds its own panels after the pages are edited. |
| D15 | A project holds several episodes, one chapter file and one story part each. Comic projects always use the Single Chapter mode. The order is changed where it is today, in Story setup's rows, and Comic shows the same order. | An episode is a story part, not a project (#1105, decision 1). Fact 13: a cut inside a panel cannot happen. One place to change the order. |
| D16 | Comic projects always use span tagging, whatever `rc3_span_tagging_enabled` says. | Fact 4. A rewritten text breaks the link between paragraphs and panels. |
| D17 | A run's panels are shown only if its paragraph count equals the panel list's. Otherwise the panels are treated as unknown. A panel's picture is cut from its page, and shown only while that page still exists. | A missing link is better than a wrong one. Fact 9: a stored crop can become another panel's. |
| D18 | When Story setup writes the story parts of a comic, it also adds each part's text digest to that episode's panel list. A run finds its list by its own `textDigest`. | Fact 18. A part's number is not enough: the order can change without a new revision (fact 14). It needs no change to the script job. |
| D19 | One list of characters for the project. Reading an episode passes the existing list on and adds only people who are new; it never changes the name or description of someone already there. | The same person keeps one name in every episode, and a name a person corrected stays. |
| D20 | A comic's own data is kept in new documents, not on the splitter's. A page is known by its own ID (`originalPageId`), never by its number. | Facts 15 and 16. |
| D21 | A new page gets a number no other page has, for every project type. | Fact 15. With several episodes, deleting a page of one and uploading another would destroy pages. |

## 4. Data and text format

All under `projects/{p}/imageSplitter/`, beside the splitter's own `data`:

| Document | Holds |
|---|---|
| `comic` | `episodes: [{ id, name, pageIds, chapterId?, textDigest? }]` and `roster: [{ id, name, description, referencePageId, referenceBox }]`. `chapterId` and `textDigest` are of the text last used as the story |
| `comic/pages/{pageId}` | `panels: [{ box, characterIds, action, lines: [{ kind, speakerId?, speakerName?, text, check }], edited, leftOut }]`, the checked text |
| `source_{chapterId}` | The panel list of one episode's text |

A checked text belongs to a panel by its **box**, not its position, so adding or removing another panel does not move it.
A panel whose box changed has to be read again; a text a person edited is kept and marked **check**. The splitter's own
`storyboard` field stays as the first reading.

**The panel list** has one entry per paragraph, in order:

| Field | Meaning |
|---|---|
| `pageId`, `pageImageUrl` | The page it is on |
| `box` | Its place on the page; the picture is cut from the page with it (D17) |
| `characterIds` | Roster characters in the panel |
| `camera` | The camera composition from the first reading |
| `sfx` | Sound effects |

It also holds the roster as it was, and `partDigests`, the digests of D18.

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

## 5. The new prompt (draft, for the product owner)

One call per page. It gets the page with numbered panel boxes, each panel's crop, fact 6's reading of each panel, and the
characters with their IDs.

> You are given one comic page with numbered panels, a crop of each panel, the text already read from each panel, and the
> list of known characters.
>
> For every panel, return:
> - `action`: one plain sentence saying what happens, in {language}. Name characters as in the list. Do not mention the
>   camera, the drawing, speech bubbles or sound effects. Leave it empty if nothing can be seen.
> - `lines`: every piece of text in the panel, in reading order, each with
>   - `kind`: `speech`, `thought`, `narration` or `sfx`
>   - `speakerId`: for speech and thought, the ID from the list of the person speaking; empty if you are not sure
>   - `text`: the words exactly as given in the text already read
>
> Decide the speaker by the bubble's tail first, then by who is facing or answering whom. The speaker may be outside the
> panel. Never guess: an empty speaker is better than a wrong one.
> Do not correct, translate, join, shorten or leave out any words.
> Return every panel once, with its number.

## 6. Requirements

**Projects**
- R1. With the switch off, new manga and webtoon projects are made exactly as today. Existing ones never change.
- R2. With both switches on, a new `manga-to-video` or `webtoon-to-video` project gets its RC3 type and opens on Comic.
  The adult types and `manga-to-webtoon` are made as today.
- R3. The project list shows the new types under their existing Manga and Webtoon categories.

**Episodes**
- R20. A person can add, name and remove an episode. Pages uploaded go to the open episode. Another episode's pages,
  panels and texts never change because of it.
- R21. After 작품분석, there is one story part per episode used as a story, in the order of Story setup's rows.
- R22. A page never takes the number of a page that still exists, in any project type.

**Reading**
- R4. After panels are found, one action runs, for the open episode, the reading, the roster and the speakers, showing its
  progress. If one page fails, the others are kept and that page can be run again.
- R5. Running it again never overwrites a panel a person has edited, unless they ask for that panel.
- R6. Manga is read right to left and a webtoon top to bottom, unless the person changes it.

**Checking**
- R7. Check shows every panel in reading order with its picture, action and lines, how many lines still need checking,
  and a way to jump to the next one.
- R8. Every edit in D8 is still there after a reload. A failed save says so and keeps the edit on screen.
- R9. Renaming a character changes the name on all their lines, in every episode. Episodes already used as a story then
  say so (R13).

**Applying**
- R10. Use as story shows why it is off (D9).
- R11. For any set of panels in an episode, the text has as many paragraphs as panels used, in order, under both ways of
  cutting (D10). A panel with no text at all is not used and is not in the list.
- R12. If the panel list cannot be saved, the project's list of files does not change. An episode with no usable panel
  cannot be used.
- R13. Changing a panel after Use as story does not change the story. Comic then says the story is older than the panels,
  and Use as story replaces that episode's file. When scripts already exist it asks first, and says that the scripts of
  **every** episode will be out of date after the next 작품분석 (fact 14).
- R14. Story setup shows the episodes' files with 작품분석 and their order, and a link back to Comic. Pasting, uploading,
  adding and removing files, and the choice between Full Novel and Single Chapter, are not offered.
- R23. Removing an episode that is used as a story also removes its file, after the same question.

**After**
- R15. A comic goes through Script to Final cut, including the finished-video steps of #1186, with no change in those
  steps.
- R16. Given a run and a beat, the panels behind it can be looked up, also after the episodes' order has changed; D17
  applies.
- R17. The step bar shows Comic as complete once at least one episode is used as a story and none is older than its
  panels. Story setup waits for one episode.
- R18. Novel projects send the same requests and prompts as before.
- R19. Every new text has Korean and English, and `npm run i18n:check` passes.

## 7. Risks

| Risk | Handling |
|---|---|
| Wrong speakers. A bubble's tail is small, and people often speak from outside the panel. | A person checks before applying. Count the mistakes on real pages first; if most lines need fixing, improve the prompt before building Check further. |
| RC3's script changes the comic's lines. | The fidelity contract can lock them (fact 12). This part does not turn it on by itself; the count in the intent decides whether comics should. |
| A long webtoon has hundreds of panels, so checking takes too long. | R7 leads the person to the marked lines only. |
| A quiet page of many small panels becomes a slow or repetitive script. | Direction may merge them (intent, open question 1). |
| A series made week by week: each new episode puts every earlier script out of date and may change the glossary's IDs (fact 14). Novels have this today. | Make the episodes ready together, then press 작품분석 once. R13 asks first. Question 3 decides whether to fix it first. |
| The project type cannot be read when tagging starts, so with `rc3_span_tagging_enabled` off a model rewrites the text. | D17's count hides the panels when paragraphs changed. Keep that switch on wherever comics are on. |
| Pages closed during reading. The reading calls run from the page, not as a job. | Each finished page is saved, so R4 continues from there. Moving it to a job is a later change if it matters. |

## 8. Out of scope

As in the intent. Also: panel pictures or colours in any later step (parts 2 and 3), series for comics,
adding an episode without touching the earlier ones (fact 14), linking the comic's roster to RC3's characters (part 2),
and showing panels on the Script or Direction pages.

## 9. Checks

1. **Open, before building:** the database rules are not in this repository. Confirm that a page may read and write the
   new documents of section 4.
2. **Answered:** a hand-made crop can replace another panel's file (fact 9), so D17 cuts pictures from the page.
3. **Answered:** the reading calls never look at the project type. The splitter treats a type as adult only when its name
   contains `nsfw`, which the new types' names do not.
4. **Answered:** a copy of a project has to carry the documents of section 4, since it also carries the chapter files.

## 10. Open questions

1. Does the product owner agree to the prompt in section 5?
2. Is the Korean format in section 4 right, especially `(생각)` and `내레이션`? (PD)
3. Is it acceptable at first that adding an episode puts the earlier episodes' scripts out of date (fact 14)? If comics
   are made week by week, that has to be fixed first, for novels too, as its own piece of work. Assumed here: acceptable.
