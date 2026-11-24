/**
 * Step 3 M0 (S3-004): what a character's sheet description says about the look, and which of its clauses are
 * confidently not a look (a personality, a scene setting). Pure; no I/O. This is the classification the Step 3
 * page runs; nothing on the backend classifies at runtime.
 *
 * - Part a, `lookOf`: whether the description states any look (hair, eyes, face, marks, build, skin, clothes). The
 *   sheets step shows "No look stated" when it states none. Information only: nothing is invented.
 * - Part b, `sheetLookText`: the clauses that are confidently not a look, suggested for the producer to leave out of a
 *   character's story description (S3-004b, owner decision O-11): nothing leaves a drawing request unless the producer
 *   accepts, which saves the description without them as their own edit. Behind its own switch, which stays off. It
 *   prefers keeping text: a false suggestion is worse than a kept personality phrase, so a clause is suggested only
 *   when it is a whole, independent clause, and nothing is suggested whenever the clauses are uncertain.
 *
 * The lists are one file, `mithril-backend/app/core/rc3_step3_look_terms.json` (see its `_comment` for the entry
 * forms). `app/core/rc3_step3_look.py` reads the same file for the backend tests only; no live backend path uses it.
 * They are not the live backend lists (keyframe LOOK, Step 1 glossary check), which M0 leaves unchanged.
 */
import terms from '../../../mithril-backend/app/core/rc3_step3_look_terms.json';

const HANGUL = '가-힣';
/** The one space class both readers use (JavaScript's `\s` and Python's differ on rare characters). */
const SP = '[ \\t\\n\\r\\f\\v\\u00a0\\u3000]';

/** One list entry (see the JSON's `_comment`). */
export interface LookTermEntry {
  ko?: string;
  en?: string;
  pattern?: string;
  probe?: string;
  before?: string[];
  beforeSets?: string[];
  between?: string[];
  afterParticles?: string[];
  afterWords?: string[];
  end?: boolean;
  inside?: boolean;
  notBefore?: string[];
  notAfter?: string[];
  /** Ruled out right after the term, with no space in between (third correction, G-4). */
  notRightAfter?: string[];
  /** A stem (날씬): followed only by `endings` or the list's `stemEndings` (S3-004a CP2.1, O-5). */
  stem?: boolean;
  endings?: string[];
  /** A particle form must follow (가면을), not just may (CP2.1 fix pass, B-5). */
  needsForm?: boolean;
  /** Endings added to the shared `stemEndings` (곱슬; second correction, F-1). */
  moreEndings?: string[];
}

interface LookCategoryList {
  ko?: string[];
  stems?: string[];
  en?: string[];
  enForms?: { s?: string[]; ed?: string[] };
  entries?: LookTermEntry[];
}

/** Part b's word lists (see the JSON's `guard._comment`). */
interface GuardLists {
  personalityHeads: string[];
  personalityStems: string[];
  personalityEndings: string[];
  personalityEnglish: string[];
  degreeKo: string[];
  connectorsEn: string[];
  fillerKo: string[];
  fillerEn: string[];
  conjunctionsKo: string[];
  conjunctionsEn: string[];
  connectiveEndingsKo: string[];
  caseParticlesKo: string[];
  dependentEndEn: string[];
  lookNounCategories: string[];
  /** S3-004b CP4.1 (H2): English body nouns a personality word before them may describe (wide eyes, square jaw). */
  bodyNounsEn: string[];
  /** S3-004b CP4.1 (H2): the `modifiers` sets that start an English look noun phrase (faceWordsEn). */
  visualModifierSetsEn: string[];
  /** S3-004b CP4.1 (M1): Korean words that lean on what follows, like a connective (외모와 달리, 키에 비해). */
  leaningWordsKo: string[];
  /** S3-004b CP4.1 (M1): English words that make a clause lean on the next one (unlike his looks, despite …). */
  leaningStartsEn: string[];
}

const TERMS = terms as unknown as {
  particles: string[];
  copulas: string[];
  vowelCopulas: string[];
  particleStacks: string[];
  compoundSuffixes: string[];
  stemEndings: string[];
  enVerbContext: string[];
  enVerbBases: string[];
  modifiers: Record<string, string[]>;
  look: Record<string, LookCategoryList>;
  lookExclusions: LookTermEntry[];
  notLook: { hiddenFace: LookTermEntry[]; sceneSetting: LookTermEntry[] };
  sceneStates: { lastingMarks: string[]; labels: Array<{ label: string; entries: LookTermEntry[] }> };
  guard: GuardLists;
};

/** The regex specials only, exactly as the backend `_escape` does. */
const escape = (text: string): string => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const ko = (text: string): string => escape(text).replace(/ /g, `${SP}*`);
const en = (text: string): string => escape(text).replace(/ /g, `${SP}+`);
/** A JSON `pattern` with its `\s` read as the shared space class. */
const raw = (pattern: string): string => pattern.replace(/\\s/g, SP);

function beforeWords(entry: LookTermEntry): string[] {
  return [...(entry.beforeSets ?? []).flatMap((name) => TERMS.modifiers[name] ?? []), ...(entry.before ?? [])];
}

/** Longest first, ties in list order (a stable sort; the backend sorts the same way). */
const longestFirst = (words: string[]): string[] => [...words].sort((a, b) => b.length - a.length);

