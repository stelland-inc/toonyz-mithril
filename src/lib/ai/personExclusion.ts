/**
 * Person-exclusion guard for background prompts (PD critical principle).
 *
 * Background prompts must describe only architecture, objects, lighting,
 * material, and color — never a person/character, body part, silhouette, or
 * any trace implying a person's presence. This applies to the POSITIVE prompt
 * text itself, independent of any negative-prompt channel (the Gemini
 * generate-from-reference path has no negative channel at all).
 *
 * Run assertNoPersonAssoc() right before every z-image-turbo and
 * generate-from-reference call. On violation, regenerate from the planner.
 */

export const PERSON_ASSOC_KEYWORDS = [
  "person",
  "people",
  "human",
  "man",
  "woman",
  "child",
  "character",
  "figure",
  "silhouette",
  "face",
  "hand",
  "hands",
  "foot",
  "footprint",
  "body",
  "crowd",
] as const;

/**
 * Approved negation clauses ("no characters, no people") are allowed — the
 * banned thing is an AFFIRMATIVE person reference, not the literal token used
 * to exclude one. Strip these before scanning so the guard does not reject the
 * very wording it mandates.
 */
const NEGATION_RE =
  /\bno (characters?|people|persons?|humans?|figures?|silhouettes?|bodies|body|faces?|hands?|feet|crowds?)\b/gi;

/**
 * Returns the first affirmative person-associated keyword in the text, or null.
 * Word-boundary matched so "surface" (face), "manga" (man), "handle" (hand),
 * and "footpath" (foot) do NOT false-positive.
 */
export function findPersonAssoc(promptText: string): string | null {
  const scrubbed = promptText.toLowerCase().replace(NEGATION_RE, " ");
  for (const k of PERSON_ASSOC_KEYWORDS) {
    if (new RegExp(`\\b${k}\\b`).test(scrubbed)) return k;
  }
  return null;
}

/**
 * User-facing, actionable message for a person-exclusion violation. The raw
 * keyword is kept (quoted) so the user knows exactly what to edit, but framed
 * as guidance rather than a dev error string.
 */
export function personAssocMessage(keyword: string): string {
  return `This background's description mentions a person or character ("${keyword}"). Backgrounds must be empty scenes — remove people/characters from the description, then regenerate.`;
}

/**
 * Throws (with a user-facing message) if the prompt contains an affirmative
 * person-associated keyword. Call immediately before dispatching to the image
 * provider. The thrown message is safe to show in a toast.
 */
export function assertNoPersonAssoc(promptText: string): void {
  const hit = findPersonAssoc(promptText);
  if (hit) {
    throw new Error(personAssocMessage(hit));
  }
}
