// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { ReadState } from '../../services/firestore/liveList';
import { Rc3UpstreamPicker, type Rc3PickerNotice } from './Rc3UpstreamPicker';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

function setup(
  options: Array<{ id: string; label: string }>,
  approveStageId: number | null = 40,
  notice?: Rc3PickerNotice,
  state?: ReadState
) {
  const onChange = vi.fn();
  const onGoApprove = vi.fn();
  render(
    <LanguageProvider>
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={options}
        selectedId={options[0]?.id ?? null}
        onChange={onChange}
        approveStageId={approveStageId ?? undefined}
        onGoApprove={onGoApprove}
        notice={notice}
        state={state}
      />
    </LanguageProvider>
  );
  return { onChange, onGoApprove };
}

describe('Rc3UpstreamPicker', () => {
  it('nothing approved: says what to approve and links to that stage', () => {
    const { onGoApprove } = setup([]);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_go_approve_script')));
    expect(onGoApprove).toHaveBeenCalledWith(40);
  });

  it('nothing approved and no stage: message without a link', () => {
    setup([], null);
    expect(screen.queryByText(t('rc3_go_approve_script'))).toBeNull();
  });

  it('one approved: shows it, no select', () => {
    setup([{ id: 'r1', label: 'r1abcdef' }]);
    expect(screen.getByText('r1abcdef')).toBeTruthy();
    expect(screen.queryByRole('combobox')).toBeNull();
  });

  it('two approved: select that reports the pick', () => {
    const { onChange } = setup([
      { id: 'r1', label: 'aaaa' },
      { id: 'r2', label: 'bbbb' },
    ]);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'r2' } });
    expect(onChange).toHaveBeenCalledWith('r2');
  });
});

describe('Rc3UpstreamPicker while the options are read', () => {
  const missing = () => screen.queryByText(t('rc3_step_approve_script_first'));

  it('loading with nothing to show: says so, and asks for no approval', () => {
    setup([], 40, { lines: ['left out'] }, 'loading');
    expect(screen.getByRole('status').textContent).toBe(`${t('rc3_step_pick_run')}: ${t('rc3_read_loading')}`);
    expect(missing()).toBeNull();
    expect(screen.queryByText('left out')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('answered with nothing: asks for the approval', () => {
    setup([], 40, undefined, 'ready');
    expect(missing()).toBeTruthy();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('cannot be read: an error, not loading and not "approve first"', () => {
    setup([], 40, undefined, 'error');
    expect(screen.getByRole('alert').textContent).toContain(t('rc3_read_failed'));
    expect(missing()).toBeNull();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('with options: shown while the rest loads, and beside an error', () => {
    setup([{ id: 'r1', label: 'r1abcdef' }], 40, undefined, 'loading');
    expect(screen.getByText('r1abcdef')).toBeTruthy();
    expect(screen.queryByRole('status')).toBeNull();
    cleanup();
    setup([{ id: 'r1', label: 'r1abcdef' }], 40, undefined, 'error');
    expect(screen.getByText('r1abcdef')).toBeTruthy();
    expect(screen.getByRole('alert')).toBeTruthy();
  });
});

describe('Rc3UpstreamPicker notice (S3-007 R-M3)', () => {
  const notice: Rc3PickerNotice = { lines: ['line one', 'line two'], actionKey: 'rc3_step_go_direction' };

  it('nothing to pick: the notice replaces "approve X first", inline and announced, with its own button', () => {
    const { onGoApprove } = setup([], 41, notice);
    const box = screen.getByRole('status');
    expect(box.textContent).toContain('line one');
    expect(box.textContent).toContain('line two');
    expect(screen.queryByText(t('rc3_step_approve_script_first'))).toBeNull();
    expect(screen.queryByText(t('rc3_step_go_approve'))).toBeNull();
    fireEvent.click(screen.getByText(t('rc3_step_go_direction')));
    expect(onGoApprove).toHaveBeenCalledWith(41);
  });

  it('something to pick: the notice shows below the picker, and the options are as before', () => {
    const { onChange } = setup(
      [
        { id: 'd1', label: '#1' },
        { id: 'd2', label: '#2' },
      ],
      41,
      notice
    );
    expect(screen.getByRole('status').textContent).toContain('line one');
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['#1', '#2']);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'd2' } });
    expect(onChange).toHaveBeenCalledWith('d2');
  });

  it('no notice: nothing is added', () => {
    setup([{ id: 'd1', label: '#1' }], 41);
    expect(screen.queryByRole('status')).toBeNull();
    cleanup();
    setup([], 41);
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
  });

  it('without a stage, the notice has no button', () => {
    setup([], null, notice);
    expect(screen.getByRole('status')).toBeTruthy();
    expect(screen.queryByText(t('rc3_step_go_direction'))).toBeNull();
  });
});
