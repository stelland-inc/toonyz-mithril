// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import { ClipBody, type ClipEdit } from './StoryboardViewerPopup';
import type { ClipDocument, VideoPromptSource } from '../services/firestore/types';
import type { SentVideoPrompts } from './utils/sentVideoPrompt';

vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProjectId: 'p1' }) }));
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast: vi.fn() }) }));
vi.mock('../hooks/usePromptReadingTranslation', () => ({
  usePromptReadingTranslation: () => ({
    active: false,
    registerNode: vi.fn(),
    getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: false }),
  }),
}));

// The provider starts in Korean, so expected strings come from the same dictionary.
const t = (key: string) => translate(key as TranslationKey, 'ko');

const reading = {
  active: false,
  registerNode: vi.fn(),
  getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: false }),
} as unknown as ClipEdit['reading'];

function makeEdit(): ClipEdit {
  return {
    projectId: 'p1',
    reading,
    lockReason: () => null,
    onSave: vi.fn(),
    onSaveSourceKo: vi.fn(),
  };
}

function makeClip(extra: Partial<ClipDocument> = {}): ClipDocument {
  return {
    clipIndex: 0,
    videoPrompt: 'main video prompt text',
    soraVideoPrompt: 'sora video prompt text',
    veoVideoPrompt: 'veo video prompt text',
    videoPromptA: 'variant A video text',
    videoPromptB: 'variant B video text',
    videoPromptC: 'variant C video text',
    videoPromptD: 'variant D video text',
    imagePromptA: 'variant A image text',
    imagePromptB: 'variant B image text',
    imagePromptC: 'variant C image text',
    imagePromptD: 'variant D image text',
    ...extra,
  } as ClipDocument;
}

function renderBody(tab: 'image' | 'video', clip: ClipDocument, edit?: ClipEdit, sentVideo?: SentVideoPrompts) {
  render(
    <LanguageProvider>
      <ClipBody tab={tab} clip={clip} lang="ko" tr={t} edit={edit} sentVideo={sentVideo} />
    </LanguageProvider>,
  );
}

const sent = (text: string, kind: VideoPromptSource['kind']) => ({ text, source: { kind } });

const editButtons = () => screen.queryAllByTitle(translate('storyboard_edit_button', 'ko'));

afterEach(cleanup);

describe('ClipBody video tab (#989)', () => {
  it.each([
    ['editable', makeEdit()],
    ['read-only', undefined],
  ])('shows A-D read-only and no Sora/Veo/main (%s)', (_mode, edit) => {
    renderBody('video', makeClip(), edit);
    for (const v of ['A', 'B', 'C', 'D']) expect(screen.getByText(`variant ${v} video text`)).toBeTruthy();
    expect(screen.queryByText('main video prompt text')).toBeNull();
    expect(screen.queryByText('sora video prompt text')).toBeNull();
    expect(screen.queryByText('veo video prompt text')).toBeNull();
    expect(screen.queryByText('Sora')).toBeNull();
    expect(screen.queryByText('Veo')).toBeNull();
    expect(screen.queryByText(t('sbv_video_main'))).toBeNull();
    expect(editButtons()).toHaveLength(0);
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('shows the trailer-stage hint line', () => {
    renderBody('video', makeClip(), makeEdit());
    expect(screen.getByText(t('sbv_video_edit_on_trailer'))).toBeTruthy();
  });

  it('keeps an empty variant visible with a note', () => {
    renderBody('video', makeClip({ videoPromptC: '  ', videoPromptD: undefined }), makeEdit());
    expect(screen.getAllByText(t('sbv_video_none'))).toHaveLength(2);
    expect(screen.getByText(`C · ${t('sbv_var_c')}`)).toBeTruthy();
    expect(screen.getByText(`D · ${t('sbv_var_d')}`)).toBeTruthy();
  });
});

describe('ClipBody video tab: sent text and source (#989)', () => {
  const sentVideo: SentVideoPrompts = {
    A: sent('da text A', 'direction_analysis'),
    B: sent('trailer edit B', 'manual'),
    C: sent('csv text C', 'csv'),
    D: sent('variant D video text', 'storyboard_fallback'),
  };

  it('shows the sent text, not the stored text', () => {
    renderBody('video', makeClip(), makeEdit(), sentVideo);
    expect(screen.getByText('da text A')).toBeTruthy();
    expect(screen.getByText('trailer edit B')).toBeTruthy();
    expect(screen.queryByText('variant A video text')).toBeNull();
    expect(screen.queryByText('variant B video text')).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('badges Direction Analysis and trailer edits, nothing for a fallback', () => {
    renderBody('video', makeClip(), makeEdit(), sentVideo);
    const badges = screen.getAllByTestId('sent-video-source').map((el) => el.textContent);
    expect(badges).toEqual([t('sbv_video_src_da'), t('sbv_video_src_trailer'), t('sbv_video_src_trailer')]);
  });

  it('an empty sent variant shows the empty note even when the stored text is filled', () => {
    renderBody('video', makeClip(), makeEdit(), { ...sentVideo, A: sent('', 'direction_analysis') });
    expect(screen.getAllByText(t('sbv_video_none'))).toHaveLength(1);
    expect(screen.queryByText('variant A video text')).toBeNull();
  });

  it('without sentVideo shows the stored text and no badge', () => {
    renderBody('video', makeClip(), makeEdit());
    expect(screen.getByText('variant A video text')).toBeTruthy();
    expect(screen.queryAllByTestId('sent-video-source')).toHaveLength(0);
  });
});

describe('ClipBody image tab', () => {
  it('stays editable when edit is passed', () => {
    renderBody('image', makeClip(), makeEdit());
    expect(editButtons()).toHaveLength(4);
  });
});
