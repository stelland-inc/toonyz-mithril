'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { useProject } from '@/contexts/ProjectContext';
import { findPersonAssoc, stripPersonAssoc } from '@/lib/ai/personExclusion';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';
import { useMithril } from '../../MithrilContext';
import { getCharacterDesignSheetPrompt, getObjectDesignSheetPrompt } from '../../PropDesigner/types';
import { recordPromptProvenance } from '../../services/firestore';
import {
  getBackgrounds,
  saveBackground,
  updateBackgroundAngleImage,
  updateBackgroundReferenceData,
} from '../../services/firestore/bgSheet';
import { getIdConverter } from '../../services/firestore/idConverter';
import { getProps, saveProp, updatePropDesignSheetImage } from '../../services/firestore/propDesigner';
import type { Rc3Run } from '../../services/firestore/types';
import { uploadBackgroundImage, uploadPropDesignSheetImage } from '../../services/s3';
import { getProjectStylePrompt } from '../../Studio/styleConfig';
import { buildBgImagePrompt, buildBgNegativePrompt } from '../../Studio/hooks/useGuidedPropBgDesign';
import { buildRc3SheetRows, type Rc3SheetRow } from '../utils/sheets';

/**
 * RC3 sheets step (#991 D7). Creates the prop / background entries the approved script names,
 * and draws their sheets through the same routes, upload helpers and Firestore writers the
 * guided flow uses (`useGuidedPropBgDesign`), so `build_assets` reads them unchanged.
 */

const BG_ANGLE = 'medium';
const DEFAULT_GENRE = 'Modern';

export type Rc3SheetStatus = 'idle' | 'generating' | 'failed';

export interface Rc3SheetState {
  status: Rc3SheetStatus;
  error?: string;
}

export interface UseRc3Sheets {
  rows: Rc3SheetRow[];
  loading: boolean;
  creating: boolean;
  error: string | null;
  /** Per-row draw state, keyed by `rowKey(row)`. */
  states: Record<string, Rc3SheetState>;
  refresh: () => Promise<void>;
  createEntries: () => Promise<void>;
  draw: (row: Rc3SheetRow) => Promise<void>;
}

export const rowKey = (row: Pick<Rc3SheetRow, 'kind' | 'id'>): string => `${row.kind}:${row.id}`;

