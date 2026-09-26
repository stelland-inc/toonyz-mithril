"use client";

import { useCallback, useState, useEffect, useRef } from 'react';
import { useMithril } from '../../MithrilContext';
import {
  buildVoiceMap,
  TTS_VOICES,
  type TtsVoice,
} from '@/utils/voiceAssignment';
import {
  getVoiceConfig,
  saveVoiceConfig,
} from '../../services/firestore/voiceConfig';
import { getCharacters } from '../../services/firestore/characterSheet';
import { getVideoClips } from '../../services/firestore';
import {
  getWebnovelTrailerClips,
  type WebnovelTrailerClipDocument,
} from '../../services/firestore/webnovelTrailer';
import {
  subscribeToProjectJobs,
  type JobQueueDocument,
  type JobStatus,
} from '../../services/firestore/jobQueue';
import { matchSfx } from '@/utils/sfxMatcher';
import { SFX_CATALOG } from '@/constants/sfxCatalog';
import type {
  CharacterVoiceAssignment,
  ClipDocument,
  DialogueLanguage,
  SfxEntry,
  CharacterDocument,
  VideoClipDocument,
} from '../../services/firestore/types';

export type AudioExportPhase = 'idle' | 'submitting' | 'running' | 'done' | 'error';

// Lives in firestore/types.ts now that it is persisted on ProjectVoiceConfig
// and read by the WebnovelTrailer auto-embed; re-exported for existing callers.
export type { DialogueLanguage } from '../../services/firestore/types';

export interface AudioExportClipInfo {
  sceneIndex: number;
  clipIndex: number;
  clipKey: string;
  videoS3FileName: string | null;
  /** Dialogue text for the selected language — already resolved, may be empty. */
  dialogue: string;
  sfxCue: string;
  sfxEntry: SfxEntry | null;
  sfxLabel: string | null;
  voiceId: string;
}

export interface AudioExportUpdate {
  jobId: string;
  phase: AudioExportPhase;
  progress: number;
  audioExportUrl: string | null;
  error: string | null;
}

export interface UseAudioExport {
  phase: AudioExportPhase;
  progress: number;
  error: string | null;
  audioExportUrl: string | null;
  voiceAssignments: CharacterVoiceAssignment[];
  updateVoiceAssignment: (characterId: string, voiceId: TtsVoice) => void;
  hasDialogue: boolean;
  dialogueLanguage: DialogueLanguage;
  setDialogueLanguage: (language: DialogueLanguage) => void;
  /** Clip counts per language, so the picker can show what actually has text. */
  dialogueAvailability: Record<DialogueLanguage, number>;
  buildClipList: () => AudioExportClipInfo[];
  sfxOverrides: Map<string, SfxEntry | null>;
  overrideSfx: (clipKey: string, entry: SfxEntry | null) => void;
  exportWithAudio: () => Promise<void>;
  cancelExport: () => Promise<void>;
  pendingUpdates: AudioExportUpdate[];
  clearPendingUpdates: () => void;
  TTS_VOICES: typeof TTS_VOICES;
}

function isTerminalStatus(status: JobStatus): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

function mapJobToUpdate(job: JobQueueDocument): AudioExportUpdate {
  let phase: AudioExportPhase;
  switch (job.status) {
    case 'completed':
      phase = 'done';
      break;
    case 'failed':
    case 'cancelled':
      phase = 'error';
      break;
    default:
      phase = 'running';
  }

  return {
    jobId: job.id,
    phase,
    // Job docs carry fractional progress (0.0-1.0); the UI renders a percentage.
    progress: Math.round((job.progress ?? 0) * 100),
    audioExportUrl: job.audio_export_url ?? null,
    error:
      job.status === 'cancelled'
        ? 'Export cancelled'
        : (job.error_message ?? null),
  };
}

