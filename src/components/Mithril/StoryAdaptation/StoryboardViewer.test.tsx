// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import { ClipBody, type ClipEdit } from './StoryboardViewerPopup';
import type { ClipDocument } from '../services/firestore/types';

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

function renderBody(tab: 'image' | 'video', clip: ClipDocument, edit?: ClipEdit) {
  render(
    <LanguageProvider>
      <ClipBody tab={tab} clip={clip} lang="ko" tr={t} edit={edit} />
    </LanguageProvider>,
  );
}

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

describe('ClipBody image tab', () => {
  it('stays editable when edit is passed', () => {
    renderBody('image', makeClip(), makeEdit());
    expect(editButtons()).toHaveLength(4);
  });
});
