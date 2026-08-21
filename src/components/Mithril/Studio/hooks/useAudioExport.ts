"use client";

import { useState, useEffect, useRef } from 'react';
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
import { matchSfx } from '@/utils/sfxMatcher';
import { SFX_CATALOG } from '@/constants/sfxCatalog';
import type {
  CharacterVoiceAssignment,
  ClipDocument,
  SfxEntry,
  CharacterDocument,
  VideoClipDocument,
} from '../../services/firestore/types';

export type AudioExportPhase = 'idle' | 'synthesizing' | 'muxing' | 'done' | 'error';

export interface AudioExportClipInfo {
  sceneIndex: number;
  clipIndex: number;
  clipKey: string;
  videoS3FileName: string | null;
  dialogueEn: string;
  sfxCue: string;
  sfxEntry: SfxEntry | null;
  sfxLabel: string | null;
  voiceId: string;
}

export interface UseAudioExport {
  phase: AudioExportPhase;
  progress: number;
  error: string | null;
  voiceAssignments: CharacterVoiceAssignment[];
  updateVoiceAssignment: (characterId: string, voiceId: TtsVoice) => void;
  hasDialogue: boolean;
  buildClipList: () => AudioExportClipInfo[];
  sfxOverrides: Map<string, SfxEntry | null>;
  overrideSfx: (clipKey: string, entry: SfxEntry | null) => void;
  exportWithAudio: () => Promise<void>;
  TTS_VOICES: typeof TTS_VOICES;
}

export function useAudioExport(): UseAudioExport {
  const { storyboardGenerator, currentProjectId } = useMithril();

  const [phase, setPhase] = useState<AudioExportPhase>('idle');
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [voiceAssignments, setVoiceAssignments] = useState<
    CharacterVoiceAssignment[]
  >([]);
  const [sfxOverrides, setSfxOverrides] = useState<
    Map<string, SfxEntry | null>
  >(new Map());

  // Cache loaded video clips to avoid re-fetching in buildClipList
  const videoClipsRef = useRef<VideoClipDocument[]>([]);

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

        if (savedConfig?.voiceAssignments?.length) {
          setVoiceAssignments(savedConfig.voiceAssignments);
        } else if (chars.length > 0) {
          const built = buildVoiceMap(
            chars.map((c: CharacterDocument) => ({
              id: c.id,
              name: c.name,
            }))
          );
          setVoiceAssignments(built);
        }
      } catch {
        // Non-fatal: voice assignments default to empty
      }
    })();

    // Also pre-load saved video clips
    void (async () => {
      try {
        const clips = await getVideoClips(currentProjectId);
        if (!cancelled) {
          videoClipsRef.current = clips;
        }
      } catch {
        // Non-fatal
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [currentProjectId]);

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
        });
      }
      return updated;
    });
  }

  function overrideSfx(clipKey: string, entry: SfxEntry | null) {
    setSfxOverrides((prev) => new Map(prev).set(clipKey, entry));
  }

  function buildClipList(): AudioExportClipInfo[] {
    const scenes = storyboardGenerator.scenes ?? [];
    const savedClips = videoClipsRef.current;

    return scenes.flatMap((scene, sceneIndex) =>
      (scene.clips ?? []).map((clip, clipIndex) => {
        const clipKey = `${sceneIndex}_${clipIndex}`;
        const sfxCue = clip.sfxEn ?? '';
        const autoSfx = matchSfx(sfxCue, SFX_CATALOG);
        const sfxEntry = sfxOverrides.has(clipKey)
          ? (sfxOverrides.get(clipKey) ?? null)
          : autoSfx;

        // Find saved video clip for this scene/clip index
        const savedClip = savedClips.find(
          (c) => c.sceneIndex === sceneIndex && c.clipIndex === clipIndex
        );
        const videoS3FileName = savedClip?.s3FileName ?? null;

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

        return {
          sceneIndex,
          clipIndex,
          clipKey,
          videoS3FileName,
          dialogueEn: clip.dialogueEn ?? '',
          sfxCue,
          sfxEntry,
          sfxLabel: sfxEntry?.label ?? null,
          voiceId: defaultVoice,
        };
      })
    );
  }

  const hasDialogue = buildClipList().some(
    (c) => c.dialogueEn.trim().length > 0
  );

  async function exportWithAudio() {
    if (!currentProjectId) return;

    setPhase('synthesizing');
    setProgress(0);
    setError(null);

    try {
      // Refresh video clips before export
      const freshClips = await getVideoClips(currentProjectId);
      videoClipsRef.current = freshClips;

      const clipList = buildClipList();
      const exportableClips = clipList.filter((c) => c.videoS3FileName);

      if (exportableClips.length === 0) {
        throw new Error(
          'No completed video clips found. Generate videos first.'
        );
      }

      setPhase('muxing');

      const res = await fetch('/api/audio/export-with-audio', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: currentProjectId,
          clips: exportableClips.map((c) => ({
            sceneIndex: c.sceneIndex,
            clipIndex: c.clipIndex,
            videoS3FileName: c.videoS3FileName,
            dialogueEn: c.dialogueEn,
            sfxS3Key: c.sfxEntry?.s3Key,
            voiceId: c.voiceId,
          })),
        }),
      });

      if (!res.ok) {
        throw new Error(await res.text());
      }

      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${currentProjectId}_audio_export.zip`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);

      setPhase('done');
      setProgress(100);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Export failed');
      setPhase('error');
    }
  }

  return {
    phase,
    progress,
    error,
    voiceAssignments,
    updateVoiceAssignment,
    hasDialogue,
    buildClipList,
    sfxOverrides,
    overrideSfx,
    exportWithAudio,
    TTS_VOICES,
  };
}
