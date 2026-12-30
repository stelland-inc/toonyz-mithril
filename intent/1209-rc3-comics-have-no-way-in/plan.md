# Plan: The Comic step, so a manga or webtoon can enter RC3

Source: intent/1209-rc3-comics-have-no-way-in/intent.md, spec.md (part 1 only)
Issue: #1209
Status: draft
Date: 2026-12-28

Three checks first, then four parts, committed directly on `sandbox`. Nothing shows until the switch is on, except the
page-number fix (step 1), which every project gets.

## Before building

- **A. Trial, no code (a PD).** Paste one webtoon episode's story and dialogue, in the spec's text format, into a new RC3
  project on sandbox, and take it to an approved direction.
  Go on when: the PD accepts that the script and direction suit a comic. Note every line the script changed: that decides
  whether comics lock their dialogue (spec, risks).
- **B. Speaker test.** Run the spec's prompt on about 10 pages of one manga and 10 of one webtoon, in a throwaway script
  outside the repo. Count wrong and empty speakers against a person's list.
  Go on when: a person can fix an episode in reasonable time. If most lines need fixing, improve the prompt first.
- **C. Database rules.** Confirm that a page may read and write `imageSplitter/comic`, `imageSplitter/comic/pages/*` and
  `imageSplitter/source_*` (the rules are not in this repo).
  Go on when: a write from a signed-in page works on sandbox.

Also needed: the product owner's yes to the prompt (spec, question 1) before step 5, and the PD's answers on the Korean
format (question 2) before step 4 and on adding episodes later (question 3) before anything.