/** Whether the word ends in a Hangul syllable with no final consonant (대머리, 미녀; not 흑발). */
function vowelFinal(word: string): boolean {
  const code = word === '' ? -1 : word.charCodeAt(word.length - 1) - 0xac00;
  return code >= 0 && code < 11172 && code % 28 === 0;
}

const formsFor = (vowel: boolean): string =>
  longestFirst([...TERMS.particleStacks, ...TERMS.copulas, ...(vowel ? TERMS.vowelCopulas : []), ...TERMS.particles])
    .map(ko)
    .join('|');

/**
 * S3-004a CP2.1 (O-5): what may end a Korean look word: at most one particle form, then no Hangul. After a syllable
 * with no final consonant the vowel copulas (다, 였다 …) may follow too (fix pass, B-1).
 */
const PARTICLE_FORMS = formsFor(false);
const PARTICLE_FORMS_VOWEL = formsFor(true);

/**
 * The right boundary of a bounded Korean entry, then no Hangul syllable:
 * - a stem: one of its endings, then at most one particle form (no vowel copula: 날씬한, never 날씬다);
 * - `needsForm`: a particle form is required (가면을);
 * - otherwise: a compound suffix with the particle forms its last syllable allows, or the term's own particle forms
 *   (the vowel copulas only after a syllable with no final consonant: 대머리였다, 단발머리였다).
 */
/**
 * A stem's endings: its own `endings` for the two stems that are not 하다-stems (잘생, 주름), otherwise the shared
 * `stemEndings` plus its `moreEndings`, added in order and never replacing them (곱슬; second correction, F-1).
 */
export function stemEndings(entry: LookTermEntry): string[] {
  if (entry.endings?.length) return [...entry.endings];
  const out = [...TERMS.stemEndings];
  for (const word of entry.moreEndings ?? []) if (!out.includes(word)) out.push(word);
  return out;
}

function right(entry: LookTermEntry): string {
  const hangul = `(?![${HANGUL}])`;
  if (entry.stem) {
    return `(?:${stemEndings(entry).map(ko).join('|')})?(?:${PARTICLE_FORMS})?${hangul}`;
  }
  const own = vowelFinal(entry.ko ?? '') ? PARTICLE_FORMS_VOWEL : PARTICLE_FORMS;
  if (entry.needsForm) return `(?:${own})${hangul}`;
  const joins: string[] = [];
  const vowel = TERMS.compoundSuffixes.filter(vowelFinal);
  const other = TERMS.compoundSuffixes.filter((w) => !vowelFinal(w));
  if (vowel.length) joins.push(`(?:${vowel.map(ko).join('|')})(?:${PARTICLE_FORMS_VOWEL})?`);
  if (other.length) joins.push(`(?:${other.map(ko).join('|')})(?:${PARTICLE_FORMS})?`);
  return `(?:${[...joins, `(?:${own})`].join('|')})?${hangul}`;
}

/**
 * What must follow an entry with `afterWords`: spaces, one of its particles, spaces, one of those words. An empty
 * particle ("", or no `afterParticles`) means "no particle". It is written as an optional group rather than as
 * "spaces, nothing, spaces": two space runs in a row backtrack quadratically on a long run of spaces (S3-004a audit,
 * 2026-11-24). The answers are the same; the backend builds the same string (`rc3_step3_look._after`).
 */
function afterLookahead(entry: LookTermEntry): string {
  const listed = entry.afterParticles?.length ? entry.afterParticles : [''];
  const particles = listed.filter((w) => w !== '').map(ko);
  const words = `(?:${(entry.afterWords ?? []).map(ko).join('|')})`;
  if (particles.length === listed.length) return `(?=${SP}*(?:${particles.join('|')})${SP}*${words})`;
  if (particles.length > 0) return `(?=${SP}*(?:(?:${particles.join('|')})${SP}*)?${words})`;
  return `(?=${SP}*${words})`;
}

/** The regex source of one entry; the backend builds the very same string (`rc3_step3_look.entry_pattern`). */
export function entryPattern(entry: LookTermEntry): string {
  if (entry.pattern !== undefined) return raw(entry.pattern);
  const before = beforeWords(entry);
  if (entry.ko !== undefined) {
    let core = ko(entry.ko);
    if (entry.between?.length) core = `(?:(?:${entry.between.map(ko).join('|')})${SP}*)?${core}`;
    if (before.length > 0) core = `(?:${before.map(ko).join('|')})${SP}*${core}`;
    const notBefore = (entry.notBefore ?? []).map((w) => `(?<!${escape(w)})(?<!${escape(w)} )`).join('');
    const left = entry.inside ? '' : `(?<![${HANGUL}])`;
    // Third correction (G-4): what may not follow with no space in between (안대고, not 안대 고정끈).
    const notRight = entry.notRightAfter?.length ? `(?!(?:${entry.notRightAfter.map(ko).join('|')}))` : '';
    const notAfter = entry.notAfter?.length ? `(?!${SP}*(?:${entry.notAfter.map(ko).join('|')}))` : '';
    const after = entry.afterWords?.length ? afterLookahead(entry) : '';
    const ending = entry.end || entry.stem || entry.needsForm ? right(entry) : '';
    return `${notBefore}${left}${core}${notRight}${notAfter}${after}${ending}`;
  }
  let core = en(entry.en ?? '');
  if (before.length > 0) core = `(?:${before.map(en).join('|')})(?:-|${SP})+${core}`;
  const notAfter = entry.notAfter?.length ? `(?!${SP}+(?:${entry.notAfter.map(en).join('|')})(?![A-Za-z]))` : '';
  const after = entry.afterWords?.length ? `(?=${SP}+(?:${entry.afterWords.map(en).join('|')})(?![A-Za-z]))` : '';
  return `(?<![A-Za-z])${core}(?![A-Za-z])${notAfter}${after}`;
}

