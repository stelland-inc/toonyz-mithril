import { Gowun_Batang, Playfair_Display } from 'next/font/google';

/**
 * Display serif for headlines (marketing, auth, page titles).
 * Latin glyphs come from Playfair Display; Korean glyphs fall through to
 * Gowun Batang via the `font-display` stack in tailwind.config.js.
 * Body/UI text stays Pretendard (loaded globally in app/layout.tsx).
 */
export const displayFont = Playfair_Display({
  subsets: ['latin'],
  variable: '--font-display',
  display: 'swap',
});

export const displayFontKo = Gowun_Batang({
  weight: ['400', '700'],
  variable: '--font-display-ko',
  display: 'swap',
  // CJK fonts ship as many unicode-range slices; let the browser fetch only
  // the slices a page actually uses instead of preloading them.
  preload: false,
});

/** Class names that define the font CSS variables; put on <html>. */
export const fontVariables = `${displayFont.variable} ${displayFontKo.variable}`;
