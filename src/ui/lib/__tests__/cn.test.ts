import { describe, expect, it } from 'vitest';
import { cn } from '../cn';

describe('cn (Mithril tailwind-merge config)', () => {
  it('keeps a custom font size next to a text color', () => {
    expect(cn('text-display-xl text-ink')).toBe('text-display-xl text-ink');
    expect(cn('text-body text-ink-muted')).toBe('text-body text-ink-muted');
  });

  it('lets a later custom font size override an earlier one', () => {
    expect(cn('text-body', 'text-small')).toBe('text-small');
    expect(cn('text-sm', 'text-title-md')).toBe('text-title-md');
  });

  it('lets a later text color override an earlier one', () => {
    expect(cn('text-ink', 'text-brand-strong')).toBe('text-brand-strong');
  });

  it('treats custom shadows as one group, separate from shadow colors', () => {
    expect(cn('shadow-card', 'shadow-glow')).toBe('shadow-glow');
    expect(cn('shadow-glow shadow-brand/40')).toBe('shadow-glow shadow-brand/40');
  });

  it('keeps a background image next to a background color', () => {
    expect(cn('bg-surface bg-brand-gradient')).toBe('bg-surface bg-brand-gradient');
    expect(cn('bg-scrim-b', 'bg-brand-gradient')).toBe('bg-brand-gradient');
  });

  it('merges the custom easing with default easings', () => {
    expect(cn('ease-in', 'ease-out-expo')).toBe('ease-out-expo');
  });
});
