import { resolveStyle } from "@/lib/ai/directing-style";

/**
 * Single source of truth for the guided flow's "Style & Design" step (PR6, §4.4).
 *
 * Each preset maps a user-facing visual style to a resolved internal Mithril
 * `stylePrompt` string. That string is injected — frontend-only — into every
 * downstream generator's existing free-text style slot:
 *   - Image generation (Stage 7): persisted via `saveImageGenMeta(stylePrompt, …)`.
 *   - Props: passed as `styleKeyword` to the prop orchestrator (the proxy route
 *     prepends `Style: <styleKeyword>` into the prompt).
 *   - Backgrounds: merged into the bg `prompt` string.
 *   - Characters: merged into the character prompt string (synchronous Gemini call).
 *
 * The `stylePrompt` phrasings are derived from already-proven in-app defaults
 * (the image-gen default "2D Anime, High Quality, Cinematic Lighting", the
 * character-sheet default "2020 Japanese Anime Style, Pastel Color", and the
 * prop-designer "anime 2d style") — no exotic/unvalidated vocabulary is invented.
 */

export type GuidedStyleId =
  | 'anime-2d'
  | 'anime-3d'
  | 'disney'
  | 'pixar'
  | 'japanese-anime'
  | 'theatrical'
  | 'live-action'
  | 'korean-webtoon'
  | 'wkw-itmfl'
  | 'wkw-chungking'
  | 'piccoma-koushaku'
  | 'piccoma-akuyaku'
  | 'piccoma-ryokuin'
  | 'piccoma-daredare'
  | 'piccoma-jamamono'
  | 'piccoma-osusume'
  | 'vintage'
  | 'watercolor';

export interface GuidedStyleConfig {
  /** Preset key. */
  id: GuidedStyleId;
  /** User-facing label. */
  label: string;
  /** Short helper line shown under the card. */
  description: string;
  /** Resolved internal Mithril style-prompt string injected into generators. */
  stylePrompt: string;
  /** Optional preview thumbnail (public/ path) shown on the picker card. */
  thumbnail?: string;
}

