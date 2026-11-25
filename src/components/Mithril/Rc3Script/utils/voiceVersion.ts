import type { Rc3VoiceProfile } from '../../services/firestore/rc3VoiceBible';
import type { Rc3ClipVoice } from '../../services/firestore/types';

/**
 * Owner decision R3 (2026-11-18): a clip whose line was spoken with an older voice than the Voice Bible has now.
 *
 * - `versionChanged`: the profile's version moved since (a new voice, or a voice for another language).
 * - `settingsChanged`: the voice's expressiveness changed since; that changes how a line sounds without a new
 *   version.
 * - `approved`: the current version is approved, so a re-voice or a new render can use it.
 */
export interface Rc3VoiceChange {
  name: string;
  was: number | null;
  now: number;
  versionChanged: boolean;
  settingsChanged: boolean;
  approved: boolean;
}

/**
 * The change between the voice a clip was spoken with and the profile as it is now, or `null` when there is none
 * or it cannot be told: a clip with no Voice Bible record (older clips, the Voice Bible off) or a profile that is
 * gone. The profile is found by its document, else by its character key.
 */
export function rc3VoiceChange(
  voice: Rc3ClipVoice | null | undefined,
  profiles: Rc3VoiceProfile[]
): Rc3VoiceChange | null {
  const recorded = voice?.profile;
  if (!recorded) return null;
  const current =
    (recorded.docId ? profiles.find((p) => p.docId === recorded.docId) : undefined) ??
    (recorded.key ? profiles.find((p) => p.characterKey === recorded.key) : undefined);
  if (!current) return null;
  const was = typeof recorded.version === 'number' ? recorded.version : null;
  const versionChanged = was !== null && was !== current.version;
  // Recorded only by clips made after expressiveness was written down (Audio V2); older ones are not compared.
  const settingsChanged =
    'expressiveness' in recorded && (recorded.expressiveness ?? null) !== (current.voice?.expressiveness ?? null);
  if (!versionChanged && !settingsChanged) return null;
  return {
    name: current.displayName || voice?.speaker || current.characterKey,
    was,
    now: current.version,
    versionChanged,
    settingsChanged,
    approved: current.status === 'approved',
  };
}
