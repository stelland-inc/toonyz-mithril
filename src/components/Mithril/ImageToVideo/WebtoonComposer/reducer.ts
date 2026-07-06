import type { BubbleItem } from '../WebtoonReframe/types';
import type {
  BubblePositionOverride,
  ComposerPanel,
  PanelTransformOverride,
  SfxItem,
  WebtoonComposerState,
  WebtoonSliceManifestItem,
} from './types';

export const initialState: WebtoonComposerState = {
  panels: [],
  panelOrder: [],
  pageBreaks: [],
  pageBreaksUserEdited: false,
  bubblesByPage: {},
  gutterPx: 0,
  backgroundColor: '#ffffff',
  canvasSectionColors: {},
  perPanelPadding: 0,
  webtoonWidth: 800,
  maxSliceHeight: 16000,
  panelsPerPage: 5,
  bubbleOverrides: {},
  panelOverrides: {},
  hiddenBubbleIds: [],
  sfxItems: [],
  slices: [],
  isLoading: false,
  isStitching: false,
  isExporting: false,
  statusMessage: '',
};

export type WebtoonComposerAction =
  | {
      type: 'SET_DATA';
      panels: ComposerPanel[];
      panelOrder: number[];
      bubblesByPage: Record<number, BubbleItem[]>;
    }
  | {
      type: 'SET_CONFIG';
      gutterPx?: number;
      backgroundColor?: string;
      perPanelPadding?: number;
      webtoonWidth?: number;
      maxSliceHeight?: number;
      panelsPerPage?: number;
    }
  | { type: 'SET_PANEL_ORDER'; panelOrder: number[] }
  | { type: 'SET_PAGE_BREAKS'; pageBreaks: number[] }
  | { type: 'ADD_PAGE_BREAK'; position: number }
  | { type: 'REMOVE_PAGE_BREAK'; position: number }
  | { type: 'SET_CANVAS_SECTION_COLOR'; sectionIndex: number; color: string }
  | { type: 'RESET_CANVAS_SECTION_COLORS' }
  | {
      type: 'SET_BUBBLE_OVERRIDE';
      bubbleId: string;
      override: BubblePositionOverride;
    }
  | { type: 'RESET_BUBBLE_OVERRIDES' }
  | {
      type: 'SET_PANEL_OVERRIDE';
      panelIndex: number;
      override: PanelTransformOverride;
    }
  | { type: 'RESET_PANEL_OVERRIDES' }
  | { type: 'TOGGLE_BUBBLE_HIDDEN'; bubbleId: string }
  | { type: 'CLEAR_HIDDEN_BUBBLES' }
  | {
      /**
       * Seed initial positions for bubbles that do NOT yet have an override.
       * Entries in `seeds` are skipped when the bubble id is already present in
       * `bubbleOverrides`, making this idempotent and safe to call after load.
       */
      type: 'SEED_BUBBLE_OVERRIDES';
      seeds: Record<string, BubblePositionOverride>;
    }
  | {
      type: 'RESTORE_SETTINGS';
      gutterPx: number;
      backgroundColor: string;
      perPanelPadding: number;
      webtoonWidth: number;
      maxSliceHeight: number;
      panelsPerPage: number;
      canvasSectionColors: Record<number, string>;
      panelOrder: number[];
      pageBreaks: number[];
      pageBreaksUserEdited: boolean;
      bubbleOverrides: Record<string, BubblePositionOverride>;
      panelOverrides: Record<number, PanelTransformOverride>;
      hiddenBubbleIds: string[];
      sfxItems?: SfxItem[];
      slices: WebtoonSliceManifestItem[];
    }
  | { type: 'ADD_SFX'; item: SfxItem }
  | { type: 'UPDATE_SFX'; id: string; patch: Partial<Omit<SfxItem, 'id'>> }
  | { type: 'DELETE_SFX'; id: string }
  | { type: 'SET_SLICES'; slices: WebtoonSliceManifestItem[] }
  | { type: 'SET_LOADING'; isLoading: boolean }
  | { type: 'SET_STITCHING'; isStitching: boolean }
  | { type: 'SET_EXPORTING'; isExporting: boolean }
  | { type: 'SET_STATUS'; statusMessage: string }
  | {
      type: 'UPDATE_BUBBLE_IMAGE';
      pageIndex: number;
      bubbleId: string;
      imageRef: string;
      bboxOnPage: { x: number; y: number; w: number; h: number };
    }
  | { type: 'PATCH_PANEL_DIMS'; imageRef: string; naturalW: number; naturalH: number };

