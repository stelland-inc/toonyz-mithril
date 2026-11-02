// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { StoryboardPopup } from './StoryboardPopup';
import { cameraMovementLabel, shotTypeLabel } from './utils/cinematicLabels';
import type { AdaptedScene, FinalShot } from '../services/firestore/types';

vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProjectId: 'p1' }) }));
vi.mock('../hooks/usePromptReadingTranslation', () => ({
  usePromptReadingTranslation: () => ({
    active: false,
    registerNode: vi.fn(),
    getDisplay: (text: string) => ({ text, isTranslated: false, isLoading: false }),
  }),
}));

// The provider starts in Korean, so expected strings come from the same dictionary.
const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const finalShot: FinalShot = {
  openingShot: 'close_up',
  closingShot: 'wide',
  primaryMove: 'dolly',
  framingSource: 'start_frame',
  moveSource: 'camera_line',
};

function clip(uid: string, extra: Record<string, unknown> = {}) {
  return {
    clipUid: uid,
    clipIndex: 0,
    action: `action ${uid}`,
    charactersFeatured: [],
    characterEmotions: {},
    colorPalette: [],
    estimatedDurationSeconds: 5,
    shotType: 'medium',
    cameraMovement: 'static',
    transitionOut: 'cut',
    ...extra,
  };
}

function renderPopup(clipData: Record<string, unknown>, storyboardScenes?: Parameters<typeof StoryboardPopup>[0]['storyboardScenes']) {
  const scenes = [
    { sceneTitle: 'S', narrativeBeat: 'b', charactersFeatured: [], clips: [clipData] },
  ] as unknown as AdaptedScene[];
  render(
    <LanguageProvider>
      <StoryboardPopup open readOnly scenes={scenes} onClose={vi.fn()} partNumber={1} storyboardScenes={storyboardScenes} />
    </LanguageProvider>
  );
  fireEvent.click(screen.getByText(t('story_adaptation_popup_details')));
}

afterEach(cleanup);

describe('StoryboardPopup clip details (#969)', () => {
  it('shows the final shot and camera chips from the matching storyboard clip', () => {
    renderPopup(clip('c1'), [{ clips: [{ clipUid: 'c1', directionAnalysis: { finalShot } }] }]);
    const shot = interpolate(t('direction_final_shot_then'), { a: shotTypeLabel('close_up', 'ko'), b: shotTypeLabel('wide', 'ko') });
    expect(screen.getByText(`${t('direction_final_shot')}: ${shot}`)).toBeTruthy();
    expect(screen.getByText(`${t('direction_final_camera')}: ${cameraMovementLabel('dolly', 'ko')}`)).toBeTruthy();
    expect(screen.queryByText(t('direction_final_shot_after_da'))).toBeNull();
  });

  it('says when the shot gets set, and hides the placeholder, before Direction Analysis', () => {
    renderPopup(clip('c1'), [{ clips: [{ clipUid: 'c1' }] }]);
    expect(screen.getByText(t('direction_final_shot_after_da'))).toBeTruthy();
    expect(screen.queryByText(new RegExp(shotTypeLabel('medium', 'ko')))).toBeNull();
    expect(screen.queryByText(new RegExp(cameraMovementLabel('static', 'ko')))).toBeNull();
  });

  it('does not join a storyboard clip with another clip uid', () => {
    renderPopup(clip('c1'), [{ clips: [{ clipUid: 'other', directionAnalysis: { finalShot } }] }]);
    expect(screen.getByText(t('direction_final_shot_after_da'))).toBeTruthy();
  });

  it('keeps the declared shot of a split clip, with no "after Direction Analysis" line', () => {
    renderPopup(clip('c1', { clipSplit: true, shotType: 'close_up', cameraMovement: 'static' }));
    expect(screen.getByText(`${t('story_adaptation_popup_shot')}: ${shotTypeLabel('close_up', 'ko')}`)).toBeTruthy();
    expect(screen.queryByText(t('direction_final_shot_after_da'))).toBeNull();
  });
});

describe('StoryboardPopup planned shot (#969)', () => {
  const planned = { shotPlanSource: 'pass_b', shotType: 'wide', cameraMovement: 'tracking' };
  const plannedText = `${t('direction_planned_shot')}: ${shotTypeLabel('wide', 'ko')} / ${cameraMovementLabel('tracking', 'ko')}`;

  it('labels the Pass B plan as planned, and drops the "after Direction Analysis" line', () => {
    renderPopup(clip('c1', planned), [{ clips: [{ clipUid: 'c1' }] }]);
    expect(screen.getByText(plannedText)).toBeTruthy();
    expect(screen.queryByText(t('direction_final_shot_after_da'))).toBeNull();
  });

  it('shows the planned shot only when there is no final shot', () => {
    renderPopup(clip('c1', planned), [{ clips: [{ clipUid: 'c1', directionAnalysis: { finalShot } }] }]);
    expect(screen.queryByText(plannedText)).toBeNull();
    expect(screen.getByText(t('direction_final_shot'), { exact: false })).toBeTruthy();
  });

  it('shows no planned chip for an unplanned clip', () => {
    renderPopup(clip('c1'), [{ clips: [{ clipUid: 'c1' }] }]);
    expect(screen.queryByText(new RegExp(t('direction_planned_shot')))).toBeNull();
  });
});
