'use client';

import { useMemo } from 'react';

import { rc3LiveAssetSources } from '../../services/firestore/rc3Runs';
import type { Rc3AssetSource, Rc3Direction } from '../../services/firestore/types';
import { useRc3SheetDocs } from './useRc3SheetDocs';

/**
 * The direction's assets with each image read from the sheet docs now (#1027 S9, S11, S12): what
 * frame and clip currency compare their recorded references against. `undefined` while the docs
 * load, so a frame never flickers stale on first paint.
 */
export function useRc3LiveAssetSources(
  projectId: string | null,
  direction: Rc3Direction
): Record<string, Rc3AssetSource> | undefined {
  const sheetDocs = useRc3SheetDocs(projectId);
  return useMemo(
    () => (sheetDocs.loaded ? rc3LiveAssetSources(direction, sheetDocs.props, sheetDocs.backgrounds) : undefined),
    [direction, sheetDocs.loaded, sheetDocs.props, sheetDocs.backgrounds]
  );
}