/**
 * Sort ascending, dedupe, and clamp page-break positions to the valid open
 * range (0, panelCount). Position 0 is the implicit first page and is never
 * stored; a break at/after panelCount is out of range.
 */
export function normalizePageBreaks(breaks: number[], panelCount: number): number[] {
  return Array.from(new Set(breaks))
    .filter((p) => Number.isInteger(p) && p > 0 && p < panelCount)
    .sort((a, b) => a - b);
}

export function webtoonComposerReducer(
  state: WebtoonComposerState,
  action: WebtoonComposerAction
): WebtoonComposerState {
  switch (action.type) {
    case 'SET_DATA':
      // Reset settings + slices to defaults so stale state from a previous
      // project never bleeds through. RESTORE_SETTINGS (dispatched only when a
      // saved doc exists) overrides these afterwards.
      return {
        ...state,
        panels: action.panels,
        panelOrder: action.panelOrder,
        pageBreaks: initialState.pageBreaks,
        pageBreaksUserEdited: initialState.pageBreaksUserEdited,
        bubblesByPage: action.bubblesByPage,
        gutterPx: initialState.gutterPx,
        backgroundColor: initialState.backgroundColor,
        canvasSectionColors: {},
        perPanelPadding: initialState.perPanelPadding,
        webtoonWidth: initialState.webtoonWidth,
        maxSliceHeight: initialState.maxSliceHeight,
        panelsPerPage: initialState.panelsPerPage,
        bubbleOverrides: {},
        panelOverrides: {},
        hiddenBubbleIds: [],
        sfxItems: [],
        slices: initialState.slices,
      };

    case 'SET_CONFIG':
      return {
        ...state,
        gutterPx: action.gutterPx ?? state.gutterPx,
        backgroundColor: action.backgroundColor ?? state.backgroundColor,
        perPanelPadding: action.perPanelPadding ?? state.perPanelPadding,
        webtoonWidth: action.webtoonWidth ?? state.webtoonWidth,
        maxSliceHeight: action.maxSliceHeight ?? state.maxSliceHeight,
        panelsPerPage: action.panelsPerPage ?? state.panelsPerPage,
      };

    case 'SET_PANEL_ORDER':
      return { ...state, panelOrder: action.panelOrder };

    case 'SET_PAGE_BREAKS':
      return {
        ...state,
        pageBreaks: normalizePageBreaks(action.pageBreaks, state.panelOrder.length),
        // Wholesale page-break writes (e.g. auto-split) are a user action, so
        // mark the doc user-edited — otherwise the loader's empty-breaks re-seed
        // could fight a high-N auto-split that legitimately yields no breaks.
        pageBreaksUserEdited: true,
      };

    case 'ADD_PAGE_BREAK':
      return {
        ...state,
        pageBreaks: normalizePageBreaks(
          [...state.pageBreaks, action.position],
          state.panelOrder.length
        ),
        pageBreaksUserEdited: true,
      };

    case 'REMOVE_PAGE_BREAK':
      return {
        ...state,
        pageBreaks: state.pageBreaks.filter((p) => p !== action.position),
        pageBreaksUserEdited: true,
      };

    case 'SET_CANVAS_SECTION_COLOR':
      return {
        ...state,
        canvasSectionColors: {
          ...state.canvasSectionColors,
          [action.sectionIndex]: action.color,
        },
      };

    case 'RESET_CANVAS_SECTION_COLORS':
      return { ...state, canvasSectionColors: {} };

    case 'SET_BUBBLE_OVERRIDE':
      return {
        ...state,
        bubbleOverrides: {
          ...state.bubbleOverrides,
          [action.bubbleId]: action.override,
        },
      };

    case 'RESET_BUBBLE_OVERRIDES':
      return { ...state, bubbleOverrides: {} };

    case 'SET_PANEL_OVERRIDE':
      return {
        ...state,
        panelOverrides: {
          ...state.panelOverrides,
          [action.panelIndex]: action.override,
        },
      };

    case 'RESET_PANEL_OVERRIDES':
      return { ...state, panelOverrides: {} };

    case 'TOGGLE_BUBBLE_HIDDEN': {
      const hidden = new Set(state.hiddenBubbleIds);
      if (hidden.has(action.bubbleId)) {
        hidden.delete(action.bubbleId);
      } else {
        hidden.add(action.bubbleId);
      }
      return { ...state, hiddenBubbleIds: Array.from(hidden) };
    }

    case 'CLEAR_HIDDEN_BUBBLES':
      return { ...state, hiddenBubbleIds: [] };

    case 'SEED_BUBBLE_OVERRIDES': {
      // Only add entries for bubbles that don't already have a saved override.
      const incoming = action.seeds;
      const existing = state.bubbleOverrides;
      const merged: Record<string, BubblePositionOverride> = { ...existing };
      for (const [id, pos] of Object.entries(incoming)) {
        if (!(id in merged)) {
          merged[id] = pos;
        }
      }
      return { ...state, bubbleOverrides: merged };
    }

    case 'RESTORE_SETTINGS':
      return {
        ...state,
        gutterPx: action.gutterPx,
        backgroundColor: action.backgroundColor,
        canvasSectionColors: action.canvasSectionColors,
        perPanelPadding: action.perPanelPadding,
        webtoonWidth: action.webtoonWidth,
        maxSliceHeight: action.maxSliceHeight,
        panelsPerPage: action.panelsPerPage,
        panelOrder: action.panelOrder,
        pageBreaks: normalizePageBreaks(action.pageBreaks, action.panelOrder.length),
        pageBreaksUserEdited: action.pageBreaksUserEdited,
        bubbleOverrides: action.bubbleOverrides,
        panelOverrides: action.panelOverrides,
        hiddenBubbleIds: action.hiddenBubbleIds,
        sfxItems: action.sfxItems ?? [],
        slices: action.slices,
      };

    case 'ADD_SFX':
      return { ...state, sfxItems: [...state.sfxItems, action.item] };

    case 'UPDATE_SFX':
      return {
        ...state,
        sfxItems: state.sfxItems.map((s) =>
          s.id === action.id ? { ...s, ...action.patch } : s
        ),
      };

    case 'DELETE_SFX':
      return {
        ...state,
        sfxItems: state.sfxItems.filter((s) => s.id !== action.id),
      };

    case 'SET_SLICES':
      return { ...state, slices: action.slices };

    case 'SET_LOADING':
      return { ...state, isLoading: action.isLoading };

    case 'SET_STITCHING':
      return { ...state, isStitching: action.isStitching };

    case 'SET_EXPORTING':
      return { ...state, isExporting: action.isExporting };

    case 'SET_STATUS':
      return { ...state, statusMessage: action.statusMessage };

    case 'UPDATE_BUBBLE_IMAGE': {
      const pageBubbles = state.bubblesByPage[action.pageIndex] ?? [];
      const updatedByPage = pageBubbles.map((b) =>
        b.id === action.bubbleId ? { ...b, imageRef: action.imageRef, bboxOnPage: action.bboxOnPage } : b
      );
      // Also update the imageRef inside panels[i].bubbles so ensureImages picks up
      // the new URL on the next stitch (ensureImages reads stateRef.current.panels).
      const updatedPanels = state.panels.map((panel) => ({
        ...panel,
        bubbles: panel.bubbles.map((b) =>
          b.id === action.bubbleId ? { ...b, imageRef: action.imageRef, bboxOnPage: action.bboxOnPage } : b
        ),
      }));
      return {
        ...state,
        bubblesByPage: { ...state.bubblesByPage, [action.pageIndex]: updatedByPage },
        panels: updatedPanels,
      };
    }

    case 'PATCH_PANEL_DIMS':
      return {
        ...state,
        panels: state.panels.map((p) =>
          p.imageRef === action.imageRef
            ? { ...p, naturalW: action.naturalW, naturalH: action.naturalH }
            : p
        ),
      };

    default:
      return state;
  }
}
