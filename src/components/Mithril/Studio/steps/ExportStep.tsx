"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Loader2,
  Download,
  CheckCircle2,
  Film,
  AlertTriangle,
  Mic,
  Volume2,
} from "lucide-react";
import type { GuidedStepProps } from "./types";
import { useMithril } from "../../MithrilContext";
import { getVideoClips } from "../../services/firestore";
import { useAudioExport } from "../hooks/useAudioExport";
import type {
  AudioExportClipInfo,
  AudioExportPhase,
  DialogueLanguage,
} from "../hooks/useAudioExport";
import { TTS_VOICES } from "@/utils/voiceAssignment";
import type { TtsVoice } from "@/utils/voiceAssignment";
import type { CharacterVoiceAssignment } from "../../services/firestore/types";

/**
 * Guided export step (terminal). Lists every completed video from the project's
 * saved clips and offers per-video download plus a "Download all (ZIP)" action
 * (mirrors VideoGeneratorOrchestrator.handleDownloadAll).
 *
 * This is the LAST step: the shell's Next is a disabled finish action, and this
 * step NEVER calls onNext(). No generation happens here — videos are produced in
 * the Video step.
 */

interface ExportClip {
  sceneIndex: number;
  clipIndex: number;
  sceneTitle: string;
  videoUrl: string;
  s3FileName: string | null;
}

