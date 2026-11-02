// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

afterEach(cleanup);

function setup(options: Array<{ id: string; label: string }>, approveStageId: number | null = 40) {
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
      />
    </LanguageProvider>
  );
  return { onChange, onGoApprove };
}

describe('Rc3UpstreamPicker', () => {
  it('nothing approved: says what to approve and links to that stage', () => {
    const { onGoApprove } = setup([]);
    expect(screen.getByText(t('rc3_step_approve_script_first'))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_step_go_approve')));
    expect(onGoApprove).toHaveBeenCalledWith(40);
  });

  it('nothing approved and no stage: message without a link', () => {
    setup([], null);
    expect(screen.queryByText(t('rc3_step_go_approve'))).toBeNull();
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