/**
 * The generated English entries of a category (`enForms`), in list order, without any already listed: -s (-es after
 * s, x, z, ch, sh) for `s` and -ed (-d after e) for `ed`. Each keeps the `notAfter` of its base entry (coat → coats
 * keeps "of arms"). A form of an `enVerbBases` word (also a verb: mask, coat, dress …) may also not be followed by an
 * `enVerbContext` word (masks his, dressed his wounds): there it is a verb, not a look (B-4). Other plurals keep
 * reading as looks (skirts that …; second correction, F-2).
 */
function englishFormEntries(category: LookCategoryList): LookTermEntry[] {
  const forms = category.enForms ?? {};
  const bases = new Map((category.entries ?? []).filter((e) => e.en !== undefined).map((e) => [e.en!, e] as const));
  const pairs: Array<[string, string]> = [
    ...(forms.s ?? []).map((w): [string, string] => [w, w + (/(?:s|x|z|ch|sh)$/.test(w) ? 'es' : 's')]),
    ...(forms.ed ?? []).map((w): [string, string] => [w, w + (w.endsWith('e') ? 'd' : 'ed')]),
  ];
  const seen = new Set(category.en ?? []);
  const out: LookTermEntry[] = [];
  for (const [base, word] of pairs) {
    if (seen.has(word)) continue;
    seen.add(word);
    const notAfter = [...(bases.get(base)?.notAfter ?? []), ...(TERMS.enVerbBases.includes(base) ? TERMS.enVerbContext : [])];
    out.push(notAfter.length ? { en: word, notAfter } : { en: word });
  }
  return out;
}

/** The generated English forms of a category (see `englishFormEntries`). */
export function englishForms(category: LookCategoryList): string[] {
  return englishFormEntries(category).map((e) => e.en!);
}

/**
 * A Korean look entry ends its word by default (O-5); a `pattern` or English entry is as written, and so is an entry
 * with `afterWords`: what it requires next already bounds it (키가 큰, 키가큰; fix pass, B-3).
 */
const bounded = (entry: LookTermEntry): LookTermEntry =>
  entry.ko !== undefined && entry.pattern === undefined && !entry.afterWords?.length ? { ...entry, end: true } : entry;

/**
 * A look category's entries: its plain Korean terms, its stems, its English terms and their generated forms, then its
 * special entries. Every Korean one ends its word (see `right`).
 */
export function categoryEntries(category: LookCategoryList): LookTermEntry[] {
  return [
    ...(category.ko ?? []).map((t) => ({ ko: t, end: true })),
    ...(category.stems ?? []).map((t) => ({ ko: t, stem: true, end: true })),
    ...(category.en ?? []).map((t) => ({ en: t })),
    ...englishFormEntries(category),
    ...(category.entries ?? []).map(bounded),
  ];
}

const compile = (entries: LookTermEntry[], flags = 'i'): RegExp =>
  new RegExp(entries.map((e) => `(?:${entryPattern(e)})`).join('|'), flags);

export type LookCategory = 'identity' | 'outfit' | 'build' | 'skin' | 'face';

/**
 * The largest regexp source a look category is compiled into. V8 12.4 (Node 22, the CI runtime) generates unoptimized
 * code for a regexp whose source exceeds about 20 KB. Since CP2.1's right boundaries, the identity, outfit and build
 * alternations are 23 to 69 KB: they ran about 13 times slower there, with a compile of about 2 s once per process
 * (P1, 2026-11-24). Each category is therefore compiled as several regexps, cut only between whole entries, each source
 * below this size; a category is stated when any of them matches. Every category over this size is cut, face (18 KB,
 * close to the limit) included; a smaller one stays a single regexp. The entry patterns, and `patternSources`, are
 * unchanged.
 */
const MAX_LOOK_SOURCE = 16_000;

const compileChunks = (entries: LookTermEntry[], flags = 'i'): RegExp[] => {
  const chunks: RegExp[] = [];
  let parts: string[] = [];
  let length = 0;
  for (const entry of entries) {
    const part = `(?:${entryPattern(entry)})`;
    if (parts.length > 0 && length + part.length + 1 > MAX_LOOK_SOURCE) {
      chunks.push(new RegExp(parts.join('|'), flags));
      parts = [];
      length = 0;
    }
    parts.push(part);
    length += part.length + 1;
  }
  if (parts.length > 0) chunks.push(new RegExp(parts.join('|'), flags));
  return chunks;
};

/** The categories in list order. */
export const LOOK_CATEGORIES = Object.keys(TERMS.look) as LookCategory[];
const LOOK = new Map(LOOK_CATEGORIES.map((name) => [name, compileChunks(categoryEntries(TERMS.look[name]))] as const));

