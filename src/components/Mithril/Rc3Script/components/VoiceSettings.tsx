"use client";

import { isRc3VoiceBibleEnabled, isRc3VoiceLanguageEnabled } from "@/lib/rc3/rc3VoiceBible";
import type { Rc3VoiceProfile } from "../../services/firestore/rc3VoiceBible";
import { PronunciationPanel } from "./PronunciationPanel";
import { VoiceBiblePanel } from "./VoiceBiblePanel";
import { VoiceCastPanel } from "./VoiceCastPanel";

/**
 * VS-7 (owner decision, 2026-11-19): a character's voice is set with its look, in the Character
 * step; the Video step keeps only the voice gate.
 *
 * VC P-3 (2026-11-19): this is the "Series voices" section above the character list. It holds what
 * belongs to the whole series: making draft voices, the counts, pronunciation, and the profiles no
 * character card shows (`hidden` are the ones the cards show). With the Voice Bible off, the batch 11
 * cast panel, as before.
 */
export function VoiceSettings({
  projectId,
  seriesId,
  approver,
  profiles,
  hidden,
  runId = null,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
  profiles?: Rc3VoiceProfile[];
  hidden?: ReadonlySet<string>;
  /** CD-103: the run shown, so the drafts include the speakers its script adds to the glossary. */
  runId?: string | null;
}) {
  return (
    <section className="space-y-4" data-testid="rc3-voice-settings">
      {isRc3VoiceBibleEnabled() ? (
        // Audio V1: the Voice Bible replaces the cast panel with its gate.
        <VoiceBiblePanel
          projectId={projectId}
          seriesId={seriesId}
          approver={approver}
          profiles={profiles}
          hidden={hidden}
          runId={runId}
        />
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
