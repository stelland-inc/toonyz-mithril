/**
 * Which sheets go to Seedance as reference images for a clip, and the glossary ID each one is bound to (#964).
 *
 * The backend numbers the references ("Image N") and rewrites `{C_X}` placeholders in the prompt to those
 * numbers, so every sheet is sent with the ID the placeholder uses. That ID is the clip's own
 * `charactersFeatured` entry, not the sheet's id, when the two differ only by state tag.
 */

import { matchSheetsForPrompt, type SheetLike } from './sheetMatching';

export const MAX_REFERENCE_IMAGES = 9;

const GLOSSARY_ID = /^[CI]_/;

export interface SheetWithUrl extends SheetLike {
  imageUrl: string;
}

export interface ClipCharacters {
  charactersFeatured?: string[];
  focusCharacter?: string;
}

export interface SelectedSheet<T extends SheetLike> {
  sheet: T;
  /** The ID a `{ID}` placeholder in the prompt would use for this sheet. */
  id: string;
}

/**
 * Sheets for a clip. With an adaptation clip: focus character first, then the other featured characters,
 * then whatever else the prompt text names (items, and characters the clip did not list). Without one
 * (CSV-imported frames) the prompt text alone decides, as before.
 * A featured ID with no sheet is skipped; the backend strips its placeholder.
 */
export function selectReferenceSheets<T extends SheetLike>(
  promptText: string,
  sheets: T[],
  clip?: ClipCharacters | null,
): SelectedSheet<T>[] {
  const selected: SelectedSheet<T>[] = [];
  const taken = new Set<T>();

  // Only glossary IDs bind. A plain name (pre-v19 adaptation, or a v19 slip flagged `nonIdCharacters`)
  // would match sheets by name and can pick the wrong time variant; the prompt-text match below covers it.
  const featured = [
    ...new Set([clip?.focusCharacter, ...(clip?.charactersFeatured ?? [])].filter((id): id is string => !!id && GLOSSARY_ID.test(id))),
  ];
  for (const id of featured) {
    const sheet = matchSheetsForPrompt(id, sheets).find((s) => !taken.has(s));
    if (!sheet) continue;
    taken.add(sheet);
    selected.push({ sheet, id });
  }

  for (const sheet of matchSheetsForPrompt(promptText, sheets)) {
    if (taken.has(sheet)) continue;
    taken.add(sheet);
    selected.push({ sheet, id: sheet.id });
  }
  return selected;
}

export interface ReferenceList {
  urls: string[];
  /** Parallel to `urls`: the bound ID, or null for the start frame and uploads. */
  ids: (string | null)[];
}

const placeholderIds = (prompt: string) => new Set([...prompt.matchAll(/\{([^{}\s]+)\}/g)].map((m) => m[1]));

/**
 * Start frame, then sheets, then uploads, one URL once, capped. Sheets whose ID is a placeholder in the
 * prompt go ahead of the other sheets, so the cap never drops a bound character before an unbound one.
 * A sheet whose URL is already in the list (e.g. it is the start frame) hands its ID to that entry.
 */
export function buildReferenceList<T extends SheetWithUrl>(
  startUrl: string | undefined,
  selected: SelectedSheet<T>[],
  extraUrls: string[],
  prompt: string,
  cap: number = MAX_REFERENCE_IMAGES,
): ReferenceList {
  const bound = placeholderIds(prompt);
  const ordered = [...selected.filter((s) => bound.has(s.id)), ...selected.filter((s) => !bound.has(s.id))];

  const urls: string[] = [];
  const ids: (string | null)[] = [];
  const add = (url: string | undefined, id: string | null) => {
    if (!url) return;
    const at = urls.indexOf(url);
    if (at !== -1) {
      if (id && !ids[at]) ids[at] = id;
      return;
    }
    if (urls.length >= cap) return;
    urls.push(url);
    ids.push(id);
  };

  add(startUrl, null);
  for (const { sheet, id } of ordered) add(sheet.imageUrl, id);
  for (const url of extraUrls) add(url, null);
  return { urls, ids };
}
