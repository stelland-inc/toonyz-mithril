/**
 * Reading the story's own text on the Script step (19 Dec 2026), so the page can ask about narration and length before a
 * script is paid for, and say afterwards what the script left out. Plain counting, in Korean and English: no model call,
 * and nothing here knows a particular story.
 */

/** The speaking rates and pauses of the backend's length advice (`rc3_duration.py`, `rc3_duration_advice.py`). */
const SYLLABLES_PER_SEC = 5.5;
const WORDS_PER_SEC = 2.6;
const LINE_GAP_SEC = 0.4;

const HANGUL = /[\uAC00-\uD7A3]/g;
const LATIN_WORD = /[A-Za-z]+(?:['\u2019][A-Za-z]+)*/g;

export interface SourceParagraph {
  id: string;
  text: string;
}

/** The paragraphs and IDs the backend gives a story (`rc3_script.split_paragraphs`): a script's `source_refs` name them. */
export function sourceParagraphs(text: string, split: 'line' | 'blank' = 'line'): SourceParagraph[] {
  return text
    .replace(/\r\n?/g, '\n')
    .split(split === 'line' ? /\n/ : /\n\s*\n/)
    .map((chunk) => chunk.trim())
    .filter(Boolean)
    .map((chunk, i) => ({ id: `P${String(i + 1).padStart(4, '0')}`, text: chunk }));
}

/** Whether a paragraph tells something: a title, a divider ("*") or "(to be continued)" does not. */
export function tellsStory(text: string): boolean {
  if (!/\p{L}/u.test(text) || /^[([（].*[)\]）]$/.test(text)) return false;
  return /[.!?\u2026\u3002\u201C\u201D"\u2018\u2019'\u300D\u300F]$/.test(text);
}

/** What is said aloud: the text between double quotation marks or corner brackets, with whichever mark closes it. */
export function spokenLines(text: string): string[] {
  const found: string[] = [];
  for (const m of text.matchAll(/["\u201C\u201D]([^"\u201C\u201D\n]+)["\u201C\u201D]|\u300C([^\u300D\n]+)\u300D/g)) {
    const line = (m[1] ?? m[2]).trim();
    if (/\p{L}/u.test(line)) found.push(line);
  }
  return found;
}

const withoutSpeech = (text: string): string =>
  text.replace(/["\u201C\u201D][^"\u201C\u201D\n]*["\u201C\u201D]|\u300C[^\u300D\n]*\u300D/g, ' ');

/** A thought this short in single quotation marks is a word being quoted ('lucid dream'). */
const MIN_THOUGHT = 8;

/**
 * Thoughts written as lines of their own between single quotation marks. Only in a story that marks speech another way:
 * in one that does not, single marks are its speech.
 */
export function thoughtLines(text: string): string[] {
  if (spokenLines(text).length === 0) return [];
  return text.split(/\r?\n/).flatMap((raw) => {
    const inner = /^['\u2018\u2019](.+)$/.exec(raw.trim())?.[1] ?? '';
    const closed = /['\u2018\u2019]$/.test(inner);
    // Marks that close at once and a sentence that goes on: a quoted word at the start of a line.
    const mark = inner.search(/['\u2018\u2019]/);
    if (!closed && mark >= 0 && mark < MIN_THOUGHT) return [];
    const thought = (closed ? inner.slice(0, -1) : inner).trim();
    return thought.length >= MIN_THOUGHT ? [thought] : [];
  });
}

/* eslint-disable mithril/no-raw-hangul -- Korean words for "I", looked for in the story's text; never shown */
const FIRST_PERSON =
  /(?:^|[\s(])(?:나는|난|내가|나를|날|나도|나의|내|나에게|내게|나한테|저는|제가|저를)(?=[\s,.!?…])|\b(?:I|I['’](?:m|d|ve|ll)|[Mm]e|[Mm]y|[Mm]yself)\b/;
/* eslint-enable mithril/no-raw-hangul */

export interface InnerVoice {
  /** Whether the story is largely told by what somebody thinks, which only narration can let a viewer hear. */
  told: boolean;
  /** Lines of thought, or sentences told as "I". */
  count: number;
  /** One of them, to show what is meant. */
  example: string;
}

/** Three thoughts are a way of telling; one or two are a passing remark. */
const MIN_THOUGHTS = 3;
const MIN_FIRST_PERSON = 8;
const FIRST_PERSON_SHARE = 0.2;

export function innerVoice(text: string): InnerVoice {
  const thoughts = thoughtLines(text);
  if (thoughts.length >= MIN_THOUGHTS) return { told: true, count: thoughts.length, example: thoughts[0] };
  const sentences = text
    .split(/\r?\n/)
    .flatMap((line) => withoutSpeech(line).split(/(?<=[.!?\u2026\u3002])\s+/))
    .map((s) => s.trim())
    .filter((s) => /\p{L}/u.test(s));
  const own = sentences.filter((s) => FIRST_PERSON.test(s));
  const told = own.length >= MIN_FIRST_PERSON && own.length / sentences.length >= FIRST_PERSON_SHARE;
  return { told, count: told ? own.length : thoughts.length, example: (told ? own[0] : thoughts[0]) ?? '' };
}

const doubleMarks = (line: string): number => line.match(/["\u201C\u201D]/g)?.length ?? 0;

/** The story's lines, with one speech written over several of them put back into one. */
function wholeSpeeches(text: string): string[] {
  const lines = text.split(/\r?\n/);
  const out: string[] = [];
  for (let i = 0; i < lines.length; i += 1) {
    let line = lines[i];
    if (/^\s*["\u201C]/.test(line) && doubleMarks(line) % 2 === 1) {
      let end = i + 1;
      // A blank line ends it: a mark that was simply forgotten takes nothing else with it.
      while (end < lines.length && lines[end].trim() && doubleMarks(lines[end]) === 0) end += 1;
      if (end < lines.length && doubleMarks(lines[end]) % 2 === 1 && /["\u201C\u201D]\s*$/.test(lines[end])) {
        line = lines.slice(i, end + 1).join(' ');
        i = end;
      }
    }
    out.push(line);
  }
  return out;
}

/** How long the story's spoken lines take to say, in whole seconds: the least a video that keeps them all can last. */
export function speechSeconds(text: string): number {
  const sec = wholeSpeeches(text)
    .flatMap(spokenLines)
    .reduce((sum, line) => {
      const syllables = line.match(HANGUL)?.length ?? 0;
      const words = line.match(LATIN_WORD)?.length ?? 0;
      return sum + syllables / SYLLABLES_PER_SEC + words / WORDS_PER_SEC + LINE_GAP_SEC;
    }, 0);
  return Math.round(sec);
}

/** A passage short enough to recognise it by. */
export function short(text: string, max = 140): string {
  const one = text.replace(/\s+/g, ' ').trim();
  return one.length <= max ? one : `${one.slice(0, max).trimEnd()}\u2026`;
}
