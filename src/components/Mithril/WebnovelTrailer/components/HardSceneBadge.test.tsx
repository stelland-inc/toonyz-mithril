// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { HardSceneBadge } from './HardSceneBadge';
import { HardSceneSummary } from './HardSceneSummary';
import type { HardSceneBucket } from './hardSceneLabels';
import type { HardSceneState } from '../utils/hardSceneLookup';

const ko = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const QUOTE = 'She grabs his wrist and pulls him close.';

const priority: HardSceneState = {
  state: 'assessed',
  level: 2,
  codes: ['A2', 'F'],
  evidence: [
    { code: 'A2', quote: QUOTE },
    { code: 'F', quote: 'threads the needle with two fingers' },
  ],
};

const caution: HardSceneState = {
  state: 'assessed',
  level: 1,
  codes: ['E'],
  evidence: [{ code: 'E', quote: 'a door appears out of nowhere' }],
};

function renderBadge(state: HardSceneState) {
  return render(
    <LanguageProvider>
      <HardSceneBadge state={state} />
    </LanguageProvider>,
  );
}

const badge = () => screen.getByRole('button');

afterEach(cleanup);

describe('HardSceneBadge (#971)', () => {
  const cases: Array<[string, HardSceneState, Parameters<typeof translate>[0], string]> = [
    ['priority', priority, 'hard_scene_state_priority', 'triangle-filled'],
    ['caution', caution, 'hard_scene_state_caution', 'triangle-outline'],
    ['stale', { state: 'stale' }, 'hard_scene_state_unassessed', 'circle-dashed'],
    ['withheld', { state: 'withheld', reason: 'blocked', reviewReasons: [] }, 'hard_scene_state_unassessed', 'circle-dashed'],
    ['none', { state: 'none' }, 'hard_scene_state_unassessed', 'circle-dashed'],
  ];

  it.each(cases)('shows the label and shape for %s', (_name, state, labelKey, shape) => {
    renderBadge(state);
    expect(badge().textContent).toContain(ko(labelKey));
    expect(badge().querySelector(`[data-shape="${shape}"]`)).not.toBeNull();
  });

  it('shows level 0 as a label with no shape', () => {
    renderBadge({ state: 'assessed', level: 0, codes: [], evidence: [] });
    expect(badge().textContent).toContain(ko('hard_scene_state_clear'));
    expect(badge().querySelector('[data-shape]')).toBeNull();
  });

  it('opens on click with each code name, its quote, the rewrite hint and the advisory note', async () => {
    const user = userEvent.setup();
    renderBadge(priority);
    expect(badge().getAttribute('aria-expanded')).toBe('false');
    await user.click(badge());
    expect(badge().getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByText(ko('hard_scene_code_a2'))).toBeTruthy();
    expect(screen.getByText(QUOTE)).toBeTruthy();
    expect(screen.getByText(ko('hard_scene_code_f'))).toBeTruthy();
    expect(screen.getByText(ko('hard_scene_rewrite_hint'))).toBeTruthy();
    expect(screen.getByText(ko('hard_scene_advisory'))).toBeTruthy();
  });

  it('leaves the rewrite hint off a level 1 panel', async () => {
    renderBadge(caution);
    await userEvent.setup().click(badge());
    expect(screen.getByText('a door appears out of nowhere')).toBeTruthy();
    expect(screen.queryByText(ko('hard_scene_rewrite_hint'))).toBeNull();
  });

  it('explains a withheld check in plain words, with any review reasons', async () => {
    renderBadge({ state: 'withheld', reason: 'needs_review', reviewReasons: ['Two readings of the grip'] });
    await userEvent.setup().click(badge());
    expect(screen.getByText(ko('hard_scene_reason_unsure'))).toBeTruthy();
    expect(screen.getByText('Two readings of the grip')).toBeTruthy();
  });

  it('explains a stale check', async () => {
    renderBadge({ state: 'stale' });
    await userEvent.setup().click(badge());
    expect(screen.getByText(ko('hard_scene_stale_note'))).toBeTruthy();
  });

  it('opens with the keyboard, closes with Escape and returns focus to the badge', async () => {
    const user = userEvent.setup();
    renderBadge(priority);
    await user.tab();
    expect(document.activeElement).toBe(badge());
    await user.keyboard('{Enter}');
    expect(screen.getByText(QUOTE)).toBeTruthy();
    await user.keyboard('{Escape}');
    expect(screen.queryByText(QUOTE)).toBeNull();
    expect(document.activeElement).toBe(badge());
  });
});

describe('HardSceneSummary (#971)', () => {
  const counts: Record<HardSceneBucket, number> = { priority: 3, caution: 5, clear: 1, unassessed: 2 };

  function Harness({ checkedCount = 11, onChange }: { checkedCount?: number; onChange?: (f: HardSceneBucket | null) => void }) {
    const [filter, setFilter] = useState<HardSceneBucket | null>(null);
    return (
      <LanguageProvider>
        <HardSceneSummary
          counts={counts}
          checkedCount={checkedCount}
          filter={filter}
          onFilterChange={(f) => {
            setFilter(f);
            onChange?.(f);
          }}
        />
      </LanguageProvider>
    );
  }

  it('shows a count per state', () => {
    render(<Harness />);
    expect(screen.getByRole('button', { name: `${ko('hard_scene_state_priority')} 3` })).toBeTruthy();
    expect(screen.getByRole('button', { name: `${ko('hard_scene_state_caution')} 5` })).toBeTruthy();
    expect(screen.getByRole('button', { name: `${ko('hard_scene_state_unassessed')} 2` })).toBeTruthy();
  });

  it('toggles a filter with aria-pressed and clears it with Show all', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Harness onChange={onChange} />);
    const chip = screen.getByRole('button', { name: `${ko('hard_scene_state_priority')} 3` });
    expect(chip.getAttribute('aria-pressed')).toBe('false');
    await user.click(chip);
    expect(onChange).toHaveBeenLastCalledWith('priority');
    expect(chip.getAttribute('aria-pressed')).toBe('true');
    await user.click(screen.getByRole('button', { name: ko('hard_scene_show_all') }));
    expect(onChange).toHaveBeenLastCalledWith(null);
    expect(chip.getAttribute('aria-pressed')).toBe('false');
  });

  it('says nothing has been checked yet when no clip has an assessment', () => {
    render(<Harness checkedCount={0} />);
    expect(screen.getByText(ko('hard_scene_summary_empty'))).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