/** The source and flags of every compiled look-category regexp, by category (for the size and coverage tests). */
export function lookChunks(): Record<LookCategory, Array<{ source: string; flags: string }>> {
  return Object.fromEntries(
    [...LOOK].map(([name, chunks]) => [name, chunks.map((rx) => ({ source: rx.source, flags: rx.flags }))])
  ) as Record<LookCategory, Array<{ source: string; flags: string }>>;
}

const EXCLUSIONS = compile(TERMS.lookExclusions, 'gi');
const NOT_LOOK = compile([...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting], 'gi');
const LASTING_SOURCE = longestFirst(TERMS.sceneStates.lastingMarks).map(en).join('|');
const LASTING = new RegExp(LASTING_SOURCE, 'gi');
const SCENE_STATES = TERMS.sceneStates.labels.map((s) => [s.label, compile(s.entries)] as const);

/**
 * Every pattern this module builds, in list order, plus the flags: what the parity hash covers. The backend returns
 * the very same strings (`rc3_step3_look.pattern_sources`).
 */
export function patternSources(): string[] {
  return [
    ...LOOK_CATEGORIES.flatMap((n) => categoryEntries(TERMS.look[n]).map((e) => entryPattern(e))),
    ...TERMS.lookExclusions.map((e) => entryPattern(e)),
    ...[...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting].map((e) => entryPattern(e)),
    ...TERMS.sceneStates.labels.flatMap((s) => s.entries.map((e) => entryPattern(e))),
    LASTING_SOURCE,
    'flags: ignore case; ASCII-only case folding and classes',
  ];
}

/**
 * The text with its exclusion phrases (idioms such as 머리가 좋은, follows suit) replaced by a break. Read by `lookOf`
 * only (O-5): the hidden-face and scene phrases and the prompt guard do not use it.
 */
export function withoutExclusions(text: string): string {
  return text.replace(EXCLUSIONS, ' , ');
}

/**
 * The text with its hidden-face and scene-setting phrases replaced by a break. With `keepFace`, the word 얼굴 / face
 * of a hidden-face phrase stays, so a stated face ("갸름한 얼굴이 가려진") is still read as a look (part a).
 */
export function withoutNotLook(text: string, keepFace = true): string {
  return text.replace(NOT_LOOK, (...args: unknown[]) => {
    const kept = keepFace ? args.slice(1, -2).find((g) => typeof g === 'string') : undefined;
    return `${(kept as string | undefined) ?? ''} , `;
  });
}

/**
 * Part a: which kinds of look the description states, in list order. A hidden face or a dream setting is not a
 * look; `stated` is false for an empty description too.
 */
export function lookOf(description: unknown): { stated: boolean; categories: LookCategory[] } {
  const text = withoutNotLook(withoutExclusions(typeof description === 'string' ? description : ''));
  const categories = LOOK_CATEGORIES.filter((name) => LOOK.get(name)!.some((rx) => rx.test(text)));
  return { stated: categories.length > 0, categories };
}

/** Labels of the scene states and temporary injuries in `text`, each once, in list order (information only). */
export function sceneStateTerms(text: unknown): string[] {
  if (typeof text !== 'string' || text === '') return [];
  const masked = text.replace(LASTING, ' ');
  return SCENE_STATES.filter(([, pattern]) => pattern.test(masked)).map(([label]) => label);
}

// --- part b ----------------------------------------------------------------------------------------------------------

const G = TERMS.guard;
const alternation = (words: string[]): string =>
  [...words].sort((a, b) => b.length - a.length).map(escape).join('|');
/** An adjectival form of a personality stem: the ending is required, so a bare stem (a possible name) never counts. */
const PERSONALITY_FORM = new RegExp(`^(?:${alternation(G.personalityStems)})(?:${alternation(G.personalityEndings)})$`);
const HEAD_LAST = new RegExp(`^(?:${alternation(G.personalityHeads)})(?:이다|임)?$`);
const HEAD_FIRST = new RegExp(`^(?:${alternation(G.personalityHeads)})(?:은|는|이)$`);
const DEGREE = new Set(G.degreeKo);
const PERSONALITY_EN = new Set(G.personalityEnglish);
const CONNECTORS_EN = new Set(G.connectorsEn);
const FILLER = new Set([...G.fillerKo, ...G.fillerEn]);
/** A clause that starts with a conjunction or a relative word continues the one before it (each a whole word). */
const CONJUNCTION = new RegExp(
  `^(?:(?:${alternation(G.conjunctionsKo)})(?![${HANGUL}])|(?:${alternation(G.conjunctionsEn)})(?![A-Za-z]))`,
  'i'
);
const CONNECTIVE_END = new RegExp(`(?:${alternation(G.connectiveEndingsKo)})$`);
const PARTICLE_END = new RegExp(`(?:${alternation(G.caseParticlesKo)})$`);
const DEPENDENT_EN = new Set(G.dependentEndEn);
/** Single-word Korean nouns of the look lists named in `lookNounCategories` (흑발, 눈, 얼굴, 가면, 바지). */
const LOOK_NOUN_END = new RegExp(
  `(?:${alternation(
    G.lookNounCategories
      .flatMap((name) => categoryEntries(TERMS.look[name]))
      .map((entry) => entry.ko)
      .filter((term): term is string => typeof term === 'string' && term !== '' && !term.includes(' '))
  )})$`
);
const MARK = '\u0000';
/** S3-004b CP4.1: the guard's own English look-phrase words (H2) and leaning words (M1); part a never reads them. */
const BODY_NOUNS_EN = new Set(G.bodyNounsEn);
const VISUAL_MODIFIERS_EN = new Set(G.visualModifierSetsEn.flatMap((name) => TERMS.modifiers[name] ?? []));
const LEANING_WORD_KO = new RegExp(`(?:${alternation(G.leaningWordsKo)})$`);
const LEANING_START_EN = new Set(G.leaningStartsEn);
/** S3-004b CP4.1: the two kinds of not-look phrase apart: a hidden-face rule (O-12) and a scene setting (H1). */
const HIDDEN_FACE = compile(TERMS.notLook.hiddenFace);
const SCENE_SETTING = compile(TERMS.notLook.sceneSetting);

