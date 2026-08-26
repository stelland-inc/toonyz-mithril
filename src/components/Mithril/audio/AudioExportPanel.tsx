"use client";

import { useCallback, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Loader2,
  Mic,
  Play,
} from "lucide-react";
import { useMithril } from "../MithrilContext";
import {
  useAudioExport,
  type DialogueLanguage,
} from "../Studio/hooks/useAudioExport";
import type { TtsVoice } from "@/utils/voiceAssignment";

// Exported so the WebnovelTrailer stage's inline toggle shows the same two
// options from one definition — the endonym and its lint exemption should
// not be duplicated per surface.
export const LANGUAGE_OPTIONS: { value: DialogueLanguage; label: string }[] = [
  { value: "en", label: "English" },
  // Language endonym — a language picker shows each language in its own script
  // regardless of the active UI locale, so this is not translated copy.
  // eslint-disable-next-line mithril/no-raw-hangul
  { value: "ko", label: "한국어" },
];

/**
 * Dialogue audio export, self-contained so it can mount on any stage that has
 * generated videos. Videos are read from both the storyboard VideoGenerator and
 * WebnovelTrailer collections, so this works from either page.
 */
export default function AudioExportPanel() {
  const { currentProjectId } = useMithril();
  const {
    phase,
    progress,
    error,
    audioExportUrl,
    voiceAssignments,
    updateVoiceAssignment,
    hasDialogue,
    dialogueLanguage,
    setDialogueLanguage,
    dialogueAvailability,
    buildClipList,
    exportWithAudio,
    TTS_VOICES,
  } = useAudioExport();

  const [previewUrls, setPreviewUrls] = useState<Map<string, string>>(new Map());
  const [previewLoading, setPreviewLoading] = useState<Set<string>>(new Set());
  const [previewErrors, setPreviewErrors] = useState<Map<string, string>>(
    new Map(),
  );

  const clipList = buildClipList();
  const exportable = clipList.filter(
    (c) => c.videoS3FileName && c.dialogue.trim(),
  );
  const isRunning = phase === "submitting" || phase === "running";

  const previewAudio = useCallback(
    async (
      clipKey: string,
      sceneIndex: number,
      clipIndex: number,
      text: string,
      voiceId: string,
    ) => {
      if (!currentProjectId) return;
      // Cache key includes the voice so switching voices re-synthesizes.
      const cacheKey = `${clipKey}_${voiceId}_${dialogueLanguage}`;
      if (previewUrls.has(cacheKey)) return;

      setPreviewLoading((prev) => new Set(prev).add(clipKey));
      setPreviewErrors((prev) => {
        const next = new Map(prev);
        next.delete(clipKey);
        return next;
      });
      try {
        const res = await fetch("/api/audio/tts/synthesize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            voiceId,
            projectId: currentProjectId,
            sceneIndex,
            clipIndex,
          }),
        });
        const data = (await res.json()) as { audioUrl?: string; error?: string };
        if (!res.ok) throw new Error(data.error || "Preview failed");
        setPreviewUrls((prev) =>
          new Map(prev).set(cacheKey, data.audioUrl ?? ""),
        );
      } catch (err) {
        setPreviewErrors((prev) =>
          new Map(prev).set(
            clipKey,
            err instanceof Error ? err.message : "Preview failed",
          ),
        );
      } finally {
        setPreviewLoading((prev) => {
          const next = new Set(prev);
          next.delete(clipKey);
          return next;
        });
      }
    },
    [currentProjectId, dialogueLanguage, previewUrls],
  );

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-4">
      <div className="flex items-center gap-2 text-indigo-600 dark:text-indigo-400">
        <Mic size={18} />
        <h3 className="text-sm font-semibold">Export with Dialogue Audio</h3>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Synthesizes each clip&apos;s dialogue with ElevenLabs, muxes it into the
        video, and returns a ZIP. Runs as a background job — you can leave this
        page.
      </p>

      {/* Dialogue language */}
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xs font-medium text-gray-600 dark:text-gray-300">
          Dialogue language
        </span>
        <div className="flex overflow-hidden rounded-md border border-gray-300 dark:border-gray-600">
          {LANGUAGE_OPTIONS.map((option) => {
            const count = dialogueAvailability[option.value];
            const isActive = dialogueLanguage === option.value;
            return (
              <button
                key={option.value}
                type="button"
                onClick={() => setDialogueLanguage(option.value)}
                disabled={count === 0}
                title={
                  count === 0
                    ? "No clips have dialogue in this language"
                    : `${count} clip${count === 1 ? "" : "s"} with dialogue`
                }
                className={`px-3 py-1.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
                  isActive
                    ? "bg-indigo-600 text-white"
                    : "bg-white text-gray-600 hover:bg-gray-100 dark:bg-gray-900 dark:text-gray-300 dark:hover:bg-gray-800"
                }`}
              >
                {option.label}
                <span className="ml-1.5 tabular-nums opacity-70">{count}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Character voices */}
      {voiceAssignments.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-300">
            Character voices
          </p>
          <div className="flex flex-col gap-1.5">
            {voiceAssignments.map((a) => (
              <div
                key={a.characterId}
                className="flex items-center gap-3 rounded-md border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2"
              >
                <span className="flex-1 truncate text-xs font-medium text-gray-700 dark:text-gray-300">
                  {a.characterName}
                </span>
                <select
                  value={a.voiceId}
                  onChange={(e) =>
                    updateVoiceAssignment(
                      a.characterId,
                      e.target.value as TtsVoice,
                    )
                  }
                  className="rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 px-2 py-1 text-xs text-gray-700 dark:text-gray-200 focus:outline-none focus:ring-1 focus:ring-indigo-400"
                >
                  {TTS_VOICES.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Per-clip preview */}
      {exportable.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-300">
            Clips with dialogue ({exportable.length})
          </p>
          <div className="flex max-h-56 flex-col gap-1 overflow-y-auto">
            {exportable.map((c) => {
              const cacheKey = `${c.clipKey}_${c.voiceId}_${dialogueLanguage}`;
              const url = previewUrls.get(cacheKey);
              const loading = previewLoading.has(c.clipKey);
              const err = previewErrors.get(c.clipKey);
              return (
                <div
                  key={c.clipKey}
                  className="flex flex-col gap-1 rounded bg-white/60 dark:bg-gray-900/50 px-2 py-1.5"
                >
                  <div className="flex items-center gap-2 text-xs">
                    <span className="shrink-0 text-gray-500 dark:text-gray-400">
                      S{c.sceneIndex + 1}·C{c.clipIndex + 1}
                    </span>
                    <span className="flex-1 truncate text-gray-600 dark:text-gray-300">
                      {c.dialogue}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        void previewAudio(
                          c.clipKey,
                          c.sceneIndex,
                          c.clipIndex,
                          c.dialogue,
                          c.voiceId,
                        )
                      }
                      disabled={loading}
                      className="flex shrink-0 items-center gap-1 rounded border border-gray-300 px-1.5 py-0.5 text-[11px] text-gray-600 transition-colors hover:bg-gray-100 disabled:opacity-50 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
                    >
                      {loading ? (
                        <Loader2 size={11} className="animate-spin" />
                      ) : (
                        <Play size={11} />
                      )}
                      Preview
                    </button>
                  </div>
                  {url && (
                    <audio controls src={url} className="h-7 w-full" />
                  )}
                  {err && <p className="text-[11px] text-red-400">{err}</p>}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Progress */}
      {isRunning && (
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-2 text-xs text-indigo-500 dark:text-indigo-300">
            <Loader2 size={14} className="animate-spin" />
            {phase === "submitting"
              ? "Submitting export job…"
              : `Building audio export… ${progress}%`}
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-indigo-100 dark:bg-indigo-900/50">
            <div
              className="h-full rounded-full bg-indigo-500 transition-all"
              style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
            />
          </div>
        </div>
      )}

      {phase === "done" && audioExportUrl && (
        <a
          href={audioExportUrl}
          download
          className="flex items-center gap-2 text-xs text-green-500 dark:text-green-400 hover:underline"
        >
          <CheckCircle2 size={14} />
          Audio export ready — download ZIP
        </a>
      )}

      {phase === "error" && error && (
        <div className="flex items-center gap-2 text-xs text-red-400">
          <AlertTriangle size={14} />
          {error}
        </div>
      )}

      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => void exportWithAudio()}
          disabled={exportable.length === 0 || isRunning}
          className="flex items-center gap-2 rounded-md bg-indigo-600 px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isRunning ? (
            <>
              <Loader2 className="animate-spin" size={16} />
              {phase === "submitting" ? "Submitting…" : `Exporting… ${progress}%`}
            </>
          ) : (
            <>
              <Download size={16} /> Export with Audio (ZIP)
            </>
          )}
        </button>
        {exportable.length === 0 && (
          <p className="text-xs text-gray-400">
            {hasDialogue
              ? "Dialogue found, but no generated videos to mux it into yet."
              : "No dialogue in the selected language."}
          </p>
        )}
      </div>
    </div>
  );
}
