// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

vi.mock('../../../../../contexts/LanguageContext', () => ({
  useLanguage: () => ({ language: 'en', t: (key: string) => key }),
}));

import { CarriedPlaceNote } from '../CarriedPlaceNote';
import { ScenePlaceBadge } from '../ScenePlaceBadge';
import { ScenePlaceControl } from '../ScenePlaceControl';
import type { AdaptationPlaceContext } from '../../../services/firestore/types';

afterEach(cleanup);

const context: AdaptationPlaceContext = {
  carriedPlaceId: 'L_SUWAN_YARD',
  carriedFromPart: 0,
  partPlaceIds: ['L_TAESEOB_HOUSE', 'L_SUWAN_KITCHEN'],
  placeNames: { L_SUWAN_YARD: 'Suwan yard', L_TAESEOB_HOUSE: 'Taeseob house', L_SUWAN_KITCHEN: 'Suwan kitchen' },
};

describe('ScenePlaceBadge', () => {
  it('names the problem and what to do next for a place outside the source', () => {
    render(<ScenePlaceBadge state="outside" place="Gallery" />);
    const badge = screen.getByText('story_adaptation_place_outside');
    expect(badge.getAttribute('title')).toBe('story_adaptation_place_outside_title');
  });

  it('says the source names no place', () => {
    render(<ScenePlaceBadge state="none" />);
    const badge = screen.getByText('story_adaptation_place_none');
    expect(badge.getAttribute('title')).toBe('story_adaptation_place_none_title');
  });
});

describe('ScenePlaceControl', () => {
  it('lists Not set, then this part places, then the carried place', () => {
    render(<ScenePlaceControl placeId="L_TAESEOB_HOUSE" placeContext={context} onChange={vi.fn()} />);
    const select = screen.getByLabelText('story_adaptation_place_label') as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.value)).toEqual([
      '', 'L_TAESEOB_HOUSE', 'L_SUWAN_KITCHEN', 'L_SUWAN_YARD',
    ]);
    expect(select.value).toBe('L_TAESEOB_HOUSE');
  });

  it('keeps an unsupported place selectable so the select shows what is saved', () => {
    render(<ScenePlaceControl placeId="L_GALLERY" placeContext={context} onChange={vi.fn()} />);
    const select = screen.getByLabelText('story_adaptation_place_label') as HTMLSelectElement;
    expect(select.value).toBe('L_GALLERY');
    expect(Array.from(select.options).map((o) => o.value)).toContain('L_GALLERY');
  });

  it('writes the place and its source, so the badge clears', () => {
    const onChange = vi.fn();
    render(<ScenePlaceControl placeId={null} placeContext={context} onChange={onChange} />);
    const select = screen.getByLabelText('story_adaptation_place_label');

    fireEvent.change(select, { target: { value: 'L_SUWAN_YARD' } });
    expect(onChange).toHaveBeenLastCalledWith({ placeId: 'L_SUWAN_YARD', placeSource: 'carried' });

    fireEvent.change(select, { target: { value: 'L_TAESEOB_HOUSE' } });
    expect(onChange).toHaveBeenLastCalledWith({ placeId: 'L_TAESEOB_HOUSE', placeSource: 'text' });
  });

  it('writes null for Not set', () => {
    const onChange = vi.fn();
    render(<ScenePlaceControl placeId="L_TAESEOB_HOUSE" placeContext={context} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('story_adaptation_place_label'), { target: { value: '' } });
    expect(onChange).toHaveBeenCalledWith({ placeId: null, placeSource: 'none' });
  });

  it('does not let a click or a key reach the clickable scene header', () => {
    const onHeaderClick = vi.fn();
    const onHeaderKey = vi.fn();
    render(
      <div onClick={onHeaderClick} onKeyDown={onHeaderKey}>
        <ScenePlaceControl placeId={null} placeContext={context} onChange={vi.fn()} />
      </div>,
    );
    const select = screen.getByLabelText('story_adaptation_place_label');
    fireEvent.click(select);
    fireEvent.keyDown(select, { key: ' ' });
    expect(onHeaderClick).not.toHaveBeenCalled();
    expect(onHeaderKey).not.toHaveBeenCalled();
  });
});

describe('CarriedPlaceNote', () => {
  it('renders a quiet line, not an alert, when a place is carried', () => {
    render(<CarriedPlaceNote placeContext={context} partIndex={1} />);
    expect(screen.getByText('story_adaptation_place_carried_note')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('renders nothing without a carried place or a context', () => {
    const none = { ...context, carriedPlaceId: null, carriedFromPart: null };
    expect(render(<CarriedPlaceNote placeContext={none} partIndex={0} />).container.innerHTML).toBe('');
    expect(render(<CarriedPlaceNote placeContext={null} partIndex={1} />).container.innerHTML).toBe('');
    expect(render(<CarriedPlaceNote placeContext={undefined} partIndex={1} />).container.innerHTML).toBe('');
  });
});
