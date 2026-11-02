import type { IdConverterEntity } from "../services/firestore/types";

/**
 * #968: variantId → the gender the IdConverter glossary read from the raw source text.
 *
 * The glossary is the only stage that sees the novel's pronouns: IdConverter then replaces
 * nearly every 그녀/그 with an ID tag, so later stages (Character Design on the converted
 * chapter, PropDesigner detect on storyboard clips) cannot recover gender themselves.
 *
 * Empty when `NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS` is off or the glossary predates the
 * gender fields, in which case callers send nothing and behave exactly as before.
 */
export type CharacterSourceFacts = Record<
  string,
  { gender: "female" | "male" | "unknown"; evidence?: string }
>;

export function buildCharacterSourceFacts(
  glossary: readonly IdConverterEntity[] | undefined | null,
): CharacterSourceFacts {
  const facts: CharacterSourceFacts = {};
  if (process.env.NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS !== "true") return facts;
  for (const entity of glossary ?? []) {
    if (entity.type !== "CHARACTER") continue;
    for (const variant of entity.variants) {
      if (!variant.gender) continue;
      facts[variant.id] = {
        gender: variant.gender,
        ...(variant.genderEvidence ? { evidence: variant.genderEvidence } : {}),
      };
    }
  }
  return facts;
}
