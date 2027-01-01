import type { TranslationKey } from '@/lib/i18n';
import type { Rc3VoiceProfile } from '@/components/Mithril/services/firestore/rc3VoiceBible';
import type { Rc3VoiceGroup } from '@/lib/rc3/voices';
import { retiredVoiceName } from '@/utils/voiceAssignment';

/**
 * VS (owner decisions VS-1..VS-9, 2026-11-19): a character whose glossary variants carry two or more
 * ages has one Voice Bible profile per life stage. The backend writes `stage` and `baseKey` on each
 * stage profile; this groups a character's profiles into one card, youngest stage first, with the
 * base profile (variants of unknown age, VS-4) last. A character with one profile shows as before.
 */

/** The glossary's life stages, youngest first (mirrors `voice_bible.AGE_ORDER`). */
export const AGE_ORDER = ['young_child', 'pre_teen', 'teenager', 'young_adult', 'middle_aged', 'elderly'] as const;
/** VS-9: the stages an adult pool voice may not fit. */
export const YOUNG_STAGES: ReadonlySet<string> = new Set(['young_child', 'pre_teen', 'teenager']);
/**
 * CD-103 fix passes: the vocal ages (the backend's `AGE_WORDS`) of a script-only draft that a default voice may not fit:
 * the same stages as `YOUNG_STAGES` (VS-9), teenagers included.
 */
export const SCRIPT_YOUNG_AGES: ReadonlySet<string> = new Set(['young child', 'pre-teen', 'teenage']);

const STAGE_KEYS: Record<(typeof AGE_ORDER)[number], TranslationKey> = {
  young_child: 'rc3_voice_stage_young_child',
  pre_teen: 'rc3_voice_stage_pre_teen',
  teenager: 'rc3_voice_stage_teenager',
  young_adult: 'rc3_voice_stage_young_adult',
  middle_aged: 'rc3_voice_stage_middle_aged',
  elderly: 'rc3_voice_stage_elderly',
};

/** The age word's key; an age this page does not know reads as "Age unknown". */
export function stageKey(stage: string | null | undefined): TranslationKey {
  return (stage && STAGE_KEYS[stage as (typeof AGE_ORDER)[number]]) || 'rc3_voice_stage_unknown';
}

const STAGE_MARK = '#age:';

export function baseKeyOf(profile: Rc3VoiceProfile): string {
  return profile.baseKey || (profile.characterKey || '').split(STAGE_MARK, 1)[0];
}

export interface VoiceGroup {
  /** The character's base key. */
  base: string;
  name: string;
  /** Stage profiles, youngest first. Empty: the character has one profile, shown as before. */
  stages: Rc3VoiceProfile[];
  /** The profile without a stage: the only one, or a staged character's unknown-age profile. */
  unstaged: Rc3VoiceProfile | null;
  /** On a staged character: the variant ids the unstaged profile still speaks for (VS-4). */
  unknownIds: string[];
}

const rank = (stage: string | null | undefined) => {
  const at = AGE_ORDER.indexOf((stage ?? '') as (typeof AGE_ORDER)[number]);
  return at < 0 ? AGE_ORDER.length : at;
};

/** One group per character, in the order the profiles come (by name). */
export function groupVoiceProfiles(profiles: Rc3VoiceProfile[]): VoiceGroup[] {
  const groups = new Map<string, VoiceGroup>();
  for (const profile of profiles) {
    const base = baseKeyOf(profile);
    const group = groups.get(base) ?? { base, name: profile.displayName, stages: [], unstaged: null, unknownIds: [] };
    if (profile.stage) group.stages.push(profile);
    else group.unstaged = profile;
    groups.set(base, group);
  }
  for (const group of groups.values()) {
    group.stages.sort((a, b) => rank(a.stage) - rank(b.stage));
    if (group.stages.length > 0 && group.unstaged) {
      const staged = new Set(group.stages.flatMap((p) => p.variantIds ?? []));
      group.unknownIds = (group.unstaged.variantIds ?? []).filter((id) => !staged.has(id));
    }
  }
  return Array.from(groups.values());
}

const normName = (value: string | null | undefined) => (value ?? '').replace(/\s+/g, '').toLowerCase();

/**
 * VC (owner decisions P-1..P-3, 2026-11-19): the profile a character card shows, for the card's
 * script variant id. In order: the stage profile holding the id; an unstaged profile holding it; an
 * unstaged profile with the card's name, unless that character already has stage profiles (the
 * backend would then give the variant its age's profile, not the base); else none.
 */
export function profileForRow(
  profiles: Rc3VoiceProfile[],
  rowId: string,
  label: string | null | undefined
): Rc3VoiceProfile | null {
  const holds = (p: Rc3VoiceProfile) => (p.variantIds ?? []).includes(rowId);
  const stage = profiles.find((p) => p.stage && holds(p));
  if (stage) return stage;
  const unstaged = profiles.filter((p) => !p.stage);
  const byId = unstaged.find(holds);
  if (byId) return byId;
  const needle = normName(label);
  if (!needle) return null;
  const staged = new Set(profiles.filter((p) => p.stage).map(baseKeyOf));
  const byName = unstaged.filter(
    (p) => !staged.has(baseKeyOf(p)) && [p.displayName, ...(p.names ?? [])].some((n) => normName(n) === needle)
  );
  return byName.length === 1 ? byName[0] : null;
}

/** VC P-2: for each profile a card shows, the ids of the cards that show it, in card order. */
export function sharedWith(
  profiles: Rc3VoiceProfile[],
  rows: { id: string; label: string }[]
): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const row of rows) {
    const profile = profileForRow(profiles, row.id, row.label);
    if (!profile) continue;
    out.set(profile.docId, [...(out.get(profile.docId) ?? []), row.id]);
  }
  return out;
}

/** The voice list's age groups, by their word. */
export const VOICE_GROUP_KEYS: Record<Rc3VoiceGroup, TranslationKey> = {
  young: 'rc3_voice_group_young',
  middle: 'rc3_voice_group_middle',
  older: 'rc3_voice_group_older',
};

/** The profile speaks, in its main voice or one language's, with an old voice ElevenLabs has retired. */
export function usesRetiredVoice(profile: Rc3VoiceProfile): boolean {
  const languages = Object.values(profile.languageVoices ?? {}).map((entry) => entry?.voiceId);
  return [profile.voice?.providerVoiceId, ...languages].some((id) => retiredVoiceName(id) !== null);
}

/** VS-9: a young stage still on the pool voice it was seeded with. */
export function mayNotFitAge(profile: Rc3VoiceProfile): boolean {
  // CD-103 fix pass (builder R-1): a draft for a person only the script names, whose story says a child or a pre-teen,
  // is marked the same way (the backend's traits words for those stages), so the PD knows to pick or design a voice.
  const young = profile.stage
    ? YOUNG_STAGES.has(profile.stage)
    : profile.scriptOnly === true && SCRIPT_YOUNG_AGES.has(profile.traits?.vocalAge ?? '');
  if (!young || profile.source !== 'pool') return false;
  const seeded = profile.history?.[0]?.voiceId;
  return !seeded || seeded === profile.voice?.providerVoiceId;
}
