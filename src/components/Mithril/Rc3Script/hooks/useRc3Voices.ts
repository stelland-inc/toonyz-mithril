'use client';

import { useCallback, useEffect, useState } from 'react';

import { rc3CharacterVoices, rc3ResolveVoice } from '@/lib/rc3/voices';
import { saveRc3Voice, subscribeRc3Voices } from '../../services/firestore/propDesigner';

export interface Rc3ResolvedVoice {
  voiceId: string;
  /** True when the PD chose it; false = the automatic voice. */
  picked: boolean;
}

export interface UseRc3Voices {
  /** The PD's picks, variant ID -> voice ID. `{}` until loaded or when there are none. */
  picks: Record<string, string>;
  loaded: boolean;
  /** The voice a character speaks with now: the PD's pick, else the automatic one (#1033 R2, R3). */
  voiceFor: (variantId: string, gender?: string | null, description?: string | null) => Rc3ResolvedVoice;
  /** Pick a voice for one character, or `null` to go back to automatic. */
  pick: (variantId: string, voiceId: string | null) => Promise<void>;
}

/**
 * The project's RC3 voice picks, live (#1033). A pick that is no longer a listed character voice
 * counts as automatic, as on the backend. Resets when the project changes.
 */
export function useRc3Voices(projectId: string | null | undefined): UseRc3Voices {
  const [state, setState] = useState<{ projectId: string; picks: Record<string, string> } | null>(null);

  useEffect(() => {
    if (!projectId) return;
    return subscribeRc3Voices(
      projectId,
      (picks) => setState({ projectId, picks }),
      (error) => console.error('[useRc3Voices] could not read the voice picks', error)
    );
  }, [projectId]);

  // A snapshot from another project never leaks through while the new one is in flight.
  const current = projectId && state?.projectId === projectId ? state.picks : null;
  const picks = current ?? {};

  const voiceFor = useCallback(
    (variantId: string, gender?: string | null, description?: string | null): Rc3ResolvedVoice => {
      const voiceId = rc3ResolveVoice(variantId, picks, gender, description);
      const chosen = picks[variantId];
      return {
        voiceId,
        picked: Boolean(chosen) && chosen === voiceId && rc3CharacterVoices().some((v) => v.id === chosen),
      };
    },
    // `picks` is `{}` (a new object) until loaded; key on the loaded object instead.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [current]
  );

  const pick = useCallback(
    async (variantId: string, voiceId: string | null) => {
      if (!projectId) return;
      await saveRc3Voice(projectId, variantId, voiceId);
    },
    [projectId]
  );

  return { picks, loaded: current !== null, voiceFor, pick };
}
