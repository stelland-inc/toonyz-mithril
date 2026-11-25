import { JetBrains_Mono, Playfair_Display } from 'next/font/google';

/**
 * Typography: Latin headlines in Playfair Display (editorial serif); all
 * Korean text — headlines included — in Pretendard, which the `font-display`
 * and `font-label` stacks fall back to for Hangul (see tailwind.config.js).
 * Body/UI text is Pretendard (loaded globally in app/layout.tsx).
 */
export const displayFont = Playfair_Display({
  subsets: ['latin'],
  variable: '--font-display',
  display: 'swap',
});

/**
 * Monospace for production metadata (scene slates, timecodes, step counters) —
 * the "studio slate" motif. Never for sentences.
 */
export const labelFont = JetBrains_Mono({
  subsets: ['latin'],
  variable: '--font-label',
  display: 'swap',
  weight: ['400', '500'],
});

/** Class names that define the font CSS variables; put on <html>. */
export const fontVariables = `${displayFont.variable} ${labelFont.variable}`;
