/**
 * #968: gender facts the IdConverter glossary read from the source text, and the
 * deterministic override that applies them to detected characters.
 *
 * The model's own gender answer is never used on the source-facts path (FR3): a known
 * fact wins, anything else is left empty. Pure, no I/O.
 */

export type SourceGender = 'female' | 'male' | 'unknown';

export interface SourceFact {
  gender: SourceGender;
  evidence?: string;
}

export type CharacterSourceFacts = Record<string, SourceFact>;

export const SOURCE_FACT_KEY_PATTERN = /^[A-Za-z0-9_가-힣]{1,80}$/;
export const MAX_EVIDENCE_CHARS = 40;

const GENDERS: readonly string[] = ['female', 'male', 'unknown'];
const CONTROL_CHARS = new RegExp('[\u0000-\u001f\u007f-\u009f]', 'g');

function cleanEvidence(value: unknown): string {
  if (typeof value !== 'string') return '';
  return value.replace(CONTROL_CHARS, ' ').replace(/\s+/g, ' ').trim().slice(0, MAX_EVIDENCE_CHARS);
}

/**
 * Validates untrusted request input. Keeps an entry only when its key looks like a
 * glossary ID, is one of the requested `characterIds`, and carries an enum gender.
 * Evidence is stripped of control characters and newlines and cut to 40 characters.
 * Invalid entries are dropped, never repaired.
 */
export function sanitizeSourceFacts(raw: unknown, characterIds: readonly string[]): CharacterSourceFacts {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const allowed = new Set(characterIds);
  const out: CharacterSourceFacts = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!SOURCE_FACT_KEY_PATTERN.test(key) || !allowed.has(key)) continue;
    if (!value || typeof value !== 'object') continue;
    const { gender, evidence } = value as { gender?: unknown; evidence?: unknown };
    if (typeof gender !== 'string' || !GENDERS.includes(gender)) continue;
    const fact: SourceFact = { gender: gender as SourceGender };
    const cleaned = cleanEvidence(evidence);
    if (cleaned && gender !== 'unknown') fact.evidence = cleaned;
    out[key] = fact;
  }
  return out;
}

export function hasKnownFact(facts: CharacterSourceFacts): boolean {
  return Object.values(facts).some((f) => f.gender === 'female' || f.gender === 'male');
}

/**
 * The fact for a character the model named itself. An exact ID wins. Otherwise the name may
 * extend a glossary ID (`C_SUAH_PRESENT_INJURED`) or be cut short of one (`C_SUAH`); such a
 * near match counts only when every near-matching ID has the same gender, so a name that
 * spans variants or characters with different facts gets none.
 */
export function findSourceFact(facts: CharacterSourceFacts, name: string): SourceFact | undefined {
  if (facts[name]) return facts[name];
  const near = Object.entries(facts).filter(
    ([id]) => name.startsWith(`${id}_`) || id.startsWith(`${name}_`),
  );
  if (near.length === 0) return undefined;
  const gender = near[0][1].gender;
  if (!near.every(([, fact]) => fact.gender === gender)) return undefined;
  return near.length === 1 ? near[0][1] : { gender };
}

export interface GenderedCharacter {
  name: string;
  gender?: string;
  genderSource?: 'source' | 'unset';
  genderEvidence?: string;
}

/**
 * A known fact gives `Female` / `Male`, `genderSource: 'source'` and the quote. Anything
 * else (unknown, or no fact for that character) gives `""` and `genderSource: 'unset'`,
 * whatever the model returned.
 */
export function applySourceGender<T extends GenderedCharacter>(
  characters: T[],
  facts: CharacterSourceFacts,
): T[] {
  return characters.map((char) => {
    const fact = facts[char.name];
    if (fact && (fact.gender === 'female' || fact.gender === 'male')) {
      return {
        ...char,
        gender: fact.gender === 'female' ? 'Female' : 'Male',
        genderSource: 'source' as const,
        genderEvidence: fact.evidence ?? '',
      };
    }
    return { ...char, gender: '', genderSource: 'unset' as const, genderEvidence: '' };
  });
}