export function useAudioExport(): UseAudioExport {
  const { storyboardGenerator, currentProjectId } = useMithril();

  const [phase, setPhase] = useState<AudioExportPhase>('idle');
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [audioExportUrl, setAudioExportUrl] = useState<string | null>(null);
  const [voiceAssignments, setVoiceAssignments] = useState<
    CharacterVoiceAssignment[]
  >([]);
  const [sfxOverrides, setSfxOverrides] = useState<
    Map<string, SfxEntry | null>
  >(new Map());
  // Defaults to 'en' so existing projects export exactly as they did before;
  // hydrated from the project's saved voice config below when one exists.
  const [dialogueLanguage, setDialogueLanguageState] =
    useState<DialogueLanguage>('en');

  // Cache loaded video clips to avoid re-fetching in buildClipList
  const videoClipsRef = useRef<VideoClipDocument[]>([]);
  const trailerClipsRef = useRef<WebnovelTrailerClipDocument[]>([]);
  // Gates pendingUpdates: the initial Firestore snapshot fires before the
  // saved clips have loaded.
  const [clipsLoaded, setClipsLoaded] = useState(false);

  const activeJobIdRef = useRef<string | null>(null);
  const initialSnapshotRef = useRef(true);
  const processedJobIdsRef = useRef<Set<string>>(new Set());
  const [pendingUpdates, setPendingUpdates] = useState<AudioExportUpdate[]>([]);

  const clearPendingUpdates = useCallback(() => {
    setPendingUpdates([]);
  }, []);

  const applyUpdate = useCallback((update: AudioExportUpdate) => {
    activeJobIdRef.current = update.jobId;
    setPhase(update.phase);
    setProgress(update.progress);
    setAudioExportUrl(update.audioExportUrl);
    setError(update.error);
  }, []);

  // Load voice config and characters when project changes
  useEffect(() => {
    if (!currentProjectId) return;

    let cancelled = false;

    void (async () => {
      try {
        const [savedConfig, chars] = await Promise.all([
          getVoiceConfig(currentProjectId),
          getCharacters(currentProjectId),
        ]);

        if (cancelled) return;

        if (savedConfig?.dialogueLanguage) {
          setDialogueLanguageState(savedConfig.dialogueLanguage);
        }

        if (savedConfig?.voiceAssignments?.length) {
          setVoiceAssignments(savedConfig.voiceAssignments);
        } else if (chars.length > 0) {
          const built = buildVoiceMap(
            chars.map((c: CharacterDocument) => ({
              id: c.id,
              name: c.name,
              voiceId: c.voiceId,
            }))
          );
          setVoiceAssignments(built);
        }
      } catch {
        // Non-fatal: voice assignments default to empty
      }
    })();

    // Pre-load both video sources. Videos live in two different collections
    // depending on which stage produced them: the storyboard VideoGenerator
    // writes storyboard/video/clips, WebnovelTrailer writes
    // webnovelTrailer/data/clips. Export has to see either.
    void (async () => {
      try {
        const [storyboardClips, trailerClips] = await Promise.all([
          getVideoClips(currentProjectId).catch(() => []),
          getWebnovelTrailerClips(currentProjectId).catch(() => []),
        ]);
        if (!cancelled) {
          videoClipsRef.current = storyboardClips;
          trailerClipsRef.current = trailerClips;
        }
      } catch {
        // Non-fatal
      } finally {
        if (!cancelled) setClipsLoaded(true);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

  // Reset orchestrator state when the project changes
  useEffect(() => {
    initialSnapshotRef.current = true;
    processedJobIdsRef.current = new Set();
    activeJobIdRef.current = null;
    setPendingUpdates([]);
    setClipsLoaded(false);
    setPhase('idle');
    setProgress(0);
    setError(null);
    setAudioExportUrl(null);
  }, [currentProjectId]);

  // Subscribe to this project's audio_export jobs
  useEffect(() => {
    if (!currentProjectId) return;

    const unsubscribe = subscribeToProjectJobs(
      currentProjectId,
      (allJobs: JobQueueDocument[]) => {
        const jobs = allJobs.filter((job) => job.type === 'audio_export');
        if (jobs.length === 0) return;

        if (initialSnapshotRef.current) {
          initialSnapshotRef.current = false;

          // One job doc per export click, so the newest one owns the UI.
          const latest = jobs.reduce((newest, job) =>
            job.created_at > newest.created_at ? job : newest
          );

          // Re-track the job whether it is still running (navigation cleared
          // the in-memory ref) or finished while the step was unmounted.
          activeJobIdRef.current = latest.id;
          if (isTerminalStatus(latest.status)) {
            processedJobIdsRef.current.add(latest.id);
          }
          setPendingUpdates([mapJobToUpdate(latest)]);
          return;
        }

        jobs.forEach((job) => {
          if (!job.id) return;
          if (job.id !== activeJobIdRef.current) return;
          if (processedJobIdsRef.current.has(job.id)) return;

          applyUpdate(mapJobToUpdate(job));

          if (isTerminalStatus(job.status)) {
            processedJobIdsRef.current.add(job.id);
          }
        });
      }
    );

    return unsubscribe;
  }, [currentProjectId, applyUpdate]);

  // Apply queued initial-snapshot updates once local data is ready
  useEffect(() => {
    if (!clipsLoaded || pendingUpdates.length === 0) return;
    pendingUpdates.forEach(applyUpdate);
    setPendingUpdates([]);
  }, [clipsLoaded, pendingUpdates, applyUpdate]);

  function updateVoiceAssignment(characterId: string, voiceId: TtsVoice) {
    setVoiceAssignments((prev) => {
      const updated = prev.map((a) =>
        a.characterId === characterId ? { ...a, voiceId } : a
      );
      if (currentProjectId) {
        void saveVoiceConfig(currentProjectId, {
          voiceAssignments: updated,
          narratorVoiceId: TTS_VOICES[0].id,
          ttsProvider: 'elevenlabs',
          dialogueLanguage,
        });
      }
      return updated;
    });
  }

  // Persisted, not just local state: the #801 auto-embed reads this same field
  // off the voice config, so a picker change has to reach it.
  function setDialogueLanguage(language: DialogueLanguage) {
    setDialogueLanguageState(language);
    if (currentProjectId) {
      void saveVoiceConfig(currentProjectId, {
        voiceAssignments,
        narratorVoiceId: TTS_VOICES[0].id,
        ttsProvider: 'elevenlabs',
        dialogueLanguage: language,
      });
    }
  }

  function overrideSfx(clipKey: string, entry: SfxEntry | null) {
    setSfxOverrides((prev) => new Map(prev).set(clipKey, entry));
  }

  function buildClipList(): AudioExportClipInfo[] {
    const scenes = storyboardGenerator.scenes ?? [];
    const savedClips = videoClipsRef.current;
    const trailerClips = trailerClipsRef.current;

    return scenes.flatMap((scene, sceneIndex) =>
      (scene.clips ?? []).map((clip, clipIndex) => {
        const clipKey = `${sceneIndex}_${clipIndex}`;
        const sfxCue = clip.sfxEn ?? '';
        const autoSfx = matchSfx(sfxCue, SFX_CATALOG);
        const sfxEntry = sfxOverrides.has(clipKey)
          ? (sfxOverrides.get(clipKey) ?? null)
          : autoSfx;

        // Find saved video clip for this scene/clip index. Storyboard clips win
        // when both exist; WebnovelTrailer clips keep one video per A/B/C/D
        // variant, so read the selected one.
        const savedClip = savedClips.find(
          (c) => c.sceneIndex === sceneIndex && c.clipIndex === clipIndex
        );
        const trailerClip = trailerClips.find(
          (c) => c.sceneIndex === sceneIndex && c.clipIndex === clipIndex
        );
        const variant = trailerClip?.selectedVariant ?? 'A';
        const trailerS3FileName =
          (trailerClip?.[`s3FileName${variant}` as keyof WebnovelTrailerClipDocument] as
            | string
            | null
            | undefined) ??
          trailerClip?.s3FileName ??
          null;
        const videoS3FileName = savedClip?.s3FileName ?? trailerS3FileName;

        // Determine speaker voice — ClipDocument has characterInfo (e.g. "AREL=Protagonist's son"),
        // so we do a best-effort name match against voiceAssignments.
        const characterInfo: string = (clip as ClipDocument & { characterInfo?: string }).characterInfo ?? '';
        const firstCharId = characterInfo.split('=')[0]?.trim() ?? '';
        const speakerAssignment = firstCharId
          ? (voiceAssignments.find(
              (a) =>
                a.characterId === firstCharId ||
                a.characterName === firstCharId
            ) ?? null)
          : null;
        const defaultVoice = speakerAssignment?.voiceId ?? voiceAssignments[0]?.voiceId ?? TTS_VOICES[0].id;

        // ClipDocument keeps the authored Korean in `dialogue`, the translation in
        // `dialogueEn`, and the same pair for the off-screen `narration` channel
        // (app/prompts/storyboard.py, field 7-1) that a clip with no in-scene speech
        // is filed under.
        //
        // Resolution order matches WebnovelTrailer's resolveDialogueAndVoice exactly,
        // so the manual export and the auto-embed voice the same clips with the same
        // text: selected language first, then the other column. Reading only the
        // selected column left a Korean-authored project that was never translated
        // exporting nothing, and narration clips silent whatever the language.
        // Dialogue outranks narration throughout — in-scene speech should be spoken,
        // not narrated over.
        const ko = dialogueLanguage === 'ko';
        const clipText = clip as ClipDocument & { narration?: string; narrationEn?: string };
        const dialogue =
          [
            ko ? clip.dialogue : clip.dialogueEn,
            ko ? clip.dialogueEn : clip.dialogue,
            ko ? clipText.narration : clipText.narrationEn,
            ko ? clipText.narrationEn : clipText.narration,
          ].find((candidate) => (candidate ?? '').trim()) ?? '';

        return {
          sceneIndex,
          clipIndex,
          clipKey,
          videoS3FileName,
          dialogue,
          sfxCue,
          sfxEntry,
          sfxLabel: sfxEntry?.label ?? null,
          voiceId: defaultVoice,
        };
      })
    );
  }

  const hasDialogue = buildClipList().some(
    (c) => c.dialogue.trim().length > 0
  );

  const dialogueAvailability = (
    storyboardGenerator.scenes ?? []
  ).reduce<Record<DialogueLanguage, number>>(
    (acc, scene) => {
      (scene.clips ?? []).forEach((clip) => {
        // Counts what the picker can actually voice, narration included — a
        // project whose lines are all narration would otherwise report 0 for both
        // languages and disable every language button.
        const n = clip as ClipDocument & { narration?: string; narrationEn?: string };
        if ((clip.dialogueEn ?? '').trim() || (n.narrationEn ?? '').trim()) acc.en += 1;
        if ((clip.dialogue ?? '').trim() || (n.narration ?? '').trim()) acc.ko += 1;
      });
      return acc;
    },
    { en: 0, ko: 0 }
  );

  async function exportWithAudio() {
    if (!currentProjectId) return;

    setPhase('submitting');
    setProgress(0);
    setError(null);
    setAudioExportUrl(null);

    try {
      // Refresh video clips before export
      const [freshClips, freshTrailerClips] = await Promise.all([
        getVideoClips(currentProjectId).catch(() => []),
        getWebnovelTrailerClips(currentProjectId).catch(() => []),
      ]);
      videoClipsRef.current = freshClips;
      trailerClipsRef.current = freshTrailerClips;

      const exportableClips = buildClipList().filter((c) => c.videoS3FileName);

      if (exportableClips.length === 0) {
        throw new Error(
          'No completed video clips found. Generate videos first.'
        );
      }

      const res = await fetch('/api/audio-export/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: currentProjectId,
          clips: exportableClips.map((c) => ({
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
            videoS3FileName: c.videoS3FileName,
            dialogue: c.dialogue,
            sfxS3Key: c.sfxEntry?.s3Key,
            voiceId: c.voiceId,
          })),
          dialogueLanguage,
        }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || 'Failed to submit audio export job');
      }

      activeJobIdRef.current = data.jobId;
      setPhase('running');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Export failed');
      setPhase('error');
    }
  }

  async function cancelExport() {
    const jobId = activeJobIdRef.current;
    if (!jobId) return;

    const res = await fetch('/api/audio-export/orchestrator/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jobId }),
    });

    if (!res.ok) {
      const data = await res.json();
      throw new Error(data.error || 'Failed to cancel audio export job');
    }
  }

  return {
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
    sfxOverrides,
    overrideSfx,
    exportWithAudio,
    cancelExport,
    pendingUpdates,
    clearPendingUpdates,
    TTS_VOICES,
  };
}
