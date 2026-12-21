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
  /**
   * Step 3 M0 (S3-007): present (true) only while sheet image pinning is enforced (`step3SheetPin`, with the
   * foundation switch: O-10). The checks then compare the pinned image of a marked direction.
   */
  pinImage?: true;
}

const EMPTY: Rc3SheetDocs = { props: [], backgrounds: [], loaded: false };

export function useRc3SheetDocs(projectId: string | null, enabled = true): Rc3SheetDocs {
  const [props, setProps] = useState<PropDocument[] | null>(null);
  const [backgrounds, setBackgrounds] = useState<BackgroundDocument[] | null>(null);
  // S3-007 SW-1 (O-10): the checks that read these docs compare a marked direction's pinned image only while
  // enforcement is on. The server already sends `step3SheetPin` ANDed with the foundation switch; the page ANDs
  // them again so an older or partial config can never enforce alone. Off, the returned object is exactly what it
  // was before M0.
  const config = useRc3Config();
  const pinImage = Boolean(config?.step3Foundation && config?.step3SheetPin);

  const live = enabled && projectId !== null;

  useEffect(() => {
    setProps(null);
    setBackgrounds(null);
    if (!live) return;
    // A list the server has not answered for yet may lack sheets that exist: it is not "arrived", or every direction
    // would be said to have changed sheets.
    const stopProps = subscribeToProps(projectId, (read, answered) => {
      if (answered !== false) setProps(read);
    });
    const stopBackgrounds = subscribeToBackgrounds(projectId, (read, answered) => {
      if (answered !== false) setBackgrounds(read);
    });
    return () => {
      stopProps();
      stopBackgrounds();
    };
  }, [live, projectId]);

  if (!live || props === null || backgrounds === null) return EMPTY;
  return pinImage ? { props, backgrounds, loaded: true, pinImage: true } : { props, backgrounds, loaded: true };
}
