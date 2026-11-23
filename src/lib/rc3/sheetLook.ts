/**
 * Step 3 M0 (S3-004): what a character's sheet description says about the look, and which of its clauses are
 * confidently not a look (a personality, a scene setting). Pure; no I/O. This is the classification the Step 3
 * page runs; nothing on the backend classifies at runtime.
 *
 * - Part a, `lookOf`: whether the description states any look (hair, eyes, face, marks, build, skin, clothes). The
 *   sheets step shows "No look stated" when it states none. Information only: nothing is invented.
 * - Part b, `sheetLookText`: the description without the clauses that are confidently not a look, for the character
 *   sheet prompt. Behind its own switch, which stays off until a paid check (PV-1) is authorized. It prefers keeping
 *   text: a false removal is worse than a kept personality phrase, so a clause goes only when it is a whole,
 *   independent clause, and the description comes back unchanged whenever its clauses are uncertain.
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
}

interface LookCategoryList {
  ko?: string[];
  en?: string[];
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
}

const TERMS = terms as unknown as {
  particles: string[];
  modifiers: Record<string, string[]>;
  look: Record<string, LookCategoryList>;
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
    const notAfter = entry.notAfter?.length ? `(?!${SP}*(?:${entry.notAfter.map(ko).join('|')}))` : '';
    const after = entry.afterWords?.length
      ? `(?=${SP}*(?:${(entry.afterParticles ?? []).map(ko).join('|')})${SP}*(?:${entry.afterWords.map(ko).join('|')}))`
      : '';
    const right = entry.end ? `(?:${TERMS.particles.join('|')})?(?![${HANGUL}])` : '';
    return `${notBefore}${left}${core}${notAfter}${after}${right}`;
  }
  let core = en(entry.en ?? '');
  if (before.length > 0) core = `(?:${before.map(en).join('|')})(?:-|${SP})+${core}`;
  const notAfter = entry.notAfter?.length ? `(?!${SP}+(?:${entry.notAfter.map(en).join('|')})(?![A-Za-z]))` : '';
  const after = entry.afterWords?.length ? `(?=${SP}+(?:${entry.afterWords.map(en).join('|')})(?![A-Za-z]))` : '';
  return `(?<![A-Za-z])${core}(?![A-Za-z])${notAfter}${after}`;
}

/** A look category's entries: its plain Korean and English terms, then its special entries. */
export function categoryEntries(category: LookCategoryList): LookTermEntry[] {
  return [
    ...(category.ko ?? []).map((t) => ({ ko: t })),
    ...(category.en ?? []).map((t) => ({ en: t })),
    ...(category.entries ?? []),
  ];
}

const compile = (entries: LookTermEntry[], flags = 'i'): RegExp =>
  new RegExp(entries.map((e) => `(?:${entryPattern(e)})`).join('|'), flags);

export type LookCategory = 'identity' | 'outfit' | 'build' | 'skin' | 'face';

/** The categories in list order. */
export const LOOK_CATEGORIES = Object.keys(TERMS.look) as LookCategory[];
const LOOK = new Map(LOOK_CATEGORIES.map((name) => [name, compile(categoryEntries(TERMS.look[name]))] as const));
const NOT_LOOK = compile([...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting], 'gi');
const LASTING = new RegExp(
  [...TERMS.sceneStates.lastingMarks].sort((a, b) => b.length - a.length).map(en).join('|'),
  'gi'
);
const SCENE_STATES = TERMS.sceneStates.labels.map((s) => [s.label, compile(s.entries)] as const);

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
  const text = withoutNotLook(typeof description === 'string' ? description : '');
  const categories = LOOK_CATEGORIES.filter((name) => LOOK.get(name)!.test(text));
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

const words = (text: string): string[] => text.split(/[ \t\n\r\f\v\u00a0\u3000]+/).filter((t) => t !== '');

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
 */
