'use client';

/** The panels of the comic a run's script was written from (#1209 part 2), and storing the crops picked from them. */
import { useEffect, useState } from 'react';
import { nanoid } from 'nanoid';

import { panelsOfRun, type RosterEntry } from '../../Comic/comicText';
import {
  characterCandidates,
  characterPicks,
  matchRoster,
  panelRef,
  placeCandidates,
  placePicks,
  type PanelPick,
  type RunPanels,
} from '../../Comic/comicPanels';
import type { ScreenplayScene } from '../utils/screenplay';
import type { Rc3SheetRow } from '../utils/sheets';
import { getComicSources } from '../../services/firestore/comic';
import { getMangaPages } from '../../services/firestore/imageSplitter';
import type { ComicPick, Rc3Run } from '../../services/firestore/types';
import { uploadBackgroundImage, uploadPropReferenceImage } from '../../services/s3';

export type ComicPanelsState =
  | { status: 'off' | 'loading' | 'failed' | 'unmatched' }
  | { status: 'ready'; panels: RunPanels; roster: RosterEntry[] };

/** Reads once per run, and only in a webtoon project. A failed read is `failed`, never an empty list. */
export function useComicPanels(projectId: string | null, run: Rc3Run | null, projectType: string | undefined): ComicPanelsState {
  const on = projectType === 'webtoon-to-video-rc3' && Boolean(projectId) && Boolean(run);
  const digest = run?.source?.textDigest ?? '';
  const paragraphs = run?.source?.paragraphCount ?? 0;
  const key = on ? `${projectId}/${run!.id}/${digest}/${paragraphs}` : '';
  const [read, setRead] = useState<{ key: string; state: ComicPanelsState } | null>(null);

  useEffect(() => {
    if (!key) return;
    let live = true;
    const done = (state: ComicPanelsState) => live && setRead({ key, state });
    Promise.all([getComicSources(projectId!), getMangaPages(projectId!)]).then(
      ([sources, pages]) => {
        const pageIds = new Set(pages.map((page) => page.originalPageId || page.id));
        const panels = panelsOfRun(sources, digest, paragraphs, pageIds);
        const roster = sources.find((s) => s.partDigests.includes(digest))?.roster ?? [];
        done(panels ? { status: 'ready', panels, roster } : { status: 'unmatched' });
      },
      (error) => {
        console.error('[comic] could not read the panels:', error);
        done({ status: 'failed' });
      },
    );
    return () => {
      live = false;
    };
    // `key` holds everything else read here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (!key) return { status: 'off' };
  return read?.key === key ? read.state : { status: 'loading' };
}

/**
 * Stores one picked crop (a data URL) as a file of its own and returns its address. It sits with the sheet's files, not
 * the comic's pages, so deleting a page leaves it. A place never uses `_reference`: that is one file per background.
 */
export function storeComicCrop(projectId: string, kind: 'character' | 'background', docId: string, dataUrl: string) {
  const [head, base64] = dataUrl.split(',');
  const mimeType = head.slice(head.indexOf(':') + 1, head.indexOf(';'));
  const name = `panel-${nanoid(10)}`;
  return kind === 'background'
    ? uploadBackgroundImage(projectId, docId, name, base64, mimeType)
    : uploadPropReferenceImage(projectId, docId, base64, mimeType, name);
}

/** A character's saved picks, else the automatic ones. None until the panels are read; the draw refuses then. */
export function characterPanelPicks(
  row: Rc3SheetRow,
  comic: ComicPanelsState,
  scenes: ScreenplayScene[],
  room: number,
): PanelPick[] {
  if (row.comicPanels) return row.comicPanels;
  if (comic.status !== 'ready') return [];
  const match = matchRoster(row.label, comic.roster, row.comicRosterId);
  return match ? characterPicks(characterCandidates(comic.panels, scenes, row.id, match.id).panels, match.id, room) : [];
}

/** A place's saved picks, else the automatic ones. */
export function placePanelPicks(row: Rc3SheetRow, comic: ComicPanelsState, scenes: ScreenplayScene[]): PanelPick[] {
  if (row.comicPanels) return row.comicPanels;
  return comic.status === 'ready' ? placePicks(placeCandidates(comic.panels, scenes, row.id)) : [];
}

/** What the next draw of a place sends from the comic, in the shape a character card's `nextDrawing` has. */
export function placeNextDrawing(row: Rc3SheetRow, comic: ComicPanelsState, scenes: ScreenplayScene[]) {
  const panels = placePanelPicks(row, comic, scenes);
  const panelRefs = panels.slice(0, 4).map(panelRef);
  return { panels, panelRefs, references: panelRefs };
}

/** Cuts and stores the picks that have no file yet, and returns them as saved on the card. Throws on any failure. */
export async function cutComicPicks(
  projectId: string,
  kind: 'character' | 'background',
  docId: string,
  picks: PanelPick[],
): Promise<ComicPick[]> {
  const { cropPanelFromSource } = await import('../../ImageToVideo/CharacterDesigner/useCharacterRoster');
  return Promise.all(
    picks.map(async (pick) => {
      if (pick.url !== undefined) return { pageId: pick.pageId, box: pick.box, url: pick.url };
      // The sizes are only a fallback for an image that reports none.
      const crop = await cropPanelFromSource(pick.pageImageUrl, pick.box, 0, 0);
      return { pageId: pick.pageId, box: pick.box, url: await storeComicCrop(projectId, kind, docId, crop) };
    }),
  );
}
