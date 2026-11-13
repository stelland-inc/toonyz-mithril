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
  "persons",
  "people",
  "human",
  "humans",
  "man",
  "men",
  "woman",
  "women",
  "child",
  "children",
  "character",
  "characters",
  "figure",
  "figures",
  "silhouette",
  "silhouettes",
  "face",
  "faces",
  "hand",
  "hands",
  "foot",
  "feet",
  "footprint",
  "footprints",
  "body",
  "bodies",
  "crowd",
  "crowds",
] as const;

/**
 * Approved negation clauses are allowed — the banned thing is an AFFIRMATIVE
 * person reference, not the literal token used to exclude one. Strip these
 * before scanning so the guard does not reject the very wording it mandates.
 *
 * A negation covers a whole list: "no characters or people", "no people, figures
 * or silhouettes", "without people". Before 2026-11 only "no X" for one word was
 * understood, so the bg template's own "no characters or people" was rejected
 * for "people", the client then dropped that sentence, and the image model drew
 * a person (7 of 9 draws in the 2026-11-13 run, 3 of 5 in the next).
 * Lists continue with ",", "or" and "nor" only: "and" can start an affirmative
 * clause ("no characters and children playing").
 */
const PERSON_NOUN =
  "(?:characters?|people|persons?|humans?|figures?|silhouettes?|bodies|body|faces?|hands?|feet|foot|footprints?|crowds?|men|man|women|woman|children|child)";
const NEGATION_RE = new RegExp(
  `\\b(?:no|without|free of|devoid of)\\s+${PERSON_NOUN}(?:\\s*(?:,\\s*(?:or|nor)?|or|nor)\\s*(?:no\\s+)?${PERSON_NOUN})*\\b`,
  "gi"
);

/**
 * Idioms where a person keyword is not a person ("a body of water"). Stripped
 * before scanning so scenery wording does not trip the guard.
 */
const BENIGN_RE = /\bbod(?:y|ies) of (?:water|land|work)\b/gi;

/**
 * Returns the first affirmative person-associated keyword in the text, or null.
 * Word-boundary matched so "surface" (face), "manga" (man), "handle" (hand),
 * and "footpath" (foot) do NOT false-positive.
 */
export function findPersonAssoc(promptText: string): string | null {
  const scrubbed = promptText
    .toLowerCase()
    .replace(NEGATION_RE, " ")
    .replace(BENIGN_RE, " ");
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

/**
 * Drops the sentences/clauses that mention a person so the rest of a background
 * description can still be generated. Returns the original text when nothing is
 * left, or when it was already clean (callers compare to decide whether to retry).
 */
export function stripPersonAssoc(promptText: string): string {
  const kept = splitSentences(promptText).filter((part) => findPersonAssoc(part) === null);
  const result = kept.join(" ").trim();
  return result.length > 0 ? result : promptText;
}

function splitSentences(promptText: string): string[] {
  return promptText.split(/(?<=[.!?;])\s+|\n+/);
}

/**
 * The sentences/clauses of a prompt that mention a person — the same split
 * `stripPersonAssoc` drops. Lets the UI show the PD exactly what to remove
 * (#1000). Empty when the prompt is clean.
 */
export function personAssocSentences(promptText: string): string[] {
  return splitSentences(promptText)
    .map((part) => part.trim())
    .filter((part) => part.length > 0 && findPersonAssoc(part) !== null);
}
