'use client';

import { arrayUnion, deleteField } from 'firebase/firestore';
import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { fetchRc3Identity, isFaceHidden, seriesSheetAnchor, type Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import {
  fetchRc3SheetLooks,
  fromRecordOf,
  NO_RUN,
  READ_FAILED,
  sheetLookFor,
  type Rc3SheetLook,
  type Rc3SheetLooks,
} from '@/lib/rc3/sheetFromRecord';
import { nanoid } from 'nanoid';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { useProject } from '@/contexts/ProjectContext';
import { projectOutputLanguage, type OutputLanguage } from '@/lib/rc3/outputLanguage';
import {
  findPersonAssoc,
  personAssocMessage,
  personAssocSentences,
  stripPersonAssoc,
} from '@/lib/ai/personExclusion';
import type { PromptProvenance } from '@/lib/ai/prompts/provenance';
import { useTranslateOnSave } from '../../hooks/useTranslateOnSave';
import { useMithril } from '../../MithrilContext';
import { recordPromptProvenance } from '../../services/firestore';
import {
  getBackgrounds,
  saveBackground,
  updateBackground,
  updateBackgroundAnglePrompts,
} from '../../services/firestore/bgSheet';
import { getIdConverter } from '../../services/firestore/idConverter';
import {
  getProps,
  getStyleProfile,
  saveProp,
  updateProp,
} from '../../services/firestore/propDesigner';
import {
  applyBackgroundSheetDraw,
  applyPropSheetDraw,
  markBackgroundSheetDrawPending,
  markPropSheetDrawPending,
  writeDescriptionEn,
  Rc3SheetRestoreError,
  restoreBackgroundSheet,
  restorePropSheet,
  type Rc3SheetWriteResult,
} from '../../services/firestore/rc3Sheets';
import type { IdConverterEntity, Rc3Run, Rc3SheetDraw } from '../../services/firestore/types';
import { uploadPropReferenceImage } from '../../services/s3';
import { getProjectStylePrompt } from '../../Studio/styleConfig';
import { buildBgImagePrompt, buildBgNegativePrompt } from '../../Studio/hooks/useGuidedPropBgDesign';
import { subscribeToProjectBgJobs, subscribeToProjectPropDesignJobs, type JobQueueDocument } from '../../services/firestore/jobQueue';
import { mediumAngleOf, restoreStamp, type Rc3SheetRestoreCode } from '../utils/sheetHistory';
import { sameEntitySuggestions, type Rc3SameEntitySuggestion } from '../utils/sameEntity';
import { matchRoster, type PanelPick } from '../../Comic/comicPanels';
import type { PanelPictures } from '../../PropDesigner/types';
import { characterPanelPicks, cutComicPicks, placePanelPicks, type ComicPanelsState } from './useComicPanels';
import { scenesOf } from '../utils/screenplay';
import { rc3NextDrawing, type Rc3NextDrawing } from '../utils/nextDrawing';
import type { Rc3DrawIdentity, Rc3IdentityForDraw } from './useRc3Identity';
import {
  rc3CharacterSourceText,
  rc3FaceHiddenInStory,
  rc3LookSuggestion,
  rc3PropSheetPrompt,
  rc3RecordRow,
  rc3RecordSheetPrompt,
  type Rc3LookSuggestion,
} from '../utils/sheetPrompt';
import { buildRc3SheetRows, markCharactersOutsideScript, connectedPlacesOf, copyOutdated, homePlaceOf, promptBasisOf, promptDescription, type Rc3SheetRow } from '../utils/sheets';
import { containsHangul } from '@/lib/promptTranslate';
import { latestJobByProp, latestRc3PlaceJob, rc3GenreLabel, rc3SheetPaidRequest, rowJobState, shouldApplyCompletion } from '../utils/sheetJobs';
import { GEMINI_IMAGE_PRO_MODEL, SEEDREAM_IMAGE_MODEL } from '@/lib/ai/imageModels';
import { FLOW_HEADER, OPENAI_IMAGE_MODEL, TEXT_TO_VIDEO } from '@/lib/ai/openaiImage';
import { bgGenerateImageNegativeV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from '@/lib/ai/prompts/provenance';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import { readStoredLanguage, submitFailureText } from '@/lib/credits/refusal';
import { askPaidAhead } from '@/lib/paid/paidGuard';

/**
 * RC3 sheets step (#991 D7). Creates the prop / background entries the approved script names,
 * and draws their sheets through the same routes, upload helpers and Firestore writers the
 * guided flow uses (`useGuidedPropBgDesign`), so `build_assets` reads them unchanged.
 */

const BG_ANGLE = 'medium';
/** S3-005 review R-2: why a prompt of a row with no sheet entry cannot be stored (as a Draw of it says). */
/** S3-005 review R-2: one prompt write of a row: whether it is still the newest, and what the document holds once stored. */
interface Rc3PromptWrite {
  newest: () => boolean;
  stored: (patch: Partial<Rc3SheetRow>) => void;
}
interface Rc3PromptEdit {
  seq: number;
  text: string | null;
  error: string | null;
  refused: boolean;
}
/** Uploaded references per character / item row (#1000 D6). */
export const MAX_REFERENCES = 4;

function readAsBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new PlainError(translate('rc3_sheet_err_read_image', readStoredLanguage())));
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
  /** The job failed on `style_drift` (#1001): the step shows its own message. */
  styleDrift?: boolean;
  /** #1182: the failed attempt came after the card's picture, which is still the earlier one. */
  overPicture?: boolean;
  /** Background prompt sentences that mention a person (D11); the row offers "Remove and draw". */
  personSentences?: string[];
  /** Every sentence of the description mentions a person: the row asks for a new description, not "Remove and draw". */
  personNothingLeft?: boolean;
}

/** Why a restore failed (#1020 S7), or `generic` for anything else (network, rules). */
export type Rc3SheetRestoreErrorCode = Rc3SheetRestoreCode | 'generic';

export interface Rc3SheetRestoreFailure {
  rowKey: string;
  code: Rc3SheetRestoreErrorCode;
}

/**
 * M0 CP1.3: what a character's last Draw did with its identity reference, when the card could not show it beforehand
 * (S3-005 final pass: the card showed a list that was not confirmed at the press, or none; a Draw of a confirmed list
 * the card showed gets no notice, as the card already said all of it).
 * 'unreadable': whether the row is linked could not be checked (the read failed, or no link could be read from the
 * reply), so the drawing went without a linked-character reference; 'not_refreshed': the card showed a reference of
 * `baseName` from a list that could not be read again, so the drawing went without it; 'unavailable': the row is linked
 * to `baseName`, whose picture could not be sent; 'used': `baseName`'s picture went first; `notSent` are the row's
 * uploads that request left out (the four-image limit), exactly as sent.
 */
export type Rc3IdentityNotice =
  | { kind: 'unreadable' }
  | { kind: 'not_refreshed'; baseId: string; baseName: string }
  | { kind: 'unavailable'; baseId: string; baseName: string }
  | { kind: 'used'; baseId: string; baseName: string; imageUrl: string; source: 'face' | 'torso' | 'sheet'; notSent: string[] };

/**
 * S3-005 review R-2: prompt text the PD left in the box that is not stored yet. `failed`: its save failed; `refused`: a
 * save failed since the prompt was last stored (also while the next one runs, so what the card says does not come and go
 * under the PD's click).
 */
export interface Rc3UnsavedPrompt {
  text: string;
  failed: boolean;
  refused: boolean;
}

/**
 * #1121 D3, D6: asks the server for the set rewrite of a background's description. Returns it, or the reason the
 * literal copy is used instead (a fallback from the server, a bad answer or a network error); never throws.
 */
async function requestBackgroundSet(projectId: string, description: string): Promise<{ en: string; ko: string } | string> {
  try {
    const res = await fetch('/api/rc3-background-set', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ projectId, description }),
    });
    if (!res.ok) return `http_${res.status}`;
    const data = (await res.json()) as { en?: unknown; ko?: unknown; mode?: unknown; fallback?: unknown };
    if (data.mode === 'set' && typeof data.en === 'string' && data.en && typeof data.ko === 'string' && data.ko) {
      return { en: data.en, ko: data.ko };
    }
    return typeof data.fallback === 'string' ? data.fallback : 'invalid';
  } catch {
    return 'network_error';
  }
}

