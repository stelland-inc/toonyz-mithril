'use client';

import { nanoid } from 'nanoid';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useProject } from '@/contexts/ProjectContext';
import {
  findPersonAssoc,
  personAssocMessage,
  personAssocSentences,
  stripPersonAssoc,
} from '@/lib/ai/personExclusion';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';
import { useTranslateOnSave } from '../../hooks/useTranslateOnSave';
import { useMithril } from '../../MithrilContext';
import { getCharacterDesignSheetPrompt, getObjectDesignSheetPrompt } from '../../PropDesigner/types';
import { recordPromptProvenance } from '../../services/firestore';
import {
  getBackgrounds,
  saveBackground,
  updateBackground,
  updateBackgroundAngleImage,
  updateBackgroundAnglePrompts,
  updateBackgroundReferenceData,
} from '../../services/firestore/bgSheet';
import { getIdConverter } from '../../services/firestore/idConverter';
import {
  getProps,
  saveProp,
  updateProp,
  updatePropDesignSheetImage,
  updatePropDesignSheetPrompt,
} from '../../services/firestore/propDesigner';
import type { Rc3Run } from '../../services/firestore/types';
import {
  uploadBackgroundImage,
  uploadPropDesignSheetImage,
  uploadPropReferenceImage,
} from '../../services/s3';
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
/** Uploaded references per character / item row (#1000 D6). */
export const MAX_REFERENCES = 4;

function readAsBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Could not read the image.'));
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      resolve(result.slice(result.indexOf(',') + 1));
    };
    reader.readAsDataURL(file);
  });
}

export type Rc3SheetStatus = 'idle' | 'generating' | 'failed';

export interface Rc3SheetState {
  status: Rc3SheetStatus;
  error?: string;
  /** Background prompt sentences that mention a person (D11); the row offers "Remove and draw". */
  personSentences?: string[];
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
  /** The prompt a draw sends for this row today, built from its current description and style. */
  defaultPrompt: (row: Rc3SheetRow) => string;
  /** Save the description verbatim (D2: no translation; direction reads it as is). */
  saveDescription: (row: Rc3SheetRow, text: string) => Promise<void>;
  /** Save an edited image prompt: KO to EN, remembers the description it was written against (D4). */
  savePrompt: (row: Rc3SheetRow, text: string) => Promise<void>;
  /** Drop the edit: the next draw builds the default prompt again. */
  rebuildPrompt: (row: Rc3SheetRow) => Promise<void>;
  /** Upload reference images for a character / item row (at most 4 in all). */
  addReferences: (row: Rc3SheetRow, files: File[]) => Promise<void>;
  /** Save the prompt with its person sentences removed (as an edit), then draw (D11). */
  removeAndDraw: (row: Rc3SheetRow) => Promise<void>;
  /** Drop a reference from the row. The S3 object stays. */
  removeReference: (row: Rc3SheetRow, url: string) => Promise<void>;
}

export const rowKey = (row: Pick<Rc3SheetRow, 'kind' | 'id'>): string => `${row.kind}:${row.id}`;

