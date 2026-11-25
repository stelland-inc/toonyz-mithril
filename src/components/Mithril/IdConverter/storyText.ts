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

/**
 * A short line that reads as a chapter or section heading: "1화", "제3장", "1. 대리성전이",
 * "Chapter 2", "EP 4", "프롤로그". Deliberately strict, so ordinary short lines of dialogue stay text.
 */
export function isHeadingLine(line: string): boolean {
  const text = line.trim();
  if (text.length === 0 || text.length > 32 || /["“”'‘’「」『』]/.test(text)) return false;
  if (/^(\d{1,3}\s*[.)]\s*\S|제\s*\d{1,4}\s*[화장부편]|\d{1,4}\s*[화장]$|chapter\s*\d+|ep\.?\s*\d+|episode\s*\d+|프롤로그|에필로그|prologue|epilogue)/i.test(text)) {
    return true;
  }
  // A title followed by its number: "사방신의 수호자 1화".
  return /\S\s+(제\s*)?\d{1,4}\s*[화장]$/.test(text) && !/[.!?…]$/.test(text);
}
