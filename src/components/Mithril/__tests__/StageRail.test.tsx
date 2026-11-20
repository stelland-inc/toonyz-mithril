// @vitest-environment jsdom
/**
 * Stage rail behaviour the redesign keeps: every non-skipped step is clickable, skipped
 * steps are disabled, the current step is aria-current="step", passed steps show a check
 * instead of their number, and on wide screens a copy of the rail goes into the header slot.
 */
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import StageRail, { HEADER_STAGE_RAIL_SLOT_ID } from '../StageRail';

const steps = [
  { id: 1, stepNumber: 1, label: 'Upload' },
  { id: 2, stepNumber: 2, label: 'Split' },
  { id: 4, stepNumber: 3, label: 'Storyboard' },
  { id: 7, stepNumber: 4, label: 'Video' },
];

const renderRail = (props: Partial<React.ComponentProps<typeof StageRail>> = {}) => {
  const onSelect = vi.fn();
  render(
    <StageRail
      steps={steps}
      currentStage={4}
      onSelect={onSelect}
      isStageSkipped={(id) => id === 2}
      skippedHint="Skipped"
      title="Storyboard"
      description="Plan the shots"
      compact
      {...props}
    />,
  );
  return { onSelect };
};

afterEach(() => {
  cleanup();
  document.getElementById(HEADER_STAGE_RAIL_SLOT_ID)?.remove();
});

describe('StageRail', () => {
  it('selects any step that is not skipped, before or after the current one', () => {
    const { onSelect } = renderRail();
    fireEvent.click(screen.getByRole('button', { name: /Upload/ }));
    fireEvent.click(screen.getByRole('button', { name: /Video/ }));
    expect(onSelect.mock.calls).toEqual([[1], [7]]);
  });

  it('disables skipped steps', () => {
    const { onSelect } = renderRail();
    const skipped = screen.getByRole('button', { name: /Split/ });
    expect((skipped as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(skipped);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('marks the current step and shows passed steps as done', () => {
    renderRail();
    const current = screen.getByRole('button', { name: /Storyboard/ });
    expect(current.getAttribute('aria-current')).toBe('step');
    expect(within(current).getByText('3')).toBeTruthy();
    // Passed: the number is replaced by a check.
    expect(within(screen.getByRole('button', { name: /Upload/ })).queryByText('1')).toBeNull();
    // Ahead: still numbered.
    expect(within(screen.getByRole('button', { name: /Video/ })).getByText('4')).toBeTruthy();
  });

  it('shows the stage title and description', () => {
    renderRail();
    expect(screen.getByRole('heading', { name: 'Storyboard' })).toBeTruthy();
    expect(screen.getByText('Plan the shots')).toBeTruthy();
  });

  it('puts a copy of the rail into the header slot on the full layout', async () => {
    const slot = document.createElement('div');
    slot.id = HEADER_STAGE_RAIL_SLOT_ID;
    document.body.appendChild(slot);
    const { onSelect } = renderRail({ compact: false });
    await waitFor(() => expect(within(slot).getAllByRole('button').length).toBe(4));
    fireEvent.click(within(slot).getByRole('button', { name: /Video/ }));
    expect(onSelect).toHaveBeenCalledWith(7);
  });

  it('does not open a locked step, explains why, and still opens earlier steps', () => {
    const { onSelect } = renderRail({
      currentStage: 1,
      isStageLocked: (id) => id === 4 || id === 7,
      lockedHint: 'Choose the video length and genre first',
    });
    const locked = screen.getByRole('button', { name: /Video/ });
    expect((locked as HTMLButtonElement).disabled).toBe(true);
    expect(locked.getAttribute('title')).toBe('Choose the video length and genre first');
    fireEvent.click(locked);
    expect(onSelect).not.toHaveBeenCalled();
    expect((screen.getByRole('button', { name: /Upload/ }) as HTMLButtonElement).disabled).toBe(false);
  });

  it('never shows a locked step as passed', () => {
    renderRail({ currentStage: 7, isStageLocked: (id) => id === 4 });
    const storyboard = screen.getByRole('button', { name: /Storyboard/ });
    expect(within(storyboard).queryByText('3')).toBeNull();
    expect((storyboard as HTMLButtonElement).disabled).toBe(true);
  });
});

