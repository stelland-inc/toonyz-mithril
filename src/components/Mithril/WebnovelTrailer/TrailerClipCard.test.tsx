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
        onRemoveVariant={vi.fn()}
        onEdit={vi.fn()}
        onRestoreVariant={vi.fn()}
        requestDelete={vi.fn()}
        readTranslation={makeReadTranslation(true)}
        {...props}
      />
    </LanguageProvider>
  );
  return { ...utils, onUpdatePrompt, onCommitPrompt, onGenerate };
}

/**
 * The prompt panel is always expanded and directly editable — there is no
 * collapsed bar to open and no edit button to click. The textarea holds the
 * displayed prompt whether or not an edit session is running, so the reading
 * layer is asserted on its value rather than on rendered text.
 */
const summary = () => screen.getByTitle(translate('vpe_click_to_edit', 'ko')) as HTMLButtonElement;

/** The prompt shows as a short summary; clicking it opens the edit window (that opening is the edit session). */
const startEditing = () => {
  if (!document.querySelector('textarea')) fireEvent.click(summary());
};

/** The edit window's first field (the action, which holds the whole text of an unlabelled prompt). */
const editor = () => {
  startEditing();
  return document.querySelector('textarea') as HTMLTextAreaElement;
};

/** Closing the window ends the edit session, which is what triggers the commit (#803). */
const stopEditing = () => fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });

const generateButton = () =>
  screen.getByText(translate('sora_clip_generate', 'ko')) as HTMLButtonElement;

afterEach(cleanup);