Step 1 depends on none of these.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/ImageToVideo/ImageSplitter/useImageSplitter.ts` | a new page's number (D21); the stage its result is stored under (D5) | R22 |
| `src/components/Mithril/ImageToVideo/ImageSplitter/index.tsx` | split into the hook call and `ImageSplitterView`, which takes the pages to show and can hide Clear all (D4) | R20 |
| `src/components/Mithril/config/projectTypes.ts` | the two types, stage 46 `rc3-comic`, `RC3_COMIC_STAGES`, `isRc3ComicProjectType`, the two mappings | R1, R2 |
| `src/lib/rc3/rc3Enabled.ts` | `isRc3ComicEnabled()`: both switches (D2) | R1 |
| `src/components/Mithril/services/firestore/projects.ts` | the new type at creation, opening on stage 46; copying the comic's documents | R2 |
| `src/components/Mithril/CreateProjectPage.tsx` | the steps shown before creation; a comic RC3 project opens like the others | R2 |
| `src/components/Mithril/ProjectListPage.tsx` | the two types in `TYPE_CATEGORY_MAP` | R3 |
| `src/components/Mithril/MithrilContext.tsx` | the panels under stage 46 on load (D5) | R14 |
| `src/components/Mithril/Mithril.tsx` | `ComicStep` in `STAGE_COMPONENTS`; the step bar's state for stage 46 | R17 |
| `src/components/Mithril/storySetup/stepStatus.ts`, `useRc3StepOverview.ts`, `shared/WhatsLeft.tsx` | a `comic` step, only for comic projects | R17 |
| `src/components/Mithril/Comic/comicText.ts` (new) | pure: text of an episode, checks of D7, matching a text to its panel by box, merging the roster (D19) | R5, R9–R11 |
| `src/components/Mithril/services/firestore/comic.ts` (new), `types.ts` | read and write the documents of the spec's section 4; find a run's panels | R8, R12, R16 |
| `src/lib/ai/prompts/manga.ts`, `prompts.lock.json` | the new prompt, `manga-name-speakers-v1` | R4 |
| `src/app/api/manga/name-speakers/route.ts` (new) | one page per request, shaped like `extract-characters` | R4 |
| `mithril-backend/app/api/routes/credits.py` | `i2v_name_speakers` in the known job types | R4 |
| `src/components/Mithril/Comic/useComicReading.ts` (new) | reading, roster, speakers, saved page by page | R4, R5 |
| `src/components/Mithril/Comic/{index,EpisodeList,CheckPanels}.tsx` (new) | the step's page | R7–R10, R13, R20, R23 |
| `src/components/Mithril/IdConverter/chapterStore.ts` (new) | `putChapterText` moved out of `IdConverter.tsx`, and saving the list of files | R12 |
| `src/components/Mithril/IdConverter.tsx`, `IdConverter/ChapterList.tsx` | rows without upload, add and remove, and the link to Comic, for comic projects | R14 |
| `src/components/Mithril/IdConverter/chapterSync.ts` | add each part's digest to its panel list (D18), for comic projects | R16, R21 |
| `mithril-backend/app/workers/handlers/id_converter_generation.py` | the two types in `RC3_PROJECT_TYPES`; span tagging always on for them (D16) | R11 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | new text, Korean and English | R19 |
| tests next to each new or changed file | as below | all |

The RC3 steps after Story setup, the script job, and the splitter's own save functions are not touched.
`Rc3Script/utils/brief.ts` also names an RC3 type, but needs no change: a comic gets the normal episode purpose.

## Part 1: groundwork

1. **Page numbers (D21). Done 2026-12-28.** A new page gets one past the highest number in use, on the page or saved
   (`nextPageIndex`), before it is shown. If the saved pages cannot be read, the upload stops with a message. It fixes data
   loss in today's manga and webtoon projects too.
2. **Types and switch.** Add the types, the stage list, the switch and the mappings. Give `toRc3ProjectType` the comic
   types only when `isRc3ComicEnabled()`. The types are `image-to-video`, not adult, and `deprecated` as the other RC3 types
   are. Stage 46 shows a placeholder until step 7.
   Done when: tests cover each switch combination; the adult types and `manga-to-webtoon` never map; a new comic project
   opens on Comic, also after a reload; and `projectTypes.rc3.test.ts` passes unchanged for novels.
3. **Backend types.** Add them to `RC3_PROJECT_TYPES`. In `_tagging_mode`, read the project before the switch check, so a
   comic gets span mode with the switch off. When the project cannot be read, behave as today.
   Done when: tests cover comic and novel with the switch on and off, and the existing span tagging tests pass unchanged.

## Part 2: reading

4. **Rules and storage.** `comicText.ts` and `services/firestore/comic.ts`. Page IDs are `originalPageId`; panels are named
   `{pageId}:{index}` in requests, since stored panel IDs repeat on every page.
   Done when: tests cover R11 under both ways of cutting (the same cases run through `split_paragraphs` in a backend test),
   quotation marks and line breaks inside words, every reason for **check** in D7, an empty panel, a left-out panel, a
   panel added before an edited one, a changed box, and a roster that comes back with changed names.
5. **Prompt and route.** Add the template, run `npm run prompts:lock`, add the route with its credit record and
   provenance. A page with more than 20 panels goes in groups, as `analyze-storyboard` does, without the overlap. The app
   sends no pages from adult types here.
   Done when: route tests cover a normal page, a missing panel in the reply, an unknown speaker ID and a failed call, and
   the lock check passes.
6. **Reading an episode.** For its pages only: the splitter's own reading for pages without one, then the roster in windows
   of 12 with the project's list passed on (D19), then the speakers page by page. Save after each page.
   Done when: tests cover one failed page among three, a second run that keeps edited panels, a reload in the middle, and a
   second episode that keeps the first one's names.

## Part 3: the pages

7. **Episodes and Pages view.** `ComicStep` calls `useImageSplitter` once and passes it to `ImageSplitterView`. Uploaded
   pages are added to the open episode. A page in no episode (a failed save) is shown with a choice of episode. Removing an
   episode deletes its pages one by one with the splitter's own `remove`, never Clear all.
   Done when: tests show that uploading, deleting and removing in one episode leave another's pages and texts as they were,
   and today's manga and webtoon projects show the splitter exactly as before.
8. **Check view.** Panels in reading order with picture and text, all edits of D8, the count and **next to check**. Saves use
   `useAutosave`, as Story setup does. Build it to stay quick with 300 panels: load pictures lazily.
   Done when: tests cover each edit, a failed save, renaming a character in two episodes, and a reload.
9. **Use as story.** In this order: ask when scripts exist (`hasDownstreamOutput`), store the text (`putChapterText`), save
   the panel list, then read the project's list of files again and put the new file in it. Then remember its ID and digest on
   the episode.
   Done when: tests cover the first use, a replacement in the middle of three, a failure at each stage (the list of files
   stays as it was), an episode edited afterwards, and the removal of a used episode.

## Part 4: Story setup and the link back

10. **Story setup.** For a comic: rows with order and 작품분석 only, the link to Comic, no other way to give a text.
    Done when: `IdConverter.storySetup.test.tsx` passes unchanged for novels, and tests cover the comic's rows, the stale
    mark after a replacement, and a new order that needs no job.
11. **Digests and lookup (D18).** `syncChapterOutputs` takes an optional function that receives each file's ID and text; only
    comic projects pass it. It runs even when the parts are already right, so a failed write is made good on the next load.
    The lookup finds the list by `textDigest`, then applies D17.
    Done when: a test looks up a beat's panels before and after a new order, and after the page was edited, and gets none
    when the counts differ or the page is gone.
12. **Step bar and copying.** The `comic` step's state (R17), and Story setup waiting for it. `copyProject` copies the
    comic's documents.
    Done when: `stepStatus.test.ts` and `useRc3StepOverview.test.ts` pass unchanged for novels, and a copied project opens
    with its episodes, texts and panel lists.
13. **Checks.** `npm run i18n:generate`, `npm run i18n:check`, `npm run prompts:lock:check`, `npm run lint`,
    `npx tsc --noEmit`, `npm run test`, and the full backend suite.
    Done when: all pass, apart from failures that also fail on `sandbox`.

## On sandbox

14. **Turn it on.** Set `NEXT_PUBLIC_RC3_COMIC_ENABLED=true` for the web app and build it again. The backend needs only its
    normal deploy.
15. **Try it (a PD).** One webtoon project with two episodes and one manga project with one, from pages to final cut. Count
    what the intent's Measurement asks for. Change the episodes' order once and check a shot's panels. Then open one older
    webtoon project and one novel project and check that they are as before.
    Done when: the counts are written in the intent, and a person decides on part 2.

To undo it: set the switch to false and build again. New projects are then made as before. Comic projects already made keep
working, and no stored data has to change.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: B.** Speakers are wrong too often, so checking an episode takes longer than typing it | Known before any page is built |
| Adding an episode puts every earlier script out of date (spec, fact 14) | Step 9 asks first. Weekly episodes need their own fix before real use |
| Step 7 splits a component that today's manga and webtoon projects use | The split moves no logic. Those projects pass no list of pages and see everything |
| `IdConverter.tsx` is 2,600 lines and changed on 2026-12-28 (#1175) | Only `putChapterText` moves out. Pull before starting steps 9 and 10 |
| Two people check the same episode at once | The last save of a page wins, as elsewhere in Mithril. Left as is |

## Rejected alternatives

- **One project per episode:** an episode is a story part, and characters would be named again in every project.
- **Joining all episodes into one text:** the story splitter could cut inside a panel.
- **Fields on the splitter's own documents:** its save calls would delete them (spec, fact 16).
- **Sending the episode's ID with the script job:** it changes a contract novels share. The digest is already there.
- **Copying every crop when a text is used:** hundreds of uploads each time. The page and the box are enough until part 2.