function leansOnNext(text: string): boolean {
  const last = words(text).pop() ?? '';
  if (/[A-Za-z]$/.test(last)) return DEPENDENT_EN.has(/[A-Za-z]+$/.exec(last)![0].toLowerCase());
  if (!HANGUL_CHAR.test(last.slice(-1)) || LOOK_NOUN_END.test(last)) return false;
  return CONNECTIVE_END.test(last) || PARTICLE_END.test(last) || MODIFIER_FINALS.has(finalConsonant(last.slice(-1)));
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

export type LeftOutReason = 'personality' | 'scene';

/** One clause `sheetLookText` left out, exactly as written (`kept` is always null: no clause is ever shortened). */
export interface LeftOutPart {
  part: string;
  reason: LeftOutReason;
  kept: null;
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
const LIST_SEPARATOR = ',;\n，；';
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

/** A quote opens a quotation only at the start of a word (so the apostrophe in "he's" opens nothing). */
function opensQuote(text: string, i: number): boolean {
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
  if (sep.includes('\n')) return 4;
  if (SENTENCE_STOP.test(sep)) return 3;
  return /[;；]/.test(sep) ? 2 : 1;
}

/**
 * Part b: the description as the character sheet prompt should carry it, with the clauses left out and why.
 *
 * Only two kinds of whole clause go, both confidently not a look: a personality clause and a scene clause (see
 * `personalityClause`, `sceneClause`). A clause with anything else in it stays whole, and nothing inside a clause is
 * ever changed. A removable clause still stays whenever it may depend on the text around it: the text before it
 * leans on it (`leansOnNext`), it leans on the text after it, or the next clause starts with a conjunction or a
 * relative word ("shy, but tall", "shy, who rarely smiles"); a sentence stop between two clauses ends any leaning.
 * When the clauses themselves are uncertain (an unclosed quotation or bracket), or every clause would go, the
 * description comes back unchanged, byte for byte.
 *
 * The kept text keeps every kept clause as written. Where clauses were removed between two kept ones, the strongest
 * separator among them stays (a line break over a sentence stop over a semicolon over a comma), so lines and
 * sentences are never joined. The last kept clause takes the description's own ending without its list separators
 * (no ",." or trailing ","), and without a second full stop when it already ends one ("Black hair." stays as is).
 * When the kept text would newly end in "!", "?" or "…", nothing is removed (the prompt would read "!.").
 */
export function sheetLookText(description: string): { text: string; leftOut: LeftOutPart[] } {
  const segments = segmentsOf(description);
  if (segments === null) return { text: description, leftOut: [] };
  const reasons: Array<LeftOutReason | null> = segments.map(({ clause }) => {
    const body = clause.trim();
    if (body === '' || lookOf(body).stated) return null;
    if (personalityClause(body)) return 'personality';
    if (sceneClause(body)) return 'scene';
    return null;
  });
  const filled = (i: number) => segments[i].clause.trim() !== '';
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
      if (leanedOn || leans || (next !== '' && CONJUNCTION.test(next))) {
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
        return (strongest === sep ? clause : clause.replace(/[ \t\u00a0\u3000]+$/, '')) + strongest;
      }
      if (i === last) return clause + sep;
      // The last kept clause takes the description's own ending, never a separator it no longer needs.
      const trimmed = clause.replace(/[ \t\n\r\f\v\u00a0\u3000]+$/, '');
      let ending = segments[last].sep.replace(/[,;，；]/g, '');
      if (TERMINAL.test(trimmed)) ending = ending.replace(/[.!?…。！？]/g, '');
      if (OTHER_TERMINAL.test(trimmed)) endsOddly = true;
      return trimmed + ending;
    })
    .join('');
  // The sheet prompt (Prop Designer, unchanged) puts a full stop after a description that does not end in one, so a
  // kept text newly ending in "!", "?" or "…" would read "!." there: nothing is removed instead.
  if (endsOddly) return { text: description, leftOut: [] };
  const leading = /^[ \t\n\r\f\v\u00a0\u3000]*/.exec(description)?.[0] ?? '';
  const text = kept[0] === 0 ? body : leading + body.replace(/^[ \t\n\r\f\v\u00a0\u3000]+/, '');
  return { text, leftOut };
}