const words = (text: string): string[] => text.split(/[ \t\n\r\f\v\u00a0\u3000]+/).filter((t) => t !== '');
/** A word as an English word: lowercase, without the punctuation around it ("Eyes." \u2192 "eyes"). */
const plainEn = (word: string): string => word.toLowerCase().replace(/^[^a-z]+|[^a-z-]+$/g, '');

/** The final consonant index of a Hangul syllable (0 for none), or -1 for any other character. */
function finalConsonant(ch: string): number {
  const code = ch.charCodeAt(0) - 0xac00;
  return code >= 0 && code < 11172 ? code % 28 : -1;
}
/** ㄴ and ㄹ: every Korean modifier ending (-ㄴ, -은, -는, -던, -ㄹ, -을) ends a syllable with one of them. */
const MODIFIER_FINALS = new Set([4, 8]);

/**
 * Whether text ending like `text` may lean on what follows it, so the clause after it cannot be confidently removed:
 * its last word ends in a Korean connective ending (키가 커서, 날씬한데), a syllable shaped like a modifier ending
 * (final ㄴ or ㄹ: 여린, 센, 하얀, and also names such as 나린, which the rules cannot tell apart), a case particle
 * (머리를, 흑발에), or is an English word that cannot end a phrase (and, with, which). A word that ends in a look noun
 * (흑발, 눈, 얼굴) leans on nothing, nor does a word ending in a digit, punctuation, a quote or a bracket.
 * S3-004b CP4.1 (M1): so does a last word ending in a leaning word (외모와 달리, 키에 비해), and a clause whose first
 * word makes it depend on the next (unlike his looks, despite …), which would otherwise be left dangling.
 */
function leansOnNext(text: string): boolean {
  const all = words(text);
  if (LEANING_START_EN.has(plainEn(all[0] ?? ''))) return true;
  const last = all.pop() ?? '';
  if (/[A-Za-z]$/.test(last)) return DEPENDENT_EN.has(/[A-Za-z]+$/.exec(last)![0].toLowerCase());
  if (!HANGUL_CHAR.test(last.slice(-1)) || LOOK_NOUN_END.test(last)) return false;
  return (
    CONNECTIVE_END.test(last) ||
    PARTICLE_END.test(last) ||
    LEANING_WORD_KO.test(last) ||
    MODIFIER_FINALS.has(finalConsonant(last.slice(-1)))
  );
}

/**
 * S3-004b CP4.1 (H2): an English look noun phrase, which a personality word just before it (past a comma) may
 * describe: it starts with a visual modifier (square, freckled), or a body noun comes before any function word
 * ("wide eyes", "drooping left eye"; not "with a scar", which is a phrase of its own).
 */
function lookPhraseEn(clause: string): boolean {
  const tokens = words(clause).map(plainEn);
  // Fix pass (B2): a phrase with a head after its adjectives ("wide eyes", "slender body"; not "tall" alone), which does
  // not open with a function word ("with a scar" is a phrase of its own).
  if (tokens.length < 2 || functionWordEn(tokens[0])) return false;
  // The shared classifier first (S3-004a), so the guard never contradicts it ("slender body" is a build); the guard's
  // own body nouns and faceWordsEn only for what it reads nothing in ("wide eyes", "square jaw").
  if (lookOf(clause).stated) return true;
  if (VISUAL_MODIFIERS_EN.has(tokens[0])) return true;
  for (const token of tokens) {
    if (functionWordEn(token)) return false;
    if (BODY_NOUNS_EN.has(token)) return true;
  }
  return false;
}

/** An English word that cannot start or continue an adjective run ("with", "and", "unlike"), or no English word. */
function functionWordEn(word: string): boolean {
  return word === '' || DEPENDENT_EN.has(word) || LEANING_START_EN.has(word) || CONJUNCTION.test(word);
}

/**
 * Fix pass (B2): a one-word English clause that can continue an adjective run toward its head ("bright" and "timid" in
 * "curious, bright, wide eyes", "shy, timid, downcast eyes").
 */
function runWordEn(clause: string): boolean {
  const tokens = words(clause);
  return tokens.length === 1 && !HANGUL_CHAR.test(clause) && !functionWordEn(plainEn(tokens[0]));
}

