/**
 * RC3 test lane kill-switch (#991). ON in the sandbox deploy only; prod leaves it unset,
 * so the RC3 page, its Story Adaptation link and every `/api/rc3-*` proxy stay hidden.
 * Mirrors the backend `RC3_ENABLED` setting.
 */
export function isRc3Enabled(): boolean {
  return process.env.NEXT_PUBLIC_RC3_ENABLED === "true";
}
