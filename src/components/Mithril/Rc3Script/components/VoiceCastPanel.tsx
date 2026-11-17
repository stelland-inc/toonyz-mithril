"use client";

import { useEffect, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { TTS_VOICES } from "@/utils/voiceAssignment";
import {
  setRc3CastVoice,
  subscribeToRc3VoiceCast,
  type Rc3CastVoice,
} from "../../services/firestore/rc3VoiceCast";

/**
 * Batch 11: the voice each character speaks with, for the whole series. Rows appear once the
 * backend has cast a character (series voices gate); the PD can pick another voice, which every
 * later clip uses. Renders nothing while no character is cast.
 */
export function VoiceCastPanel({
  projectId,
  seriesId,
  approver,
}: {
  projectId: string;
  seriesId: string | null;
  approver: { id: string; name: string } | null;
}) {
  const { t } = useLanguage();
  const [cast, setCast] = useState<Rc3CastVoice[]>([]);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCast([]);
    return subscribeToRc3VoiceCast(projectId, seriesId, setCast);
  }, [projectId, seriesId]);

  if (cast.length === 0) return null;

  const pick = async (entry: Rc3CastVoice, voiceId: string) => {
    if (!approver || voiceId === entry.voiceId) return;
    setSaving(entry.identity);
    setError(null);
    try {
      await setRc3CastVoice(projectId, seriesId, entry.identity, voiceId, approver.name);
    } catch (err) {
      console.error("Failed to save the voice:", err);
      setError(interpolate(t("rc3_voice_cast_save_failed"), { name: entry.identity }));
    } finally {
      setSaving(null);
    }
  };

  return (
    <details className="rounded-lg border p-4 border-line" data-testid="voice-cast">
      <summary className="cursor-pointer text-sm font-bold text-ink-muted">
        {t(seriesId ? "rc3_voice_cast_title_series" : "rc3_voice_cast_title")}
      </summary>
      <ul className="mt-2 space-y-1 text-sm">
        {cast.map((entry) => {
          const voices = TTS_VOICES.filter((v) => !entry.gender || !v.gender || v.gender === entry.gender);
          const known = voices.some((v) => v.id === entry.voiceId);
          return (
            <li key={entry.key} className="flex flex-wrap items-center gap-2">
              <span className="min-w-[8rem] font-medium text-ink">{entry.identity}</span>
              <select
                aria-label={entry.identity}
                data-testid={`voice-cast-${entry.identity}`}
                className="rounded border px-2 py-1 text-sm border-line-strong bg-surface-raised"
                value={entry.voiceId}
                disabled={!approver || saving === entry.identity}
                onChange={(e) => void pick(entry, e.target.value)}
              >
                {!known && <option value={entry.voiceId}>{entry.voiceId}</option>}
                {voices.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
              {entry.overriddenBy && (
                <span className="text-xs text-ink-muted">
                  {interpolate(t("rc3_voice_cast_picked_by"), { name: entry.overriddenBy })}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-xs text-ink-muted">{t("rc3_voice_cast_note")}</p>
      {error && <p className="mt-1 text-xs text-status-failed">{error}</p>}
    </details>
  );
}
