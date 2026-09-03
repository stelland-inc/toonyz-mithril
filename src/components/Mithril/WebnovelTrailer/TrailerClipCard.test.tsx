// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import type { ComponentProps } from 'react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { PromptReadingTranslation } from '../hooks/usePromptReadingTranslation';
import type { WebnovelTrailerFrame } from './types';

// The stage module pulls in Firestore, the video orchestrator and the inpaint
// editor at import time. None of them are reachable from the card, so they are
// stubbed rather than initialised — this test only exercises TrailerClipCard.
vi.mock('../MithrilContext', () => ({ useMithril: () => ({}) }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProject: null }) }));
vi.mock('../services/firestore', () => ({}));
vi.mock('../services/firestore/storyboard', () => ({}));
vi.mock('../services/firestore/projects', () => ({}));
vi.mock('../services/firestore/storyAdaptation', () => ({}));
vi.mock('../VideoGenerator/useVideoOrchestrator', () => ({ useVideoOrchestrator: () => ({}) }));
vi.mock('@/components/Mithril/VideoInpaint/VideoInpaintEditor', () => ({ default: () => null }));

const { TrailerClipCard } = await import('./index');

const ENGLISH =
  'Slow dolly in on C_ELISA_BEFORE_30 at the window, warm afternoon light, subtle hair movement.';
const KOREAN =
  // eslint-disable-next-line mithril/no-raw-hangul -- test fixture standing in for model output, not UI copy
  'C_ELISA_BEFORE_30를 향해 천천히 달리 인, 따뜻한 오후 햇살, 미세한 머리카락 움직임.';
const KOREAN_EDIT =
  // eslint-disable-next-line mithril/no-raw-hangul -- test fixture standing in for director input, not UI copy
  'C_ELISA_BEFORE_30를 향해 빠르게 줌 인, 차가운 새벽 빛.';

