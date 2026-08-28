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
  | 'watercolor'
  | 'pack-crimson-gothic'
  | 'pack-moonlit-romance'
  | 'pack-krw-webtoon-transfer'
  | 'pack-cinematic-2d'
  | 'pack-webtoon-flat-color'
  | 'pack-dark-storybook-fantasy';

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
  /**
   * Marks this preset as belonging to the compact "Visual Style Pack" strip
   * (WebnovelTrailer, CreateProjectPage, homepage quickstart popup) rather
   * than only appearing in the full Studio Style & Design grid. Independent
   * of `thumbnail` — a pack entry can ship without a thumbnail yet and still
   * render as a placeholder box until its art is added.
   */
  pack?: boolean;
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
    pack: true,
  },
  watercolor: {
    id: 'watercolor',
    label: 'Watercolor',
    description: 'Hand-painted watercolor illustration with soft washes and bleeding edges.',
    stylePrompt: 'Watercolor Illustration Style, Soft Color Wash, Bleeding Edges, Textured Paper, High Quality',
    thumbnail: '/images/수채화.png',
    pack: true,
  },
  // ── 6-pack expansion (public/prompt/visualstylepacks6.md) — art added later,
  // shown as label-only placeholder boxes in the pack strip until then. ──
  'pack-crimson-gothic': {
    id: 'pack-crimson-gothic',
    label: 'Crimson Gothic Romance Fantasy',
    description: 'Dark, dreamy gothic romance-fantasy anime with a fixed crimson-haired heroine for consistent face/costume.',
    stylePrompt: 'Maintain the same high-end romance fantasy anime illustration style and character design consistently across all frames. The character is an elegant adult woman with a short red bob haircut, soft layered strands, cool violet-gray eyes, pale luminous skin, and a calm, subtly alluring expression. She has delicate East Asian anime facial proportions, a slim neck, refined shoulders, and a graceful feminine presence. She wears a luxurious dark crimson fantasy dress with black lace trim, jewel accents, ornate gothic-romance details, and elegant accessories such as a lace choker and refined drop earrings. Keep the costume rich, decorative, and aristocratic, but balanced so the face remains the main focus. Use a premium polished 2D anime illustration style with extremely fine clean linework, detailed eyes, softly glossy hair, luminous skin, refined facial rendering, and high-detail decorative costume textures. Combine soft painterly shading with clean anime rendering. Keep the result elegant, romantic, dramatic, and visually rich. Use warm glowing indoor light mixed with a soft dreamy fantasy atmosphere. Add subtle sparkles, soft bokeh-like light, gentle rim light around the hair, and a luxurious high-end romance-fantasy mood. The palette should emphasize deep crimson, black lace, muted violet-gray, soft gold highlights, and warm blush skin tones. Preserve the same face, hairstyle, eye color, hair color, costume design, shading style, line quality, lighting mood, and color grading consistently throughout the shot. Do not shift into 3D CGI, flat cel shading, photorealistic live-action, simplified cartoon rendering, or generic anime style.',
    pack: true,
  },
  'pack-moonlit-romance': {
    id: 'pack-moonlit-romance',
    label: 'Moonlit Romance-Fantasy',
    description: 'Calm, cinematic moonlit webnovel-cover mood — cool blue/violet/navy/silver palette, restrained emotion.',
    stylePrompt: 'Maintain a luxurious romance-fantasy illustration style consistently across all frames. Use refined East Asian anime-inspired character rendering with delicate clean linework, elegant facial proportions, clear luminous skin, softly glossy flowing hair, and detailed but controlled eyes. Keep the rendering polished, graceful, and emotionally restrained. Use soft cinematic moonlit lighting with cool blue, violet, deep navy, silver, and muted crimson tones. Preserve gentle rim light, subtle reflected light, soft atmospheric glow, and a premium illustrated finish. The image style should feel like a high-end romance fantasy webnovel cover: elegant, dreamy, dramatic, slightly melancholic, and visually rich, with clean character focus and softly painterly background treatment. Keep shading smooth and refined, with soft transitions rather than flat cel shading. Preserve a premium 2D illustrated look, not photorealistic and not 3D. Maintain style consistency across the entire shot, including line quality, facial rendering, hair treatment, shading, lighting mood, and color grading.',
    pack: true,
  },
  'pack-krw-webtoon-transfer': {
    id: 'pack-krw-webtoon-transfer',
    label: 'Korean RF Webtoon (Style Transfer)',
    description: 'Korean romance-fantasy webtoon rendering — clean linework + cel/gradient shading. Style transfer only, no fixed character design.',
    stylePrompt: 'Visual Style: Maintain a refined Korean romance-fantasy 2D webtoon animation style consistently across all frames. Use clean, precise linework, polished cel shading blended with soft gradients, refined adult anime-style facial proportions, clear expressive eyes, finely layered hair strands, and detailed fabric rendering. Keep crisp character silhouettes, smooth tonal transitions, controlled highlights, and sophisticated contrast. Use delicate silver rim light along the hair, face contour, shoulders, and silhouette, with soft frontal fill light to keep facial features and expressions clear. Maintain an elegant, dreamy, romantic, premium visual mood with the polished finish of a high-end Korean romance-fantasy webtoon. Preserve the same line quality, facial rendering, eye treatment, hair rendering, cel-shading balance, gradient treatment, contrast, and lighting language throughout the entire shot. Transfer only the visual rendering style. Do not inherit any specific character design, hairstyle, costume, props, architecture, background, pose, or composition. Avoid photorealism, 3D CGI, thick outlines, chibi proportions, plastic skin, rough painterly rendering, flat low-detail cel shading, or generic anime rendering.',
    pack: true,
  },
  'pack-cinematic-2d': {
    id: 'pack-cinematic-2d',
    label: 'Cinematic 2D (General)',
    description: 'Original cinematic 2D style for general-genre trailers (action/slice-of-life/thriller) — no specific IP reference.',
    stylePrompt: 'Visual style: Original cinematic 2D animation with clean expressive linework, softly layered shading, detailed illustrated backgrounds, natural character proportions, delicate hair and fabric texture, refined seasonal colors, atmospheric depth, and natural directional lighting. Use subtle edge highlights, soft contact shadows, and clear visual separation between the character and environment. Maintain a completely original visual identity without referencing any existing artist, studio, film, series, franchise, or character.',
    pack: true,
  },
  'pack-webtoon-flat-color': {
    id: 'pack-webtoon-flat-color',
    label: 'Korean Webtoon Flat Color',
    description: 'Serialized webtoon flat-color look — clean vector linework, bold flat colors, minimal gradient shading.',
    stylePrompt: 'STYLE: Korean webtoon flat-color illustration, clean vector-like linework, minimal gradient shading, bold flat color blocks, vertical-scroll panel composition sensibility, crisp outlines, soft ambient occlusion only (no heavy cel shadow bands), bright saturated but tasteful romance-fantasy palette',
    pack: true,
  },
  'pack-dark-storybook-fantasy': {
    id: 'pack-dark-storybook-fantasy',
    label: 'Dark Storybook Fantasy',
    description: 'Dark, mysterious storybook fantasy for revenge/thriller trailers — desaturated palette with selective luminous accents.',
    stylePrompt: 'Create a cinematic dark-storybook fantasy style with richly textured surfaces, mysterious stylized forms, restrained desaturated colors, deep atmospheric shadows, and selective luminous accents. Use soft volumetric light, layered haze, tactile detail, expressive silhouettes, and elegant fantasy atmosphere while preserving warmth and visual readability.',
    pack: true,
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
  'pack-crimson-gothic',
  'pack-moonlit-romance',
  'pack-krw-webtoon-transfer',
  'pack-cinematic-2d',
  'pack-webtoon-flat-color',
  'pack-dark-storybook-fantasy',
];

/**
 * Resolve a preset key to its internal Mithril style-prompt string.
 * Falls back to the 2D-anime default for unknown/legacy ids.
 */
export function resolveStylePrompt(id: string): string {
  const preset = GUIDED_STYLES[id as GuidedStyleId];
  return preset ? preset.stylePrompt : GUIDED_STYLES['anime-2d'].stylePrompt;
}