/** A whole personality clause: "성실하고 무사안일주의 성격", "성격은 털털함", "shy and timid". */
function personalityClause(clause: string): boolean {
  const tokens = words(clause);
  if (tokens.length === 0) return false;
  const korean = (list: string[]) => list.length > 0 && list.every((t) => DEGREE.has(t) || PERSONALITY_FORM.test(t));
  if (HEAD_LAST.test(tokens[tokens.length - 1])) return korean(tokens.slice(0, -1));
  if (HEAD_FIRST.test(tokens[0])) return korean(tokens.slice(1));
  // English: every word lowercase (a capitalised word may be a name: "Kind", "Earnest").
  if (tokens.some((t) => t !== t.toLowerCase() || /[^a-z-]/.test(t))) return false;
  return tokens.some((t) => PERSONALITY_EN.has(t)) && tokens.every((t) => PERSONALITY_EN.has(t) || CONNECTORS_EN.has(t));
}

/** A whole scene clause: only a dream or scene setting, a hidden-face rule, and filler ("꿈속의 모습"). */
function sceneClause(clause: string): boolean {
  const marked = withoutNotLook(clause, false).replace(/ , /g, ` ${MARK} `);
  if (marked === clause) return false;
  return words(marked).every((t) => t === MARK || t === ',' || FILLER.has(t.toLowerCase()));
}

/**
 * Why a clause is suggested: a personality clause, a scene setting (a dream, a flashback, one scene), or a hidden-face
 * rule (S3-004b CP4.3, O-12: only once the character's face-hidden constraint is confirmed).
 */
export type LeftOutReason = 'personality' | 'scene' | 'hiddenFace';

/** One clause `sheetLookText` left out, exactly as written (`kept` is always null: no clause is ever shortened). */
export interface LeftOutPart {
  part: string;
  reason: LeftOutReason;
  kept: null;
}

/** S3-004b CP4.3 (O-12): what the guard knows besides the text. */
export interface SheetLookOptions {
  /**
   * The character's face-hidden constraint is confirmed (the PD ticked and saved it). Only then may a hidden-face rule
   * be suggested: the keyframes keep the face hidden, so the sheet may draw it for reference. Never otherwise.
   */
  faceHidden?: boolean;
}

/** S3-004b CP4.3 (O-12): whether the text says the character's face is hidden (얼굴이 보이지 않음, face hidden). */
export function statesHiddenFace(text: unknown): boolean {
  return typeof text === 'string' && HIDDEN_FACE.test(text);
}

interface Segment {
  clause: string;
  /** The separator after the clause, as written (with the spaces after it); '' for the last one. */
  sep: string;
}

const OPEN = '([{「『（【';
const CLOSE = ')]}」』）】';
const QUOTE_CLOSE: Record<string, string> = { '"': '"', '“': '”', "'": "'", '‘': '’' };
const SPACE = /[ \t\n\r\f\v\u00a0\u3000]/;
const HANGUL_CHAR = new RegExp(`[${HANGUL}]`);
// S3-004b CP4.1 (L2): a carriage return is a line break too, so "\r\n" is one separator and stays whole.
const LIST_SEPARATOR = ',;\n\r，；';
const SENTENCE_STOP = /[.。]/;
const TERMINAL = /[.!?…。！？]$/;
const OTHER_TERMINAL = /[!?…！？]$/;

/**
 * The description cut into clauses at `, ; newline` and at a full stop that ends a Korean sentence (after a Hangul
 * syllable or a closing bracket or quote, before a space or the end). Never inside brackets or quotes; never at
 * "Mr." / "Dr." / "1.8" / "..." / "…." / an English full stop. A run of separators ("，, ") is one separator, and a
 * separator at the very end belongs to the last clause, so no clause is empty except a leading one. Every clause and
 * separator together give the description back byte for byte. Null when the clauses are uncertain: a quotation that
 * never closes, a bracket that never closes, or a closing bracket with no opening one.
 */
function segmentsOf(text: string): Segment[] | null {
  const out: Segment[] = [];
  let depth = 0;
  let quote: string | null = null;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quote !== null) {
      if (ch === quote) quote = null;
      continue;
    }
    if (OPEN.includes(ch)) depth += 1;
    else if (CLOSE.includes(ch)) {
      if (depth === 0) return null;
      depth -= 1;
    } else if (ch in QUOTE_CLOSE && opensQuote(text, i)) quote = QUOTE_CLOSE[ch];
    else if (depth === 0 && isSeparator(text, i)) {
      let j = i + 1;
      while (j < text.length && (SPACE.test(text[j]) || LIST_SEPARATOR.includes(text[j]))) j += 1;
      out.push({ clause: text.slice(start, i), sep: text.slice(i, j) });
      start = j;
      i = j - 1;
    }
  }
  if (quote !== null || depth !== 0) return null;
  const tail = text.slice(start);
  if (tail === '' && out.length > 0) return out;
  out.push({ clause: tail, sep: '' });
  return out;
}

/**
 * A single quote opens a quotation only at the start of a word (so the apostrophe in "he's" opens nothing). A double
 * quote always opens one (S3-004b CP4.1, L1: 별명은"바보, 착한 성격, 곰" is one quotation, never split).
 */
function opensQuote(text: string, i: number): boolean {
  if (text[i] === '"' || text[i] === '“') return true;
  const prev = text[i - 1];
  return prev === undefined || SPACE.test(prev) || OPEN.includes(prev) || ',;'.includes(prev);
}

