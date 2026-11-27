'use client';

import { useCallback, useEffect, useState } from 'react';
import type { Rc3Direction } from '../../services/firestore/types';
import { rc3CallUrl } from '../utils/brief';
import { compareDraft, draftShots, editorCall, type DraftComparison } from '../utils/draftDiff';

export type EditorDraftState = 'unavailable' | 'idle' | 'loading' | 'ready' | 'failed';

/**
 * Step 4 editor pass: the first version of the shots, read from the recorded editor call through the page's own
 * read-only file proxy, only when the producer asks to compare. `unavailable` without an edit that was kept or without
 * a recorded call the page can read.
 */
export function useEditorDraft(direction: Rc3Direction): {
  state: EditorDraftState;
  comparison: DraftComparison | null;
  load: () => void;
} {
  const call = editorCall(direction);
  const url = call ? rc3CallUrl(call.s3Key) : null;
  const key = `${direction.id}|${direction.directionDigest ?? ''}|${url ?? ''}`;
  const [read, setRead] = useState<{ key: string; state: 'loading' | 'ready' | 'failed'; comparison: DraftComparison | null } | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  // What the editor left, before any change by the producer.
  const edited = (direction.modelDirection ?? direction.direction)?.shots;

  useEffect(() => {
    if (!url || asked !== key || !edited) return;
    let live = true;
    setRead({ key, state: 'loading', comparison: null });
    fetch(url)
      .then(async (response) => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const draft = draftShots(await response.json());
        if (!draft) throw new Error('no first version in the record');
        if (live) setRead({ key, state: 'ready', comparison: compareDraft(draft, edited) });
      })
      .catch(() => live && setRead({ key, state: 'failed', comparison: null }));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `edited` belongs to `key` (the direction and its version)
  }, [url, asked, key]);

  const load = useCallback(() => setAsked(key), [key]);
  if (!url || !edited) return { state: 'unavailable', comparison: null, load };
  if (read?.key === key) return { state: read.state, comparison: read.comparison, load };
  return { state: 'idle', comparison: null, load };
}
