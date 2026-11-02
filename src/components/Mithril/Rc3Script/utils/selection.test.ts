import { describe, expect, it } from 'vitest';
import { pickApproved } from './selection';

const items = [
  { id: 'c', ok: true },
  { id: 'b', ok: false },
  { id: 'a', ok: true },
];
const approved = (item: { ok: boolean }) => item.ok;

describe('pickApproved', () => {
  it('defaults to the newest approved item', () => {
    const { options, selected } = pickApproved(items, approved, null);
    expect(options.map((i) => i.id)).toEqual(['c', 'a']);
    expect(selected?.id).toBe('c');
  });

  it('keeps the pick while it is approved', () => {
    expect(pickApproved(items, approved, 'a').selected?.id).toBe('a');
  });

  it('falls back when the pick is not approved or gone', () => {
    expect(pickApproved(items, approved, 'b').selected?.id).toBe('c');
    expect(pickApproved(items, approved, 'zzz').selected?.id).toBe('c');
  });

  it('returns nothing when nothing is approved', () => {
    expect(pickApproved([{ id: 'x', ok: false }], approved, 'x')).toEqual({ options: [], selected: null });
  });

  it('defaults to the newest approved item prefer accepts', () => {
    const { options, selected } = pickApproved(items, approved, null, (i) => i.id === 'a');
    expect(options.map((i) => i.id)).toEqual(['c', 'a']);
    expect(selected?.id).toBe('a');
  });

  it('falls back to the newest approved item when prefer accepts none', () => {
    expect(pickApproved(items, approved, null, (i) => i.id === 'b').selected?.id).toBe('c');
  });

  it('keeps the user pick over prefer', () => {
    expect(pickApproved(items, approved, 'c', (i) => i.id === 'a').selected?.id).toBe('c');
  });
});
