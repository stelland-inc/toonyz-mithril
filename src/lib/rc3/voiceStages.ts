import type { TranslationKey } from '@/lib/i18n';
import type { Rc3VoiceProfile } from '@/components/Mithril/services/firestore/rc3VoiceBible';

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

/** VS-9: a young stage still on the pool voice it was seeded with. */
export function mayNotFitAge(profile: Rc3VoiceProfile): boolean {
  if (!profile.stage || !YOUNG_STAGES.has(profile.stage) || profile.source !== 'pool') return false;
  const seeded = profile.history?.[0]?.voiceId;
  return !seeded || seeded === profile.voice?.providerVoiceId;
}
