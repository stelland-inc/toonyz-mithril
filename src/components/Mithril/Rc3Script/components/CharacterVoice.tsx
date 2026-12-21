"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { Button } from "@/ui";
import { interpolate } from "@/lib/i18n";
import { mayNotFitAge, stageKey } from "@/lib/rc3/voiceStages";
import type { Rc3VoiceProfile } from "../../services/firestore/rc3VoiceBible";
import { ProfileRow, useVoiceBibleActions } from "./VoiceBiblePanel";

/**
 * VC (owner decisions P-1, P-2, 2026-11-19): a character card's own voice, the Voice Bible profile
 * its script variant speaks with. Approve, pick, design and details work as in the series panel.
 * When other cards show the same profile, it says which, since a change here changes them too.
 */
export function CharacterVoice({
  projectId,
  rowId,
  name,
  profile,
  sharedNames,
  approver,
  runId,
}: {
  projectId: string;
  rowId: string;
  /** Step 3 raw-ID follow-up (I1): the card's name as the page shows it, for the voice row. Absent: the stored name. */
  name?: string;
  profile: Rc3VoiceProfile | null;
  /** The other cards that show this profile (their display names). */
  sharedNames: string[];
  approver: { id: string; name: string } | null;
  /** The script shown: the draft voices also cover the speakers it adds. */
  runId?: string | null;
}) {
  const { t } = useLanguage();
  const { run, busy, error } = useVoiceBibleActions(projectId);

  return (
    <section className="space-y-2" data-testid={`character-voice-${rowId}`}>
      <h4 className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{t("rc3_voice_card_title")}</h4>
      {profile ? (
        <>
          <ul>
            <ProfileRow
              profile={profile}
              locked={!approver || busy !== null}
              run={run}
              stageLabel={profile.stage ? t(stageKey(profile.stage)) : undefined}
              ageMark={mayNotFitAge(profile)}
              name={name}
            />
          </ul>
          {sharedNames.length > 0 && (
            <p className="text-[12px] leading-snug text-ink-muted" data-testid={`character-voice-shared-${rowId}`}>
              {interpolate(t("rc3_voice_card_shared"), { names: sharedNames.join(", ") })}
            </p>
          )}
        </>
      ) : (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-line-strong px-3.5 py-3 text-small text-ink-muted"
          data-testid={`character-voice-none-${rowId}`}
        >
          {t("rc3_voice_card_none")}
          <Button
            size="sm"
            variant="secondary"
            disabled={!approver || busy !== null}
            loading={busy === "seed"}
            onClick={() => void run("seed", "seed", runId ? { runId } : {})}
          >
            {t("rc3_voice_card_make")}
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-small text-status-failed">
          {error}
        </p>
      )}
    </section>
  );
}
