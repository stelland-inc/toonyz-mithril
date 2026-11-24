'use client';

import { useEffect, useState } from 'react';

import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { subscribeToBackgrounds } from '../../services/firestore/bgSheet';
import { subscribeToProps } from '../../services/firestore/propDesigner';
import type { BackgroundDocument, PropDocument } from '../../services/firestore/types';

/**
 * The project's prop and background docs, live (#1000 D10). The RC3 pages compare them to a
 * direction's `sheetPin` through `rc3DirectionSheetChanges`.
 *
 * `loaded` is true once both lists have arrived. Callers must treat a not-yet-loaded or failed
 * listener as "nothing changed": a direction must never flicker stale while the docs load.
 * A listener error leaves `loaded` false, so the gates stay open.
 */
export interface Rc3SheetDocs {
  props: PropDocument[];
  backgrounds: BackgroundDocument[];
  loaded: boolean;
  /** Step 3 M0 (S3-007): present (true) only when the server's Step 3 switch is on. */
  pinImage?: true;
}

const EMPTY: Rc3SheetDocs = { props: [], backgrounds: [], loaded: false };

export function useRc3SheetDocs(projectId: string | null, enabled = true): Rc3SheetDocs {
  const [props, setProps] = useState<PropDocument[] | null>(null);
  const [backgrounds, setBackgrounds] = useState<BackgroundDocument[] | null>(null);
  // S3-007: the checks that read these docs compare the pinned image too when the switch is on. Off, the
  // returned object is exactly what it was before M0.
  const pinImage = Boolean(useRc3Config()?.step3Foundation);

  const live = enabled && projectId !== null;

  useEffect(() => {
    setProps(null);
    setBackgrounds(null);
    if (!live) return;
    const stopProps = subscribeToProps(projectId, setProps);
    const stopBackgrounds = subscribeToBackgrounds(projectId, setBackgrounds);
    return () => {
      stopProps();
      stopBackgrounds();
    };
  }, [live, projectId]);

  if (!live || props === null || backgrounds === null) return EMPTY;
  return pinImage ? { props, backgrounds, loaded: true, pinImage: true } : { props, backgrounds, loaded: true };
}
