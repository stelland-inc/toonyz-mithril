import type { BubbleItem } from '../WebtoonReframe/types';
import type {
  BubblePositionOverride,
  ComposerPanel,
  WebtoonComposerState,
  WebtoonSliceManifestItem,
} from './types';

export const initialState: WebtoonComposerState = {
  panels: [],
  panelOrder: [],
  bubblesByPage: {},
  gutterPx: 0,
  backgroundColor: '#ffffff',
  perPanelPadding: 0,
  webtoonWidth: 800,
  maxSliceHeight: 1280,
  bubbleOverrides: {},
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
    }
  | { type: 'SET_PANEL_ORDER'; panelOrder: number[] }
  | {
      type: 'SET_BUBBLE_OVERRIDE';
      bubbleId: string;
      override: BubblePositionOverride;
    }
  | { type: 'RESET_BUBBLE_OVERRIDES' }
  | {
      type: 'RESTORE_SETTINGS';
      gutterPx: number;
      backgroundColor: string;
      perPanelPadding: number;
      webtoonWidth: number;
      maxSliceHeight: number;
      panelOrder: number[];
      bubbleOverrides: Record<string, BubblePositionOverride>;
      slices: WebtoonSliceManifestItem[];
    }
  | { type: 'SET_SLICES'; slices: WebtoonSliceManifestItem[] }
  | { type: 'SET_LOADING'; isLoading: boolean }
  | { type: 'SET_STITCHING'; isStitching: boolean }
  | { type: 'SET_EXPORTING'; isExporting: boolean }
  | { type: 'SET_STATUS'; statusMessage: string };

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
        bubblesByPage: action.bubblesByPage,
        gutterPx: initialState.gutterPx,
        backgroundColor: initialState.backgroundColor,
        perPanelPadding: initialState.perPanelPadding,
        webtoonWidth: initialState.webtoonWidth,
        maxSliceHeight: initialState.maxSliceHeight,
        bubbleOverrides: {},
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
      };

    case 'SET_PANEL_ORDER':
      return { ...state, panelOrder: action.panelOrder };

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

    case 'RESTORE_SETTINGS':
      return {
        ...state,
        gutterPx: action.gutterPx,
        backgroundColor: action.backgroundColor,
        perPanelPadding: action.perPanelPadding,
        webtoonWidth: action.webtoonWidth,
        maxSliceHeight: action.maxSliceHeight,
        panelOrder: action.panelOrder,
        bubbleOverrides: action.bubbleOverrides,
        slices: action.slices,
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

    default:
      return state;
  }
}
