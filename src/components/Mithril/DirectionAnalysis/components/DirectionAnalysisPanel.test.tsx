// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { DirectionAnalysisPanel } from './DirectionAnalysisPanel';
import { cameraMovementLabel, shotTypeLabel } from '../../StoryAdaptation/utils/cinematicLabels';
import type { DirectionAnalysis, FinalShot } from '../../services/firestore/types';
import type { PromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';

// The provider starts in Korean, so expected strings come from the same dictionary.
const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const readTranslation: PromptReadingTranslation = {
  active: false,
  registerNode: vi.fn(),
  getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: false }),
};

const finalShot: FinalShot = {
  openingShot: 'close_up',
  closingShot: 'wide',
  primaryMove: 'dolly',
  framingSource: 'start_frame',
  moveSource: 'camera_line',
};

const base = {
  archetypeCategory: 'general',
  sceneArchetype: 'reveal',
  styleMood: 'calm',
  dynamicDescriptionA: 'ECU fixed on her eye',
  dynamicDescriptionB: '',
  dynamicDescriptionC: '',
  dynamicDescriptionD: '',
  staticDescription: 'a room',
  lightingNotes: '',
  negativeConstraints: '',
} as unknown as DirectionAnalysis;

function renderOpen(da: Partial<DirectionAnalysis>) {
  render(
    <LanguageProvider>
      <DirectionAnalysisPanel directionAnalysis={{ ...base, ...da }} readTranslation={readTranslation} showOriginals={false} />
    </LanguageProvider>
  );
  fireEvent.click(screen.getAllByRole('button')[0]);
}

afterEach(cleanup);

describe('DirectionAnalysisPanel final shot (#969)', () => {
  it('shows the final shot, the camera and where it was read from', () => {
    renderOpen({ finalShot, beats: [{ t: 0, action: 'she turns' }] });
    expect(screen.getByText(interpolate(t('direction_final_shot_then'), { a: shotTypeLabel('close_up', 'ko'), b: shotTypeLabel('wide', 'ko') }))).toBeTruthy();
    expect(screen.getByText(cameraMovementLabel('dolly', 'ko'))).toBeTruthy();
    expect(screen.getByText(`(${t('direction_final_shot_from_start_frame')})`)).toBeTruthy();
    expect(screen.queryByText(t('direction_final_shot_not_decided'), { exact: false })).toBeNull();
  });

  it.each([
    ['no final shot', undefined],
    ['a cleared final shot', null],
    ['a final shot that names nothing', { ...finalShot, openingShot: null, primaryMove: null, framingSource: null }],
  ])('says not decided for %s', (_name, value) => {
    renderOpen({ finalShot: value as DirectionAnalysis['finalShot'] });
    expect(screen.getByText(t('direction_final_shot_not_decided'), { exact: false })).toBeTruthy();
  });

  it('never renders the Pass A placeholder as a shot', () => {
    renderOpen({});
    expect(screen.queryByText(shotTypeLabel('medium', 'ko'))).toBeNull();
    expect(screen.queryByText(cameraMovementLabel('static', 'ko'))).toBeNull();
  });

  it('notes the earlier-draft descriptions on beat clips only', () => {
    renderOpen({ beats: [{ t: 0, action: 'she turns' }] });
    expect(screen.getByText(t('direction_archive_description_note'))).toBeTruthy();
    cleanup();
    renderOpen({ beats: [] });
    expect(screen.queryByText(t('direction_archive_description_note'))).toBeNull();
  });
});
