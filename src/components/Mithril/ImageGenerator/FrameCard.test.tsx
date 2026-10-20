// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, fireEvent, cleanup } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { ToastProvider } from '@/hooks/use-toast';
import FrameCard from './FrameCard';
import type { ImageGenFrame } from './types';
import type { PromptReadingTranslation } from '../hooks/usePromptReadingTranslation';

const ENGLISH = 'Medium shot of C_ELISA_BEFORE_30 at the window, warm afternoon light.';
const KOREAN =
  // eslint-disable-next-line mithril/no-raw-hangul -- test fixture standing in for model output, not UI copy
  'C_ELISA_BEFORE_30가 창가에 서 있는 미디엄 샷, 따뜻한 오후 햇살.';
const KOREAN_EDIT =
  // eslint-disable-next-line mithril/no-raw-hangul -- test fixture standing in for director input, not UI copy
  'C_ELISA_BEFORE_30가 창가에 서 있는 클로즈업, 차가운 새벽 빛.';
const ENGLISH_AFTER_EDIT = 'Close-up of C_ELISA_BEFORE_30 at the window, cold dawn light.';

const frame: ImageGenFrame = {
  id: 'frame-1',
  sceneIndex: 0,
  clipIndex: 0,
  frameLabel: '1A',
  frameNumber: '0101A',
  shotGroup: 1,
  prompt: ENGLISH,
  // eslint-disable-next-line mithril/no-raw-hangul -- storyboard fixture data, not UI copy
  story: '엘리사가 창가에 선다.',
  backgroundId: '3-2',
  refFrame: '',
  imageUrl: null,
  imageBase64: null,
  status: 'pending',
  isLoading: false,
  remixPrompt: '',
  remixImageUrl: null,
  remixImageBase64: null,
  hasDrawingEdits: false,
  editedImageUrl: null,
  inpaintedImageUrl: null,
};

/** Stands in for the real hook: pretends the EN->KO rendering already resolved. */
function makeReadTranslation(active: boolean): PromptReadingTranslation {
  return {
    active,
    registerNode: vi.fn(),
    getDisplay: (text: string, sourceKo?: string | null) => {
      if (sourceKo) return { text: sourceKo, isTranslated: true, isLoading: false };
      return active && text === ENGLISH
        ? { text: KOREAN, isTranslated: true, isLoading: false }
        : { text, isTranslated: false, isLoading: false };
    },
  };
}

function renderCard(props: Partial<ComponentProps<typeof FrameCard>> = {}) {
  const onPromptChange = vi.fn();
  const onPromptSourceKoChange = vi.fn();
  const utils = render(
    <LanguageProvider>
      <ToastProvider>
      <FrameCard
        frame={frame}
        onPromptChange={onPromptChange}
        onBgChange={vi.fn()}
        onRefChange={vi.fn()}
        onGenerate={vi.fn()}
        onEdit={vi.fn()}
        onDownload={vi.fn()}
        onOpenModal={vi.fn()}
        isBatchRunning={false}
        globalIdx={0}
        characterAssets={[]}
        readTranslation={makeReadTranslation(true)}
        onPromptSourceKoChange={onPromptSourceKoChange}
        projectId="p1"
        {...props}
      />
      </ToastProvider>
    </LanguageProvider>
  );
  return { ...utils, onPromptChange, onPromptSourceKoChange };
}

const openPanel = () =>
  fireEvent.click(screen.getByRole('button', { expanded: false }));