function isSeparator(text: string, i: number): boolean {
  const ch = text[i];
  if (LIST_SEPARATOR.includes(ch)) return true;
  if (ch !== '.' && ch !== '。') return false;
  const next = text[i + 1];
  const prev = text[i - 1] ?? '';
  const endsWord = next === undefined || SPACE.test(next);
  return endsWord && (HANGUL_CHAR.test(prev) || `${CLOSE}"'”’`.includes(prev));
}

/** How strongly a separator divides: a line break, then a sentence stop, then a semicolon, then a comma. */
function strength(sep: string): number {
  if (/[\n\r]/.test(sep)) return 4;
  if (SENTENCE_STOP.test(sep)) return 3;
  return /[;；]/.test(sep) ? 2 : 1;
}

/**
 * Part b: the description as the character sheet prompt should carry it, with the clauses left out and why.
 * S3-004b CP4.2 (owner decision O-11): this is a suggestion only. The page shows the parts and the PD accepts or keeps
 * them; the drawing request is never changed by it, and an accepted removal is saved as the PD's own description.
 *
 * Only these kinds of whole clause are suggested, all confidently not a look: a personality clause, a scene clause
 * (see `personalityClause`, `sceneClause`), and a hidden-face rule once `options.faceHidden` says the constraint is
 * confirmed (O-12). A clause with anything else in it stays whole, and nothing inside a clause is ever changed. A
 * removable clause still stays whenever it may depend on the text around it:
 * - the text before it leans on it (`leansOnNext`), it leans on the text after it, or the next clause starts with a
 *   conjunction or a relative word ("shy, but tall", "shy, who rarely smiles"); a sentence stop between two clauses
 *   ends any leaning;
 * - H1: a scene setting (a dream, a flashback, one scene) governs every clause after it, so it is never suggested
 *   while anything kept follows it, and nothing after a kept setting is suggested either ("평소에는 흑발, 꿈속의 모습,
 *   은발에 날개" stays whole; "검은 머리, 소심한 성격, 꿈속의 모습." loses the last two);
 * - H2: an English personality word just before a look noun phrase, past a comma only, describes that phrase
 *   ("curious, wide eyes");
 * - a look term that runs across the separator next to it touches the clause (part a reads the two together).
 * When the clauses themselves are uncertain (an unclosed quotation or bracket), or every clause would go, the
 * description comes back unchanged, byte for byte.
 *
 * The kept text keeps every kept clause as written. Where clauses were removed between two kept ones, the strongest
 * separator among them stays (a line break over a sentence stop over a semicolon over a comma), so lines and
 * sentences are never joined, and a kept clause keeps its own sentence stop ("검은 머리. 소심한 성격\n큰 눈" →
 * "검은 머리.\n큰 눈"). The last kept clause takes the description's own ending without its list separators (no ",."
 * or trailing ","), and without a second full stop when it already ends one ("Black hair." stays as is). When the kept
 * text would newly end in "!", "?" or "…", nothing is removed (the prompt would read "!.").
 */
