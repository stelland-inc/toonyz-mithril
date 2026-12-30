# Spec: Characters and places drawn from the comic's panels

- **Issue:** #1209
- **Intent:** [intent.md](intent.md), part 2 only. Part 1 is [spec.md](spec.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-30
- **Plan:** [plan-part-2.md](plan-part-2.md)

Changes stage 41 (Characters and places) for RC3 **webtoon** projects only. Novel and manga projects do not change (E12).

---

## 1. Summary

A webtoon has already designed its characters and places. Today stage 41 ignores that and draws them from text, as for a
novel.

With this part, each character and place card shows the panels it appears in, with the best ones already picked. A person
can change the picks. Draw then makes a clean sheet **from those panels, in the webtoon's own drawing style**. The text
fills in only what no panel shows. A card with no usable panel is drawn from text, and says so.

The panels themselves are never used as the sheet: they have speech bubbles, cut-off bodies, odd angles and people
standing in front of the place.

## 2. Facts (from code on `sandbox`, 2026-12-30)

**What the Comic step leaves behind**
1. Each episode used as a story has a panel list, `imageSplitter/source_{chapterId}`: one entry per paragraph, with
   `pageId`, `pageImageUrl`, `box`, `characterIds`, `camera` and `sfx`, plus the roster. Nothing after the Comic step
   reads it. `panelsOfRun` (`Comic/comicText.ts`) already finds a run's panels, but only tests call it.
2. The list does not say how much text a panel holds, or how large it is in pixels.
3. A roster entry has a name, a visual description (hair, clothing, features) and one reference panel. Its
   `referenceBox` is the **whole panel**, not the person, so another person can be in it.

**What the script gives**
4. A beat has `actor_refs` (character IDs) and `source_refs` (paragraphs); a scene has `location_ref`. So the panels of a
   character or a place can be found with no new AI call.
5. Script characters have glossary IDs, not roster IDs. A character's child and adult versions are separate IDs under one
   glossary name. The story text uses the roster's names, so names normally match.

**Drawing a character**
6. A character card already takes up to 4 uploaded pictures (`referenceImageRefs`). They are sent as identity pictures.
   The fixed label sent with them asks for the face and hair only, **not the clothes or colours**.
   The sheet prompt itself also says that face, hair and outfit come **only from the description**, and that other
   pictures must not be copied. E18 replaces that rule for comics.
7. A variant's base sheet, or a series sheet, takes the first of those 4 places.
8. A card can also be drawn from an approved Step 3 look, and a face can be marked as hidden by the story.

**Drawing a place**
9. A place card takes no uploads. An RC3 place job uses at most one picture, that of its home or a connected place
   (`home`), and its wording says so.
10. A place job is not sent the project's style images. It gets the style as text only.

**Style**
11. The project's style profile holds up to 4 style images. They go with every character and item sheet, and the first
    one goes with every storyboard picture. The label sent with them says to copy line, colouring, shading and palette,
    never a character.
12. The style text is the first of these that is set: the drawing style on stage 41, the style pack picked at creation,
    the script's brief. All can be empty.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| E1 | Applies to `webtoon-to-video-rc3` only. No new switch. | New comic projects are already behind `NEXT_PUBLIC_RC3_COMIC_ENABLED`. |
| E2 | The sheet is redrawn from the panels. A panel is never used as the sheet itself. | Intent, D2. Later steps need a clean, complete picture. |
| E3 | **The panels win over the text** for face, hair, clothes, colours and a place's look. The text fills what no panel shows. Two exceptions: a hidden face stays hidden, and a person's own edited prompt is sent as written. | The webtoon is the design. Exceptions: fact 8, and today's rule for edited prompts. |
| E4 | A character is matched to the roster **by name**, ignoring spaces. No match, or two, is left open and the card asks. A person can choose or change the match, and it is remembered. | Fact 5. No AI call; a wrong guess would draw the wrong person. |
| E5 | A character's candidates are the panels of the beats they act in that also show the matched roster character. If there are none, all panels showing that roster character, marked as "may be another age or outfit". | Fact 4. Going through the beats keeps the child's panels apart from the adult's. |
| E6 | Automatic picks for a character: up to 3 panels in which they are **alone**, those with no words first, then the largest. Panels with other people are offered but never picked automatically. | Fact 3. With two people in a picture, the model may draw the wrong one. |
| E7 | A place's candidates are the panels of its scenes. Automatic picks: up to 3 with **no listed character**, those with no words first, then the largest. Others are offered. | A scene's panels are mostly faces; the widest empty ones show the place. |
| E8 | A card has at most 4 pictures in all, in this order: a base or series sheet (fact 7), uploads, panels. Automatic picks fill only the places left. A character can still be given uploads; places get panels only. | Today's limit. An upload is a person's choice, a pick is not (decided 2026-12-30). Place uploads were not asked for. |
| E9 | Picks are only shown until they are needed. On the first draw, or when a person changes them, the crops are cut from the page, stored, and saved on the card with their page and box. Once saved, picks are never replaced automatically, also when none are left. | No uploads for cards nobody draws. A person's choice is never undone, and a picture stays traceable to its panel. |
| E10 | **The webtoon's drawing style is the default.** On the first visit, if the project has no style images, up to 4 panels are saved as its style images. If no style text is set either, the text in section 5 is used. A person can change both where they do today. They go with items, cards without panels and storyboard pictures (E19). | Fact 11: sheets and storyboard pictures then follow the webtoon with no change to them. |
| E11 | A style chosen by a person wins: with a style pack or a drawing style already set, no style images are added. The page says that the webtoon's style is not used, with a button to use it. | Someone who picked another style meant it. The button clears the text and adds the images. |
| E12 | **Manga is left out for now.** `manga-to-video-rc3` keeps drawing characters and places from text, and its page says that panels are used for webtoons only for now. | Decided 2026-12-30. Its panels have no colours, so a person must choose them (intent, D3). That needs its own wording and trial; finding and picking panels can be reused. |
| E13 | A matched character's empty or untouched description starts from the roster's description, not the glossary's. A person's own text is never replaced. | Later steps also read this text. A guess from the story ("black hair") would fight the sheet. |
| E14 | Place jobs accept panel pictures or, for a webtoon place without panels, the first style image. With panels, the home picture is still sent, after them. | Facts 9 and 10; E19. |
| E15 | Items keep today's behaviour, with the webtoon's style. | Panels are not linked to items. Uploads already work there. |
| E16 | When a character's look was approved in text (fact 8) and the panels differ, the panels win. A card with both says that the panels are followed. | Decided 2026-12-30. The webtoon is the design; E3's hidden face still holds. |
| E17 | The picks need no confirmation before the first Draw all. They are shown on the cards and can be changed. | Decided 2026-12-30. Fewer clicks. |
| E18 | For a character drawn from panels, section 5's text **replaces** two parts of today's sheet prompt: the "only from the description" rule and the identity-picture sentence. The rest of the prompt, and the label sent with the pictures, stay. Without panels, the prompt is today's. | Decided 2026-12-30, for now. Adding the text beside the old rule contradicts it. The trial favoured replacing, on few drawings (section 9). |
| E19 | A card drawn from panels sends no style images. | Decided 2026-12-30. The panels already show the style. The character trial sent none, and style images show other characters. For places they made no clear difference. |

## 4. Data

| Where | Added | For |
|---|---|---|
| `source_{chapterId}.panels[]` | `words` (number of characters of text), `size` (`[width, height]` in pixels) | E6, E7 |
| Character and place documents | `comicPanels: [{ pageId, box, url }]`, the saved picks. Missing means "not decided yet"; an empty list means "none" | E9 |
| Character document | `comicRosterId`, the match a person chose | E4 |
| Background job | `panel_urls`, `style_url`, both optional | E14 |

- A list saved before this part has no `words` or `size`. It still works: its panels are ordered by box size alone.
- Saved picks stay apart from `referenceImageRefs`, so uploads keep working as they do.
- `panel_urls` and `style_url` are accepted only for the project's own stored pictures. Without them, a place job is
  exactly what it is today.
- Copying a project must copy the new fields and point their pictures at the copy, as it does for uploads.

## 5. New prompt text (draft, for the product owner)

**Character, webtoon,** in place of today's "only from the description" rule (E18):

> The identity pictures are panels of the original webtoon showing {name}. Draw exactly this person: the same face, hair,
> body, clothes, accessories and colours. Where the description differs from the panels, follow the panels. Use the
> description only for what the panels do not show. Do not copy the panels' pose, framing, background, speech bubbles,
> lettering or effects.

When the face is hidden in the story, "face" is left out and the existing hidden-face wording stays.

**Place, webtoon,** before the pictures:

> The first {n} attached pictures are panels of the original webtoon showing this place. Draw this same place: the same
> architecture, layout, furniture, materials, colours and light. Where the description differs from the panels, follow
> the panels. Leave out every person, speech bubble, lettering and effect, and complete what they cover. Do not copy the
> panels' framing.

A style picture is introduced as:

> The last attached picture shows the drawing style only: match its line, colouring and shading, not what it shows.

**Style text,** when none is set:

> The original webtoon's own drawing style, exactly as the style images show it: the same line, colouring, shading and
> palette.

## 6. The page

On each character and place card of a webtoon project:

- **From the webtoon:** the picked panels, small, with "Change panels".
- **Change panels** opens all candidates, best first. The person ticks up to the limit. "Show all panels" lists every
  panel of the episode, for when the right one was not found.
- A panel with other people in it says so before it is picked.
- A character without a match shows "Who is this in the webtoon?" with the roster's names and pictures, and "Not in the
  webtoon".
- A card with no picks says **"Not from the webtoon: drawn from the text"**.
- After a change of picks, a card already drawn says that its picture was made from other panels. Nothing is redrawn by
  itself.

Draw all lists the cards that will be drawn without panels before it starts.

## 7. Requirements

- P1. Novel and manga projects send the same requests, prompts and pictures as before, and their cards look the same, apart from the manga note (E12).
- P2. In a webtoon project, a character or place with saved or automatic picks is never drawn without them. If a picture
  cannot be cut, stored or loaded, the draw stops and says so. It never falls back to text silently.
- P3. A run's panels are used only when `panelsOfRun` returns them (part 1, D17). Otherwise every card says that the
  panels could not be matched, and draws from text.
- P4. Two versions of one character (child, adult) get their own candidates (E5).
- P5. A person's match, picks, description, prompt and style are never replaced automatically.
- P6. Deleting a page never removes a saved pick: its crop is its own file.
- P7. The number of pictures sent never passes the limit, and the card shows any that are left out, as it does for uploads.
- P8. The drawing's record says which panels and which style images it used.
- P9. Finding candidates and picking makes no AI call and costs nothing. The cost of a draw is shown as today.
- P10. Place prompts still pass the check that keeps people out of a background.
- P11. Every new text has Korean and English, and `npm run i18n:check` passes. The changed prompts are in the prompt lock.

## 8. Risks

| Risk | Handling |
|---|---|
| The model copies the panel (bubbles, pose, crop) and not only the design. | The wording in section 5, and panels without words first. Measured in the trial before building. |
| Identity pictures come with a fixed label about face and hair (fact 6), so clothes or colours drift. | Section 5's text names them (E18). It did not always hold in the trial, so this risk is **open**: a person checks each sheet and redraws. If that happens too often: fuller descriptions (E13), then an automatic check against the panels. |
| A wide picture of a place does not exist; every panel has people in it. | The person can pick those. The wording asks to leave people out. |
| The person changes clothes during the episode. | Not solved here: the picks decide the outfit. Existing state sheets handle later changes. |
| Later steps read a place's description, which can differ from its panels. | The person can edit it. The trial counts how often it matters; describing a place from its panels would be a later part. |
| The first style image goes with every storyboard picture, so a poor pick affects the whole video. | Style panels are picked as in E7 but **with** a character, no words, from different pages. They are shown on the page, and can be changed. |
| Seedream or GPT Image may follow panels less closely than Gemini. | The trial uses each model the project can pick. |

## 9. Trial before building

No product code. On sandbox, with one webtoon episode: 5 characters and 5 places, with hand-cut panels.

1. **Characters** can be tried in the app today: upload the panels on the card and add section 5's sentence to its prompt.
2. **Places** need a throwaway script outside the repo, because their cards take no pictures.
3. Draw each one three ways: text only (today), panels, and panels with style images. Use each picture model.

For characters, two wordings are compared: section 5's sentence **added** to today's prompt, and today's
"only from the description" rule (fact 6) **replaced** by it. Novels keep today's rule either way.
**Replaced** was chosen (E18).

A PD judges each: same person or place? Same clothes and colours? Same drawing style? Anything copied that should not be?

**Go on when** at least 4 of 5 characters and 4 of 5 places are recognisably the webtoon's own, and clearly better than
text only. If only characters pass, build characters and style first.

**Results so far (2026-12-30): 3 of 5 places passed; characters not reliable yet**

- **Ballroom, courtyard and gallery: accepted by Stella.** From three panels each, Gemini and Seedream drew the webtoon's
  own places, with its colours and style, also where people cover much of the panels. No people were copied. Text only
  gave generic places.
- **Seedream left comic marks in 3 of its 6 pictures with panels** (a dust cloud, lettering, an empty bubble). Gemini's 6
  were clean. Seedream needs stronger wording, or panels cleaned first.
- **The style image made no clear difference** when panels were sent, so a place with panels does not get it (E19).
- Both models invent or drop details (tables, a second gateway, a missing staircase), and two draws of one place differ
  in layout. A person has to look at each picture, and a redraw can change a place already used in a storyboard.
- Time per picture with panels: Gemini about 15 to 17 seconds, Seedream about 25 to 40 (about 10 without panels).
- GPT Image is not tried: the sandbox's OpenAI quota has run out.
- The washroom and balcony are skipped: their panels are clearer than those of the places that passed.
- **Characters: not reliable (Gemini, 3 characters, 3 panels each, very short descriptions).** Text only: 0 of 3 match.
  Section 5's sentence added to today's prompt: 1 of 3. Today's "only from the description" rule replaced by it: 2 of 3.
  Also without the style-picture rule, and with the storyboard's picture label instead of the identity label: 3 of 6
  (Aron 2 of 2, Nox 1 of 2, Via 0 of 2). A good sheet matches face, hair, uniform and style closely; a bad one keeps
  only the rough look (red uniform, eyepatch) and invents the rest. This is Claude's reading, not a PD's judgement.
- **Stella chose to go on with "replaced" (E18)**, without a further trial. The go rule above is not met for characters;
  the open risk is in section 8.

## 10. Order of work

Each step is useful alone:

1. Find and rank panels, the character match, and the webtoon's style (E4–E7, E10, E11).
2. Characters: picks on the card, and drawing from them.
3. Places: the job accepts panels, then picks on the card.

## 11. Out of scope

- Manga (E12). It comes later, with its own wording and trial.
- Panels as references in Storyboard or Direction (part 3).
- Items from panels, uploads on place cards, and cutting one person out of a shared panel.
- An AI call that ranks panels or describes a place.
- Series for comics, and changing sheets that are already drawn.

## 12. Open questions

1. Does the product owner agree to the text in section 5? It is used only in webtoon projects.

Answered 2026-12-30: the panels win over an approved text look (E16), and picks need no confirmation (E17).