function message(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

export function useRc3Sheets(projectId: string | null, run: Rc3Run | null): UseRc3Sheets {
  const { currentProject } = useProject();
  const { customApiKey } = useMithril();

  const [rows, setRows] = useState<Rc3SheetRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [states, setStates] = useState<Record<string, Rc3SheetState>>({});

  const creatingRef = useRef(false);
  const drawingRef = useRef(new Set<string>());
  const aliveRef = useRef(true);
  useEffect(() => {
    aliveRef.current = true;
    return () => {
      aliveRef.current = false;
    };
  }, []);

  const script = run?.script ?? null;
  const storyPack = run?.storyPack ?? null;
  const sourceItemRefs = run?.sourceItemRefs;

  const load = useCallback(async (): Promise<Rc3SheetRow[]> => {
    if (!projectId || !script) return [];
    const [props, backgrounds, converter] = await Promise.all([
      getProps(projectId),
      getBackgrounds(projectId),
      getIdConverter(projectId),
    ]);
    return buildRc3SheetRows({
      script,
      storyPack,
      glossary: converter?.glossary ?? null,
      props,
      backgrounds,
      sourceItemRefs,
    });
  }, [projectId, script, storyPack, sourceItemRefs]);

  const refresh = useCallback(async () => {
    if (!projectId || !script) {
      setRows([]);
      return;
    }
    setLoading(true);
    try {
      const next = await load();
      if (aliveRef.current) {
        setRows(next);
        setError(null);
      }
    } catch (err) {
      if (aliveRef.current) setError(message(err, 'Could not load sheets.'));
    } finally {
      if (aliveRef.current) setLoading(false);
    }
  }, [projectId, script, load]);

  useEffect(() => {
    setStates({});
    void refresh();
  }, [refresh]);

  const createEntries = useCallback(async () => {
    if (!projectId || !script || creatingRef.current) return;
    creatingRef.current = true;
    setCreating(true);
    try {
      // Re-read right before writing, so a second click (or another tab) never duplicates.
      const fresh = await load();
      for (const row of fresh) {
        if (row.docId) continue;
        if (row.kind === 'character' || row.kind === 'item') {
          await saveProp(projectId, {
            name: row.id,
            category: row.kind === 'item' ? 'object' : 'character',
            description: row.description,
            descriptionKo: '',
            appearingClips: [],
          });
        } else {
          await saveBackground(projectId, {
            name: row.label,
            description: row.description,
            matchedLocationId: row.id,
            angles: [],
          });
        }
      }
      const next = await load();
      if (aliveRef.current) {
        setRows(next);
        setError(null);
      }
    } catch (err) {
      if (aliveRef.current) setError(message(err, 'Could not create entries.'));
    } finally {
      creatingRef.current = false;
      if (aliveRef.current) setCreating(false);
    }
  }, [projectId, script, load]);

  const setState = useCallback((key: string, state: Rc3SheetState) => {
    if (aliveRef.current) setStates((prev) => ({ ...prev, [key]: state }));
  }, []);

  const patchImage = useCallback((row: Rc3SheetRow, url: string) => {
    if (!aliveRef.current) return;
    setRows((prev) =>
      prev.map((r) => (r.kind === row.kind && r.id === row.id ? { ...r, imageRef: url } : r))
    );
  }, []);

  const stylePrompt = (): string => {
    const fromProject = getProjectStylePrompt(currentProject);
    if (fromProject) return fromProject;
    const brief = run?.brief?.style;
    return typeof brief === 'string' ? brief.trim() : '';
  };

  const drawCharacter = async (pid: string, row: Rc3SheetRow, docId: string) => {
    const style = stylePrompt();
    const sheetPrompt = row.kind === 'item' ? getObjectDesignSheetPrompt : getCharacterDesignSheetPrompt;
    const base = sheetPrompt({ name: row.label, description: row.description }, DEFAULT_GENRE, style);
    const prompt = style ? `${base} Style: ${style}` : base;
    const res = await fetch('/api/generate_prop_sheet/generate-image', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, aspectRatio: '16:9', customApiKey: customApiKey || undefined }),
    });
    const data = (await res.json()) as { error?: string; imageBase64?: string };
    if (!res.ok) throw new Error(data?.error || 'Character sheet generation failed.');
    if (!data.imageBase64) throw new Error('No image was generated.');
    const url = await uploadPropDesignSheetImage(pid, docId, data.imageBase64);
    await updatePropDesignSheetImage(pid, docId, url, prompt);
    patchImage(row, url);
  };

  const drawBackground = async (pid: string, row: Rc3SheetRow, docId: string) => {
    const style = stylePrompt();
    const negativePrompt = buildBgNegativePrompt(currentProject?.guidedSettings?.styleId) || undefined;
    const request = async (prompt: string) => {
      const response = await fetch('/api/generate_bg_sheet/generate-image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt, aspectRatio: '16:9', negativePrompt }),
      });
      const body = (await response.json()) as {
        error?: string;
        imageBase64?: string;
        promptProvenance?: PromptProvenance;
      };
      return { response, body };
    };

    const original = buildBgImagePrompt(style, row.description || row.label);
    let used = original;
    let { response, body } = await request(used);
    // The person-exclusion guard 400s on any mention of a person: drop those sentences, retry once.
    if (!response.ok && response.status === 400) {
      const stripped = stripPersonAssoc(original);
      if (stripped !== original && findPersonAssoc(original) !== null) {
        used = stripped;
        ({ response, body } = await request(used));
      }
    }
    if (!response.ok) throw new Error(body?.error || 'Background image generation failed.');
    await recordPromptProvenance(pid, body.promptProvenance);
    if (!body.imageBase64) throw new Error('No image was generated.');
    const url = await uploadBackgroundImage(pid, docId, BG_ANGLE, body.imageBase64);
    await updateBackgroundAngleImage(pid, docId, BG_ANGLE, url, used, row.label);
    await updateBackgroundReferenceData(pid, docId, { referenceImageRef: url }, row.label);
    patchImage(row, url);
  };

  const draw = useCallback(
    async (row: Rc3SheetRow) => {
      const key = rowKey(row);
      if (!projectId || drawingRef.current.has(key)) return;
      if (!row.docId) {
        setState(key, { status: 'failed', error: 'Create entries first.' });
        return;
      }
      drawingRef.current.add(key);
      setState(key, { status: 'generating' });
      try {
        if (row.kind === 'character' || row.kind === 'item') await drawCharacter(projectId, row, row.docId);
        else await drawBackground(projectId, row, row.docId);
        setState(key, { status: 'idle' });
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'Sheet generation failed.') });
      } finally {
        drawingRef.current.delete(key);
      }
    },
    // drawCharacter / drawBackground close over these.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectId, customApiKey, currentProject, run, setState, patchImage]
  );

  return { rows, loading, creating, error, states, refresh, createEntries, draw };
}
