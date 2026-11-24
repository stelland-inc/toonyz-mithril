// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { BackgroundBindingPanel } from './BackgroundBindingPanel';
import type { Rc3BindingDetail } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const missing: Rc3BindingDetail = { shotId: 'S01_SH02', code: 'FRAME_BACKGROUND_MISSING', expected: 'BG:L1', found: [], place: 'L1' };
const noSheet: Rc3BindingDetail = { shotId: 'S01_SH03', code: 'PLACE_WITHOUT_BACKGROUND', expected: null, found: [], place: 'L2' };

const show = (details: Rc3BindingDetail[], onRepair = vi.fn().mockResolvedValue({ success: true, storyboardDigest: 'x' }),
  exceptions: Record<string, { reason: string }> = {}) => {
  render(
    <LanguageProvider>
      <BackgroundBindingPanel details={details} exceptions={exceptions} pendingShotId={null} errorCode={null} onRepair={onRepair} />
    </LanguageProvider>
  );
  return onRepair;
};

afterEach(cleanup);

describe('BackgroundBindingPanel (R0.3)', () => {
  it('shows nothing when every frame uses its scene background', () => {
    show([]);
    expect(screen.queryByTestId('background-binding-panel')).toBeNull();
  });

  it('says what is wrong in plain words and keeps the code in the technical fold', () => {
    show([missing, noSheet]);
    const row = screen.getByTestId('binding-S01_SH02');
    expect(row.textContent).toContain(t('rc3_binding_missing'));
    expect(within(row).getByText('FRAME_BACKGROUND_MISSING').closest('details')).not.toBeNull();
    // a place with no picture at all is listed, with nothing to repair
    const info = screen.getByTestId('binding-S01_SH03');
    expect(info.textContent).toContain(t('rc3_binding_no_sheet'));
    expect(within(info).queryByText(t('rc3_binding_use_scene'))).toBeNull();
  });

  it('puts the scene background back in one click', () => {
    const onRepair = show([missing]);
    fireEvent.click(screen.getByText(t('rc3_binding_use_scene')));
    expect(onRepair).toHaveBeenCalledWith('S01_SH02', 'use_scene_background');
  });

  it('marks a shot as having no background only with a reason of ten characters or more', () => {
    const onRepair = show([missing]);
    fireEvent.click(screen.getByText(t('rc3_binding_mark_none')));
    const confirm = screen.getByText(t('rc3_binding_mark_confirm')).closest('button') as HTMLButtonElement;
    const input = screen.getByLabelText(t('rc3_binding_reason_placeholder'));
    fireEvent.change(input, { target: { value: 'short' } });
    expect(confirm.disabled).toBe(true);
    fireEvent.change(input, { target: { value: 'a black title card' } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    expect(onRepair).toHaveBeenCalledWith('S01_SH02', 'mark_no_background', 'a black title card');
  });

  it('lists the shots already marked, with their reason', () => {
    show([], undefined, { S01_SH04: { reason: 'a black title card' } });
    expect(screen.getByTestId('background-binding-panel').textContent).toContain('a black title card');
  });
});
