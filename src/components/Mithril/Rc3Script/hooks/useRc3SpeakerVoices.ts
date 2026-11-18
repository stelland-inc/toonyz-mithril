'use client';

import { useEffect, useMemo, useState } from 'react';

import { RC3_VOICES, rc3GlossaryGenders } from '@/lib/rc3/voices';
import { getIdConverter } from '../../services/firestore/idConverter';
import { getProps } from '../../services/firestore/propDesigner';
import type { IdConverterEntity, PropDocument, Rc3Run } from '../../services/firestore/types';
import { buildRc3SheetRows } from '../utils/sheets';
import { useRc3Voices } from './useRc3Voices';

export interface Rc3SpeakerVoices {
  /** Speaker (variant ID) -> the voice ID the speaker has now. */
  voices: Record<string, string>;
  /** The PD's picks, variant ID -> voice ID. */
  picks: Record<string, string>;
  /** The voice's display name, or null for an ID that is not in the list. */
  nameOf: (voiceId: string) => string | null;
}

const NAME_BY_ID = new Map(RC3_VOICES.map((v) => [v.id, v.name] as const));

/**
 * Each speaker's voice now, for the Video and Final cut steps (#1033 R7, D12). Resolves the way the
 * backend does and the Sheets picker does: the PD's pick, else the automatic voice from the
 * glossary gender, else the gender cue in the sheet text (or the glossary text for a row with no
 * sheet). Returns `null` until the picks, props and glossary have all loaded, so a clip is never
 * judged against half the inputs.
 */
export function useRc3SpeakerVoices(
  projectId: string | null | undefined,
  run: Rc3Run | null
): Rc3SpeakerVoices | null {
  const picked = useRc3Voices(projectId);
  const [source, setSource] = useState<{
    key: string;
    props: PropDocument[];
    glossary: IdConverterEntity[] | null;
  } | null>(null);

  const script = run?.script ?? null;
  const storyPack = run?.storyPack ?? null;
  const sourceItemRefs = run?.sourceItemRefs;
  const key = projectId && run ? `${projectId}:${run.id}` : null;

  useEffect(() => {
    if (!projectId || !key) return;
    let cancelled = false;
    Promise.all([getProps(projectId), getIdConverter(projectId)])
      .then(([props, converter]) => {
        if (!cancelled) setSource({ key, props, glossary: converter?.glossary ?? null });
      })
      .catch((err) => {
        // Fail open as the backend does: no props or glossary = automatic voices from the ID.
        console.error('[useRc3SpeakerVoices] could not read the props or glossary', err);
        if (!cancelled) setSource({ key, props: [], glossary: null });
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, key]);

  const ready = Boolean(key && source?.key === key && picked.loaded);

  return useMemo(() => {
    if (!ready || !source || !script) return null;
    const genders = rc3GlossaryGenders(source.glossary);
    const rows = buildRc3SheetRows({
      script,
      storyPack,
      glossary: source.glossary,
      props: source.props,
      backgrounds: [],
      sourceItemRefs,
    });
    const voices: Record<string, string> = {};
    for (const row of rows) {
      if (row.kind !== 'character') continue;
      // The same text rule as the Sheets picker: the sheet text, or the glossary text, never a story fact.
      const text = row.docId || row.inGlossary ? row.description : '';
      voices[row.id] = picked.voiceFor(row.id, genders[row.id], text).voiceId;
    }
    return { voices, picks: picked.picks, nameOf: (id: string) => NAME_BY_ID.get(id) ?? null };
    // `picked.voiceFor` changes exactly when the picks do.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, source, script, storyPack, sourceItemRefs, picked.voiceFor]);
}
