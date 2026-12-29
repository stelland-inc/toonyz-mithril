"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { Button } from "@/features/studio/StudioButton";
import type { Rc3ApprovedClipFinding } from "../../services/firestore/types";
import { shotLabel } from "../utils/shotLabels";

const FOUND: Record<string, TranslationKey> = {
  person_missing: "rc4_clip_found_missing",
  person_too_early: "rc4_clip_found_too_early",
  person_not_in_it: "rc4_clip_found_not_in_it",
  sides_swapped: "rc4_clip_found_swapped",
  door_state: "rc4_clip_found_door",
};

const VALUES: Record<string, TranslationKey> = {
  left: "rc3_stage_screen_left",
  center: "rc4_picture_center",
  right: "rc4_picture_right",
  open: "rc4_positions_door_open",
  ajar: "rc4_positions_door_ajar",
  "half open": "rc4_positions_door_ajar",
  closed: "rc4_positions_door_closed",
};

/** What a clip's text says otherwise than the approved positions, one sentence for each thing. */
function Found({ found, testId }: { found: Rc3ApprovedClipFinding[]; testId: string }) {
  const { t } = useLanguage();
  const value = (said?: string | null) => (said && VALUES[said] ? t(VALUES[said]) : "");
  const lines = [
    ...new Set(
      found.map((f) =>
        interpolate(t(FOUND[f.code] ?? "rc4_picture_found_other"), {
          who: f.whoName || (f.code === "person_not_in_it" && f.told) || t("rc4_picture_somebody"),
          door: f.doorName || t("rc4_picture_door"),
          approved: value(f.approved),
          told: value(f.told),
        })
      )
    ),
  ];
  return (
    <ul className="list-disc space-y-0.5 pl-4" data-testid={testId}>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

/** Why this clip cannot be made yet: its own picture, or that of the shot it goes straight on from, is not ready. */
export function ClipWaitsForPicture({ shotId, waitsFor, onGoStoryboard }: { shotId: string; waitsFor: string[]; onGoStoryboard?: () => void }) {
  const { t } = useLanguage();
  if (waitsFor.length === 0) return null;
  const others = waitsFor.filter((id) => id !== shotId);
  return (
    <div className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-ink" data-testid={`clip-waits-${shotId}`}>
      {waitsFor.includes(shotId) && <p>{t("rc4_clip_waits_own")}</p>}
      {others.map((id) => (
        <p key={id}>{interpolate(t("rc4_clip_waits_before"), { shot: shotLabel(t, id) })}</p>
      ))}
      {onGoStoryboard && (
        <Button variant="outline" size="sm" onClick={onGoStoryboard}>
          {t("rc4_clip_waits_go")}
        </Button>
      )}
    </div>
  );
}

/** What stopped a clip before it was paid for. */
export function ApprovedClipHeld({ found, shotId }: { found: Rc3ApprovedClipFinding[] | null | undefined; shotId: string }) {
  const held = (found ?? []).filter((f) => f.hold);
  return held.length > 0 ? (
    <div className="text-left text-sm text-ink">
      <Found found={held} testId={`clip-approved-found-${shotId}`} />
    </div>
  ) : null;
}

/** An instruction that says otherwise than the approved positions. It is told; what somebody wrote themselves is never written over. */
export function ClipTextWarning({ found, edited, shotId }: { found: Rc3ApprovedClipFinding[] | null | undefined; edited: boolean; shotId: string }) {
  const { t } = useLanguage();
  if (!found?.length) return null;
  return (
    <div className="space-y-1 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-ink" data-testid={`clip-text-warning-${shotId}`}>
      <p>{t(edited ? "rc4_clip_text_warning" : "rc4_clip_text_warning_ai")}</p>
      <Found found={found} testId={`clip-text-found-${shotId}`} />
    </div>
  );
}
