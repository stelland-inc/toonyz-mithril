'use client';

/** #1209 E10, E11: the webtoon's drawing style as the project's style. */
import { useEffect, useRef, useState } from 'react';

import { COMIC_STYLE_TEXT, stylePicks, type RunPanels } from '../../Comic/comicPanels';
import { getComicStyleState, saveComicStyle } from '../../services/firestore/propDesigner';
import { storeComicCrop, type ComicPanelsState } from './useComicPanels';

/**
 * Cuts the style panels and stores them as the picks are stored: at an address the drawing jobs can read, under the
 * project's own prefix, so a copied project gets its own files.
 */
async function storeStylePanels(projectId: string, panels: RunPanels): Promise<string[]> {
  const { cropPanelFromSource } = await import('../../ImageToVideo/CharacterDesigner/useCharacterRoster');
  return Promise.all(
    stylePicks(panels).map(async (panel) =>
      storeComicCrop(projectId, 'character', 'comic-style', await cropPanelFromSource(panel.pageImageUrl, panel.box, 0, 0)),
    ),
  );
}

interface Args {
  projectId: string | null;
  comic: ComicPanelsState;
  /** The project's settings are read, so an empty style means none is set. */
  settingsLoaded: boolean;
  /** The style a person chose (the drawing style, else the style pack); "" when none. */
  chosen: string;
  /** The script brief's style; "" when it has none. */
  brief: string;
  saveArtStyle: (text: string) => Promise<void>;
  /** The style images changed. */
  onSaved: () => Promise<void>;
}

export function useComicStyle({ projectId, comic, settingsLoaded, chosen, brief, saveArtStyle, onSaved }: Args) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const panels = comic.status === 'ready' ? comic.panels : null;
  const usable = Boolean(panels) && stylePicks(panels!).length > 0;
  const seenRef = useRef('');
  const chosenRef = useRef(chosen);
  chosenRef.current = chosen;

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setFailed(false);
    try {
      await work();
    } catch (err) {
      console.error('[comic] could not set the webtoon style:', err);
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };

  // The first visit (E10). A failure leaves it unmarked, so the next visit tries again.
  useEffect(() => {
    if (!projectId || !usable || !settingsLoaded || seenRef.current === projectId) return;
    seenRef.current = projectId;
    void run(async () => {
      const state = await getComicStyleState(projectId);
      if (state.done) return;
      const anchors = chosen || state.hasImages ? [] : await storeStylePanels(projectId, panels!);
      // A style chosen while the panels were stored wins (P5).
      if (!(await saveComicStyle(projectId, chosenRef.current ? [] : anchors, brief || COMIC_STYLE_TEXT, false))) return;
      if (!brief) await saveArtStyle(COMIC_STYLE_TEXT);
      await onSaved();
    });
    // Once per project: the rest is read at that moment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, usable, settingsLoaded]);

  return {
    busy,
    failed,
    /** E11: another style is chosen, so the webtoon's is not used. */
    notUsed: usable && Boolean(chosen) && chosen !== COMIC_STYLE_TEXT,
    use: () =>
      run(async () => {
        if (!projectId || !panels) return;
        await saveComicStyle(projectId, await storeStylePanels(projectId, panels), COMIC_STYLE_TEXT, true);
        await saveArtStyle(COMIC_STYLE_TEXT);
        await onSaved();
      }),
  };
}
