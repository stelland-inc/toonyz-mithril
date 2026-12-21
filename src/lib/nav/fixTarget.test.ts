// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { onFixRequest, onFixReveal, requestFix, revealNow, revealWhenReady } from './fixTarget';

const shown = () => true;

afterEach(() => {
  document.body.innerHTML = '';
  vi.useRealTimers();
});

describe('fix targets (handoff 4.4)', () => {
  it('passes the stage and id to the shell', () => {
    const seen: unknown[] = [];
    const off = onFixRequest((t) => seen.push(t));
    requestFix({ stage: 41, id: 'sheet:C_HERO' });
    off();
    requestFix({ stage: 42, id: 'x' });
    expect(seen).toEqual([{ stage: 41, id: 'sheet:C_HERO' }]);
  });

  it('opens closed folds, focuses the first control and highlights the target', () => {
    document.body.innerHTML = `
      <details id="outer"><summary>More</summary>
        <div data-fix-id="sheet:C_HERO"><input id="field" /></div>
      </details>`;
    const scroll = vi.fn();
    (document.querySelector('[data-fix-id]') as HTMLElement).scrollIntoView = scroll;
    expect(revealNow('sheet:C_HERO', document, shown)).toBe(true);
    expect((document.getElementById('outer') as HTMLDetailsElement).open).toBe(true);
    expect(document.activeElement?.id).toBe('field');
    expect(document.querySelector('[data-fix-id]')?.hasAttribute('data-fix-highlight')).toBe(true);
    expect(scroll).toHaveBeenCalledWith(expect.objectContaining({ block: 'center' }));
  });

  it('finds ids with special characters exactly, never by text', () => {
    document.body.innerHTML = `<p>sheet:C"1</p><div data-fix-id='sheet:C"1'>x</div>`;
    expect(revealNow('sheet:C"1', document, shown)).toBe(true);
    expect(revealNow('sheet:C', document, shown)).toBe(false);
  });

  it('finds a place that answers to several ids', () => {
    document.body.innerHTML = '<div data-fix-also="frame:open frame:failed" tabindex="-1"></div>';
    expect(revealNow('frame:failed', document, shown)).toBe(true);
    expect(revealNow('frame', document, shown)).toBe(false);
  });

  it('waits for a target that renders later, asking the step to open its tab meanwhile', async () => {
    const asked: string[] = [];
    const off = onFixReveal((id) => {
      asked.push(id);
      if (asked.length === 2) document.body.innerHTML = '<div data-fix-id="sheet:L_HALL" tabindex="0"></div>';
    });
    const found = await revealWhenReady('sheet:L_HALL', 2000, shown);
    off();
    expect(found).toBe(true);
    expect(asked[0]).toBe('sheet:L_HALL');
  });

  it('gives up quietly when the target never appears', async () => {
    expect(await revealWhenReady('nope', 200, shown)).toBe(false);
  });
});