/** A background draw stopped on a person mention; carries the sentences to show the PD. */
class PersonGuardError extends Error {
  constructor(
    message: string,
    readonly sentences: string[]
  ) {
    super(message);
  }
}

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

  const { save: translateOnSave } = useTranslateOnSave();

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

  // Latest rows, kept in step with every patch so a draw started right after an edit sees it.
  const rowsRef = useRef<Rc3SheetRow[]>([]);
  rowsRef.current = rows;
  // Edits still being written; a draw waits for them so it never sends a stale prompt.
  const pendingRef = useRef(new Set<Promise<void>>());
  const track = useCallback((work: Promise<void>): Promise<void> => {
    pendingRef.current.add(work);
    const done = () => void pendingRef.current.delete(work);
    work.then(done, done);
    return work;
  }, []);

  const patchRow = useCallback((row: Rc3SheetRow, patch: Partial<Rc3SheetRow>) => {
    const next = rowsRef.current.map((r) =>
      r.kind === row.kind && r.id === row.id ? { ...r, ...patch } : r
    );
    rowsRef.current = next;
    if (aliveRef.current) setRows(next);
  }, []);

  const patchImage = useCallback(
    (row: Rc3SheetRow, url: string) => patchRow(row, { imageRef: url }),
    [patchRow]
  );

  const saveDescriptionImpl = useCallback(
    async (row: Rc3SheetRow, value: string) => {
      if (!projectId || !row.docId) return;
      const key = rowKey(row);
      try {
        if (row.kind === 'background') await updateBackground(projectId, row.docId, { description: value });
        else await updateProp(projectId, row.docId, { description: value });
        // A blank description falls back to the glossary on the next load; reload to show that.
        if (value.trim() === '') await refresh();
        else {
          patchRow(row, {
            description: value,
            glossaryDescription:
              row.glossaryDescription ?? (row.description !== value.trim() ? row.description : null),
          });
        }
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'Could not save the description.') });
      }
    },
    [projectId, patchRow, refresh, setState]
  );

  const rebuildPromptImpl = useCallback(
    async (row: Rc3SheetRow) => {
      if (!projectId || !row.docId) return;
      const key = rowKey(row);
      try {
        if (row.kind === 'background') {
          await updateBackgroundAnglePrompts(projectId, row.docId, [
            { angle: BG_ANGLE, prompt: row.prompt ?? '', promptSourceKo: null, promptBasis: null },
          ]);
        } else {
          await updateProp(projectId, row.docId, {
            designSheetPromptBasis: '',
            designSheetPromptSourceKo: '',
          });
        }
        patchRow(row, { promptBasis: null, promptSourceKo: null });
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'Could not rebuild the prompt.') });
      }
    },
    [projectId, patchRow, setState]
  );

  const savePromptImpl = useCallback(
    async (row: Rc3SheetRow, value: string) => {
      if (!projectId || !row.docId) return;
      if (value.trim() === '') {
        await rebuildPromptImpl(row);
        return;
      }
      const key = rowKey(row);
      try {
        const { finalValue, sourceKo } = await translateOnSave(value.trim(), 'image', projectId);
        if (row.kind === 'background') {
          await updateBackgroundAnglePrompts(projectId, row.docId, [
            { angle: BG_ANGLE, prompt: finalValue, promptSourceKo: sourceKo, promptBasis: row.description },
          ]);
        } else {
          await updatePropDesignSheetPrompt(projectId, row.docId, finalValue, sourceKo);
          await updateProp(projectId, row.docId, { designSheetPromptBasis: row.description });
        }
        patchRow(row, { prompt: finalValue, promptSourceKo: sourceKo, promptBasis: row.description });
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'Could not save the prompt.') });
      }
    },
    [projectId, translateOnSave, rebuildPromptImpl, patchRow, setState]
  );

  const saveDescription = useCallback(
    (row: Rc3SheetRow, value: string) => track(saveDescriptionImpl(row, value)),
    [track, saveDescriptionImpl]
  );
  const rebuildPrompt = useCallback(
    (row: Rc3SheetRow) => track(rebuildPromptImpl(row)),
    [track, rebuildPromptImpl]
  );
  const savePrompt = useCallback(
    (row: Rc3SheetRow, value: string) => track(savePromptImpl(row, value)),
    [track, savePromptImpl]
  );

  const addReferencesImpl = useCallback(
    async (row: Rc3SheetRow, files: File[]) => {
      if (!projectId || !row.docId || row.kind === 'background') return;
      const key = rowKey(row);
      const images = files.filter((f) => f.type.startsWith('image/'));
      if (images.length === 0) return;
      const current = () =>
        rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id)?.referenceImageRefs ?? [];
      if (current().length + images.length > MAX_REFERENCES) {
        setState(key, {
          status: 'failed',
          error: `A sheet takes at most ${MAX_REFERENCES} reference images.`,
        });
        return;
      }
      try {
        const urls: string[] = [];
        for (const file of images) {
          urls.push(
            await uploadPropReferenceImage(projectId, row.docId, await readAsBase64(file), file.type, nanoid(10))
          );
        }
        const next = [...current(), ...urls];
        await updateProp(projectId, row.docId, { referenceImageRefs: next });
        patchRow(row, { referenceImageRefs: next });
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'Could not upload the reference.') });
      }
    },
    [projectId, patchRow, setState]
  );

  const removeReferenceImpl = useCallback(
    async (row: Rc3SheetRow, url: string) => {
      if (!projectId || !row.docId || row.kind === 'background') return;
      try {
        const live =
          rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id)?.referenceImageRefs ?? [];
        const next = live.filter((u) => u !== url);
        await updateProp(projectId, row.docId, { referenceImageRefs: next });
        patchRow(row, { referenceImageRefs: next });
      } catch (err) {
        setState(rowKey(row), { status: 'failed', error: message(err, 'Could not remove the reference.') });
      }
    },
    [projectId, patchRow, setState]
  );

  const addReferences = useCallback(
    (row: Rc3SheetRow, files: File[]) => track(addReferencesImpl(row, files)),
    [track, addReferencesImpl]
  );
  const removeReference = useCallback(
    (row: Rc3SheetRow, url: string) => track(removeReferenceImpl(row, url)),
    [track, removeReferenceImpl]
  );

  const stylePrompt = (): string => {
    const fromProject = getProjectStylePrompt(currentProject);
    if (fromProject) return fromProject;
    const brief = run?.brief?.style;
    return typeof brief === 'string' ? brief.trim() : '';
  };

  const defaultPrompt = (row: Rc3SheetRow): string => {
    const style = stylePrompt();
    if (row.kind === 'background') return buildBgImagePrompt(style, row.description || row.label);
    const sheetPrompt = row.kind === 'item' ? getObjectDesignSheetPrompt : getCharacterDesignSheetPrompt;
    const base = sheetPrompt({ name: row.label, description: row.description }, DEFAULT_GENRE, style);
    return style ? `${base} Style: ${style}` : base;
  };

  /** The row as it is now, after any edit that finished since the caller captured it. */
  const latestRow = (row: Rc3SheetRow): Rc3SheetRow =>
    rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id) ?? row;

  /** Edited prompt as stored (D5), else the default built from the current description. */
  const promptToSend = (row: Rc3SheetRow): { prompt: string; edited: boolean } => {
    if (row.promptBasis && row.prompt) return { prompt: row.prompt, edited: true };
    return { prompt: defaultPrompt(row), edited: false };
  };

  /** Reference images as data URLs, fetched same-origin: CloudFront sends no CORS headers (fact 5). */
  const referenceData = async (urls: string[]): Promise<string[]> => {
    const out: string[] = [];
    for (const url of urls) {
      const res = await fetch(`/api/image-proxy?url=${encodeURIComponent(url.split('?')[0])}`);
      const data = (await res.json()) as { error?: string; base64?: string; contentType?: string };
      if (!res.ok || !data.base64) {
        throw new Error(data?.error || 'Could not load a reference image.');
      }
      out.push(`data:${data.contentType || 'image/png'};base64,${data.base64}`);
    }
    return out;
  };

  const drawCharacter = async (pid: string, row: Rc3SheetRow, docId: string) => {
    const { prompt } = promptToSend(row);
    const referenceImages = await referenceData(row.referenceImageRefs);
    const res = await fetch('/api/generate_prop_sheet/generate-image', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        prompt,
        aspectRatio: '16:9',
        customApiKey: customApiKey || undefined,
        ...(referenceImages.length > 0 && { referenceImages }),
      }),
    });
    const data = (await res.json()) as { error?: string; imageBase64?: string };
    if (!res.ok) throw new Error(data?.error || 'Character sheet generation failed.');
    if (!data.imageBase64) throw new Error('No image was generated.');
    const url = await uploadPropDesignSheetImage(pid, docId, data.imageBase64);
    await updatePropDesignSheetImage(pid, docId, url, prompt);
    // D7: the URL never changes on a redraw, so the stamp is what tells direction it moved.
    const drawnAt = Date.now();
    await updateProp(pid, docId, { sheetDrawnAt: drawnAt });
    patchRow(row, { imageRef: url, prompt, sheetDrawnAt: drawnAt });
  };

  const drawBackground = async (pid: string, row: Rc3SheetRow, docId: string) => {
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

    const { prompt: original, edited } = promptToSend(row);
    if (edited) {
      // D11: an edited prompt is the PD's text. Never send it unseen with a person in it.
      const hit = findPersonAssoc(original);
      if (hit) throw new PersonGuardError(personAssocMessage(hit), personAssocSentences(original));
    }
    let used = original;
    let { response, body } = await request(used);
    if (!response.ok && response.status === 400) {
      if (edited) {
        // Show it, never retry it: the PD sees exactly what was sent.
        throw new PersonGuardError(
          body?.error || 'Background image generation failed.',
          personAssocSentences(original)
        );
      }
      // The person-exclusion guard 400s on any mention of a person: drop those sentences, retry once.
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
    const drawnAt = Date.now();
    await updateBackgroundAngleImage(
      pid,
      docId,
      BG_ANGLE,
      url,
      used,
      row.label,
      undefined,
      undefined,
      undefined,
      { sheetDrawnAt: drawnAt }
    );
    await updateBackgroundReferenceData(pid, docId, { referenceImageRef: url }, row.label);
    patchRow(row, { imageRef: url, prompt: used, sheetDrawnAt: drawnAt });
  };

  const draw = useCallback(
    async (rowAtClick: Rc3SheetRow) => {
      const key = rowKey(rowAtClick);
      if (!projectId || drawingRef.current.has(key)) return;
      if (!rowAtClick.docId) {
        setState(key, { status: 'failed', error: 'Create entries first.' });
        return;
      }
      drawingRef.current.add(key);
      setState(key, { status: 'generating' });
      try {
        // A prompt or description edit still saving must land first (see `pendingRef`).
        await Promise.allSettled([...pendingRef.current]);
        const row = latestRow(rowAtClick);
        const docId = row.docId ?? rowAtClick.docId;
        if (row.kind === 'character' || row.kind === 'item') await drawCharacter(projectId, row, docId);
        else await drawBackground(projectId, row, docId);
        setState(key, { status: 'idle' });
      } catch (err) {
        setState(key, {
          status: 'failed',
          error: message(err, 'Sheet generation failed.'),
          ...(err instanceof PersonGuardError && err.sentences.length > 0 && { personSentences: err.sentences }),
        });
      } finally {
        drawingRef.current.delete(key);
      }
    },
    // drawCharacter / drawBackground close over these.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectId, customApiKey, currentProject, run, setState, patchRow]
  );

  const removeAndDraw = useCallback(
    async (rowAtClick: Rc3SheetRow) => {
      const row = latestRow(rowAtClick);
      if (!row.docId) return;
      // Saved as the PD's edit, so the prompt box shows what is about to be sent.
      await savePrompt(row, stripPersonAssoc(promptToSend(row).prompt));
      await draw(rowAtClick);
    },
    // latestRow / promptToSend close over the same values as draw.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [savePrompt, draw]
  );

  return { rows, loading, creating, error, states, refresh, createEntries, draw, defaultPrompt, saveDescription, savePrompt, rebuildPrompt, addReferences, removeReference, removeAndDraw };
}
