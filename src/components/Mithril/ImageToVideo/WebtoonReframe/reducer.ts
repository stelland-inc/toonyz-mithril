import { WebtoonReframeState, WebtoonPageState, WebtoonPanelState } from './types';

export const initialState: WebtoonReframeState = {
  pages: [],
  panels: [],
  targetWidth: 800,
  // targetAspectRatio/stylePrompt are no longer exposed in the UI. The backend
  // scales each panel to targetWidth keeping its native aspect ratio, so neither
  // shapes normal output. They're retained in state (and the submit payload) only
  // because the backend uses targetAspectRatio as a fallback when a source panel's
  // pixel dimensions can't be decoded; stylePrompt is sent but currently unused.
  targetAspectRatio: 0.75,
  stylePrompt: '',
  isDetecting: false,
  isReframing: false,
};

export type WebtoonReframeAction =
  | { type: 'SET_PAGES'; pages: WebtoonPageState[] }
  | { type: 'SET_PANELS'; panels: WebtoonPanelState[] }
  | { type: 'SET_CONFIG'; targetWidth?: number; targetAspectRatio?: number; stylePrompt?: string }
  | { type: 'UPDATE_PAGE'; pageIndex: number; updates: Partial<WebtoonPageState> }
  | { type: 'UPDATE_PANEL'; panelIndex: number; updates: Partial<WebtoonPanelState> }
  | { type: 'SET_DETECTING'; isDetecting: boolean }
  | { type: 'SET_REFRAMING'; isReframing: boolean };

export function webtoonReframeReducer(
  state: WebtoonReframeState,
  action: WebtoonReframeAction
): WebtoonReframeState {
  switch (action.type) {
    case 'SET_PAGES':
      return { ...state, pages: action.pages };

    case 'SET_PANELS':
      return { ...state, panels: action.panels };

    case 'SET_CONFIG':
      return {
        ...state,
        targetWidth: action.targetWidth ?? state.targetWidth,
        targetAspectRatio: action.targetAspectRatio ?? state.targetAspectRatio,
        stylePrompt: action.stylePrompt ?? state.stylePrompt,
      };

    case 'UPDATE_PAGE':
      return {
        ...state,
        pages: state.pages.map((page) =>
          page.pageIndex === action.pageIndex
            ? { ...page, ...action.updates }
            : page
        ),
      };

    case 'UPDATE_PANEL':
      return {
        ...state,
        panels: state.panels.map((panel) =>
          panel.panelIndex === action.panelIndex
            ? { ...panel, ...action.updates }
            : panel
        ),
      };

    case 'SET_DETECTING':
      return { ...state, isDetecting: action.isDetecting };

    case 'SET_REFRAMING':
      return { ...state, isReframing: action.isReframing };

    default:
      return state;
  }
}
