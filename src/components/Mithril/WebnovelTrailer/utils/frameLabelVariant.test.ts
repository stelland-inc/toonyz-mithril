import { describe, it, expect } from 'vitest';
import { variantFromFrameLabel, resolveFrameRole } from './frameLabelVariant';

describe('variantFromFrameLabel', () => {
  it('keeps A-D suffixes', () => {
    expect(variantFromFrameLabel('3A')).toBe('A');
    expect(variantFromFrameLabel('3B')).toBe('B');
    expect(variantFromFrameLabel('12c')).toBe('C');
    expect(variantFromFrameLabel('1D')).toBe('D');
  });
  it('maps digit-only labels to A', () => {
    expect(variantFromFrameLabel('3')).toBe('A');
    expect(variantFromFrameLabel('12')).toBe('A');
  });
  it('returns null for empty or unknown labels', () => {
    expect(variantFromFrameLabel('')).toBeNull();
    expect(variantFromFrameLabel(undefined)).toBeNull();
    expect(variantFromFrameLabel(null)).toBeNull();
    expect(variantFromFrameLabel('3X')).toBeNull();
  });
});

describe('resolveFrameRole', () => {
  it('uses the persisted role first', () => {
    expect(resolveFrameRole({ frameLabel: '3B', frameRole: 'variant', variant: 'B' })).toEqual({ role: 'variant', variant: 'B' });
    expect(resolveFrameRole({ frameLabel: '3B', frameRole: 'end' })).toEqual({ role: 'end', variant: null });
  });
  it('webnovel generator: digit = single, A = start, B = end', () => {
    expect(resolveFrameRole({ frameLabel: '3' }, 'webnovel')).toEqual({ role: 'single', variant: null });
    expect(resolveFrameRole({ frameLabel: '3A' }, 'webnovel')).toEqual({ role: 'start', variant: null });
    expect(resolveFrameRole({ frameLabel: '3B' }, 'webnovel')).toEqual({ role: 'end', variant: null });
  });
  it('regular generator: trailing letter is the directing variant', () => {
    expect(resolveFrameRole({ frameLabel: '3B' }, 'regular')).toEqual({ role: 'variant', variant: 'B' });
    expect(resolveFrameRole({ frameLabel: '3' }, 'regular')).toEqual({ role: 'variant', variant: 'A' });
  });
  it('infers the generator from attentionLabel when there is no hint', () => {
    expect(resolveFrameRole({ frameLabel: '3B', attentionLabel: 'Action' })).toEqual({ role: 'variant', variant: 'B' });
    expect(resolveFrameRole({ frameLabel: '3B' })).toEqual({ role: 'end', variant: null });
  });
  it('returns null for empty or unknown labels', () => {
    expect(resolveFrameRole({ frameLabel: '' })).toBeNull();
    expect(resolveFrameRole({ frameLabel: '3X' })).toBeNull();
  });
});
