// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { Step3Guide } from './Step3Guide';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
afterEach(cleanup);

describe('Step3Guide', () => {
  it('shows each part in order with its real count, a yes/no part without one, and opens the part', () => {
    const openPlaces = vi.fn();
    render(
      <LanguageProvider>
        <Step3Guide
          parts={[
            { id: 'art-style', label: 'Art style', done: 0, total: 1, yesNo: true, onOpen: vi.fn() },
            { id: 'character', label: 'Characters', done: 4, total: 10, onOpen: vi.fn() },
            { id: 'background', label: 'Places', done: 1, total: 1, onOpen: openPlaces },
          ]}
          missing={[]}
        />
      </LanguageProvider>
    );
    expect(screen.getByTestId('step3-guide-art-style').textContent).toContain(t('rc3_step3_guide_not_set'));
    expect(screen.getByTestId('step3-guide-character').textContent).toContain(
      interpolate(t('rc3_step3_guide_drawn'), { done: 4, total: 10 })
    );
    expect(screen.getByTestId('step3-guide-background').textContent).toContain(
      interpolate(t('rc3_step3_guide_drawn'), { done: 1, total: 1 })
    );
    fireEvent.click(screen.getByTestId('step3-guide-background'));
    expect(openPlaces).toHaveBeenCalledOnce();
    expect(screen.getByTestId('step3-guide-review').textContent).toContain(t('rc3_step3_guide_review_done'));
  });

  it('Review all lists what has no picture, each opening its card', () => {
    const open = vi.fn();
    render(
      <LanguageProvider>
        <Step3Guide parts={[]} missing={[{ id: 'c:A', name: 'Blue Dragon', kindLabel: 'Characters', onOpen: open }]} />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('step3-guide-review-list')).toBeNull();
    fireEvent.click(screen.getByTestId('step3-guide-review'));
    fireEvent.click(screen.getByText('Blue Dragon'));
    expect(open).toHaveBeenCalledOnce();
  });
});
