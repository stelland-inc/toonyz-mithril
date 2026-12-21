/** How Story setup's reader lays out a story: paragraphs, scene breaks and headings. */

/** Splits text into paragraphs on line breaks; blank lines are spacing, not paragraphs. */
export function toParagraphs(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter((line) => line.trim().length > 0);
}

/** A line that only marks a scene change ("*", "***", "＊ ＊ ＊"). */
export function isSceneBreak(line: string): boolean {
  return /^[\s*＊·•―\-~]{1,9}$/.test(line) && /[*＊·•―\-~]/.test(line);
}

const EN_PART = '(?:chapter|part|book|volume|vol\\.?|act|scene|section)';
const EN_NUMBER = '(?:\\d{1,4}|[ivxl]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty(?:-\\w+)?)';
/** "Part Two", "Act III: The Gate", never "Part one of me wanted to stay". */
const EN_HEADING = new RegExp(`^${EN_PART}\\s+(?:the\\s+)?${EN_NUMBER}\\s*(?:$|[.:\\-\u2013\u2014])`, 'i');
/** "Guardian of the Gods, Episode 1". */
const EN_TITLE_NUMBER = new RegExp(`\\S\\s+(?:${EN_PART}|episode|ep\\.?|ch\\.?)\\s*\\d{1,4}$`, 'i');
/** An English title takes about twice the letters a Korean one does. */
const MAX_HEADING = 32;
const MAX_HEADING_EN = 64;

/** The English headings; a line that starts small ("see chapter 3") is a sentence. */
const englishHeading = (text: string): boolean =>
  text.length <= MAX_HEADING_EN && /^[\p{Lu}\d]/u.test(text) && (EN_HEADING.test(text) || EN_TITLE_NUMBER.test(text));

/**
 * A short line that reads as a chapter or section heading: "1화", "제3장", "1. 대리성전이",
 * "Chapter 2", "EP 4", "프롤로그", "Part One". Deliberately strict, so ordinary short lines of dialogue stay text.
 */
export function isHeadingLine(line: string): boolean {
  const text = line.trim();
  if (text.length === 0 || /["“”‘「」『』]|(?<!\p{L})['’]|['’](?!\p{L})/u.test(text)) return false;
  if (englishHeading(text)) return true;
  if (text.length > MAX_HEADING || /['’]/.test(text)) return false;
  if (/^(\d{1,3}\s*[.)]\s*\S|제\s*\d{1,4}\s*[화장부편]|\d{1,4}\s*[화장]$|chapter\s*\d+|ep\.?\s*\d+|episode\s*\d+|프롤로그|에필로그|prologue|epilogue|interlude$|the end$)/i.test(text)) {
    return true;
  }
  // A title followed by its number: "사방신의 수호자 1화".
  return /\S\s+(제\s*)?\d{1,4}\s*[화장]$/.test(text) && !/[.!?…]$/.test(text);
}