export interface UseRc3Sheets {
  rows: Rc3SheetRow[];
  loading: boolean;
  creating: boolean;
  error: string | null;
  /** Per-row draw state, keyed by `rowKey(row)`. */
  states: Record<string, Rc3SheetState>;
  /** The style text a draw uses today: the project's, else the run brief's. Saved as `styleKeyword` (#1002). */
  styleText: string;
  /** #1121: a background's English copy is a set rewrite (the switch is on), so its card shows what it is drawn as. */
  backgroundSetText: boolean;
  /** #1122: the language this project writes in, for what a card shows of a stored text. */
  outputLanguage: OutputLanguage;
  refresh: () => Promise<void>;
  createEntries: () => Promise<void>;
  /**
   * Draw the row. S3-005 final pass: `identity` is the page's identity list (`useRc3Identity().forDraw`): a character
   * draw goes by the list it confirms, after any read or identity action still running, so the card (which shows the
   * same list) and the draw never differ, and a reference about to be replaced is never sent. If no list can be
   * confirmed the draw goes without the identity reference and the card says so (see `identityNotices`). Absent: the
   * draw reads the list itself at the press. #1071: `options.fresh` draws from scratch, never from the current picture.
   */
  draw: (row: Rc3SheetRow, identity?: Rc3DrawIdentity, options?: Rc3DrawOptions) => Promise<void>;
  /** The prompt a draw sends for this row today, built from its current description and style. */
  defaultPrompt: (row: Rc3SheetRow) => string;
  /**
   * M0 CP1.2: everything the next draw of a character or item row sends (prompt, references, the identity anchor),
   * given the project's identity list. The draw builds its request with this, from the list it reads at the click;
   * the prompt box shows it from the list the page holds.
   */
  nextDrawing: (row: Rc3SheetRow, identityList: Rc3IdentityList | null) => Rc3NextDrawing;
  /**
   * C-12 (S3-202, review C12-R-M3): the approved look a character row's next draw is built from (sheets from records on,
   * as the page last read the looks), or null: the row is drawn as before. The prompt box shows the record's prompt
   * then, and says that the PD's own edit is not used.
   */
  recordLook?: (row: Rc3SheetRow) => Rc3SheetLook | null;
  /** Save the description verbatim (D2: no translation; direction reads it as is). */
  saveDescription: (row: Rc3SheetRow, text: string) => Promise<void>;
  /** Which places this one opens onto; kept the same on both sides. Rejects when it could not be saved. */
  saveConnections: (row: Rc3SheetRow, ids: string[]) => Promise<void>;
  /**
   * S3-004b fix pass (B1): the PD left the description box holding exactly the saved description, so nothing typed is
   * unsaved any more (a failed edit undone by hand). Optional: page mocks may leave it out.
   */
  descriptionUnchanged?: (row: Rc3SheetRow) => void;
  /**
   * Save an edited image prompt: KO to EN, remembers the description it was written against (D4). S3-005 review R-2:
   * saves of one row run in the order they were asked for and only the newest is written; resolves true once this text
   * is stored, false when it was not (it failed, as the card says, or a newer one took its place).
   */
  savePrompt: (row: Rc3SheetRow, text: string) => Promise<boolean>;
  /** Drop the edit (and any text not stored yet): the next draw builds the default prompt again. */
  rebuildPrompt: (row: Rc3SheetRow) => Promise<void>;
  /**
   * S3-005 review R-2: the prompt text the PD left in the box that is not stored yet, or null. `failed`: its save
   * failed, so a Draw of the row refuses until it is stored or dropped. Optional: page mocks may leave it out.
   */
  unsavedPrompt?: (row: Rc3SheetRow) => Rc3UnsavedPrompt | null;
  /** Upload reference images for a character / item row (at most 4 in all). */
  addReferences: (row: Rc3SheetRow, files: File[]) => Promise<void>;
  /** Save the prompt with its person sentences removed (as an edit), then draw (D11). */
  removeAndDraw: (row: Rc3SheetRow) => Promise<void>;
  /** Drop a reference from the row. The S3 object stays. */
  removeReference: (row: Rc3SheetRow, url: string) => Promise<void>;
  /**
   * Make an earlier sheet image the current one again (#1020 S5), with no image call. Refused
   * while the row is drawing or another restore is saving (S7).
   */
  restore: (row: Rc3SheetRow, entry: Rc3SheetDraw) => Promise<void>;
  /** Row key of the restore being saved, or null. */
  restoring: string | null;
  /** The last restore that failed, by row; cleared when the next restore starts. */
  restoreError: Rc3SheetRestoreFailure | null;
  /**
   * M0 CP1.3: by row key, the character draws that went without their identity reference; cleared when the row's next
   * draw starts. Only while the server's identity-assets switch is on.
   */
  identityNotices?: Record<string, Rc3IdentityNotice>;
  /** Batch 12: link an existing sheet to this row's ID (adds it to the sheet's `rc3Aliases`). */
  linkOrphan: (row: Rc3SheetRow, docId: string) => Promise<void>;
  /**
   * The picture a character or item sheet shows now, by its document: also of a sheet with no row here (a look's own
   * sheet, linked on its Step 3 record). Optional: page mocks may leave it out.
   */
  cardPicture?: (cardId: string) => string | null;
  /**
   * Step 3 M0 (S3-005): the glossary's versions of one character, shown as possibly one person; the PD chooses the base.
   * Empty unless the server's Step 3 switch is on. Nothing is ranked, and nothing is linked by it.
   */
  sameEntity?: Rc3SameEntitySuggestion[];
  /**
   * Step 3 M0 (S3-004b CP4.2, owner decision O-11): what the prompt guard suggests leaving out of a character's story
   * description, and the description without it; null when there is nothing to suggest (`rc3LookSuggestion`). Present
   * only while the guard is on (it stays off by default). A suggestion never changes a request: the PD accepts it
   * (`acceptLookSuggestion`) or keeps the text (`keepLookSuggestion`). `faceHidden`: the character's face-hidden
   * constraint is saved (O-12), so a hidden-face rule may be suggested too.
   */
  lookSuggestion?: (row: Rc3SheetRow, options?: { faceHidden?: boolean }) => Rc3LookSuggestion | null;
  /**
   * S3-004b CP4.2: Accept. Saves the description without the suggested parts, as the PD's own edit (like typing it);
   * nothing when the description changed since the suggestion was made.
   */
  acceptLookSuggestion?: (row: Rc3SheetRow, suggestion: Rc3LookSuggestion) => Promise<void>;
  /** S3-004b CP4.2: Keep. The description stays exactly as it is, and nothing is suggested again for this text. */
  keepLookSuggestion?: (row: Rc3SheetRow) => Promise<void>;
  /** S3-004b fix pass (B1): an Accept of this row is running; the page locks its description box meanwhile. */
  lookSuggestionAccepting?: (row: Rc3SheetRow) => boolean;
  /**
   * S3-004b CP4.3 (O-12): the story says this character's face is hidden, so the page suggests confirming the existing
   * face-hidden constraint. Never sets it: only the PD does, in the identity panel.
   */
  faceHiddenInStory?: (row: Rc3SheetRow) => boolean;
  /** #1209: cut and save a character's or a place's panel picks (an empty list means none). Optional: page mocks may leave it out. */
  saveComicPicks?: (row: Rc3SheetRow, picks: PanelPick[]) => Promise<void>;
  /** #1209 E4: who the character is in the webtoon ('' is nobody). The earlier match's picks go with it. */
  saveComicMatch?: (row: Rc3SheetRow, rosterId: string) => Promise<void>;
}

const NO_COMIC: ComicPanelsState = { status: 'off' };

export interface Rc3DrawOptions {
  /** #1071: "Draw new": never edit the current picture. */
  fresh?: boolean;
  /** Draw all: this person's series sheet at another age, used as the anchor when the project has none. */
  seriesAnchor?: { entityId: string; name: string; imageUrl: string };
}

export const rowKey = (row: Pick<Rc3SheetRow, 'kind' | 'id'>): string => `${row.kind}:${row.id}`;

const NO_NOTICES: Record<string, Rc3IdentityNotice> = {};

/** A draw given no page list (`draw` without `identity`) reads the identity list itself at the press. */
const readAtPress: Rc3DrawIdentity = async (pid) => {
  try {
    return { status: 'current', list: await fetchRc3Identity(pid), shown: false };
  } catch {
    return { status: 'unchecked', previous: null };
  }
};

/** A background draw stopped on a person mention; carries the sentences to show the PD. */
class PersonGuardError extends Error {
  constructor(
    message: string,
    readonly sentences: string[],
    /** Every sentence of the description mentions a person: removing them leaves nothing to draw. */
    readonly nothingLeft = false
  ) {
    super(message);
  }
}

/** An error whose text was written for the person (a server refusal already worded, a page sentence): shown as is. */
class PlainError extends Error {}

/**
 * Handoff §4.3: the card says what failed in the page language. Only text written for the person is shown as is; a
 * storage or network error is logged and replaced by the sentence for that action.
 */
function message(err: unknown, fallbackKey: TranslationKey): string {
  if ((err instanceof PlainError || err instanceof PersonGuardError) && err.message) return err.message;
  if (err) console.warn('[rc3-sheets]', err);
  return translate(fallbackKey, readStoredLanguage());
}

