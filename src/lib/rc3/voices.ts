/**
 * RC3 voice list and selection (#1033). Mirror of mithril-backend/app/core/rc3_voices.py and
 * rc3_voices.json; `voices.test.ts` asserts both against the JSON and the shared parity fixture
 * (mithril-backend/tests/fixtures/rc3_voice_parity.json), so changing one side alone goes red.
 *
 * Choice order for a character: the PD's pick (a listed character voice) -> the automatic voice,
 * a hash of the variant ID over the character voices of its gender (all twelve when unknown).
 */

export type Rc3VoiceGender = 'female' | 'male';
export type Rc3VoiceGroup = 'young' | 'middle' | 'older';

export interface Rc3Voice {
  id: string;
  name: string;
  gender: Rc3VoiceGender;
  group: Rc3VoiceGroup;
  /** The narrator is never assigned to or offered for a character. */
  narrator: boolean;
  /** ElevenLabs' own sample, used only when our stored sample fails to load. */
  previewUrl: string | null;
}

export const RC3_VOICES: readonly Rc3Voice[] = [
  { id: 'uyVNoMrnUku1dZyVEXwD', name: 'Anna Kim', gender: 'female', group: 'young', narrator: false, previewUrl: null },
  { id: '5I7B1di44aCL15NkP0jn', name: 'Kanna', gender: 'female', group: 'young', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/workspace/d7893cdb9e014a07b6522b415bb95eec/voices/5I7B1di44aCL15NkP0jn/bJV5NPTg0ajXk2vMiSe8.mp3' },
  { id: '8jHHF8rMqMlg8if2mOUe', name: 'Han', gender: 'female', group: 'young', narrator: false, previewUrl: null },
  { id: 'ksaI0TCD9BstzEzlxj4q', name: 'Seulki', gender: 'female', group: 'middle', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/user/2IzgfYjaHgaiOZ7ej6G902W3kKh1/voices/ksaI0TCD9BstzEzlxj4q/bizji0eQlVSfyOy39GQ7.mp3' },
  { id: '7oLyBHyhxAjrctX6ZQlw', name: 'Bomisori', gender: 'female', group: 'middle', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/workspace/8dc325c657544957a1f9717a450ed633/voices/7oLyBHyhxAjrctX6ZQlw/AgeA79WxmheDaQtH3P3z.mp3' },
  { id: 'l8LvKdZAWSv8LAgdmF9j', name: 'Joy', gender: 'female', group: 'older', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/workspace/b48a791b09424d70a0213f60756f91c2/voices/l8LvKdZAWSv8LAgdmF9j/4685f6a7-aca3-42e7-bf3c-4b21baa16cfe.mp3' },
  { id: 'm3gJBS8OofDJfycyA2Ip', name: 'Taehyung', gender: 'male', group: 'young', narrator: false, previewUrl: null },
  { id: '1W00IGEmNmwmsDeYy7ag', name: 'Krys', gender: 'male', group: 'young', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/workspace/51af31d94f3a4471a02cc10722d4573a/voices/1W00IGEmNmwmsDeYy7ag/eJXmbRKE1LXNxlAJDQcF.mp3' },
  { id: 'ZJCNdZEjYwkOElxugmW2', name: 'Hyuk', gender: 'male', group: 'middle', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/user/hSWXaUomcSNh92DBdVimNedwBFB2/voices/ZJCNdZEjYwkOElxugmW2/dOgEto9Z9e1UqrYhRSe0.mp3' },
  { id: 'jB1Cifc2UQbq1gR3wnb0', name: 'Bin', gender: 'male', group: 'middle', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/hSWXaUomcSNh92DBdVimNedwBFB2/voices/jB1Cifc2UQbq1gR3wnb0/886e42f2-9973-476a-aa1f-f348f46d35a3.mp3' },
  { id: '4JJwo477JUAx3HV0T7n7', name: 'Yohan Koo', gender: 'male', group: 'middle', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/user/UPGTftLKsJNDsHc1gJFtr9NuzVy2/voices/4JJwo477JUAx3HV0T7n7/tHnNNBfrYAs43momAwan.mp3' },
  { id: '5ON5Fnz24cnOozEQfGAm', name: 'Namchun', gender: 'male', group: 'older', narrator: false, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/workspace/0307ecff47b94ae080ef641cada7efda/voices/5ON5Fnz24cnOozEQfGAm/Y1YL92oBVchHaHsBH95L.mp3' },
  { id: 'YBRudLRm83BV5Mazcr42', name: 'Jason', gender: 'male', group: 'middle', narrator: true, previewUrl: 'https://storage.googleapis.com/eleven-public-prod/database/user/FlmXNmyAy6WxJKUoysVMdNaI8MI3/voices/YBRudLRm83BV5Mazcr42/e5S1lbdQIHQ59tQyonW8.mp3' },
];

export const RC3_NARRATOR_VOICE: Rc3Voice = RC3_VOICES.find((v) => v.narrator) as Rc3Voice;
export const RC3_NARRATOR_VOICE_ID = RC3_NARRATOR_VOICE.id;

const FEMALE_CUES = ['여성', '여자', '소녀', '아가씨', '영애', '공주', '황후', '여왕', '할머니'];
const MALE_CUES = ['남성', '남자', '소년', '왕자', '공자', '도련님', '할아버지'];

// English descriptions (#1122) have no Korean cue, so these whole words are read when an English text has none ("나린 is a
// young woman"). `his`, `him` and `her` speak of somebody else as often, so they count only when nothing else does.
// rc3_voices.py holds the same.
const FEMALE_WORDS =
  /\b(?:woman|women|female|girl|schoolgirl|lady|queen|empress|princess|duchess|countess|baroness|mother|mom|mum|mommy|mama|grandmother|grandma|granny|wife|widow|daughter|sister|aunt|auntie|niece|bride|girlfriend|waitress|actress|heroine|witch|goddess|she)\b/i;
const MALE_WORDS =
  /\b(?:man|men|male|boy|schoolboy|gentleman|king|emperor|prince|duke|baron|father|dad|daddy|papa|grandfather|grandpa|husband|widower|son|brother|uncle|nephew|groom|boyfriend|waiter|he)\b/i;
const HER = /\b(?:her|hers)\b/i;
const HIS = /\b(?:him|his)\b/i;
// Whose, not who: "the king's daughter", "the daughter of the king" ("she's" is "she is").
const OWNER = /(?<![A-Za-z])(?!(?:he|she|it|who|that)['\u2019]s)[A-Za-z\u3131-\ud7a3.-]{1,40}['\u2019]s(?![A-Za-z])/gi;
const OF_WHOM =
  /\b(daughter|son|wife|widow|husband|mother|father|sister|brother|niece|nephew|aunt|uncle|grandmother|grandfather|friend|servant|maid|guard|secretary|student|teacher)\s+of\s+(?:the|a|an|his|her|their|my|our)\s+[A-Za-z-]+/gi;

/** Non-narrator voices; only those of `gender` when it is female / male. */
export function rc3CharacterVoices(gender?: string | null): Rc3Voice[] {
  const voices = RC3_VOICES.filter((v) => !v.narrator);
  return gender === 'female' || gender === 'male' ? voices.filter((v) => v.gender === gender) : voices;
}

/** Female / male when exactly one side's cue appears in `text`; else null. */
export function rc3DescriptionGender(text?: string | null): Rc3VoiceGender | null {
  const body = text ?? '';
  let female = FEMALE_CUES.some((c) => body.includes(c));
  let male = MALE_CUES.some((c) => body.includes(c));
  // An English sentence with Korean names, never a Korean one with an English gloss.
  const english = (body.match(/[A-Za-z]+/g) ?? []).length > (body.match(/[가-힣]+/g) ?? []).length;
  if (!female && !male && english) {
    const said = body.replace(OWNER, ' ').replace(OF_WHOM, '$1');
    female = FEMALE_WORDS.test(said);
    male = MALE_WORDS.test(said);
    if (!female && !male) {
      female = HER.test(said);
      male = HIS.test(said);
    }
  }
  if (female === male) return null;
  return female ? 'female' : 'male';
}

/** Same 31-multiplier hash over UTF-16 code units as the backend and voiceAssignment.ts. */
function hash(id: string): number {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return h;
}

/** Deterministic voice for a variant ID; never the narrator. */
export function rc3AutomaticVoice(variantId: string, gender?: string | null): string {
  const pool = rc3CharacterVoices(gender);
  return pool[hash(variantId) % pool.length].id;
}

/**
 * The voice for a character: a valid PD pick, else the automatic voice. `gender` is the glossary
 * gender; when it is not female / male the description cues decide. A pick that is not a listed
 * character voice (stale, or the narrator) is ignored.
 */
export function rc3ResolveVoice(
  variantId: string,
  picks?: Record<string, string> | null,
  gender?: string | null,
  description?: string | null
): string {
  const pick = picks?.[variantId];
  if (pick && rc3CharacterVoices().some((v) => v.id === pick)) return pick;
  const resolved = gender === 'female' || gender === 'male' ? gender : rc3DescriptionGender(description);
  return rc3AutomaticVoice(variantId, resolved);
}

// Merge 2026-11-24: rc4's `Rc3ClipVoice` has optional fields (and a Voice Bible profile); entries without a
// string voiceId are skipped below.
type Rc3RecordedVoice = { speaker?: string | null; voiceId?: string | null };

/**
 * Speaker -> the voice ID a clip shipped with, from its `lipsyncVoice` (one object or a list). The
 * narrator (`speaker: null`) is left out. Mirrors the backend `clip_speakers`.
 */
export function rc3ClipSpeakers(clip: {
  lipsyncVoice?: Rc3RecordedVoice | Rc3RecordedVoice[] | null;
}): Record<string, string> {
  const recorded = clip.lipsyncVoice;
  const entries = Array.isArray(recorded) ? recorded : recorded ? [recorded] : [];
  const found: Record<string, string> = {};
  for (const entry of entries) {
    if (entry?.speaker && typeof entry.voiceId === 'string' && !(entry.speaker in found)) {
      found[entry.speaker] = entry.voiceId;
    }
  }
  return found;
}

/**
 * Whether a clip's recorded voices still match the voices its speakers have now (#1033 R7).
 * `voices` is each speaker's voice now. A clip with `voiceList` compares every speaker; an older
 * clip only a speaker the PD has picked a voice for; no `lipsyncVoice` keeps today's state.
 * Mirrors the backend `clip_voices_current`.
 */
export function rc3ClipVoicesCurrent(
  clip: Parameters<typeof rc3ClipSpeakers>[0] & { voiceList?: string | null },
  voices: Record<string, string>,
  picks?: Record<string, string> | null
): boolean {
  const versioned = Boolean(clip.voiceList);
  for (const [speaker, recorded] of Object.entries(rc3ClipSpeakers(clip))) {
    if (!versioned && !picks?.[speaker]) continue;
    const now = voices[speaker];
    if (now && now !== recorded) return false;
  }
  return true;
}

/**
 * Variant ID -> `female` / `male` from the IdConverter glossary (#968 `gender`); a variant with no
 * gender or `unknown` is left out. Mirrors the backend `glossary_genders`.
 */
export function rc3GlossaryGenders(
  glossary: ReadonlyArray<{ variants?: ReadonlyArray<{ id?: string; gender?: string }> }> | null | undefined
): Record<string, Rc3VoiceGender> {
  const genders: Record<string, Rc3VoiceGender> = {};
  for (const entity of glossary ?? []) {
    for (const variant of entity.variants ?? []) {
      const gender = String(variant.gender ?? '').trim().toLowerCase();
      if (variant.id && (gender === 'female' || gender === 'male')) genders[variant.id] = gender;
    }
  }
  return genders;
}