export const GUIDED_STYLES: Record<GuidedStyleId, GuidedStyleConfig> = {
  'anime-2d': {
    id: 'anime-2d',
    label: '2D Anime',
    description: 'Clean cel-shaded 2D anime with cinematic lighting.',
    // Matches today's image-gen default verbatim.
    stylePrompt: '2D Anime, High Quality, Cinematic Lighting',
  },
  'anime-3d': {
    id: 'anime-3d',
    label: '3D Anime',
    description: 'Stylized 3D anime render with soft shading.',
    stylePrompt: '3D Anime, Stylized Render, High Quality, Cinematic Lighting',
  },
  disney: {
    id: 'disney',
    label: 'Disney',
    description: 'Classic Disney-style 2D animation, warm and expressive.',
    stylePrompt: 'Disney Animation Style, 2D, Expressive, High Quality, Cinematic Lighting',
  },
  pixar: {
    id: 'pixar',
    label: 'Pixar',
    description: 'Polished Pixar-style 3D animation with rich detail.',
    stylePrompt: 'Pixar Animation Style, 3D Render, High Quality, Cinematic Lighting',
  },
  'japanese-anime': {
    id: 'japanese-anime',
    label: 'Japanese Anime',
    description: 'Modern Japanese anime with pastel color grading.',
    // Matches the character-sheet generator default verbatim.
    stylePrompt: '2020 Japanese Anime Style, Pastel Color, High Quality, Cinematic Lighting',
  },
  theatrical: {
    id: 'theatrical',
    label: 'Theatrical',
    description: 'Dramatic theatrical poster look, high contrast.',
    stylePrompt: 'Theatrical Cinematic Style, Dramatic Lighting, High Contrast, High Quality',
  },
  'live-action': {
    id: 'live-action',
    label: 'Live Action',
    description: 'Photorealistic live-action cinematic film look.',
    stylePrompt: 'Photorealistic, Live Action Film, Cinematic Lighting, High Quality',
  },
  'korean-webtoon': {
    id: 'korean-webtoon',
    label: 'Korean Webtoon',
    description: 'Clean Korean webtoon line art with vivid color.',
    stylePrompt: 'Korean Webtoon Style, Clean Line Art, Vivid Color, High Quality',
  },
  'wkw-itmfl': {
    id: 'wkw-itmfl',
    label: 'Wong Kar-wai / In the Mood for Love',
    description: 'Anamorphic 35mm, amber-crimson split-tone, narrow corridors.',
    stylePrompt: resolveStyle('wkw-itmfl', { projectFormat: 'landscape' }).stylePrompt,
  },
  'wkw-chungking': {
    id: 'wkw-chungking',
    label: 'Wong Kar-wai / Chungking Express',
    description: 'Neon-soaked step-printing, 28mm ultra-wide, electric blue shadows.',
    stylePrompt: resolveStyle('wkw-chungking', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-koushaku': {
    id: 'piccoma-koushaku',
    label: 'Piccoma PV / Dark Fantasy Action',
    description: 'High-key anime PV — midnight navy + gold magic, low-angle hero shots.',
    stylePrompt: resolveStyle('piccoma-koushaku', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-akuyaku': {
    id: 'piccoma-akuyaku',
    label: 'Piccoma PV / Villainess Romance',
    description: 'Soft high-key warm rose-beige, near-shadowless beauty-ad lighting.',
    stylePrompt: resolveStyle('piccoma-akuyaku', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-ryokuin': {
    id: 'piccoma-ryokuin',
    label: 'Piccoma PV / Nature Fantasy',
    description: 'Low-saturation green-grey shade palette, heavy foliage parallax.',
    stylePrompt: resolveStyle('piccoma-ryokuin', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-daredare': {
    id: 'piccoma-daredare',
    label: 'Piccoma PV / Possession Suspense',
    description: 'Monochromatic blue, symmetric two-shots, blurred-boundary fog layers.',
    stylePrompt: resolveStyle('piccoma-daredare', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-jamamono': {
    id: 'piccoma-jamamono',
    label: 'Piccoma Episode / Narrative',
    description: 'Episode grammar — fluid per-scene palette, shot/reverse-shot, longer cuts.',
    stylePrompt: resolveStyle('piccoma-jamamono', { projectFormat: 'landscape' }).stylePrompt,
  },
  'piccoma-osusume': {
    id: 'piccoma-osusume',
    label: 'Piccoma PV / Highlight Reel',
    description: 'Ultra-fast omnibus of signature cuts, each title keeping its palette.',
    stylePrompt: resolveStyle('piccoma-osusume', { projectFormat: 'landscape' }).stylePrompt,
  },
  vintage: {
    id: 'vintage',
    label: 'Vintage',
    description: 'Aged film-print look — warm sepia grade, soft grain, faded contrast.',
    stylePrompt: 'Vintage Film Style, Warm Sepia Tone, Soft Grain, Faded Contrast, Retro Aesthetic, High Quality',
    thumbnail: '/images/빈티지.png',
  },
  watercolor: {
    id: 'watercolor',
    label: 'Watercolor',
    description: 'Hand-painted watercolor illustration with soft washes and bleeding edges.',
    stylePrompt: 'Watercolor Illustration Style, Soft Color Wash, Bleeding Edges, Textured Paper, High Quality',
    thumbnail: '/images/수채화.png',
  },
};

/** Ordered list of style presets for rendering the selector grid. */
export const GUIDED_STYLE_ORDER: GuidedStyleId[] = [
  'anime-2d',
  'anime-3d',
  'disney',
  'pixar',
  'japanese-anime',
  'theatrical',
  'live-action',
  'korean-webtoon',
  'wkw-itmfl',
  'wkw-chungking',
  'piccoma-koushaku',
  'piccoma-akuyaku',
  'piccoma-ryokuin',
  'piccoma-daredare',
  'piccoma-jamamono',
  'piccoma-osusume',
  'vintage',
  'watercolor',
];

/**
 * Resolve a preset key to its internal Mithril style-prompt string.
 * Falls back to the 2D-anime default for unknown/legacy ids.
 */
export function resolveStylePrompt(id: string): string {
  const preset = GUIDED_STYLES[id as GuidedStyleId];
  return preset ? preset.stylePrompt : GUIDED_STYLES['anime-2d'].stylePrompt;
}
