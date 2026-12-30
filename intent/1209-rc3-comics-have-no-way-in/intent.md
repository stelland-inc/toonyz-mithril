# Intent: Manga and webtoon projects cannot use RC3

- **Author:** Rafi Isakh
- **Issue:** #1209
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-23

## Problem

The goal is to move every pipeline to RC3 over time. Manga and webtoon projects cannot start, because RC3 begins with
a novel's text and a comic begins with page images.

- They run their own steps: split panels, characters, colour or edit panels, script, style converter, CSV video. None
  of RC3's approvals, checks, direction or final cut reach them.
- Every feature has to be built twice. The storyboard from a finished video (#1186) needs an approved RC3 direction, so
  comics cannot use it.
- Most of what a comic needs at the start already exists: panels are found, their text is read, and a list of
  characters is made. Nothing turns that into a story RC3 can read.

## Proposed outcome

A comic gets its own first step, then follows the same RC3 steps as a novel. The video is **redrawn**: panels are
references for who, where, pose and framing, and never appear in the video themselves.

| Step | Novel | Manga and webtoon |
|---|---|---|
| Comic | none | New: pages → panels → what happens and who says what, checked by a person |
| Story setup | Text is pasted or uploaded | The text comes from the Comic step |
| Script | As today | The same, keeping the comic's dialogue and order |
| Characters and places | Drawn from text | The same, with panel crops as references. **Colours are chosen here** |
| Direction | As today | The same, and it sees how each panel is framed |
| Storyboard | As today | The same, with the matching panel as a reference; drawn in colour from the sheets |
| Video, final cut | As today | The same |

It is built in parts, each useful alone:

1. **Comic step.** A comic can go through all of RC3, as text. [spec.md](spec.md) covers this part only.
2. **Characters and places from panels**, with colours. **Webtoons first:** their colours come from the panels.
   [spec-part-2.md](spec-part-2.md) and [plan-part-2.md](plan-part-2.md) (drafts, 2026-12-30) cover this.
   **Manga comes later**, with its own wording and trial: a person picks the colours, as Character Designer does today.
   Until then RC3 draws a manga's characters and places from text.
3. **Panels as references** in the storyboard, then in direction.
4. **Switch over.** New manga-to-video and webtoon-to-video projects are RC3 projects. Existing ones keep their steps.
   Manga should not switch before its share of part 2 is done, or it is decided that text is enough.

Parts 2 to 4 each get their own spec, after part 1 has been tried on real episodes.

## Affected users and systems

- Users: PD.
- Project types: new RC3 versions of `manga-to-video` and `webtoon-to-video`. Existing projects do not change.
- Part 1 touches: the project types and creation page, the panel splitter page, Story setup, the step bar, and one new
  prompt. The RC3 steps after Story setup do not change.

## Constraints

- **One RC3.** Comics use the same script, sheets, direction, storyboard, video and final cut code as novels, not
  copies.
- **A panel stays traceable.** RC3 script beats already name the source paragraphs they came from, and shots name their
  beats. One panel is one paragraph, so any shot can be traced to its panels. Parts 2 and 3 depend on this.
- **The comic's words are copied, not rewritten.** A person can correct a misread line.
- Novel projects behave exactly as before.
- New prompt text needs the product owner's agreement. New UI text is in Korean and English.

## Out of scope

- Using the original art in the video, so colouring panels is no longer a main step.
- `manga-to-webtoon`, which ends in a webtoon and not a video.
- Adult (NSFW) comics. RC3 has no adult version, and today they use different tools and models.
- Moving existing comic projects to RC3.

## Measurement

Before building, a trial with no code: paste one comic episode's story and dialogue into a new RC3 project on sandbox
and take it to an approved direction. It shows whether RC3's script and direction suit a comic at all.

After part 1, on one manga and one webtoon episode, a person counts:
- lines with the wrong words or the wrong speaker before they correct anything;
- the comic's lines that are missing or changed in the script;
- shots whose source panels are wrong.

## Decisions (2026-12-23)

- **D1.** All pipelines move to RC3 over time, so #1186 is not built into the old comic steps.
- **D2.** The video is redrawn. Panels are references only.
- **D3.** Colours are chosen in Characters and places, and every later picture takes them from the sheets.
- **D4 (2026-12-30).** Part 2 covers webtoons only for now; manga follows later.

## Open questions

1. **How closely must the shots follow the panels?** Assumed here: dialogue and order are kept, and direction may merge,
   split or add shots. One shot per panel would mean changing how direction works. (PD)
2. Does a black-and-white reference make a colour picture look washed out? Try a few shots before part 3.
3. What happens to adult comics once the old steps are retired?
