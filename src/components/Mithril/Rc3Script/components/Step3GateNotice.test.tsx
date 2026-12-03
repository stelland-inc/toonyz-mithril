// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- test data: the story's own names and a typed reason, not UI text */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { Step3GateNotice, Step3GateWarning } from './Step3GateNotice';
import type { Rc3Step3Gate } from '../utils/step3Gate';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const names: Record<string, string> = { C_HAYUN: '하윤', C_MIRA: '미라', G_CROWD: '광장의 사람들' };
const nameOf = (id: string) => names[id] ?? id;

const STOP: Rc3Step3Gate = {
  status: 'STOP',
  required: [{ ids: ['C_HAYUN'], role: 'main' }, { ids: ['C_MIRA'], role: 'supporting' }],
  optional: [],
  failed: false,
};

afterEach(cleanup);

const renderNotice = (gate: Rc3Step3Gate, onStartAnyway = vi.fn(), busy = false) =>
  render(
    <LanguageProvider>
      <Step3GateNotice gate={gate} nameOf={nameOf} busy={busy} onStartAnyway={onStartAnyway} />
    </LanguageProvider>
  );

describe('E-04b Step3GateNotice', () => {
  it('names who is not approved in the story names and says what to do', () => {
    renderNotice(STOP);
    expect(screen.getByText(t('rc3_step3_gate_title'))).toBeTruthy();
    expect(screen.getByTestId('step3-gate-names').textContent).toBe('하윤, 미라');
    expect(screen.getByText(t('rc3_step3_gate_hint'))).toBeTruthy();
    expect(screen.queryByText(/C_HAYUN|C_MIRA|main|supporting/)).toBeNull();
  });

  it('starts anyway only with a reason of at least 10 characters, trimmed', () => {
    const onStartAnyway = vi.fn();
    renderNotice(STOP, onStartAnyway);
    const button = screen.getByTestId('step3-gate-start') as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('step3-gate-reason'), { target: { value: '  짧은 이유  ' } });
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('step3-gate-reason'), { target: { value: '  대표님이 전화로 확인한 모습입니다  ' } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    expect(onStartAnyway).toHaveBeenCalledWith('대표님이 전화로 확인한 모습입니다');
  });

  it('cannot start anyway while a start is running', () => {
    renderNotice(STOP, vi.fn(), true);
    fireEvent.change(screen.getByTestId('step3-gate-reason'), { target: { value: '대표님이 전화로 확인한 모습입니다' } });
    expect((screen.getByTestId('step3-gate-start') as HTMLButtonElement).disabled).toBe(true);
  });

  it('says the records could not be checked when that is why it stopped', () => {
    renderNotice({ status: 'STOP', required: [], optional: [], failed: true });
    expect(screen.getByText(t('rc3_step3_gate_failed_title'))).toBeTruthy();
    expect(screen.getByText(t('rc3_step3_gate_failed_hint'))).toBeTruthy();
    expect(screen.queryByTestId('step3-gate-names')).toBeNull();
  });

  it('warns after a start about the extras not approved yet, and shows nothing without any', () => {
    const { container } = render(
      <LanguageProvider>
        <Step3GateWarning gate={{ status: 'WARN', required: [], optional: [{ ids: ['G_CROWD'], role: null }], failed: false }} nameOf={nameOf} />
        <Step3GateWarning gate={{ status: 'READY', required: [], optional: [], failed: false }} nameOf={nameOf} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('step3-gate-warning').textContent).toBe(
      interpolate(t('rc3_step3_gate_warning'), { names: '광장의 사람들' })
    );
    expect(container.querySelectorAll('[data-testid="step3-gate-warning"]').length).toBe(1);
  });
});
