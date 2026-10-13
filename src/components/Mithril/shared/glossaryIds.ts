// TS twin of `find_glossary_ids` in mithril-backend/app/core/original_dialogue.py (#939).
// Same pattern: a C_/I_/L_ glossary ID not glued to a longer word.
const GLOSSARY_ID = /(?<![A-Za-z0-9_])[CIL]_[A-Z0-9]+(?:_[A-Z0-9]+)*/g;

/** Glossary IDs (C_/I_/L_) in `text`, in order of appearance, duplicates removed. */
export function findGlossaryIds(text: string | null | undefined): string[] {
  if (!text) return [];
  return Array.from(new Set(text.match(GLOSSARY_ID) ?? []));
}

/** Splits `text` into plain and glossary-ID segments, for highlighting. */
export function splitGlossaryIds(text: string): { text: string; isId: boolean }[] {
  const out: { text: string; isId: boolean }[] = [];
  let last = 0;
  for (const m of text.matchAll(GLOSSARY_ID)) {
    const at = m.index ?? 0;
    if (at > last) out.push({ text: text.slice(last, at), isId: false });
    out.push({ text: m[0], isId: true });
    last = at + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last), isId: false });
  return out;
}