/** The prompt editor specifically — the panel also holds bg-id and ref inputs. */
const editor = () => document.querySelector('textarea') as HTMLTextAreaElement;

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn(async () => ({
    ok: true,
    json: async () => ({
      text: ENGLISH_AFTER_EDIT,
      translated: true,
      maskedTokens: [],
    }),
  }));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('FrameCard prompt language (#804)', () => {
  // The collapsed bar is the reference for what the provider actually gets,
  // so it stays English regardless of the UI language.
  it('shows English in the collapsed bar while the language is Korean', () => {
    renderCard();
    expect(screen.getByText(ENGLISH)).toBeTruthy();
    expect(screen.queryByText(KOREAN)).toBeNull();
  });

  it('still shows English in the collapsed bar with no reading layer', () => {
    renderCard({ readTranslation: undefined });
    expect(screen.getByText(ENGLISH)).toBeTruthy();
  });

  it('opens the editor in Korean when the language is Korean', () => {
    renderCard();
    openPanel();
    expect(editor().value).toBe(KOREAN);
  });

  it('opens the editor in English when the language is not Korean', () => {
    renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    expect(editor().value).toBe(ENGLISH);
  });

  it('opens the editor in English when there is no project id to translate with', () => {
    renderCard({ projectId: undefined });
    openPanel();
    expect(editor().value).toBe(ENGLISH);
  });

  // The load-bearing guarantee: a Korean edit round-trips back to English
  // before it can replace the prompt the provider receives.
  it('translates a Korean edit back to English on save', async () => {
    const { onPromptChange, onPromptSourceKoChange } = renderCard();
    openPanel();
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    await act(async () => {
      fireEvent.click(screen.getByText(translate('storyboard_edit_save', 'ko')));
    });
    expect(onPromptChange).toHaveBeenCalledWith('frame-1', ENGLISH_AFTER_EDIT);
    expect(onPromptSourceKoChange).toHaveBeenCalledWith('frame-1', KOREAN_EDIT);
  });

  it('never writes the Korean draft into the prompt while typing', () => {
    const { onPromptChange } = renderCard();
    openPanel();
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    expect(onPromptChange).not.toHaveBeenCalled();
  });

  it('keeps writing English straight through when the editor is in English', () => {
    const { onPromptChange } = renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    fireEvent.change(editor(), { target: { value: `${ENGLISH} Close on her hands.` } });
    expect(onPromptChange).toHaveBeenCalledWith(
      'frame-1',
      `${ENGLISH} Close on her hands.`
    );
  });

  // The rendering arrives after the panel opens, so the editor has to say so
  // rather than presenting editable English that silently becomes Korean.
  it('locks the editor while the Korean rendering is still in flight', () => {
    const pending: PromptReadingTranslation = {
      active: true,
      registerNode: vi.fn(),
      getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: true }),
    };
    renderCard({ readTranslation: pending });
    openPanel();
    expect(editor().disabled).toBe(true);
    expect(
      (screen.getByText(translate('prompt_translate_translating', 'ko')) as HTMLElement)
    ).toBeTruthy();
  });

  // #803's free hit: a frame the director already wrote Korean for needs no
  // model call to reopen.
  it('seeds the editor from the stored Korean without a model call', () => {
    renderCard({ frame: { ...frame, promptSourceKo: KOREAN_EDIT } });
    openPanel();
    expect(editor().value).toBe(KOREAN_EDIT);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  // Registration moved from the card root to the panel: a collapsed grid must
  // not pay for renderings nobody opened.
  it('registers for translation only once the editor is open', () => {
    const readTranslation = makeReadTranslation(true);
    renderCard({ readTranslation });
    expect(readTranslation.registerNode).not.toHaveBeenCalledWith(
      expect.anything(),
      ENGLISH,
      'image'
    );
    openPanel();
    expect(readTranslation.registerNode).toHaveBeenCalledWith(
      expect.anything(),
      ENGLISH,
      'image'
    );
  });
});

describe('FrameCard references (#967)', () => {
  const references = [
    { url: 'https://cdn/taeuk.png', label: 'C_TAEUK_PRESENT (Taeuk)', role: 'sheet', loaded: true },
    { url: 'https://cdn/throne.png', label: 'Background: Throne room', role: 'background', loaded: false },
  ];
  const title = (n: number) => translate('imagegen_refs_title', 'ko').replace('{n}', String(n));

  it('shows the references strip for a frame that has them', () => {
    renderCard({ frame: { ...frame, references } });
    expect(screen.getByRole('button', { name: title(2) })).toBeTruthy();
  });

  it('opens the image modal from a reference thumbnail', () => {
    const onOpenModal = vi.fn();
    renderCard({ frame: { ...frame, references }, onOpenModal });
    fireEvent.click(screen.getByRole('button', { name: title(2) }));
    fireEvent.click(screen.getByRole('button', { name: /Taeuk/ }));
    expect(onOpenModal).toHaveBeenCalledWith('https://cdn/taeuk.png');
  });

  it('renders a frame saved before references were recorded, with no strip', () => {
    renderCard({ frame });
    expect(screen.queryByRole('button', { name: /참조 이미지/ })).toBeNull();
    expect(screen.getByText(frame.story)).toBeTruthy();
  });

  it('shows the missing-sheet warning without any recorded references', () => {
    renderCard({ frame, missingSheets: ['C_ELISA_PRESENT'] });
    expect(
      screen.getByText(translate('imagegen_refs_missing_sheet', 'ko').replace('{name}', 'Elisa')),
    ).toBeTruthy();
  });
});