export default function ExportStep(props: GuidedStepProps) {
  void props; // terminal step — never advances

  const { currentProjectId, isLoading: projectLoading } = useMithril();

  const {
    phase: audioPhase,
    progress: audioProgress,
    error: audioError,
    audioExportUrl,
    voiceAssignments,
    updateVoiceAssignment,
    hasDialogue,
    dialogueLanguage,
    setDialogueLanguage,
    dialogueAvailability,
    buildClipList,
    exportWithAudio,
  } = useAudioExport();

  const [loading, setLoading] = useState(true);
  const [clips, setClips] = useState<ExportClip[]>([]);
  const [zipping, setZipping] = useState(false);
  const [zipError, setZipError] = useState<string | null>(null);

  // Per-clip audio preview: cached by clipKey so revisiting the step
  // doesn't re-synthesize (and re-charge for) the same clip.
  const [previewUrls, setPreviewUrls] = useState<Map<string, string>>(
    new Map(),
  );
  const [previewLoading, setPreviewLoading] = useState<Set<string>>(
    new Set(),
  );
  const [previewErrors, setPreviewErrors] = useState<Map<string, string>>(
    new Map(),
  );

  const previewAudio = useCallback(
    async (
      clipKey: string,
      sceneIndex: number,
      clipIndex: number,
      text: string,
      voiceId: string,
    ) => {
      if (!currentProjectId) return;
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
        if (!res.ok) {
          throw new Error(await res.text());
        }
        const data = (await res.json()) as { audioUrl: string };
        setPreviewUrls((prev) => new Map(prev).set(clipKey, data.audioUrl));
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
    [currentProjectId],
  );

  // Load completed videos from the saved clip collection.
  useEffect(() => {
    if (projectLoading) return;
    const projectId = currentProjectId;
    if (!projectId) {
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const saved = await getVideoClips(projectId);
        const completed: ExportClip[] = saved
          .filter((c) => c.status === "completed" && c.videoRef)
          .map((c) => ({
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
            sceneTitle: c.sceneTitle || `Scene ${c.sceneIndex + 1}`,
            videoUrl: c.videoRef as string,
            s3FileName: c.s3FileName ?? null,
          }));
        if (!cancelled) setClips(completed);
      } catch {
        if (!cancelled) setClips([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [projectLoading, currentProjectId]);

  const downloadAll = useCallback(async () => {
    const zippable = clips.filter((c) => c.s3FileName);
    if (zippable.length === 0) return;

    setZipping(true);
    setZipError(null);
    try {
      const zipFileName = `videos_${Date.now()}.zip`;
      const response = await fetch("/api/video/zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          clips: zippable.map((c) => ({
            s3FileName: c.s3FileName,
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
          })),
          zipFileName,
        }),
      });
      if (!response.ok) {
        throw new Error("Failed to create ZIP");
      }

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = zipFileName;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      setZipError(
        err instanceof Error ? err.message : "Failed to download ZIP.",
      );
    } finally {
      setZipping(false);
    }
  }, [clips]);

  const completedCount = clips.length;
  const hasZippable = clips.some((c) => c.s3FileName);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 py-16 text-center m-6">
        <Loader2 className="animate-spin text-[#619CD1]" size={28} />
        <p className="text-sm text-gray-500 dark:text-gray-400">Loading…</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 p-6">
      {/* ── Summary ── */}
      {completedCount > 0 ? (
        <div className="flex flex-col gap-3 rounded-xl border border-[#619CD1]/40 bg-[#619CD1]/5 p-5">
          <div className="flex items-center gap-2 text-[#619CD1]">
            <CheckCircle2 size={20} />
            <h3 className="text-sm font-semibold">
              Your video is ready — {completedCount} clip
              {completedCount === 1 ? "" : "s"} generated
            </h3>
          </div>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Download individual clips below, or grab everything in one ZIP.
          </p>
          <div className="flex justify-start">
            <button
              type="button"
              onClick={() => void downloadAll()}
              disabled={zipping || !hasZippable}
              className="flex items-center gap-2 rounded-md bg-[#619CD1] px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-[#4A84BA] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {zipping ? (
                <>
                  <Loader2 className="animate-spin" size={16} /> Preparing ZIP…
                </>
              ) : (
                <>
                  <Download size={16} /> Download all (ZIP)
                </>
              )}
            </button>
          </div>
          {zipError && (
            <div className="flex items-center gap-2 text-xs text-red-400">
              <AlertTriangle size={14} /> {zipError}
            </div>
          )}
        </div>
      ) : (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle size={16} className="shrink-0" />
          <span>
            No finished videos yet — return to the Video step to generate them.
          </span>
        </div>
      )}

      {/* ── Per-video grid ── */}
      {completedCount > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {clips.map((clip) => {
            const clipKey = `${clip.sceneIndex}_${clip.clipIndex}`;
            const dialogueInfo = buildClipList().find(
              (c) =>
                c.sceneIndex === clip.sceneIndex &&
                c.clipIndex === clip.clipIndex,
            );
            const dialogueText = dialogueInfo?.dialogue?.trim() ?? "";
            const isPreviewLoading = previewLoading.has(clipKey);
            const previewUrl = previewUrls.get(clipKey);
            const previewError = previewErrors.get(clipKey);

            return (
              <div
                key={`${clip.sceneIndex}-${clip.clipIndex}`}
                className="flex flex-col gap-2 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-950 p-3"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-medium text-gray-700 dark:text-gray-300">
                    {clip.sceneTitle} · Cut {clip.clipIndex + 1}
                  </span>
                  <Film size={14} className="shrink-0 text-gray-400" />
                </div>
                <div className="aspect-video w-full overflow-hidden rounded-lg bg-gray-200 dark:bg-gray-800">
                  <video
                    controls
                    src={clip.videoUrl}
                    className="h-full w-full object-cover"
                  />
                </div>
                <a
                  href={clip.videoUrl}
                  download={`scene_${clip.sceneIndex + 1}_clip_${
                    clip.clipIndex + 1
                  }.mp4`}
                  className="flex items-center justify-center gap-1.5 rounded-md border border-gray-300 px-2 py-1.5 text-xs font-medium text-gray-600 transition-colors hover:bg-gray-100 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-gray-800"
                >
                  <Download size={13} /> Download
                </a>
                {dialogueText && (
                  <>
                    <button
                      type="button"
                      onClick={() =>
                        void previewAudio(
                          clipKey,
                          clip.sceneIndex,
                          clip.clipIndex,
                          dialogueText,
                          dialogueInfo?.voiceId ?? "",
                        )
                      }
                      disabled={isPreviewLoading}
                      className="flex items-center justify-center gap-1.5 rounded-md border border-indigo-300 px-2 py-1.5 text-xs font-medium text-indigo-600 transition-colors hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-indigo-800 dark:text-indigo-300 dark:hover:bg-indigo-950/40"
                    >
                      {isPreviewLoading ? (
                        <>
                          <Loader2 className="animate-spin" size={13} />{" "}
                          Synthesising…
                        </>
                      ) : (
                        <>
                          <Mic size={13} />{" "}
                          {previewUrl ? "Re-preview audio" : "Preview audio"}
                        </>
                      )}
                    </button>
                    {previewUrl && (
                      <audio controls src={previewUrl} className="w-full" />
                    )}
                    {previewError && (
                      <span className="text-xs text-red-400">
                        {previewError}
                      </span>
                    )}
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* ── Audio Export (Dialogue Voice + SFX) — hidden for now ── */}
      {false && (
        <AudioExportSection
          voiceAssignments={voiceAssignments}
          updateVoiceAssignment={updateVoiceAssignment}
          hasDialogue={hasDialogue}
          dialogueLanguage={dialogueLanguage}
          setDialogueLanguage={setDialogueLanguage}
          dialogueAvailability={dialogueAvailability}
          buildClipList={buildClipList}
          audioPhase={audioPhase}
          audioProgress={audioProgress}
          audioError={audioError}
          audioExportUrl={audioExportUrl}
          onExport={() => void exportWithAudio()}
        />
      )}
    </div>
  );
}

// ── Audio Export sub-component ────────────────────────────────────────────────

interface AudioExportSectionProps {
  voiceAssignments: CharacterVoiceAssignment[];
  updateVoiceAssignment: (characterId: string, voiceId: TtsVoice) => void;
  hasDialogue: boolean;
  dialogueLanguage: DialogueLanguage;
  setDialogueLanguage: (language: DialogueLanguage) => void;
  dialogueAvailability: Record<DialogueLanguage, number>;
  buildClipList: () => AudioExportClipInfo[];
  audioPhase: AudioExportPhase;
  audioProgress: number;
  audioError: string | null;
  audioExportUrl: string | null;
  onExport: () => void;
}

function AudioExportSection({
  voiceAssignments,
  updateVoiceAssignment,
  hasDialogue,
  dialogueLanguage,
  setDialogueLanguage,
  dialogueAvailability,
  buildClipList,
  audioPhase,
  audioProgress,
  audioError,
  audioExportUrl,
  onExport,
}: AudioExportSectionProps) {
  const clipList = buildClipList();
  const isRunning = audioPhase === "submitting" || audioPhase === "running";

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-indigo-200 dark:border-indigo-900 bg-indigo-50 dark:bg-indigo-950/30 p-5">
      {/* Header */}
      <div className="flex items-center gap-2 text-indigo-600 dark:text-indigo-400">
        <Mic size={18} />
        <h3 className="text-sm font-semibold">Export with Dialogue Audio</h3>
      </div>

      <p className="text-xs text-gray-500 dark:text-gray-400">
        Generates TTS narration for each clip&apos;s dialogue and muxes it into
        the video. Requires an ElevenLabs API key (uses the same key as video
        generation).
      </p>

      {/* Dialogue language */}
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-xs font-medium text-gray-600 dark:text-gray-300">
          Dialogue language
        </span>
        <div className="flex overflow-hidden rounded-md border border-gray-300 dark:border-gray-600">
          {(
            [
              { value: "en", label: "English" },
              // Language endonym — shown in its own script regardless of the
              // active UI locale, so it is not translated copy.
              // eslint-disable-next-line mithril/no-raw-hangul
              { value: "ko", label: "한국어" },
            ] as const
          ).map((option) => {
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

      {/* Voice assignments */}
      {voiceAssignments.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-300">
            Character voice assignments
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
                      e.target.value as TtsVoice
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

      {/* Per-clip SFX matches */}
      {clipList.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-medium text-gray-600 dark:text-gray-300 flex items-center gap-1.5">
            <Volume2 size={13} />
            SFX auto-matches
          </p>
          <div className="max-h-40 overflow-y-auto flex flex-col gap-1">
            {clipList.map((c) => (
              <div
                key={c.clipKey}
                className="flex items-center gap-2 rounded px-2 py-1 bg-white/60 dark:bg-gray-900/50 text-xs"
              >
                <span className="text-gray-500 dark:text-gray-400 shrink-0">
                  S{c.sceneIndex + 1}·C{c.clipIndex + 1}
                </span>
                {c.sfxCue ? (
                  <>
                    <span className="flex-1 truncate text-gray-600 dark:text-gray-300 italic">
                      &ldquo;{c.sfxCue}&rdquo;
                    </span>
                    <span
                      className={
                        c.sfxLabel
                          ? "text-green-600 dark:text-green-400 shrink-0"
                          : "text-gray-400 shrink-0"
                      }
                    >
                      {c.sfxLabel ?? "No match"}
                    </span>
                  </>
                ) : (
                  <span className="text-gray-400 italic">No SFX cue</span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Progress indicator */}
      {isRunning && (
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-2 text-xs text-indigo-500 dark:text-indigo-300">
            <Loader2 size={14} className="animate-spin" />
            {audioPhase === "submitting"
              ? "Submitting export job…"
              : `Building audio export… ${audioProgress}%`}
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-indigo-100 dark:bg-indigo-900/50">
            <div
              className="h-full rounded-full bg-indigo-500 transition-all"
              style={{ width: `${Math.min(100, Math.max(0, audioProgress))}%` }}
            />
          </div>
        </div>
      )}

      {audioPhase === "done" && audioExportUrl && (
        <a
          href={audioExportUrl}
          download
          className="flex items-center gap-2 text-xs text-green-500 dark:text-green-400 hover:underline"
        >
          <CheckCircle2 size={14} />
          Audio export ready — download ZIP
        </a>
      )}

      {audioPhase === "error" && audioError && (
        <div className="flex items-center gap-2 text-xs text-red-400">
          <AlertTriangle size={14} />
          {audioError}
        </div>
      )}

      {/* Export button */}
      <div className="flex justify-start">
        <button
          type="button"
          onClick={onExport}
          disabled={!hasDialogue || isRunning}
          className="flex items-center gap-2 rounded-md bg-indigo-600 px-5 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isRunning ? (
            <>
              <Loader2 className="animate-spin" size={16} />
              {audioPhase === "submitting"
                ? "Submitting…"
                : `Exporting… ${audioProgress}%`}
            </>
          ) : (
            <>
              <Download size={16} /> Export with Audio (ZIP)
            </>
          )}
        </button>
        {!hasDialogue && (
          <p className="ml-3 self-center text-xs text-gray-400">
            No dialogue found in storyboard.
          </p>
        )}
      </div>
    </div>
  );
}
