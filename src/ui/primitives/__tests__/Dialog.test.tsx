// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger, sourceMorph } from '../Dialog';

describe('sourceMorph', () => {
  const panel = { cx: 720, cy: 450, width: 768, height: 780 };

  it('starts the panel centred on the source, scaled to cover it and clipped to its exact box', () => {
    const source = { rect: { left: 340, top: 498, width: 372, height: 104 }, radius: 16 };
    const m = sourceMorph(source, panel);
    if (m.kind !== 'source') throw new Error('expected a source morph');

    // Centre moves onto the source.
    expect(panel.cx + m.dx).toBeCloseTo(340 + 372 / 2);
    expect(panel.cy + m.dy).toBeCloseTo(498 + 104 / 2);
    // The visible (clipped, then scaled) box is exactly the source's size.
    expect((panel.width - 2 * m.insetX) * m.scale).toBeCloseTo(372);
    expect((panel.height - 2 * m.insetY) * m.scale).toBeCloseTo(104);
    expect(m.radius).toBe(16);
  });

  it('never clips with negative insets and never shrinks to nothing', () => {
    const tiny = sourceMorph({ rect: { left: 0, top: 0, width: 4, height: 4 }, radius: 2 }, panel);
    const huge = sourceMorph({ rect: { left: 0, top: 0, width: 2000, height: 1600 }, radius: 24 }, panel);
    if (tiny.kind !== 'source' || huge.kind !== 'source') throw new Error('expected source morphs');
    expect(tiny.scale).toBeGreaterThanOrEqual(0.04);
    expect(huge.scale).toBeLessThanOrEqual(1.5);
    for (const m of [tiny, huge]) {
      expect(m.insetX).toBeGreaterThanOrEqual(0);
      expect(m.insetY).toBeGreaterThanOrEqual(0);
    }
  });
});

describe('Dialog', () => {
  it('keeps Radix behaviour: opens from its trigger, labels itself and closes on Escape', async () => {
    render(
      <Dialog>
        <DialogTrigger>Open</DialogTrigger>
        <DialogContent closeLabel="Close">
          <DialogTitle>Rename project</DialogTitle>
          <DialogDescription>Give it a name.</DialogDescription>
        </DialogContent>
      </Dialog>,
    );

    fireEvent.pointerDown(screen.getByText('Open'));
    fireEvent.click(screen.getByText('Open'));
    const dialog = await screen.findByRole('dialog');
    expect(document.getElementById(dialog.getAttribute('aria-labelledby') ?? '')?.textContent).toBe('Rename project');
    expect(screen.getByRole('button', { name: 'Close' })).toBeTruthy();

    await act(async () => {
      fireEvent.keyDown(dialog, { key: 'Escape' });
    });
    expect(dialog.getAttribute('data-state')).toBe('closed');
  });
});
