/**
 * A model id as people read it: "gemini-3.8-flash" -> "Gemini 3.8 Flash", "claude-sonnet-5-5" -> "Claude Sonnet 5.5".
 * Words are capitalised and neighbouring number parts joined with a dot.
 */
export function formatModelName(modelId: string): string {
  const parts = modelId.trim().split('-').filter(Boolean);
  const words: string[] = [];
  for (const part of parts) {
    const previous = words[words.length - 1];
    if (/^\d+$/.test(part) && previous !== undefined && /^\d+(\.\d+)*$/.test(previous)) {
      words[words.length - 1] = `${previous}.${part}`;
    } else {
      words.push(/^[a-z]/.test(part) ? part[0].toUpperCase() + part.slice(1) : part);
    }
  }
  return words.join(' ');
}
