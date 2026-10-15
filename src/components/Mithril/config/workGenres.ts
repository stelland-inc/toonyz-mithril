import type { TranslationKey } from "@/lib/i18n";

/**
 * The work's genre (#920) — picked once at stage 1 or in a quickstart, saved as
 * `pipelineSettings.genreHint`, and frozen for every part. The backend maps it to a
 * direction type via `mithril-backend/app/services/datasets/direction_type_rules_v1.1.json`;
 * this list mirrors that file's genres in the same order and `workGenres.test.ts`
 * fails if they drift. Unknown genres resolve to the `default` type on the backend.
 *
 * Not PropDesigner's genre picker — that one is its own prompt vocabulary.
 */
export const WORK_GENRES = [
  // emotional
  { id: "romance", labelKey: "genre_romance" },
  { id: "romance_fantasy", labelKey: "genre_romance_fantasy" },
  { id: "modern_romance", labelKey: "genre_modern_romance" },
  { id: "drama", labelKey: "genre_drama" },
  // action
  { id: "action", labelKey: "genre_action" },
  { id: "battle_fantasy", labelKey: "genre_battle_fantasy" },
  // psychological
  { id: "thriller", labelKey: "genre_thriller" },
  { id: "mystery", labelKey: "genre_mystery" },
  // default
  { id: "comedy", labelKey: "genre_comedy" },
  { id: "slice_of_life", labelKey: "genre_slice_of_life" },
  { id: "sci_fi", labelKey: "genre_scifi" },
  { id: "horror", labelKey: "genre_horror" },
  { id: "wuxia", labelKey: "genre_wuxia" },
  { id: "isekai", labelKey: "genre_isekai" },
  { id: "bl", labelKey: "genre_bl" },
  { id: "gl", labelKey: "genre_gl" },
  { id: "school", labelKey: "genre_school" },
] as const satisfies readonly { id: string; labelKey: TranslationKey }[];

export type WorkGenreId = (typeof WORK_GENRES)[number]["id"];

const WORK_GENRE_IDS = new Set<string>(WORK_GENRES.map((g) => g.id));

/**
 * A saved `genreHint` as a current genre id, or null when there is none to show.
 * Accepts the old spellings (stage 1's "Sci-Fi" / "Slice of Life", Studio's
 * "slice-of-life") by normalising case, spaces and hyphens — the same rule as the
 * backend's `normalize_genre_id`. "Fantasy" and anything unknown give null: the
 * picker then shows no selection and the user picks again.
 */
export function toWorkGenreId(raw: string | null | undefined): WorkGenreId | null {
  const id = (raw ?? "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  return WORK_GENRE_IDS.has(id) ? (id as WorkGenreId) : null;
}
