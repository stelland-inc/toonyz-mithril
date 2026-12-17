# Spec: Art style moves to Sheets; the Script step shows the genre

- **Issue:** #1156
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-17

RC3 only, behind the existing RC3 switches. Frontend, plus one backend function and its caller. No prompt file,
schema, check or gate changes.

---

## 1. Summary

A new project setting, `rc3ArtStyle`, holds the art style text. The PD sets it on the Sheets step. Sheets and new
storyboards read it first and, when it is empty, use the same sources as today.

The Script step loses its 화풍 field and gains a read-only genre row with a link to Story setup. The brief still
carries both `style` and `genre`.

## 2. Facts (from code, 2026-12-17)

1. The Script step's style is `form.style`, default `2D 한국 웹툰풍` (`Rc3Script/utils/brief.ts`,
   `DEFAULT_BRIEF_FORM`). [적용] saves it in `pipelineSettings.rc3Brief.style`; without that, the part's last run
   fills it in (`formFromRunBrief`). `buildBrief` always sends a non-empty `style`.
2. Prompts 01, 02, 03 and 05 receive the whole brief. No file in `app/prompts/rc3/prompts` refers to its style or
   genre.
3. **Sheets** take their style from `stylePrompt()` (`hooks/useRc3Sheets.ts:842`): the project's chosen style
   (`getProjectStylePrompt`: `styleId`, else `guidedSettings.stylePrompt`), else `run.brief.style`, else `''`. It is
   exposed as `styleText`.
4. **Frames** take theirs from `resolve_image_settings` (`core/rc3_storyboard.py:65`): `imageGen/settings.stylePrompt`,
   else `brief.style`. It runs when a storyboard is created (`services/firestore.py:2974`) and is stored as the
   storyboard's `imageSettings`. Every frame draw reads that stored copy (`rc3_frame_generation.py:154`).
5. So facts 3 and 4 agree only when a project has neither a chosen style nor an Image Generator setting. The RC3
   branch of project creation saves neither (`CreateProjectPage.tsx`), but a project can have them from pipeline A.
6. The storyboard shows where its style came from: `stylePromptSource` is `'imageGen' | 'brief'`
   (`types.ts:3734`, `STYLE_SOURCE_KEYS` in `StoryboardSection.tsx:101`). `rc3_storyboard_source_project`
   ("프로젝트 설정") already exists, used for the aspect ratio.
7. A new storyboard reuses an earlier approved frame only if its `stylePrompt` is the same (`core/rc3_carry.py:75`).
8. Saving the 화풍 기준 panel stamps `sheets.styleText` as the profile's `styleKeyword` (`Rc3SheetsStep.tsx:353`).
   `StyleProfilePanel` is shared with pipeline A's Prop Designer.
9. `savePipelineSettings` merge-writes a patch and cannot take `undefined`. For RC3, `setPipelineSettings` saves
   first and then updates the page.
10. Genre is `pipelineSettings.genreHint`, one of `WORK_GENRES`. `toWorkGenreId` returns null for an empty or unknown
    value, including the old "Fantasy". The Script step already sends it as `brief.genre`, and character and item
    sheet prompts already use its label (`rc3GenreLabel`).
11. Story setup disables its genre field once pipeline A has adapted a part (`genreLocked`, `IdConverter.tsx:216`)
    and explains this there.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Where the style is stored | `PipelineSettings.rc3ArtStyle?: string` on `settings/pipeline`. Empty or missing means not set. | One per project, already live on RC3 pages. Not `styleProfile.styleKeyword`: pipeline A also writes it, and RC3 stamps it as a copy (fact 8). Not `styleId`: it holds only preset ids. |
| D2 | Order for sheets | `rc3ArtStyle`, then fact 3's order unchanged. | What the PD typed for RC3 wins. Unset projects keep today's result. |
| D3 | Order for frames | `rc3ArtStyle`, then fact 4's order unchanged. The server reads `settings/pipeline` itself when it creates the storyboard. | With D2, sheets and frames agree whenever the value is set. Reading on the server needs no request change and covers auto-started storyboards. |
| D4 | Source label | `stylePromptSource` gains `'project'`, shown with `rc3_storyboard_source_project`. | Fact 6: the wording exists. Stored storyboards keep their values. |
| D5 | The field on Sheets | One text input, 그림 스타일, directly above the 화풍 기준 panel, in its own RC3 component. | Both style settings in one place, without changing the panel pipeline A shares (fact 8). The different name avoids two things called 화풍. |
| D6 | What it shows when not set | `sheets.styleText`, the style sheets use today. Nothing is written until the PD saves. | The PD sees the real current value. Opening the page must not change a project. |
| D7 | Saving | An [적용] button, enabled while the input differs from the saved `rc3ArtStyle`, so a prefilled value can be applied as it is. A failed save shows an error and keeps the text. Draws use the saved value only. | Same pattern as the Script step. Applying the prefilled value is how an older project aligns its frames with its sheets. |
| D8 | Clearing it | Saves `''`; the older sources apply again and the input shows the result. | Fact 9: no `undefined`. Gives a way back. |
| D9 | `brief.style` | Still sent: `rc3ArtStyle`, else the form's value as today. `form.style` stays in the code, with no input. | Keeps the package's brief shape, and keeps older saved styles working as the fallback. |
| D10 | Existing work | Nothing is redrawn or marked outdated. A saved style applies to the next sheet draw and the next **new** storyboard. The hint says so. | Fact 4: a storyboard keeps the style it was made with, so its frames stay consistent. |
| D11 | Genre on the Script step | A read-only row where 화풍 was: the genre's label and a "Change in Story setup" button that opens stage 1. | One home for genre. The lock rule (fact 11) stays in one place. |
| D12 | No usable genre | The row says none is chosen, with the same button. Writing a script is still allowed. | Today a run without a genre works; this change must not block it. |
| D13 | Genre hint | No text saying genre changes the script. | Fact 2: it would not be true yet. |