const frame: WebnovelTrailerFrame = {
  id: 'clip-1',
  rowIndex: 0,
  partIndex: 0,
  frameNumber: '0101',
  shotGroup: 1,
  sceneIndex: 0,
  clipIndex: 0,
  selectedVariant: 'A',
  veoPrompt: '',
  referenceFilename: '',
  videoPromptA: ENGLISH,
  imageUrlA: 'https://cdn.example/a.png',
  imageUrlB: null,
  imageUrlC: null,
  imageUrlD: null,
  imageData: null,
  endFrameData: null,
  imageUrl: null,
  videoUrl: null,
  jobId: null,
  s3FileName: null,
  status: 'idle',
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

function renderCard(props: Partial<ComponentProps<typeof TrailerClipCard>> = {}) {
  const onUpdatePrompt = vi.fn();
  const onCommitPrompt = vi.fn();
  const onGenerate = vi.fn();
  const utils = render(
    <LanguageProvider>
      <TrailerClipCard
        frame={frame}
        globalProvider="seedance"
        onGenerate={onGenerate}
        onRegenerate={vi.fn()}
        onCancel={vi.fn()}
        onGenerateAllVariants={vi.fn()}
        onDelete={vi.fn()}
        onUpdatePrompt={onUpdatePrompt}
        onCommitPrompt={onCommitPrompt}
        onKeepKoreanPrompt={vi.fn()}
        onUpdateStartImage={vi.fn()}
        onUpdateVariantImage={vi.fn()}
        onUpdateDuration={vi.fn()}
        onUpdateVideoApi={vi.fn()}
        onSelectVariant={vi.fn()}
        onEdit={vi.fn()}
        requestDelete={vi.fn()}
        readTranslation={makeReadTranslation(true)}
        {...props}
      />
    </LanguageProvider>
  );
  return { ...utils, onUpdatePrompt, onCommitPrompt, onGenerate };
}

/**
 * The collapsed prompt bar. Selected by its label rather than by role — the
 * card also carries a regenerate dropdown and per-variant thumbnails.
 */
const openPanel = () => {
  const label = screen.getByText(`${translate('trailer_video_prompt', 'ko')} (A)`);
  fireEvent.click(label.closest('button') as HTMLButtonElement);
};

const startEditing = () =>
  fireEvent.click(screen.getByTitle(translate('trailer_edit_prompt', 'ko')));

const editor = () => document.querySelector('textarea') as HTMLTextAreaElement;

const generateButton = () =>
  screen.getByText(`${translate('sora_clip_generate', 'ko')} A`) as HTMLButtonElement;

afterEach(cleanup);

describe('TrailerClipCard prompt reading layer (#804)', () => {
  it('renders the prompt in Korean while the language is Korean', () => {
    renderCard();
    openPanel();
    expect(screen.getByText(KOREAN)).toBeTruthy();
    expect(screen.queryByText(ENGLISH)).toBeNull();
  });

  it('renders the canonical English when there is no reading layer', () => {
    renderCard({ readTranslation: undefined });
    openPanel();
    expect(screen.getByText(ENGLISH)).toBeTruthy();
  });

  it('renders the canonical English when the language is not Korean', () => {
    renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    expect(screen.getByText(ENGLISH)).toBeTruthy();
  });

  // Registration is on the expanded panel, not the card: a collapsed grid must
  // not pay for renderings nobody opened.
  it('registers for translation only once the panel is open', () => {
    const readTranslation = makeReadTranslation(true);
    renderCard({ readTranslation });
    expect(readTranslation.registerNode).not.toHaveBeenCalledWith(
      expect.anything(),
      ENGLISH,
      'video'
    );
    openPanel();
    expect(readTranslation.registerNode).toHaveBeenCalledWith(
      expect.anything(),
      ENGLISH,
      'video'
    );
  });

  // #803's free hit: a clip the director already wrote Korean for needs no
  // model call to redisplay.
  it('prefers the stored Korean source over a fresh rendering', () => {
    const readTranslation = makeReadTranslation(true);
    renderCard({
      frame: { ...frame, promptSourceKo: { videoPromptA: KOREAN_EDIT } },
      readTranslation,
    });
    openPanel();
    expect(screen.getByText(KOREAN_EDIT)).toBeTruthy();
  });

  it('opens the editor in Korean', () => {
    renderCard();
    openPanel();
    startEditing();
    expect(editor().value).toBe(KOREAN);
  });

  it('opens the editor in English when the reading layer is off', () => {
    renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    startEditing();
    expect(editor().value).toBe(ENGLISH);
  });
});

describe('TrailerClipCard prompt commit (#803)', () => {
  // The canonical field must never hold Korean: a Generate between a keystroke
  // and the commit would send it straight to the provider.
  it('never writes the Korean draft into the canonical prompt while typing', () => {
    const { onUpdatePrompt } = renderCard();
    openPanel();
    startEditing();
    onUpdatePrompt.mockClear(); // beginPromptEdit seeds the field with English
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    expect(onUpdatePrompt).not.toHaveBeenCalled();
  });

  it('keeps writing English straight through when the reading layer is off', () => {
    const { onUpdatePrompt } = renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    startEditing();
    onUpdatePrompt.mockClear();
    fireEvent.change(editor(), { target: { value: `${ENGLISH} Hold on her hands.` } });
    expect(onUpdatePrompt).toHaveBeenCalledWith(
      'clip-1',
      'videoPromptA',
      `${ENGLISH} Hold on her hands.`
    );
  });

  it('commits a typed Korean edit on blur', () => {
    const { onCommitPrompt } = renderCard();
    openPanel();
    startEditing();
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    fireEvent.blur(editor());
    expect(onCommitPrompt).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'clip-1' }),
      'videoPromptA',
      KOREAN_EDIT
    );
  });

  // The editor opens pre-filled with a *translation*. Committing it untouched
  // would round-trip KO->EN and overwrite the prompt with a paraphrase of
  // itself, so an untouched panel must commit nothing.
  it('does not commit an untouched Korean draft', () => {
    const { onCommitPrompt } = renderCard();
    openPanel();
    startEditing();
    fireEvent.blur(editor());
    expect(onCommitPrompt).not.toHaveBeenCalled();
  });

  // With no reading layer the draft is the canonical English, so committing it
  // is free — the translate hook short-circuits non-Korean before any call.
  it('still commits an untouched draft when the reading layer is off', () => {
    const { onCommitPrompt } = renderCard({ readTranslation: makeReadTranslation(false) });
    openPanel();
    startEditing();
    fireEvent.blur(editor());
    expect(onCommitPrompt).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'clip-1' }),
      'videoPromptA',
      ENGLISH
    );
  });

  it('locks the editor while the Korean rendering is still in flight', () => {
    const pending: PromptReadingTranslation = {
      active: true,
      registerNode: vi.fn(),
      getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: true }),
    };
    renderCard({ readTranslation: pending });
    openPanel();
    startEditing();
    expect(editor().disabled).toBe(true);
  });
});

describe('TrailerClipCard generate gating', () => {
  it('enables Generate when the clip has an image and a prompt', () => {
    renderCard();
    expect(generateButton().disabled).toBe(false);
  });

  // Until the commit lands the canonical prompt is still the pre-edit text, so
  // generating now would silently use the stale value.
  it('disables Generate while a prompt commit is in flight', () => {
    renderCard({ isPromptTranslating: true });
    expect(generateButton().disabled).toBe(true);
  });

  it('disables the all-variants button while a prompt commit is in flight', () => {
    renderCard({ isPromptTranslating: true });
    const allButton = screen.getByTitle(
      translate('trailer_generate_all_variants', 'ko')
    ) as HTMLButtonElement;
    expect(allButton.disabled).toBe(true);
  });
});