export function useRc3Sheets(
  projectId: string | null,
  run: Rc3Run | null,
  /** #1209: the panels of a webtoon run (`useComicPanels`). */
  comic: ComicPanelsState = NO_COMIC
): UseRc3Sheets {
  const comicRef = useRef(comic);
  comicRef.current = comic;
  const { currentProject } = useProject();
  const { customApiKey, pipelineSettings } = useMithril();

  const [rows, setRows] = useState<Rc3SheetRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [states, setStates] = useState<Record<string, Rc3SheetState>>({});
  const [restoring, setRestoring] = useState<string | null>(null);
  const [restoreError, setRestoreError] = useState<Rc3SheetRestoreFailure | null>(null);
  // M0 CP1.3: the notices of one project's draws; a draw that lands after the page moved to another project never shows
  // its notice there (row IDs repeat across a series' episodes).
  const [identityNoticeState, setIdentityNoticeState] = useState<{
    projectId: string | null;
    byRow: Record<string, Rc3IdentityNotice>;
  }>({ projectId: null, byRow: {} });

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
  const scenes = useMemo(() => scenesOf(script ?? undefined), [script]);
  /** The project whose rows are on the page. */
  const rowsProjectRef = useRef<string | null>(null);

  // Background medium-angle image per doc id, as last loaded or written (#1020). A restore checks
  // the doc still shows it. The row's `imageRef` is the first angle with an image, which on a
  // background with an earlier pipeline A angle is not the one RC3 draws.
  const bgMediumImageRef = useRef(new Map<string, string | null>());
  // Audit P1.2: with the ShotSpec, listeners need sheets too.
  const config = useRc3Config();
  // Step 3 M0 (S3-005): the glossary the rows were last built from, for the same-person suggestion.
  const glossaryRef = useRef<IdConverterEntity[] | null>(null);
  // Step 3 M0 (S3-004 b): read through a ref, so a draw sees the server's value even though `draw` is memoized
  // on the closure of the render that made it, which can be before the config arrived.
  const promptGuardRef = useRef(false);
  promptGuardRef.current = Boolean(config?.step3SheetPromptGuard);
  // M0 CP1.1 (stale-config Draw): the same for the rest of what a draw builds. The config is null on the first render
  // of every mount, and the genre can change while the step is open; a draw reads both through these refs, so it sends
  // the identity wording, the variant anchor and the genre the page has now, not those of the render that made `draw`.
  const configRef = useRef(config);
  configRef.current = config;
  const pipelineSettingsRef = useRef(pipelineSettings);
  pipelineSettingsRef.current = pipelineSettings;

  // C-12 (S3-202): with sheets from records on, the approved looks of the run's episode, read from the server when the
  // step opens (for the prompt box) and again at each character draw (the draw sends what is approved at the press).
  // Off, nothing is read and every prompt is built as before.
  const sheetFromRecord = Boolean(config?.sheetFromRecord);
  const runId = run?.id ?? null;
  const runIdRef = useRef(runId);
  runIdRef.current = runId;
  const [sheetLooks, setSheetLooks] = useState<{ key: string; looks: Rc3SheetLooks | null } | null>(null);
  useEffect(() => {
    if (!sheetFromRecord || !projectId || !runId) return;
    let live = true;
    const key = `${projectId}/${runId}`;
    fetchRc3SheetLooks(projectId, runId).then(
      (looks) => live && setSheetLooks({ key, looks }),
      () => live && setSheetLooks({ key, looks: null })
    );
    return () => {
      live = false;
    };
  }, [sheetFromRecord, projectId, runId]);
  const pageLooksRef = useRef<Rc3SheetLooks | null>(null);
  pageLooksRef.current = sheetFromRecord && sheetLooks?.key === `${projectId}/${runId}` ? sheetLooks.looks : null;

  // S3-004b review R3-3: what ends after the page moved to another project never lands on that project's rows (row IDs
  // repeat across a series' episodes). Each callback keeps the `refresh`, `setState` and `patchRow` of the project it was
  // made for.
  const projectRef = useRef(projectId);
  projectRef.current = projectId;

  // The picture of every design sheet of the project, not only those the script names: a Step 3 look may be linked to a
  // sheet of its own (an outfit's), which has no row here (Guardians ep.1: its approved picture read as missing).
  const cardPicturesRef = useRef(new Map<string, string | null>());

  const load = useCallback(async (): Promise<Rc3SheetRow[]> => {
    if (!projectId || !script) return [];
    const [props, backgrounds, converter] = await Promise.all([
      getProps(projectId),
      getBackgrounds(projectId),
      getIdConverter(projectId),
    ]);
    glossaryRef.current = converter?.glossary ?? null;
    cardPicturesRef.current = new Map(props.map((p) => [p.id, p.designSheetImageRef?.trim() || null] as const));
    bgMediumImageRef.current = new Map(
      backgrounds.map((b) => [b.id, mediumAngleOf(b)?.imageRef?.trim() || null] as const)
    );
    const built = buildRc3SheetRows({
      script,
      storyPack,
      glossary: converter?.glossary ?? null,
      props,
      backgrounds,
      sourceItemRefs,
      allStoryCharacters: Boolean(config?.shotSpec),
    });
    return config?.shotSpec ? markCharactersOutsideScript(built, { script, glossary: converter?.glossary ?? null, sourceItemRefs }) : built;
  }, [projectId, script, storyPack, sourceItemRefs, config?.shotSpec]);

  const refresh = useCallback(async () => {
    if (!projectId || !script) {
      setRows([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const next = await load();
      if (aliveRef.current && projectRef.current === projectId) {
        rowsProjectRef.current = projectId;
        setRows(next);
        setError(null);
      }
    } catch (err) {
      if (aliveRef.current && projectRef.current === projectId) setError(message(err, 'rc3_sheet_err_load'));
    } finally {
      if (aliveRef.current && projectRef.current === projectId) setLoading(false);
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
      if (aliveRef.current && projectRef.current === projectId) {
        setRows(next);
        setError(null);
      }
    } catch (err) {
      if (aliveRef.current) setError(message(err, 'rc3_sheet_err_create'));
    } finally {
      creatingRef.current = false;
      if (aliveRef.current) setCreating(false);
    }
  }, [projectId, script, load]);

  const projectKey = useCallback((row: Rc3SheetRow) => `${projectId ?? ''}/${rowKey(row)}`, [projectId]);
  const setState = useCallback((key: string, state: Rc3SheetState) => {
    if (aliveRef.current && projectRef.current === projectId) setStates((prev) => ({ ...prev, [key]: state }));
  }, [projectId]);

  // Latest rows, kept in step with every patch so a draw started right after an edit sees it.
  const rowsRef = useRef<Rc3SheetRow[]>([]);
  rowsRef.current = rows;
  // A row's picture is the newest (every draw and restore patches it); any other sheet's is as last loaded.
  const cardPicture = (cardId: string): string | null =>
    rows.find((r) => r.kind !== 'background' && r.docId === cardId)?.imageRef ?? cardPicturesRef.current.get(cardId) ?? null;
  // Edits still being written; a draw waits for them so it never sends a stale prompt.
  const pendingRef = useRef(new Set<Promise<unknown>>());
  const track = useCallback(<T,>(work: Promise<T>): Promise<T> => {
    pendingRef.current.add(work);
    const done = () => void pendingRef.current.delete(work);
    work.then(done, done);
    return work;
  }, []);
  // Until no edit is being written: those running now, and those the PD starts meanwhile (bounded).
  const editsLanded = useCallback(async () => {
    for (let round = 0; round < 8 && pendingRef.current.size > 0; round += 1) {
      await Promise.allSettled([...pendingRef.current]);
    }
  }, []);

  const patchRow = useCallback((row: Rc3SheetRow, patch: Partial<Rc3SheetRow>) => {
    if (projectRef.current !== projectId) return;
    const next = rowsRef.current.map((r) =>
      r.kind === row.kind && r.id === row.id ? { ...r, ...patch } : r
    );
    rowsRef.current = next;
    if (aliveRef.current) setRows(next);
  }, [projectId]);

  const patchImage = useCallback(
    (row: Rc3SheetRow, url: string) => patchRow(row, { imageRef: url }),
    [patchRow]
  );

  // S3-004b fix pass (B1): rows whose last description edit failed to save. The PD's text is then only in the box, so
  // no suggestion is shown or applied for the row until a description save of it succeeds (a retry of their edit).
  const unsavedDescriptionRef = useRef(new Set<string>());
  // B1: Accepts still running, which a draw (and a restore) waits for as for an edit; and the rows whose description box
  // is locked meanwhile, so typing done while an Accept waits or writes is never replaced by it.
  const acceptsRef = useRef(new Set<Promise<void>>());
  const [accepting, setAccepting] = useState<readonly string[]>([]);

  // #1097: set below, once `latestRow` exists; the description save calls it through this ref.
  const ensureDescriptionEnRef = useRef<(row: Rc3SheetRow) => Promise<string | null>>(async () => null);

  const saveDescriptionImpl = useCallback(
    async (row: Rc3SheetRow, value: string): Promise<boolean> => {
      if (!projectId || !row.docId) return false;
      const key = rowKey(row);
      try {
        if (row.kind === 'background') await updateBackground(projectId, row.docId, { description: value });
        else await updateProp(projectId, row.docId, { description: value });
        const saved = value.trim() === '' ? null : { ...row, description: value };
        // A blank description falls back to the glossary on the next load; reload to show that.
        if (value.trim() === '') await refresh();
        else {
          patchRow(row, {
            description: value,
            glossaryDescription:
              row.glossaryDescription ?? (row.description !== value.trim() ? row.description : null),
          });
        }
        // #1097 D3/D4: the English copy follows the save without holding it open; a draw pressed meanwhile waits for it.
        if (saved) void track(ensureDescriptionEnRef.current(saved));
        return true;
      } catch (err) {
        setState(key, { status: 'failed', error: message(err, 'rc3_sheet_err_save_description') });
        return false;
      }
    },
    [projectId, patchRow, refresh, setState, track]
  );

  // S3-005 review R-2: a background's prompt is written in a transaction, which a conflict can make land after a later
  // one: those of one row go one at a time, and what is no longer the newest is not written. A prop's is one write, and
  // writes issued reach its document in the order they were issued.
  const placeWritesRef = useRef(new Map<string, Promise<unknown>>());
  const writePlacePrompt = useCallback(
    (row: Rc3SheetRow, newest: () => boolean, entry: Parameters<typeof updateBackgroundAnglePrompts>[2][number]): Promise<boolean> => {
      const key = projectKey(row);
      const work = async () => {
        if (!newest() || !projectId || !row.docId) return false;
        await updateBackgroundAnglePrompts(projectId, row.docId, [entry]);
        return true;
      };
      const before = placeWritesRef.current.get(key);
      const run = before ? before.then(work, work) : work();
      placeWritesRef.current.set(key, run);
      return run;
    },
    [projectId, projectKey]
  );

  const rebuildPromptImpl = useCallback(
    // S3-005 review R-2: null once the rebuilt prompt is stored (or a newer one took its place), else why it was not.
    async (row: Rc3SheetRow, write: Rc3PromptWrite): Promise<string | null> => {
      if (!projectId || !row.docId) return message(null, 'rc3_sheet_err_create_first');
      try {
        if (row.kind === 'background') {
          const done = await writePlacePrompt(row, write.newest, {
            angle: BG_ANGLE, prompt: row.prompt ?? '', promptSourceKo: null, promptBasis: null,
          });
          if (!done) return null;
        } else {
          await updateProp(projectId, row.docId, {
            designSheetPromptBasis: '',
            designSheetPromptSourceKo: '',
          });
        }
        write.stored({ promptBasis: null, promptSourceKo: null });
        return null;
      } catch (err) {
        return message(err, 'rc3_sheet_err_rebuild_prompt');
      }
    },
    [projectId, writePlacePrompt]
  );

  const savePromptImpl = useCallback(
    // S3-005 review R-2: null once the PD's prompt (or, for an empty box, the rebuilt one) is stored, else why it was not.
    // A Korean edit's translation takes seconds, an English one none: what is no longer the newest is not written. The
    // prompt, its Korean and its basis are one write, so a document never holds one edit's words with another's marks.
    async (row: Rc3SheetRow, value: string, write: Rc3PromptWrite): Promise<string | null> => {
      if (!projectId || !row.docId) return message(null, 'rc3_sheet_err_create_first');
      if (value.trim() === '') return rebuildPromptImpl(row, write);
      try {
        const { finalValue, sourceKo } = await translateOnSave(value.trim(), 'image', projectId);
        if (!write.newest()) return null;
        const basis = promptBasisOf(row.description);
        if (row.kind === 'background') {
          const done = await writePlacePrompt(row, write.newest, {
            angle: BG_ANGLE, prompt: finalValue, promptSourceKo: sourceKo, promptBasis: basis,
          });
          if (!done) return null;
        } else {
          await updateProp(projectId, row.docId, {
            designSheetPrompt: finalValue,
            designSheetPromptSourceKo: sourceKo ?? '',
            designSheetPromptBasis: basis,
          });
        }
        write.stored({ prompt: finalValue, promptSourceKo: sourceKo, promptBasis: basis });
        return null;
      } catch (err) {
        return message(err, 'rc3_sheet_err_save_prompt');
      }
    },
    [projectId, translateOnSave, rebuildPromptImpl, writePlacePrompt]
  );

  // B1: the unsaved mark changes what the page offers, so each change re-renders it.
  const [, setUnsavedVersion] = useState(0);
  const markUnsaved = useCallback((row: Rc3SheetRow, unsaved: boolean) => {
    const key = projectKey(row);
    const changed = unsaved ? !unsavedDescriptionRef.current.has(key) : unsavedDescriptionRef.current.has(key);
    if (unsaved) unsavedDescriptionRef.current.add(key);
    else unsavedDescriptionRef.current.delete(key);
    if (changed && aliveRef.current) setUnsavedVersion((n) => n + 1);
  }, [projectKey]);
  // The PD's own description edit (the box, on blur). B1: a failed one marks the row unsaved (their text is then only in
  // the box), and a saved one clears the mark.
  const saveConnections = useCallback(
    async (row: Rc3SheetRow, ids: string[]) => {
      if (!projectId) return;
      const places = rowsRef.current.filter((r) => r.kind === 'background');
      const before = new Map(places.map((r) => [r.id, r.connectedTo]));
      const next = new Map<string, string[]>([[row.id, ids]]);
      for (const other of places) {
        if (other.id === row.id) continue;
        const now = connectedPlacesOf(other, places).map((r) => r.id);
        if (now.includes(row.id) === ids.includes(other.id)) continue;
        next.set(other.id, ids.includes(other.id) ? [...now, row.id] : now.filter((id) => id !== row.id));
      }
      const changed = places.filter((r) => next.has(r.id));
      for (const r of changed) patchRow(r, { connectedTo: next.get(r.id) });
      try {
        await Promise.all(changed.filter((r) => r.docId).map((r) => updateBackground(projectId, r.docId as string, { connectedTo: next.get(r.id) })));
      } catch (err) {
        for (const r of changed) patchRow(r, { connectedTo: before.get(r.id) });
        throw err;
      }
    },
    [projectId, patchRow]
  );
  const saveDescription = useCallback(
    (row: Rc3SheetRow, value: string) => track(saveDescriptionImpl(row, value).then((saved) => markUnsaved(row, !saved))),
    [track, saveDescriptionImpl, markUnsaved]
  );
  // B1 (review E-2): the PD left the box holding exactly the saved description (their failed edit undone by hand): nothing
  // is unsaved any more, so the suggestion, if any, is offered again.
  const descriptionUnchanged = useCallback((row: Rc3SheetRow) => markUnsaved(row, false), [markUnsaved]);
  // S3-004b CP4.2 (O-11): Accept saves the description without the suggested parts, exactly like a PD edit; only while
  // the description is still the one the suggestion was made from.
  // Fix pass (B1): first every edit still saving lands, as a draw waits for them (the PD's last typing is saved on blur,
  // when the Accept button takes the focus), and edits started meanwhile too. Accept then reads the description as
  // saved, and writes nothing when: it differs from the text the suggestion was made from (the page shows a suggestion
  // for the new text, if any, to confirm again); the row's description edit failed to save (the PD's text is then only
  // in the box, and the save's own error is on the card: they retry their edit); or the row is another project's now.
  // While it runs the row's description box is locked, and a draw waits for it.
  const acceptLookSuggestion = useCallback(
    (row: Rc3SheetRow, suggestion: Rc3LookSuggestion): Promise<void> => {
      const key = rowKey(row);
      const work = (async () => {
        for (let round = 0; round < 8 && pendingRef.current.size > 0; round += 1) {
          await Promise.allSettled([...pendingRef.current]);
        }
        // Nothing after the page left the step (review E-5): another mount may hold a newer edit of this row.
        if (!aliveRef.current || pendingRef.current.size > 0 || unsavedDescriptionRef.current.has(projectKey(row))) return;
        const now = rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id);
        if (!now || now.docId !== row.docId) return;
        if (now.description !== suggestion.from || suggestion.text === suggestion.from) return;
        // Accept's own write: a failure shows its error and leaves the suggestion offered, to press again (review E-3).
        await track(saveDescriptionImpl(now, suggestion.text).then(() => undefined));
      })();
      acceptsRef.current.add(work);
      if (aliveRef.current) setAccepting((keys) => (keys.includes(key) ? keys : [...keys, key]));
      const done = () => {
        acceptsRef.current.delete(work);
        if (aliveRef.current) setAccepting((keys) => keys.filter((k) => k !== key));
      };
      work.then(done, done);
      return work;
    },
    [track, saveDescriptionImpl, projectKey]
  );
  // Keep: the description is not touched; the choice is stored with the text it was made for.
  const keepLookSuggestionImpl = useCallback(
    async (row: Rc3SheetRow) => {
      const now = rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id) ?? row;
      if (!projectId || !now.docId || now.kind !== 'character') return;
      try {
        await updateProp(projectId, now.docId, { rc3LookSuggestionKept: now.description });
        patchRow(now, { lookSuggestionKept: now.description });
      } catch (err) {
        setState(rowKey(now), { status: 'failed', error: message(err, 'rc3_sheet_err_save_choice') });
      }
    },
    [projectId, patchRow, setState]
  );
  const keepLookSuggestion = useCallback(
    (row: Rc3SheetRow) => track(keepLookSuggestionImpl(row)),
    [track, keepLookSuggestionImpl]
  );
  // S3-005 review R-2: per row, the newest prompt text the PD left in the box while it is not stored (`text`; null: they
  // dropped it), and why its save failed (`error`; null while it saves). `seq` tells the newest from an earlier save that
  // lands late, which then neither replaces it nor marks it.
  const promptEditsRef = useRef(new Map<string, Rc3PromptEdit>());
  const promptSeqRef = useRef(0);
  const promptErrorRef = useRef(new Map<string, string>());
  const [, setPromptEditsVersion] = useState(0);
  const setPromptEdit = useCallback((key: string, edit: Rc3PromptEdit | null) => {
    if (edit) promptEditsRef.current.set(key, edit);
    else promptEditsRef.current.delete(key);
    if (aliveRef.current) setPromptEditsVersion((n) => n + 1);
  }, []);
  /** The card's error of a prompt that could not be stored, taken off once that is no longer true (other errors stay). */
  const clearPromptError = useCallback((row: Rc3SheetRow) => {
    const shown = promptErrorRef.current.get(projectKey(row));
    if (shown === undefined) return;
    promptErrorRef.current.delete(projectKey(row));
    if (!aliveRef.current || projectRef.current !== projectId) return;
    setStates((prev) => {
      const state = prev[rowKey(row)];
      return state?.status === 'failed' && state.error === shown ? { ...prev, [rowKey(row)]: { status: 'idle' } } : prev;
    });
  }, [projectId, projectKey]);
  // A prompt write of a row: it becomes the newest at once, and only the newest is marked or shown as failed. What the
  // document holds is put on the row in the order it was asked for, whatever becomes of a newer one.
  const promptStoredRef = useRef(new Map<string, number>());
  const promptReplacedRef = useRef(new Map<string, () => void>());
  const writePrompt = useCallback(
    (row: Rc3SheetRow, text: string | null, run: (write: Rc3PromptWrite) => Promise<string | null>): Promise<boolean> => {
      const key = projectKey(row);
      const seq = ++promptSeqRef.current;
      const refused = promptEditsRef.current.get(key)?.refused ?? false;
      setPromptEdit(key, { seq, text, error: null, refused });
      const newest = () => promptEditsRef.current.get(key)?.seq === seq;
      const stored = (patch: Partial<Rc3SheetRow>) => {
        if (seq < (promptStoredRef.current.get(key) ?? 0)) return;
        promptStoredRef.current.set(key, seq);
        patchRow(row, patch);
      };
      const work = async (): Promise<boolean> => {
        const error = await run({ newest, stored });
        if (!newest()) return false;
        setPromptEdit(key, error === null || text === null ? null : { seq, text, error, refused: true });
        if (error === null) clearPromptError(row);
        else {
          promptErrorRef.current.set(key, error);
          setState(rowKey(row), { status: 'failed', error });
        }
        return error === null;
      };
      // Nothing waits for one a newer one replaced (its translation may never end): what is drawn is the newest.
      promptReplacedRef.current.get(key)?.();
      const replaced = new Promise<boolean>((resolve) => promptReplacedRef.current.set(key, () => resolve(false)));
      return track(Promise.race([work(), replaced]));
    },
    [projectKey, setPromptEdit, track, clearPromptError, setState, patchRow]
  );
  const rebuildPrompt = useCallback(
    async (row: Rc3SheetRow) => {
      await writePrompt(row, null, (write) => rebuildPromptImpl(row, write));
    },
    [writePrompt, rebuildPromptImpl]
  );
  const savePrompt = useCallback(
    (row: Rc3SheetRow, value: string) => writePrompt(row, value, (write) => savePromptImpl(row, value, write)),
    [writePrompt, savePromptImpl]
  );
  const unsavedPrompt = (row: Rc3SheetRow): Rc3UnsavedPrompt | null => {
    const edit = promptEditsRef.current.get(projectKey(row));
    return edit && edit.text !== null ? { text: edit.text, failed: edit.error !== null, refused: edit.refused } : null;
  };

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
          error: interpolate(translate('rc3_sheet_err_reference_limit', readStoredLanguage()), { max: MAX_REFERENCES }),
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
        setState(key, { status: 'failed', error: message(err, 'rc3_sheet_err_upload_reference') });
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
        setState(rowKey(row), { status: 'failed', error: message(err, 'rc3_sheet_err_remove_reference') });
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

  // #1209 E13: a matched character's empty or untouched description starts from the roster's. Untouched is the
  // glossary's text, or a roster entry's from an earlier match.
  const describedRef = useRef(new Map<string, string>());
  useEffect(() => {
    if (!projectId || comic.status !== 'ready' || loading || rowsProjectRef.current !== projectId) return;
    for (const row of rows) {
      if (row.kind !== 'character' || !row.docId) continue;
      const source = rc3CharacterSourceText(row.id, glossaryRef.current, storyPack);
      const current = row.description.trim();
      const untouched = !current || current === source || comic.roster.some((r) => r.description.trim() === current);
      const target = matchRoster(row.label, comic.roster, row.comicRosterId)?.description.trim() || source;
      const key = projectKey(row);
      if (!untouched || !target || target === current || describedRef.current.get(key) === target) continue;
      describedRef.current.set(key, target);
      patchRow(row, { description: target, glossaryDescription: source && source !== target ? source : null });
      void track(
        updateProp(projectId, row.docId, { description: target }).catch((err) =>
          setState(rowKey(row), { status: 'failed', error: message(err, 'rc3_sheet_err_save_description') })
        )
      );
    }
  }, [projectId, comic, loading, rows, storyPack, projectKey, patchRow, setState, track]);

  /** Cuts, stores and saves the picks, and shows them on the row. Throws when any of it fails. */
  const keepComicPicks = useCallback(
    async (pid: string, row: Rc3SheetRow, docId: string, picks: PanelPick[]) => {
      const place = row.kind === 'background';
      const comicPanels = await cutComicPicks(pid, place ? 'background' : 'character', docId, picks);
      if (place) await updateBackground(pid, docId, { comicPanels });
      else await updateProp(pid, docId, { comicPanels });
      patchRow(row, { comicPanels });
      return comicPanels;
    },
    [patchRow]
  );
  const saveComicPicksImpl = useCallback(
    async (row: Rc3SheetRow, picks: PanelPick[]) => {
      if (!projectId || !row.docId) return;
      try {
        await keepComicPicks(projectId, row, row.docId, picks);
      } catch (err) {
        setState(rowKey(row), { status: 'failed', error: message(err, 'rc3_comic_panels_save_failed') });
      }
    },
    [projectId, keepComicPicks, setState]
  );
  const saveComicPicks = useCallback(
    (row: Rc3SheetRow, picks: PanelPick[]) => track(saveComicPicksImpl(row, picks)),
    [track, saveComicPicksImpl]
  );
  const saveComicMatch = useCallback(
    (row: Rc3SheetRow, rosterId: string) =>
      track(
        (async () => {
          if (!projectId || !row.docId) return;
          try {
            await updateProp(projectId, row.docId, { comicRosterId: rosterId, comicPanels: deleteField() });
            patchRow(row, { comicRosterId: rosterId, comicPanels: undefined });
          } catch (err) {
            setState(rowKey(row), { status: 'failed', error: message(err, 'rc3_comic_panels_save_failed') });
          }
        })()
      ),
    [projectId, patchRow, setState, track]
  );

  const stylePrompt = (): string => {
    // #1156: the drawing style set on this step wins, as it does for new storyboards (`resolve_image_settings`).
    const set = pipelineSettingsRef.current?.rc3ArtStyle?.trim();
    if (set) return set;
    const fromProject = getProjectStylePrompt(currentProject);
    if (fromProject) return fromProject;
    const brief = run?.brief?.style;
    return typeof brief === 'string' ? brief.trim() : '';
  };

  /** C-12 (S3-202): the approved look a character row is drawn from, in `looks`, or null (drawn as today). */
  const recordLookOf = (row: Rc3SheetRow, looks: Rc3SheetLooks | null) =>
    row.kind === 'character' ? sheetLookFor(looks, row.id) : null;

  const defaultPrompt = (
    row: Rc3SheetRow,
    anchor = false,
    looks: Rc3SheetLooks | null = pageLooksRef.current,
    identityList: Rc3IdentityList | null = null,
    fromPanels?: PanelPictures
  ): string => {
    const style = stylePrompt();
    if (row.kind === 'background') {
      return buildBgImagePrompt(style, promptDescription(row, { setText: Boolean(configRef.current?.backgroundSetText) }) || row.label);
    }
    const ctx = {
      style,
      genre: rc3GenreLabel(pipelineSettingsRef.current?.genreHint),
      identityAssets: Boolean(configRef.current?.identityAssets),
      // #1097 D10: the saved face-hidden constraint of the list the draw uses; no list is not hidden.
      faceHidden: row.kind === 'character' && isFaceHidden(identityList?.records?.[row.id] ?? null),
      // S3-004b CP4.2 (O-11): the prompt guard never changes the request; the description is sent as it stands.
      ...(fromPanels && { fromPanels }),
    };
    const look = recordLookOf(row, looks);
    return look ? rc3RecordSheetPrompt(row, anchor, ctx, look.text) : rc3PropSheetPrompt(row, anchor, ctx);
  };

  /** The row as it is now, after any edit that finished since the caller captured it. */
  const latestRow = (row: Rc3SheetRow): Rc3SheetRow =>
    rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id) ?? row;

  /** #1097 D12: the English copy a prompt built from this row used, or null when it used the description itself. */
  const copyUsed = (row: Rc3SheetRow): string | null => {
    const used = promptDescription(row, { setText: Boolean(configRef.current?.backgroundSetText) });
    return used !== row.description ? used : null;
  };

  // #1097 D3: translations running, by row and description, so a save and a draw of the same text share one call.
  const descriptionEnRunsRef = useRef(new Map<string, Promise<string | null>>());
  /**
   * #1097 D3-D5: makes the English copy of the row's description when it has none or an outdated one, and writes it
   * (with its basis) beside the Korean. Returns null when nothing failed (including nothing to do), else why. A failed
   * or blocked translation writes nothing: the draw then sends the description as it stands (D4). The description
   * itself is never written here, so typing done meanwhile is never replaced (D5).
   */
  const ensureDescriptionEn = (rowAtCall: Rc3SheetRow): Promise<string | null> => {
    const row = latestRow(rowAtCall);
    // Rows load the description trimmed, so the basis is stored trimmed too, or a reload would read it as outdated.
    const source = row.description.trim();
    // #1121 D2, D13: read at call time, so a save or draw sees the switch the page has now.
    const setText = row.kind === 'background' && Boolean(configRef.current?.backgroundSetText);
    if (!projectId || !row.docId || !source || !copyOutdated(row, { setText })) return Promise.resolve(null);
    // The mode wanted is part of the key, so a literal run and a set run of the same text never share a promise.
    const key = `${projectKey(row)}\u0000${source}${row.kind === 'background' ? `\u0000${setText ? 'set' : 'literal'}` : ''}`;
    const running = descriptionEnRunsRef.current.get(key);
    if (running) return running;
    const docId = row.docId;
    const run = (async (): Promise<string | null> => {
      try {
        // #1121 D2: a background with the switch on gets a set rewrite, Hangul or not.
        if (setText) {
          const set = await requestBackgroundSet(projectId, source);
          if (typeof set !== 'string') {
            const fields = { descriptionEnMode: 'set:v1' as const, descriptionSetKo: set.ko };
            await writeDescriptionEn(projectId, row.kind, docId, { text: set.en, basis: source, mode: 'set:v1', setKo: set.ko });
            patchRow(row, { descriptionEn: set.en, descriptionEnBasis: source, ...fields });
            return null;
          }
          // D6, D12: today's path, marked literal so the next save or draw tries the rewrite again.
          console.warn('[rc3-background-set] fell back to the literal copy:', set);
        }
        let copy = source;
        if (containsHangul(source)) {
          const result = await translateOnSave(source, 'image', projectId);
          if (!result.translated) return message(null, 'rc3_sheet_err_save_english');
          copy = result.finalValue;
        }
        // A background copy is marked when it replaces a set copy (D13) or is a fallback (D6); every other copy has no mode.
        const mode = setText || (row.kind === 'background' && row.descriptionEnMode === 'set:v1') ? ('literal' as const) : undefined;
        await writeDescriptionEn(projectId, row.kind, docId, { text: copy, basis: source, ...(mode && { mode }) });
        patchRow(row, { descriptionEn: copy, descriptionEnBasis: source, ...(mode && { descriptionEnMode: mode, descriptionSetKo: null }) });
        return null;
      } catch (err) {
        return message(err, 'rc3_sheet_err_save_english');
      } finally {
        descriptionEnRunsRef.current.delete(key);
      }
    })();
    descriptionEnRunsRef.current.set(key, run);
    return run;
  };
  ensureDescriptionEnRef.current = ensureDescriptionEn;

  /** Edited prompt as stored (D5), else the default built from the current description. */
  const promptToSend = (row: Rc3SheetRow): { prompt: string; edited: boolean } => {
    if (row.promptBasis && row.prompt) return { prompt: row.prompt, edited: true };
    return { prompt: defaultPrompt(row), edited: false };
  };

  /**
   * M0 CP1.2: the next draw of a character or item row (`rc3NextDrawing`), the one builder the draw and the prompt box
   * share. It reads the config through its ref (CP1.1) and the base names from the rows as they are now.
   */
  const nextDrawing = (
    row: Rc3SheetRow,
    identityList: Rc3IdentityList | null,
    looks: Rc3SheetLooks | null = pageLooksRef.current,
    seriesAnchor: Rc3DrawOptions['seriesAnchor'] = undefined
  ): Rc3NextDrawing =>
    // C-12 (S3-202): a row with an approved look is drawn fresh from it, never from the PD's edit or a #1071 edit.
    rc3NextDrawing(recordLookOf(row, looks) ? rc3RecordRow(row) : row, {
      defaultPrompt: (anchor, fromPanels) => defaultPrompt(row, anchor, looks, identityList, fromPanels),
      panels: (room) => characterPanelPicks(row, comicRef.current, scenes, room),
      identityAssets: Boolean(configRef.current?.identityAssets),
      identityList,
      baseNames: Object.fromEntries(rowsRef.current.map((r) => [r.id, r.label])),
      maxReferences: MAX_REFERENCES,
      editRedraw: Boolean(configRef.current?.sheetEditRedraw),
      style: stylePrompt(),
      seriesAnchor: seriesAnchor ? seriesSheetAnchor(seriesAnchor.entityId, seriesAnchor.name, seriesAnchor.imageUrl) : null,
    });

  /**
   * S3-005 final pass: the notice a character draw leaves on its card, or null when the card showed, confirmed, exactly
   * the list the draw went by (it said all of it before the press).
   */
  const identityNotice = (
    row: Rc3SheetRow,
    resolved: Rc3IdentityForDraw,
    link: Rc3NextDrawing['identity'],
    anchor: Rc3NextDrawing['anchor'],
    notSent: string[]
  ): Rc3IdentityNotice | null => {
    if (resolved.status === 'unchecked') {
      // The reference the card showed (from the last list it had) was not sent: say so by name. Otherwise it is not
      // known whether the row is linked at all, and nothing says it is.
      const previous = resolved.previous ? nextDrawing(row, resolved.previous).anchor : null;
      return previous ? { kind: 'not_refreshed', baseId: previous.baseId, baseName: previous.baseName } : { kind: 'unreadable' };
    }
    if (resolved.shown) return null;
    if (link.status === 'unreadable') return { kind: 'unreadable' };
    if (link.status === 'unavailable') return { kind: 'unavailable', baseId: link.baseId, baseName: link.baseName };
    return anchor
      ? { kind: 'used', baseId: anchor.baseId, baseName: anchor.baseName, imageUrl: anchor.imageUrl, source: anchor.source, notSent }
      : null;
  };

  /**
   * C-12 (S3-202): the approved looks for a draw, read at the press, or why there are none (`NO_RUN`, `READ_FAILED`).
   * The page's copy is replaced by what was read, while the page still shows the same project and run.
   */
  const readLooksAtPress = async (pid: string): Promise<Rc3SheetLooks | string> => {
    const rid = runIdRef.current;
    if (!rid) return NO_RUN;
    try {
      const looks = await fetchRc3SheetLooks(pid, rid);
      if (aliveRef.current && projectRef.current === pid && runIdRef.current === rid) setSheetLooks({ key: `${pid}/${rid}`, looks });
      return looks;
    } catch {
      return READ_FAILED;
    }
  };

  /**
   * #1209 E9, P2: the row with its panel picks cut and saved, which happens before the first draw from them. Throws,
   * so nothing is drawn, when the panels are not known yet or a pick cannot be kept.
   */
  const withSavedPicks = async (pid: string, row: Rc3SheetRow, docId: string, picksOf: () => PanelPick[]): Promise<Rc3SheetRow> => {
    if (row.comicPanels) return row;
    const { status } = comicRef.current;
    if (status === 'loading' || status === 'failed') {
      const key = status === 'loading' ? 'rc3_comic_panels_loading' : 'rc3_comic_panels_read_failed';
      throw new PlainError(translate(key, readStoredLanguage()));
    }
    const picks = picksOf();
    if (picks.length === 0) return row;
    try {
      return { ...row, comicPanels: await keepComicPicks(pid, row, docId, picks) };
    } catch (err) {
      console.warn('[rc3-sheets] could not keep the panel picks', err);
      throw new PlainError(translate('rc3_comic_panels_save_failed', readStoredLanguage()));
    }
  };

  /**
   * Submit the Prop Designer job (#1001 D1-D3). The worker adds the layout page and style anchors
   * and writes `image_url` on the job doc; the subscription below lands it on the prop.
   */
  const submitSheetJob = async (
    pid: string,
    row: Rc3SheetRow,
    docId: string,
    drawIdentity: Rc3DrawIdentity | undefined,
    options: Rc3DrawOptions
  ) => {
    // Audit P1.3 (VIS-08, SER-04): a variant (child, adult) is drawn on its base character's face. S3-005 final pass: on
    // the list the page confirms for this draw (`forDraw`), the one the card shows. Fail-open: with no confirmed list
    // the draw goes without the identity reference, never with one from a list that could not be read again.
    const linkable = Boolean(configRef.current?.identityAssets) && row.kind === 'character';
    const resolved: Rc3IdentityForDraw | null = !linkable
      ? null
      : await (drawIdentity ?? readAtPress)(pid).catch((): Rc3IdentityForDraw => ({ status: 'unchecked', previous: null }));
    const identityList = resolved?.status === 'current' ? resolved.list : null;
    // C-12 (S3-202): with sheets from records on, a character draw reads the approved looks again at the press. No answer
    // (no run, a read that fails) draws as today, and the draw records why (`fromRecord`).
    const fromRecordOn = Boolean(configRef.current?.sheetFromRecord) && row.kind === 'character';
    const drawLooks = fromRecordOn ? await readLooksAtPress(pid) : null;
    const looks = drawLooks !== null && typeof drawLooks === 'object' ? drawLooks : null;
    const drawnLook = recordLookOf(row, looks);
    const drawRow =
      row.kind === 'character'
        ? await withSavedPicks(pid, row, docId, () => nextDrawing(row, identityList, looks, options.seriesAnchor).panels)
        : row;
    // A reply no anchor can be read from counts as no list (CP1.2 review L-1, in `rc3NextDrawing`).
    const { prompt, references: refs, panelRefs, identity, anchor, notSent, edit } = nextDrawing(drawRow, identityList, looks, options.seriesAnchor);
    const notice = !resolved ? null : identityNotice(row, resolved, identity, anchor, notSent);
    const res = await fetch('/api/prop-design/orchestrator/submit', {
      method: 'POST',
      // 12-17: the text-to-video flow's mark: its sheets are drawn by OpenAI.
      headers: { 'Content-Type': 'application/json', [FLOW_HEADER]: TEXT_TO_VIDEO },
      body: JSON.stringify({
        projectId: pid,
        propId: docId,
        propName: row.label,
        category: row.kind === 'item' ? 'object' : 'character',
        prompt,
        aspectRatio: '16:9',
        apiKey: customApiKey || undefined,
        // #1071: edit the current picture, unless the PD asked for a new one; the style goes with every draw.
        ...(configRef.current?.sheetEditRedraw && { styleText: stylePrompt() }),
        ...(edit && !options.fresh && { editBase: { url: edit.baseUrl, before: edit.before, after: edit.after } }),
        // Character references are the PD's picture of who this is: identity anchors, not pose guides (D2).
        ...(refs.length > 0 && (row.kind === 'item' ? { referenceUrls: refs } : { identityAnchorImages: refs })),
        // #1209 E19, P2: no style images, and the worker stops when a picture cannot be loaded.
        ...(panelRefs.length > 0 && { fromPanels: true }),
      }),
    });
    const data = (await res.json()) as { error?: string; jobId?: string };
    if (!res.ok) {
      // The server's refusal in plain words (already running, a spend refusal, ...); a technical one becomes the sentence.
      throw new PlainError(
        submitFailureText(data as Parameters<typeof submitFailureText>[0], translate('rc3_sheet_err_draw', readStoredLanguage()))
      );
    }
    // CP1.3: the drawing went; when it went without the identity reference, or with one the card could not show
    // before the click, the card says so.
    if (notice && aliveRef.current) {
      setIdentityNoticeState((prev) => ({
        projectId: pid,
        byRow: { ...(prev.projectId === pid ? prev.byRow : {}), [rowKey(row)]: notice },
      }));
    }
    // #1020 S3: what this draw started from, so its history entry keeps it even if the PD edits
    // the description while it runs. The draw itself went through, so a failure is only logged.
    if (data?.jobId) {
      try {
        await markPropSheetDrawPending(pid, docId, {
          jobId: data.jobId,
          // C-12 review C12-R-L3: a sheet drawn from the record started from the record's words, not the card line (a
          // later #1071 edit compares with what the picture was drawn from).
          description: drawnLook ? drawnLook.text : row.description,
          ...(!drawnLook && copyUsed(row) && { descriptionEn: copyUsed(row) as string }),
          references: refs.filter((url) => !panelRefs.includes(url)),
          ...(panelRefs.length > 0 && { panels: panelRefs }),
          ...(fromRecordOn && { fromRecord: fromRecordOf(drawLooks ?? READ_FAILED, row.id) }),
        });
      } catch (err) {
        console.warn('[rc3-sheets] could not record the pending draw', err);
      }
    }
  };

  const drawBackground = async (pid: string, row: Rc3SheetRow, docId: string) => {
    const negativePrompt = buildBgNegativePrompt(currentProject?.guidedSettings?.styleId) || undefined;
    const connected = connectedPlacesOf(rowsRef.current.find((r) => r.kind === row.kind && r.id === row.id) ?? row, rowsRef.current);
    // What the picture is drawn with is what Direction reads later, so links read from the script IDs are kept too.
    if (connected.length > 0 && !rowsRef.current.some((r) => r.kind === row.kind && r.id === row.id && r.connectedTo)) {
      void updateBackground(pid, docId, { connectedTo: connected.map((r) => r.id) }).catch((err) =>
        console.warn('[rc3-sheets] could not keep the connected places', err)
      );
    }
    const home = homePlaceOf(row, connected);
    // The home's picture; with none, the first connected place that is drawn, said as connected and not as the same room.
    const near = home?.imageRef ? home : connected.find((r) => r.imageRef);
    // #1161: the place is drawn by a background job (the worker builds the same text the page route did), so the
    // page sends what that text is made of. The negatives are the style's and the base set, as the route joined them.
    const baseNegative = bgGenerateImageNegativeV1.render();
    const negatives = negativePrompt?.trim() ? `${negativePrompt.trim()}, ${baseNegative}` : baseNegative;
    const homeReference = {
      ...(near?.imageRef && {
        home: { url: near.imageRef, name: near.label, relation: near !== home ? ('connected' as const) : ('home' as const) },
      }),
      ...(connected.length > 0 && { connectedPlaces: connected.map((r) => r.label) }),
    };
    // #1209: a webtoon place is drawn from its panels; without any, with the project's first style image (E14, E19).
    const drawRow = await withSavedPicks(pid, row, docId, () => placePanelPicks(row, comicRef.current, scenes));
    const panelUrls = (drawRow.comicPanels ?? []).slice(0, MAX_REFERENCES).map((pick) => pick.url);
    const styleUrl =
      comicRef.current.status !== 'off' && panelUrls.length === 0 ? (await getStyleProfile(pid))?.anchors?.[0] : undefined;
    const request = async (prompt: string) => {
      const response = await fetch('/api/bg/orchestrator/submit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        // `source: "rc3"` makes the server check the project, the running drawing and the balance, and keeps the worker
        // from writing the place: the page applies the finished job (`applyBackgroundSheetDraw`).
        body: JSON.stringify({
          projectId: pid,
          bgId: docId,
          bgAngle: BG_ANGLE,
          bgName: row.label,
          prompt,
          aspectRatio: '16:9',
          // No `apiKey`: as the page route did, a place is drawn by the app's provider for the task and its balance is
          // checked. A user's own (Gemini) key would switch the draw to Gemini and skip the balance check.
          source: 'rc3',
          task: 'location_image',
          negatives,
          ...homeReference,
          ...(panelUrls.length > 0 && { panelUrls }),
          ...(styleUrl && { styleUrl }),
        }),
      });
      const body = (await response.json()) as { error?: string; jobId?: string };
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
          body?.error || translate('rc3_sheet_err_draw', readStoredLanguage()),
          personAssocSentences(original)
        );
      }
      // The person-exclusion guard 400s on any mention of a person: drop those sentences, retry once. When every
      // sentence of the description has one, dropping them would send the template alone (style, "no characters",
      // "wide shot"), and the model draws a character on a blank set: refuse instead, and show the sentences.
      const description = promptDescription(row, { setText: Boolean(configRef.current?.backgroundSetText) }) || row.label;
      const hit = findPersonAssoc(description);
      if (hit && stripPersonAssoc(description) === description) {
        throw new PersonGuardError(personAssocMessage(hit), personAssocSentences(description), true);
      }
      const stripped = stripPersonAssoc(original);
      if (stripped !== original && findPersonAssoc(original) !== null) {
        used = stripped;
        ({ response, body } = await request(used));
      }
    }
    if (!response.ok) {
      throw new PlainError(submitFailureText(body ?? {}, translate('rc3_sheet_err_draw', readStoredLanguage())));
    }
    // Stays "drawing" until the job's own snapshot says otherwise (survives closing the page).
    if (!body.jobId) throw new PlainError(translate('rc3_sheet_err_draw', readStoredLanguage()));
    // #1161 D10: what this draw started from, so its history entry keeps it even if the PD edits the description while
    // it runs. The draw itself went through, so a failure is only logged.
    try {
      await markBackgroundSheetDrawPending(pid, docId, {
        jobId: body.jobId,
        // `draw` passes the row read after pending edits landed: the text this draw started from.
        description: row.description,
        ...(copyUsed(row) && { descriptionEn: copyUsed(row) as string }),
        prompt: used,
        ...(panelUrls.length > 0 && { panels: panelUrls }),
        ...(styleUrl && { styleImage: styleUrl }),
      });
    } catch (err) {
      console.warn('[rc3-sheets] could not record the pending place draw', err);
    }
  };

  // Prop Designer jobs of this project (#1001 D4/D5). Rows and jobs load independently, so the
  // snapshot is held and only acted on once rows exist (the initial-snapshot race); the applied-job
  // set and the job's own `completed_at` stamp keep a replay from writing twice (jobs-lost-on-navigation).
  const [jobs, setJobs] = useState<JobQueueDocument[]>([]);
  const jobsRef = useRef<JobQueueDocument[]>([]);
  jobsRef.current = jobs;
  const processedJobIdsRef = useRef(new Set<string>());
  const seenJobStateRef = useRef(new Map<string, string>());

  useEffect(() => {
    processedJobIdsRef.current = new Set();
    seenJobStateRef.current = new Map();
    setJobs([]);
    if (!projectId) return;
    return subscribeToProjectPropDesignJobs(projectId, (next) => {
      if (aliveRef.current) setJobs(next);
    });
  }, [projectId]);

  useEffect(() => {
    if (!projectId || loading || jobs.length === 0) return;
    const sheetRows = rows.filter(
      (r): r is Rc3SheetRow & { docId: string } => r.kind !== 'background' && Boolean(r.docId)
    );
    const latest = latestJobByProp(jobs, sheetRows.map((r) => r.docId));
    for (const row of sheetRows) {
      const job = latest.get(row.docId);
      if (!job) continue;
      const key = rowKey(row);
      // #1182: a failed job is judged against the picture on the card, so the key follows the state it gives.
      const shown = job.status === 'completed' ? null : rowJobState(job, row);
      const seen = `${job.id}:${job.status}:${shown?.status ?? ''}:${shown?.overPicture ? 'over' : ''}`;
      const changed = seenJobStateRef.current.get(key) !== seen;
      seenJobStateRef.current.set(key, seen);

      if (job.status === 'completed') {
        if (processedJobIdsRef.current.has(job.id)) continue;
        processedJobIdsRef.current.add(job.id);
        if (!shouldApplyCompletion(job, row)) {
          if (changed) setState(key, { status: 'idle' });
          continue;
        }
        // S3 fallback: the row's text now, used only when the pending record is for another job.
        const fallback = {
          description: row.description,
          ...(copyUsed(row) && { descriptionEn: copyUsed(row) }),
          references: row.referenceImageRefs,
        };
        void (async () => {
          try {
            // #1020 S4: one transaction lands the image, keeps the one it replaces, and stamps
            // `sheetDrawnAt` with the job's `completed_at`. Every draw has its own S3 URL since
            // #1001 (D1), but the stamp is what the direction compares (#1000 D8). The
            // transaction re-checks it on the fresh doc, so a replay writes nothing (null).
            const written = await applyPropSheetDraw(projectId, row.docId, job, fallback);
            if (written) {
              patchRow(row, {
                imageRef: written.imageRef,
                // S3-005 review R-6: the PD's own edit stays as it is on the row (the transaction keeps it too).
                ...(rowsRef.current.find((r) => rowKey(r) === key)?.promptBasis ? {} : { prompt: written.prompt }),
                sheetDrawnAt: written.sheetDrawnAt,
                currentDraw: written.currentDraw,
                history: written.history,
              });
            } else {
              // Another tab or an earlier visit landed something newer: show what the doc has.
              void refresh();
            }
            setState(key, { status: 'idle' });
          } catch (err) {
            processedJobIdsRef.current.delete(job.id);
            setState(key, { status: 'failed', error: message(err, 'rc3_sheet_err_save_sheet') });
          }
        })();
      } else if (changed && shown) {
        setState(key, shown);
      }
    }
  }, [jobs, rows, loading, projectId, patchRow, setState, refresh]);

  // #1161: the project's place drawings. A place is drawn by a background job marked `source: "rc3"`, so closing the
  // page does not lose it; its picture is applied here, once (the processed set and the transaction's stamp check
  // keep a reload or a second tab from writing twice), exactly as a prop's is above.
  const [bgJobs, setBgJobs] = useState<JobQueueDocument[]>([]);

  useEffect(() => {
    setBgJobs([]);
    if (!projectId) return;
    return subscribeToProjectBgJobs(projectId, (next) => {
      if (aliveRef.current) setBgJobs(next);
    });
  }, [projectId]);

  useEffect(() => {
    if (!projectId || loading || bgJobs.length === 0) return;
    const placeRows = rows.filter(
      (r): r is Rc3SheetRow & { docId: string } => r.kind === 'background' && Boolean(r.docId)
    );
    const latest = latestRc3PlaceJob(bgJobs, placeRows.map((r) => r.docId));
    for (const row of placeRows) {
      const job = latest.get(row.docId);
      if (!job) continue;
      const key = rowKey(row);
      // #1182: a failed job is judged against the picture on the card, so the key follows the state it gives.
      const shown = job.status === 'completed' ? null : rowJobState(job, row);
      const seen = `${job.id}:${job.status}:${shown?.status ?? ''}:${shown?.overPicture ? 'over' : ''}`;
      const changed = seenJobStateRef.current.get(key) !== seen;
      seenJobStateRef.current.set(key, seen);

      if (job.status === 'completed') {
        if (processedJobIdsRef.current.has(job.id)) continue;
        processedJobIdsRef.current.add(job.id);
        if (!shouldApplyCompletion(job, row)) {
          if (changed) setState(key, { status: 'idle' });
          continue;
        }
        // The row's text now, used only when the pending record is for another job.
        const fallback = {
          description: row.description,
          ...(copyUsed(row) && { descriptionEn: copyUsed(row) }),
          bgName: row.label,
        };
        void (async () => {
          try {
            const written = await applyBackgroundSheetDraw(projectId, row.docId, job, fallback);
            if (written) {
              bgMediumImageRef.current.set(row.docId, written.imageRef);
              patchRow(row, {
                imageRef: written.imageRef,
                // R-2 / R-6: an edit saved while this drew stays on the row (the transaction keeps it too).
                ...(rowsRef.current.find((r) => rowKey(r) === key)?.promptBasis ? {} : { prompt: written.prompt }),
                sheetDrawnAt: written.sheetDrawnAt,
                currentDraw: written.currentDraw,
                history: written.history,
              });
              // One record per applied draw, never for a replay. The model is the one that drew (the worker's choice).
              try {
                await recordPromptProvenance(
                  projectId,
                  buildPromptProvenance(
                    bgGenerateImageNegativeV1,
                    job.provider_id === 'seedream'
                      ? job.image_model ?? SEEDREAM_IMAGE_MODEL
                      : job.provider_id === 'openai' ? OPENAI_IMAGE_MODEL : GEMINI_IMAGE_PRO_MODEL,
                    'bg-generate-image'
                  )
                );
              } catch (err) {
                console.warn('[rc3-sheets] could not record the prompt provenance', err);
              }
            } else {
              // Another tab or an earlier visit landed something newer: show what the doc has.
              void refresh();
            }
            setState(key, { status: 'idle' });
          } catch (err) {
            processedJobIdsRef.current.delete(job.id);
            setState(key, { status: 'failed', error: message(err, 'rc3_sheet_err_save_sheet') });
          }
        })();
      } else if (changed && shown) {
        setState(key, shown);
      }
    }
  }, [bgJobs, rows, loading, projectId, patchRow, setState, refresh]);

  const draw = useCallback(
    async (rowAtClick: Rc3SheetRow, identity?: Rc3DrawIdentity, options: Rc3DrawOptions = {}) => {
      const key = rowKey(rowAtClick);
      if (!projectId || drawingRef.current.has(key)) return;
      if (!rowAtClick.docId) {
        setState(key, { status: 'failed', error: translate('rc3_sheet_err_create_first', readStoredLanguage()) });
        return;
      }
      drawingRef.current.add(key);
      setState(key, { status: 'generating' });
      let release: (() => void) | null = null;
      try {
        // Handoff P0-1: the English copy below is an AI call too, so the yes comes before it, not before the drawing only.
        const paid = rc3SheetPaidRequest(projectId, rowAtClick);
        release = await askPaidAhead(paid.url, paid.body);
        if (!release) {
          setState(key, { status: 'idle' });
          return;
        }
        // A prompt or description edit still saving must land first (see `pendingRef`), and an Accept of the prompt
        // guard's suggestion still running (S3-004b fix pass B1), so the draw sends the text the card ends with.
        await Promise.allSettled([...acceptsRef.current]);
        await editsLanded();
        // S3-005 review R-2: the box holds instructions that are not stored (their save failed), and a drawing follows the box's instructions
        // exactly: never draw (a paid call) from others. The card says why; they are saved by leaving the box again.
        const unsaved = promptEditsRef.current.get(projectKey(rowAtClick));
        if (unsaved && unsaved.text !== null) throw new PlainError(unsaved.error ?? translate('rc3_sheet_err_prompt_saving', readStoredLanguage()));
        // CP1.3: a notice speaks of the last draw only.
        setIdentityNoticeState((prev) => {
          if (prev.projectId !== projectId || !(key in prev.byRow)) return prev;
          const byRow = { ...prev.byRow };
          delete byRow[key];
          return { projectId, byRow };
        });
        // #1097 D3: a row with no current English copy gets one first; a failure draws with the description (D4). A row
        // with an edited prompt draws that prompt, not the description, so it needs no copy; one drawn from its approved
        // card uses the card's words.
        const beforeCopy = latestRow(rowAtClick);
        if (!(beforeCopy.promptBasis && beforeCopy.prompt) && !recordLookOf(beforeCopy, pageLooksRef.current)) await ensureDescriptionEn(beforeCopy);
        const row = latestRow(rowAtClick);
        const docId = row.docId ?? rowAtClick.docId;
        if (row.kind === 'character' || row.kind === 'item') {
          // Stays "drawing" until the job's own snapshot says otherwise (survives a reload).
          await submitSheetJob(projectId, row, docId, identity, options);
          return;
        }
        // Stays "drawing" until the job's own snapshot says otherwise (survives a reload).
        await drawBackground(projectId, row, docId);
      } catch (err) {
        setState(key, {
          status: 'failed',
          error: message(err, 'rc3_sheet_err_draw'),
          ...(err instanceof PersonGuardError && err.sentences.length > 0 && { personSentences: err.sentences }),
          ...(err instanceof PersonGuardError && err.nothingLeft && { personNothingLeft: true }),
        });
      } finally {
        release?.();
        drawingRef.current.delete(key);
      }
    },
    // drawCharacter / drawBackground close over these; the server config and the genre are read through refs (CP1.1).
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectId, customApiKey, currentProject, run, setState, patchRow]
  );

  const removeAndDraw = useCallback(
    async (rowAtClick: Rc3SheetRow) => {
      // The PD's last typing first (saved as the button took the focus): the sentences are removed from the newest text,
      // never from an older one. Text that could not be saved is left alone: the draw below refuses, and says why.
      await editsLanded();
      const row = latestRow(rowAtClick);
      if (!row.docId) return;
      // Saved as the PD's edit, so the prompt box shows what is about to be sent.
      if (!unsavedPrompt(row)) await savePrompt(row, stripPersonAssoc(promptToSend(row).prompt));
      await draw(rowAtClick);
    },
    // latestRow / promptToSend close over the same values as draw.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [savePrompt, draw]
  );

  const statesRef = useRef(states);
  statesRef.current = states;
  const restoringRef = useRef(false);

  const restore = useCallback(
    async (rowAtClick: Rc3SheetRow, entry: Rc3SheetDraw) => {
      const key = rowKey(rowAtClick);
      if (!projectId || !rowAtClick.docId) return;
      // S7: never while this row draws (a job could land between the restore and its stamp), and
      // one restore at a time.
      if (restoringRef.current || drawingRef.current.has(key) || statesRef.current[key]?.status === 'generating') {
        return;
      }
      restoringRef.current = true;
      setRestoring(key);
      setRestoreError(null);
      try {
        // A prompt or description edit still saving must land first, as for a draw (and an Accept still running).
        await Promise.allSettled([...acceptsRef.current]);
        await editsLanded();
        const row = latestRow(rowAtClick);
        const docId = row.docId ?? rowAtClick.docId;
        const editBefore = promptEditsRef.current.get(projectKey(row))?.seq;
        let written: Rc3SheetWriteResult;
        if (row.kind === 'background') {
          // The medium angle is the image RC3 draws and restores, not `row.imageRef` (first angle).
          const baseImageRef = bgMediumImageRef.current.get(docId) ?? row.currentDraw?.imageRef ?? null;
          written = await restoreBackgroundSheet(projectId, docId, {
            entryImageRef: entry.imageRef,
            baseImageRef,
            stamp: restoreStamp({ now: Date.now(), sheetDrawnAt: row.sheetDrawnAt }),
          });
          bgMediumImageRef.current.set(docId, written.imageRef);
        } else {
          // S6: newer than the newest job too, so the job this replaces never lands again.
          const latestJob = latestJobByProp(jobsRef.current, [docId]).get(docId);
          written = await restorePropSheet(projectId, docId, {
            entryImageRef: entry.imageRef,
            baseImageRef: row.imageRef,
            stamp: restoreStamp({
              now: Date.now(),
              sheetDrawnAt: row.sheetDrawnAt,
              latestJobCompletedAt: latestJob?.completed_at ?? null,
            }),
          });
        }
        patchRow(row, {
          imageRef: written.imageRef,
          prompt: written.prompt,
          promptSourceKo: written.promptSourceKo,
          promptBasis: written.promptBasis,
          sheetDrawnAt: written.sheetDrawnAt,
          currentDraw: written.currentDraw,
          history: written.history,
        });
        // R-2: the PD brought back an earlier drawing with its own prompt; text that never got stored gives way to it (not
        // what they typed since they pressed).
        if (editBefore !== undefined && promptEditsRef.current.get(projectKey(row))?.seq === editBefore) {
          setPromptEdit(projectKey(row), null);
          clearPromptError(row);
        }
      } catch (err) {
        if (err instanceof Rc3SheetRestoreError) {
          if (aliveRef.current) setRestoreError({ rowKey: key, code: err.code });
          // The doc moved underneath this page (another tab, a pipeline A page): show what it has.
          await refresh();
        } else {
          console.warn('[rc3-sheets] restore failed', err);
          if (aliveRef.current) setRestoreError({ rowKey: key, code: 'generic' });
        }
      } finally {
        restoringRef.current = false;
        if (aliveRef.current) setRestoring(null);
      }
    },
    // latestRow reads rowsRef only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectId, patchRow, refresh]
  );

  // Batch 12: the PD says an existing sheet stands for this row's (renamed) ID.
  const linkOrphan = useCallback(
    async (row: Rc3SheetRow, docId: string) => {
      if (!projectId) return;
      if (row.kind === 'background') {
        await updateBackground(projectId, docId, {
          rc3Aliases: arrayUnion(row.id),
        } as unknown as Parameters<typeof updateBackground>[2]);
      } else {
        await updateProp(projectId, docId, {
          rc3Aliases: arrayUnion(row.id),
        } as unknown as Parameters<typeof updateProp>[2]);
      }
      await refresh();
    },
    [projectId, refresh]
  );

  // Step 3 M0 (S3-004b CP4.2, O-11): what the prompt guard suggests leaving out of a character's story description;
  // only while the guard is on. Nothing leaves a request until the PD accepts: the description is then saved without
  // the parts, as the PD's own edit, and an edited description or prompt is never filtered again.
  const guardOn = Boolean(config?.step3SheetPromptGuard);
  const storyTextOf = (row: Rc3SheetRow): string => rc3CharacterSourceText(row.id, glossaryRef.current, storyPack);
  const lookSuggestion = (row: Rc3SheetRow, options: { faceHidden?: boolean } = {}): Rc3LookSuggestion | null =>
    // B1: none while the row's description edit is unsaved (the PD's text is only in the box until they save it).
    unsavedDescriptionRef.current.has(projectKey(row))
      ? null
      : rc3LookSuggestion(row, {
          guardOn: promptGuardRef.current,
          sourceDescription: promptGuardRef.current ? storyTextOf(row) : null,
          faceHidden: options.faceHidden,
        });
  const lookSuggestionAccepting = (row: Rc3SheetRow): boolean => accepting.includes(rowKey(row));
  const faceHiddenInStory = (row: Rc3SheetRow): boolean =>
    rc3FaceHiddenInStory(row, { guardOn: promptGuardRef.current, sourceDescription: promptGuardRef.current ? storyTextOf(row) : null });

  // M0 CP1.3: only with identity assets on, as the notices only come from linked draws; only this project's.
  const identityOn = Boolean(config?.identityAssets);
  const identityNotices = identityNoticeState.projectId === projectId ? identityNoticeState.byRow : NO_NOTICES;

  // Step 3 M0 (S3-005): only with the server's Step 3 switch on; off, the hook returns what it did before M0.
  const step3 = Boolean(config?.step3Foundation);
  const sameEntity = useMemo(
    () => (step3 ? sameEntitySuggestions({ glossary: glossaryRef.current, rows }) : []),
    [step3, rows]
  );

  return {
    rows, loading, creating, error, states, styleText: stylePrompt(), backgroundSetText: Boolean(configRef.current?.backgroundSetText), outputLanguage: projectOutputLanguage(currentProject), refresh, createEntries, draw, defaultPrompt,
    nextDrawing, saveDescription, saveConnections, descriptionUnchanged, savePrompt, rebuildPrompt, unsavedPrompt, addReferences, removeReference, removeAndDraw, restore, restoring,
    restoreError, linkOrphan, cardPicture, saveComicPicks, saveComicMatch, ...(step3 ? { sameEntity } : {}),
    // C-12 (review C12-R-M3): only with sheets from records on, so the step's API is as before with it off.
    ...(sheetFromRecord ? { recordLook: (row: Rc3SheetRow) => recordLookOf(row, pageLooksRef.current) } : {}),
    ...(guardOn ? { lookSuggestion, acceptLookSuggestion, keepLookSuggestion, lookSuggestionAccepting, faceHiddenInStory } : {}),
    ...(identityOn ? { identityNotices } : {}),
  };
}
