/**
 * The homepage quick-start stages the story in sessionStorage before it navigates
 * (`src/app/page.tsx`, read by A's `QuickstartIngest`). An RC3 project (#991) never opens
 * QuickstartIngest, so its stage 1 (IdConverter) takes the text instead.
 */
export function quickstartTextKey(projectId: string): string {
  return `mithril_quickstart_text_${projectId}`;
}

/**
 * Read and remove the staged story for `projectId`. Null when there is none, it is
 * malformed, or storage is unavailable. Removing it makes this one-shot: a reload never
 * submits the same story twice.
 */
export function takeStagedQuickstartText(
  projectId: string
): { text: string; fileName: string } | null {
  try {
    const key = quickstartTextKey(projectId);
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    sessionStorage.removeItem(key);
    const parsed = JSON.parse(raw) as { text?: unknown; fileName?: unknown };
    const text = typeof parsed?.text === "string" ? parsed.text : "";
    if (!text.trim()) return null;
    const fileName = typeof parsed.fileName === "string" && parsed.fileName.trim() ? parsed.fileName.trim() : "Story text";
    return { text, fileName };
  } catch {
    return null;
  }
}