## 4. Wording

New keys (the Korean is a draft for the PD to check):

| Key | KO | EN |
|---|---|---|
| `rc3_script_genre` | 장르 | Genre |
| `rc3_script_genre_none` | 선택한 장르가 없습니다 | No genre chosen |
| `rc3_script_genre_change` | 원작 준비에서 변경 | Change in Story setup |
| `rc3_sheets_art_style` | 그림 스타일 | Drawing style |
| `rc3_sheets_art_style_hint` | 설정화와 콘티 그림에 함께 쓰입니다. 바꾸면 다음에 그리는 설정화와 새로 만드는 콘티부터 적용됩니다. | Used for both sheets and storyboard frames. A change applies to the next sheet you draw and the next new storyboard. |
| `rc3_sheets_art_style_apply` | 적용 | Apply |
| `rc3_sheets_art_style_failed` | 저장하지 못했습니다. 다시 시도해 주세요. | Couldn't save. Please try again. |

Changed: `rc3_sheets_no_style_hint` also mentions the new field. Removed if nothing else uses it: `rc3_script_style`.

## 5. Requirements

**Script step**
- R1. No art style input, in either layout.
- R2. With `genreHint: 'romance_fantasy'`, the panel shows that genre's label, and the button opens stage 1. A genre
  change saved in another tab appears without a reload.
- R3. With no genre, or "Fantasy", the row shows `rc3_script_genre_none`, and a script can still be written.
- R4. `brief.style` is `rc3ArtStyle` when set. When not set, it is the same value as before this change: the applied
  style, else the last run's, else the default. `brief.genre` is unchanged.
- R5. [적용] on the Script step still saves the length, requests and narration, and does not lose a style saved in
  `rc3Brief` earlier.

**Sheets step**
- R6. When `rc3ArtStyle` is not set, the field shows `sheets.styleText`, and opening the page writes nothing.
- R7. After [적용], character, item and background prompts all use the saved text, even when the project has a
  `styleId`.
- R8. A failed save shows `rc3_sheets_art_style_failed`, keeps the typed text, and the next draw uses the old value.
- R9. Saving an empty value restores today's order (fact 3).

**Storyboard**
- R10. With `rc3ArtStyle` set, a new storyboard has that text as `stylePrompt` and source `project`, even when
  `imageGen/settings` and the brief have other styles. This includes auto-started storyboards.
- R11. With it missing, empty or only spaces, `resolve_image_settings` returns exactly what it does today. The
  existing tests in `test_rc3_storyboard_core.py` pass unchanged.
- R12. Changing the style does not change an existing storyboard's `imageSettings`, or the style of its frame redraws.

**All**
- R13. With `rc3ArtStyle` not set, the default sheet prompts are the same, byte for byte (existing golden tests).
- R14. Every new key has KO and EN text; `npm run i18n:check` and `i18n:generate -- --check` pass.

## 6. Risks

| Risk | Handling |
|---|---|
| A style change means a new storyboard cannot reuse earlier approved frames, so all its frames are drawn again and paid for (fact 7). | Correct behaviour: the old frames are in the old style. D10's hint says when a change applies. |
| Some sheets drawn before the change and some after have different styles. | The same as changing 화풍 기준 today. The hint says "the next sheet you draw". |
| The frontend ships before the backend: the field saves, but frames ignore it. | Deploy the backend first. It reads a missing field as not set. |
| Genre is now visible, so PDs expect the script to follow it. | D13, and the follow-up prompt decision in the intent. |

## 7. Out of scope

As in the intent. Also:
- Showing which genre an earlier run was written with.
- Warning when sheets and frames of an older project use different styles. Saving the new field resolves it.
