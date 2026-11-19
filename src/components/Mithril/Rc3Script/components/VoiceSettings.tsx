"use client";

import { isRc3VoiceBibleEnabled, isRc3VoiceLanguageEnabled } from "@/lib/rc3/rc3VoiceBible";
import { PronunciationPanel } from "./PronunciationPanel";
import { VoiceBiblePanel } from "./VoiceBiblePanel";
import { VoiceCastPanel } from "./VoiceCastPanel";

/**
 * VS-7 (owner decision, 2026-11-19): a character's voice is set with its look, in the Character
 * step. The whole voice group moves here from the Video step: the Voice Bible (or, with it off, the
 * batch 11 cast panel) and the pronunciation lexicon. The Video step keeps only the voice gate.
 */
export function VoiceSettings({
  projectId,
  seriesId,
  approver,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
}) {
  return (
    <section className="space-y-4" data-testid="rc3-voice-settings">
      {isRc3VoiceBibleEnabled() ? (
        // Audio V1: the Voice Bible replaces the cast panel with its gate.
        <VoiceBiblePanel projectId={projectId} seriesId={seriesId} approver={approver} />
      ) : (
        // Batch 11: the series voice cast, once the backend has cast a character.
        <VoiceCastPanel projectId={projectId} seriesId={seriesId} approver={approver} />
      )}
      {isRc3VoiceLanguageEnabled() && (
        // Audio V3: how names and terms are pronounced, for the whole series.
        <PronunciationPanel projectId={projectId} seriesId={seriesId} approver={approver} />
      )}
    </section>
  );
}
