"use client";

import { useEffect, useState } from "react";
import { AudioLines } from "lucide-react";
import { NativeSelect } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { VOICE_GROUP_KEYS } from "@/lib/rc3/voiceStages";
import { TTS_VOICES, retiredVoiceName } from "@/utils/voiceAssignment";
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
    <div data-testid="voice-cast">
      <Disclosure
        title={t(seriesId ? "rc3_voice_cast_title_series" : "rc3_voice_cast_title")}
        icon={AudioLines}
        bodyClassName="space-y-4 p-5"
      >
        {/* Each pick saves at once; the row shows who picked it. */}
        <ul className="-mx-2 space-y-1">
          {cast.map((entry) => {
            const voices = TTS_VOICES.filter((v) => !entry.gender || !v.gender || v.gender === entry.gender);
            const known = voices.some((v) => v.id === entry.voiceId);
            const retired = retiredVoiceName(entry.voiceId);
            return (
              <li
                key={entry.key}
                className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]"
              >
                <span className="min-w-[8rem] flex-1 truncate text-small font-medium text-ink">{entry.identity}</span>
                {entry.overriddenBy && (
                  <span className="text-[12px] text-ink-subtle">
                    {interpolate(t("rc3_voice_cast_picked_by"), { name: entry.overriddenBy })}
                  </span>
                )}
                <NativeSelect
                  size="sm"
                  aria-label={entry.identity}
                  data-testid={`voice-cast-${entry.identity}`}
                  wrapperClassName="w-full sm:w-56"
                  value={entry.voiceId}
                  disabled={!approver || saving === entry.identity}
                  onChange={(e) => void pick(entry, e.target.value)}
                >
                  {/* Step 3 raw-ID follow-up (I2): a voice not in the list by a word, never its ID; its value is unchanged. */}
                  {!known && (
                    <option value={entry.voiceId}>
                      {retired ? interpolate(t("rc3_voice_retired_option"), { name: retired }) : t("rc3_voice_unlisted")}
                    </option>
                  )}
                  {voices.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}{v.group ? ` · ${t(VOICE_GROUP_KEYS[v.group])}` : ""}
                    </option>
                  ))}
                </NativeSelect>
                {retired && (
                  <p className="w-full text-[12px] leading-snug text-status-draft" data-testid={`voice-cast-retired-${entry.identity}`}>
                    {t("rc3_voice_cast_retired_note")}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
        <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_voice_cast_note")}</p>
        {error && <p className="text-small text-status-failed">{error}</p>}
      </Disclosure>
    </div>
  );
}
