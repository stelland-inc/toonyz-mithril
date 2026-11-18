import { rc3ClipSpeakers } from '@/lib/rc3/voices';
import type { Rc3Clip } from '../../services/firestore/types';

export interface Rc3VoiceImpact {
  /** Clips that speak this character in another voice than `newVoiceId`. */
  total: number;
  /** Of those, lip-synced clips: they need a new Seedance render. */
  lipsync: number;
  /** The rest (muxed, or a lip-sync fallback): the voice is laid over again for cents. */
  mux: number;
}

/**
 * The clips of the newest plan a new voice for `variantId` would stop counting as current
 * (#1033 D11). A clip that recorded no voice for the character is not counted: nothing says it
 * would change.
 */
export function rc3VoiceImpact(
  clips: Pick<Rc3Clip, 'lipsyncVoice' | 'lipsyncStatus'>[],
  variantId: string,
  newVoiceId: string
): Rc3VoiceImpact {
  let lipsync = 0;
  let mux = 0;
  for (const clip of clips) {
    const recorded = rc3ClipSpeakers(clip)[variantId];
    if (!recorded || recorded === newVoiceId) continue;
    if (clip.lipsyncStatus === 'applied') lipsync++;
    else mux++;
  }
  return { total: lipsync + mux, lipsync, mux };
}