export function sheetLookText(
  description: string,
  options: SheetLookOptions = {}
): { text: string; leftOut: LeftOutPart[] } {
  const segments = segmentsOf(description);
  if (segments === null) return { text: description, leftOut: [] };
  const reasons: Array<LeftOutReason | null> = segments.map(({ clause }) => {
    const body = clause.trim();
    if (body === '' || lookOf(body).stated) return null;
    if (personalityClause(body)) return 'personality';
    if (sceneClause(body)) {
      if (!HIDDEN_FACE.test(body)) return 'scene';
      return options.faceHidden ? 'hiddenFace' : null;
    }
    return null;
  });
  const filled = (i: number) => segments[i].clause.trim() !== '';
  const setting = segments.map(({ clause }) => SCENE_SETTING.test(clause));
  // A look term across a separator (검은\n머리) touches both clauses: part a reads them together, not apart.
  const touches = (a: number, b: number): boolean => {
    if (a < 0 || b >= segments.length) return false;
    const apart = new Set([...lookOf(segments[a].clause).categories, ...lookOf(segments[b].clause).categories]);
    return lookOf(segments[a].clause + segments[a].sep + segments[b].clause).categories.some((c) => !apart.has(c));
  };
  segments.forEach((_, i) => {
    if (reasons[i] !== null && (touches(i - 1, i) || touches(i, i + 1))) reasons[i] = null;
  });
  // H2 and fix pass B2: an English personality clause that starts a run of comma-joined adjectives ending in a look
  // phrase describes that phrase ("curious, bright, wide eyes"): only commas join a run, and every clause between is one
  // word that can continue it. A phrase of its own after it ("with a scar") or nothing ends the run.
  const startsLookRun = (i: number): boolean => {
    if (reasons[i] !== 'personality' || HANGUL_CHAR.test(segments[i].clause)) return false;
    for (let j = i + 1; j < segments.length; j += 1) {
      if (strength(segments[j - 1].sep) !== 1) return false;
      if (!filled(j)) continue;
      const clause = segments[j].clause.trim();
      // The last item may open with "and" / "or" (an Oxford comma: "curious, bright, and wide eyes").
      if (lookPhraseEn(clause) || lookPhraseEn(clause.replace(/^(?:and|or)[ \t]+/i, ''))) return true;
      if (!runWordEn(clause)) return false;
    }
    return false;
  };
  // OD-1 (owner decision 2026-11-24, option b): a scene setting written after a kept clause on the same line may govern
  // what it follows ("She has white wings, in a dream"; "은발에 날개, 꿈속의 모습"), so removing it could make that look
  // permanent: it is never suggested. That holds for any clause the scene-setting phrases find, a hidden-face rule
  // holding one included ("은발에 날개, 꿈속에서 얼굴이 보이지 않음"). Bounded to the line: a line break ends it.
  const keptBeforeOnLine = (i: number): boolean => {
    for (let k = i - 1; k >= 0; k -= 1) {
      if (/[\n\r]/.test(segments[k].sep)) return false;
      if (filled(k) && reasons[k] === null) return true;
    }
    return false;
  };
  // Keep a clause the text around it depends on; repeat, since keeping one can make it the one another leans on.
  for (let changed = true; changed; ) {
    changed = false;
    segments.forEach((segment, i) => {
      if (reasons[i] === null) return;
      let before = i - 1;
      while (before >= 0 && (reasons[before] !== null || !filled(before))) before -= 1;
      let after = i + 1;
      while (after < segments.length && !filled(after)) after += 1;
      const stopBefore = segments.slice(Math.max(before, 0), i).some((s) => SENTENCE_STOP.test(s.sep));
      const leanedOn = before >= 0 && !stopBefore && leansOnNext(segments[before].clause);
      const next = after < segments.length ? segments[after].clause.trim() : '';
      const leans = next !== '' && !SENTENCE_STOP.test(segment.sep) && leansOnNext(segment.clause);
      // H1: a setting governs what follows it; one kept setting keeps everything after it.
      const governs = setting[i] && segments.some((_s, j) => j > i && filled(j) && reasons[j] === null);
      const governed = segments.some((_s, k) => k < i && setting[k] && reasons[k] === null && filled(k));
      // H2 / B2: "curious, wide eyes", "curious, bright, wide eyes": the personality word is part of the look phrase.
      const describes = startsLookRun(i);
      // OD-1: a trailing setting after a kept clause on its line.
      const trailing = setting[i] && keptBeforeOnLine(i);
      if (leanedOn || leans || (next !== '' && CONJUNCTION.test(next)) || governs || governed || describes || trailing) {
        reasons[i] = null;
        changed = true;
      }
    });
  }
  const nonEmpty = segments.filter((_, i) => filled(i)).length;
  const removing = reasons.filter((r) => r !== null).length;
  if (removing === 0 || removing >= nonEmpty) return { text: description, leftOut: [] };
  const leftOut: LeftOutPart[] = [];
  segments.forEach((segment, i) => {
    const reason = reasons[i];
    if (reason !== null) leftOut.push({ part: segment.clause.trim(), reason, kept: null });
  });
  const kept = segments.map((_, i) => i).filter((i) => reasons[i] === null);
  const last = segments.length - 1;
  let endsOddly = false;
  const body = kept
    .map((i, k) => {
      const { clause, sep } = segments[i];
      const nextKept = kept[k + 1];
      if (nextKept !== undefined) {
        if (nextKept === i + 1) return clause + sep;
        // Clauses were removed in between: the strongest separator among them stays (the first of equals).
        const seps = segments.slice(i, nextKept).map((s) => s.sep);
        const strongest = seps.reduce((best, s) => (strength(s) > strength(best) ? s : best));
        if (strongest === sep) return clause + sep;
        const trimmedEnd = clause.replace(/[ \t 　]+$/, '');
        // The kept clause keeps its own sentence stop when a line break is the stronger separator (CP4.1, L3).
        const stop = SENTENCE_STOP.exec(sep)?.[0];
        if (stop && !SENTENCE_STOP.test(strongest)) return trimmedEnd + stop + strongest.replace(/[,;，；]/g, '');
        return trimmedEnd + strongest;
      }
      if (i === last) return clause + sep;
      // The last kept clause takes the description's own ending, never a separator it no longer needs, and keeps its
      // own sentence stop ("검은 머리. 소심한 성격" → "검은 머리.").
      const trimmed = clause.replace(/[ \t\n\r\f\v 　]+$/, '');
      const ownStop = TERMINAL.test(trimmed) ? '' : (SENTENCE_STOP.exec(sep)?.[0] ?? '');
      const head = trimmed + ownStop;
      let ending = segments[last].sep.replace(/[,;，；]/g, '');
      if (TERMINAL.test(head)) ending = ending.replace(/[.!?…。！？]/g, '');
      if (OTHER_TERMINAL.test(trimmed)) endsOddly = true;
      return head + ending;
    })
    .join('');
  // The sheet prompt (Prop Designer, unchanged) puts a full stop after a description that does not end in one, so a
  // kept text newly ending in "!", "?" or "…" would read "!." there: nothing is removed instead.
  if (endsOddly) return { text: description, leftOut: [] };
  const leading = /^[ \t\n\r\f\v 　]*/.exec(description)?.[0] ?? '';
  const text = kept[0] === 0 ? body : leading + body.replace(/^[ \t\n\r\f\v 　]+/, '');
  return { text, leftOut };
}