describe('TrailerClipCard prompt reading layer (#804)', () => {
  it('renders the prompt in Korean while the language is Korean', () => {
    renderCard();
    expect(screen.getByText(KOREAN)).toBeTruthy();
    expect(screen.queryByText(ENGLISH)).toBeNull();
  });

  it('renders the canonical English when there is no reading layer', () => {
    renderCard({ readTranslation: undefined });
    expect(screen.getByText(ENGLISH)).toBeTruthy();
  });

  it('renders the canonical English when the language is not Korean', () => {
    renderCard({ readTranslation: makeReadTranslation(false) });
    expect(screen.getByText(ENGLISH)).toBeTruthy();
  });

  // Registration is the panel node handing itself to the shared reading layer.
  // It used to be gated on expanding a collapsed bar, so a grid nobody opened
  // paid for no renderings. The panel is always expanded now, so that gate moved
  // to the layer's own IntersectionObserver, which lives in the hook and is out
  // of this card's scope. What the card still owes is registering the panel node
  // against the *canonical English*, never the Korean on screen.
  it('registers the prompt panel against the canonical English', () => {
    const readTranslation = makeReadTranslation(true);
    renderCard({ readTranslation });
    expect(readTranslation.registerNode).toHaveBeenCalledWith(
      expect.anything(),
      ENGLISH,
      'video'
    );
    expect(readTranslation.registerNode).not.toHaveBeenCalledWith(
      expect.anything(),
      KOREAN,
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
    expect(screen.getByText(KOREAN_EDIT)).toBeTruthy();
  });

  it('opens the editor in Korean', () => {
    renderCard();
    startEditing();
    expect(editor().value).toBe(KOREAN);
  });

  it('opens the editor in English when the reading layer is off', () => {
    renderCard({ readTranslation: makeReadTranslation(false) });
    startEditing();
    expect(editor().value).toBe(ENGLISH);
  });
});

describe('TrailerClipCard prompt commit (#803)', () => {
  // The canonical field must never hold Korean: a Generate between a keystroke
  // and the commit would send it straight to the provider.
  it('never writes the Korean draft into the canonical prompt while typing', () => {
    const { onUpdatePrompt } = renderCard();
    startEditing();
    onUpdatePrompt.mockClear(); // beginPromptEdit seeds the field with English
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    expect(onUpdatePrompt).not.toHaveBeenCalled();
  });

  it('keeps writing English straight through when the reading layer is off', () => {
    const { onUpdatePrompt } = renderCard({ readTranslation: makeReadTranslation(false) });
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
    startEditing();
    fireEvent.change(editor(), { target: { value: KOREAN_EDIT } });
    stopEditing();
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
    startEditing();
    stopEditing();
    expect(onCommitPrompt).not.toHaveBeenCalled();
  });

  // With no reading layer the draft is the canonical English, so committing it
  // is free — the translate hook short-circuits non-Korean before any call.
  it('still commits an untouched draft when the reading layer is off', () => {
    const { onCommitPrompt } = renderCard({ readTranslation: makeReadTranslation(false) });
    startEditing();
    stopEditing();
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
    expect(summary().disabled).toBe(true);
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

describe('TrailerClipCard hard-scene badge (#971)', () => {
  it('shows no badge without a hard-scene state (gate OFF)', () => {
    renderCard();
    expect(screen.queryByText(translate('hard_scene_state_priority', 'ko'))).toBeNull();
    expect(screen.queryByText(translate('hard_scene_state_unassessed', 'ko'))).toBeNull();
  });

  it('keeps Generate enabled at level 2 and leaves the prompt alone', () => {
    const { onGenerate, onUpdatePrompt, onCommitPrompt } = renderCard({
      hardScene: { state: 'assessed', level: 2, codes: ['A2'], evidence: [{ code: 'A2', quote: 'grabs his wrist and pulls' }] },
    });
    expect(screen.getByText(translate('hard_scene_state_priority', 'ko'))).toBeTruthy();
    expect(generateButton().disabled).toBe(false);
    fireEvent.click(generateButton());
    expect(onGenerate).toHaveBeenCalledWith('clip-1', 'A');
    expect(onUpdatePrompt).not.toHaveBeenCalled();
    expect(onCommitPrompt).not.toHaveBeenCalled();
  });
});

describe('TrailerClipCard lip-sync (#1009)', () => {
  const lang = 'ko' as const;
  const withDialogue: WebnovelTrailerFrame = { ...frame, dialogue: 'line' };

  it('shows no badge for a clip made before lip-sync existed', () => {
    renderCard({ frame: withDialogue });
    expect(screen.queryByTestId('lipsync-clip-1')).toBeNull();
  });

  it('shows the applied badge and the render count after retries', () => {
    renderCard({
      frame: {
        ...withDialogue,
        lipsyncA: { status: 'applied', reason: null, attempts: [{ attempt: 1, reason: 'wrong_line' }] },
      },
    });
    const badge = screen.getByTestId('lipsync-clip-1');
    expect(badge.getAttribute('data-status')).toBe('applied');
    expect(badge.textContent).toContain(translate('rc3_video_lipsync_applied', lang));
    expect(badge.textContent).toContain('2');
  });

  it('shows the plain-audio badge with its reason, and an unknown reason as is', () => {
    renderCard({
      frame: { ...withDialogue, lipsyncA: { status: 'skipped', reason: 'line_too_long', attempts: [] } },
    });
    expect(screen.getByTestId('lipsync-clip-1').textContent).toContain(
      translate('rc3_video_lipsync_reason_line_too_long', lang)
    );
    cleanup();
    renderCard({
      frame: { ...withDialogue, lipsyncA: { status: 'fallback', reason: 'new_reason', attempts: [] } },
    });
    expect(screen.getByTestId('lipsync-clip-1').textContent).toContain('new_reason');
  });

  it('reads the badge of the selected variant', () => {
    renderCard({
      frame: {
        ...withDialogue,
        selectedVariant: 'B',
        lipsyncA: { status: 'applied', reason: null, attempts: [] },
      },
    });
    expect(screen.queryByTestId('lipsync-clip-1')).toBeNull();
  });

  it('has no delivery input on a clip without dialogue', () => {
    renderCard({ onUpdateDelivery: vi.fn() });
    expect(screen.queryByTestId('delivery-clip-1')).toBeNull();
  });

  it('saves the typed delivery tag, and only once it differs from the saved one', async () => {
    const onUpdateDelivery = vi.fn().mockResolvedValue(undefined);
    renderCard({ frame: { ...withDialogue, dialogueDelivery: '[calm]' }, onUpdateDelivery });
    const input = screen.getByTestId('delivery-input-clip-1') as HTMLInputElement;
    expect(input.value).toBe('[calm]');
    const save = screen.getByText(translate('rc3_video_delivery_save', lang)) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(input, { target: { value: '[tearful]' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await vi.waitFor(() => expect(onUpdateDelivery).toHaveBeenCalledWith('clip-1', '[tearful]'));
  });

  it('shows an error when the tag cannot be saved', async () => {
    const onUpdateDelivery = vi.fn().mockRejectedValue(new Error('offline'));
    renderCard({ frame: withDialogue, onUpdateDelivery });
    fireEvent.change(screen.getByTestId('delivery-input-clip-1'), { target: { value: '[x]' } });
    fireEvent.click(screen.getByText(translate('rc3_video_delivery_save', lang)));
    expect((await screen.findByRole('alert')).textContent).toBe(translate('rc3_video_delivery_failed', lang));
  });
});
