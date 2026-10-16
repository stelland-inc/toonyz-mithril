// Short, distinct display names for auto-generated backgrounds.
//
// A background description starts with the same style / shot wording for every location, so
// "first clause of the description" produced near-identical names. The names here come from a
// small Gemini call (place name only) with a local fallback, and are de-duplicated afterwards.

const BG_NAME_TIMEOUT_MS = 8000;
const FALLBACK_MAX_LENGTH = 12;

/** Hard-truncates a fallback name so a long description clause never becomes the label. */
export function shortenFallbackName(name: string, max = FALLBACK_MAX_LENGTH): string {
  const trimmed = name.trim();
  return trimmed.length > max ? `${trimmed.slice(0, max).trimEnd()}…` : trimmed;
}

/**
 * Asks the name endpoint for a short place name. Never throws and never waits longer than the
 * timeout: any failure falls back to a truncated local name, so naming cannot block generation.
 */
export async function resolveBgName(
  description: string,
  language: "ko" | "en",
  customApiKey: string | null | undefined,
  fallback: string,
): Promise<string> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), BG_NAME_TIMEOUT_MS);
  try {
    const res = await fetch("/api/generate_prop_sheet/generate-name", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        description: description.slice(0, 600),
        category: "background",
        language,
        customApiKey: customApiKey || undefined,
      }),
      signal: controller.signal,
    });
    const data = (await res.json()) as { name?: string };
    const name = data?.name?.trim();
    if (!res.ok || !name) throw new Error("Name generation failed.");
    return name;
  } catch {
    return shortenFallbackName(fallback);
  } finally {
    clearTimeout(timeout);
  }
}

/** Keeps the first occurrence of a name as is and numbers later duplicates ("복도", "복도 2"). */
export function dedupeBgNames(names: string[]): string[] {
  const seen = new Map<string, number>();
  return names.map((name) => {
    const key = name.trim().toLowerCase();
    const count = (seen.get(key) ?? 0) + 1;
    seen.set(key, count);
    return count === 1 ? name : `${name} ${count}`;
  });
}
