import { resolveStyle } from "@/lib/ai/directing-style";
import type { TranslationKey } from "@/lib/i18n";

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
  | 'pack-dark-storybook-fantasy'
  | 'pack-moonlit-shoujo'
  | 'pack-original-cinematic-2d'
  | 'pack-high-end-moonlit-romance'
  | 'pack-shoujo-sparkle'
  | 'pack-ghibli-watercolor-bg'
  | 'pack-painterly-animation'
  | 'pack-retro-limited'
  | 'pack-comic-motion'
  | 'pack-vintage-ink-manga'
  | 'pack-krw-webtoon-render'
  | 'pack-watercolor-shoujo-fantasy'
  | 'pack-semireal-portrait';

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
   * Translated label/description keys — when present, the pack strip
   * (VisualStylePackGrid) renders these via t() instead of the plain
   * English `label`/`description` above, which stays as the fallback for
   * locales/callers that don't localize (e.g. the full Style & Design grid).
   */
  labelKey?: TranslationKey;
  descriptionKey?: TranslationKey;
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
  },
  watercolor: {
    id: 'watercolor',
    label: 'Watercolor',
    description: 'Hand-painted watercolor illustration with soft washes and bleeding edges.',
    stylePrompt: 'Watercolor Illustration Style, Soft Color Wash, Bleeding Edges, Textured Paper, High Quality',
    thumbnail: '/images/수채화.png',
  },
  // ── 6-pack expansion (public/prompt/visualstylepacks6.md) — superseded by
  // the 12-pack set below as the compact "Visual Style Pack" strip's lineup;
  // kept here (pack flag removed) so they stay selectable in the full Style &
  // Design grid and any project that already saved one of these ids still
  // resolves correctly. ──
  'pack-crimson-gothic': {
    id: 'pack-crimson-gothic',
    label: 'Crimson Gothic Romance Fantasy',
    description: 'Dark, dreamy gothic romance-fantasy anime — ornate crimson/gold palette, premium linework and lighting.',
    stylePrompt: 'Maintain a high-end romance fantasy anime illustration style consistently across all frames, applied to the character exactly as already described elsewhere — do not alter their identity, gender, hairstyle, or design. Render with delicate East Asian anime facial proportions, extremely fine clean linework, detailed eyes, softly glossy hair, luminous skin, and refined facial rendering. Where the character\'s described outfit allows, lean into rich, decorative, aristocratic costume detailing (lace trim, jewel accents, ornate gothic-romance embellishments) while keeping the face the main focus. Combine soft painterly shading with clean anime rendering. Keep the result elegant, romantic, dramatic, and visually rich. Use warm glowing indoor light mixed with a soft dreamy fantasy atmosphere. Add subtle sparkles, soft bokeh-like light, gentle rim light around the hair, and a luxurious high-end romance-fantasy mood. Emphasize a palette of deep crimson, black lace accents, muted violet-gray, soft gold highlights, and warm blush tones in lighting, environment, and costume accents — not as a fixed hair or eye color. Preserve consistent line quality, shading style, lighting mood, and color grading throughout the shot. Do not shift into 3D CGI, flat cel shading, photorealistic live-action, simplified cartoon rendering, or generic anime style.',
  },
  'pack-moonlit-romance': {
    id: 'pack-moonlit-romance',
    label: 'Moonlit Romance-Fantasy',
    description: 'Calm, cinematic moonlit webnovel-cover mood — cool blue/violet/navy/silver palette, restrained emotion.',
    stylePrompt: 'Maintain a luxurious romance-fantasy illustration style consistently across all frames. Use refined East Asian anime-inspired character rendering with delicate clean linework, elegant facial proportions, clear luminous skin, softly glossy flowing hair, and detailed but controlled eyes. Keep the rendering polished, graceful, and emotionally restrained. Use soft cinematic moonlit lighting with cool blue, violet, deep navy, silver, and muted crimson tones. Preserve gentle rim light, subtle reflected light, soft atmospheric glow, and a premium illustrated finish. The image style should feel like a high-end romance fantasy webnovel cover: elegant, dreamy, dramatic, slightly melancholic, and visually rich, with clean character focus and softly painterly background treatment. Keep shading smooth and refined, with soft transitions rather than flat cel shading. Preserve a premium 2D illustrated look, not photorealistic and not 3D. Maintain style consistency across the entire shot, including line quality, facial rendering, hair treatment, shading, lighting mood, and color grading.',
  },
  'pack-krw-webtoon-transfer': {
    id: 'pack-krw-webtoon-transfer',
    label: 'Korean RF Webtoon (Style Transfer)',
    description: 'Korean romance-fantasy webtoon rendering — clean linework + cel/gradient shading. Style transfer only, no fixed character design.',
    stylePrompt: 'Visual Style: Maintain a refined Korean romance-fantasy 2D webtoon animation style consistently across all frames. Use clean, precise linework, polished cel shading blended with soft gradients, refined adult anime-style facial proportions, clear expressive eyes, finely layered hair strands, and detailed fabric rendering. Keep crisp character silhouettes, smooth tonal transitions, controlled highlights, and sophisticated contrast. Use delicate silver rim light along the hair, face contour, shoulders, and silhouette, with soft frontal fill light to keep facial features and expressions clear. Maintain an elegant, dreamy, romantic, premium visual mood with the polished finish of a high-end Korean romance-fantasy webtoon. Preserve the same line quality, facial rendering, eye treatment, hair rendering, cel-shading balance, gradient treatment, contrast, and lighting language throughout the entire shot. Transfer only the visual rendering style. Do not inherit any specific character design, hairstyle, costume, props, architecture, background, pose, or composition. Avoid photorealism, 3D CGI, thick outlines, chibi proportions, plastic skin, rough painterly rendering, flat low-detail cel shading, or generic anime rendering.',
  },
  'pack-cinematic-2d': {
    id: 'pack-cinematic-2d',
    label: 'Cinematic 2D (General)',
    description: 'Original cinematic 2D style for general-genre trailers (action/slice-of-life/thriller) — no specific IP reference.',
    stylePrompt: 'Visual style: Original cinematic 2D animation with clean expressive linework, softly layered shading, detailed illustrated backgrounds, natural character proportions, delicate hair and fabric texture, refined seasonal colors, atmospheric depth, and natural directional lighting. Use subtle edge highlights, soft contact shadows, and clear visual separation between the character and environment. Maintain a completely original visual identity without referencing any existing artist, studio, film, series, franchise, or character.',
  },
  'pack-webtoon-flat-color': {
    id: 'pack-webtoon-flat-color',
    label: 'Korean Webtoon Flat Color',
    description: 'Serialized webtoon flat-color look — clean vector linework, bold flat colors, minimal gradient shading.',
    stylePrompt: 'STYLE: Korean webtoon flat-color illustration, clean vector-like linework, minimal gradient shading, bold flat color blocks, vertical-scroll panel composition sensibility, crisp outlines, soft ambient occlusion only (no heavy cel shadow bands), bright saturated but tasteful romance-fantasy palette',
  },
  'pack-dark-storybook-fantasy': {
    id: 'pack-dark-storybook-fantasy',
    label: 'Dark Storybook Fantasy',
    description: 'Dark, mysterious storybook fantasy for revenge/thriller trailers — desaturated palette with selective luminous accents.',
    stylePrompt: 'Create a cinematic dark-storybook fantasy style with richly textured surfaces, mysterious stylized forms, restrained desaturated colors, deep atmospheric shadows, and selective luminous accents. Use soft volumetric light, layered haze, tactile detail, expressive silhouettes, and elegant fantasy atmosphere while preserving warmth and visual readability.',
  },
  // ── 12-pack curated set (미쓰릴_비주얼스타일_프롬프트팩_선정본.md) — the
  // current "Visual Style Pack" strip lineup. Prompt text is verbatim from the
  // selection doc (several already validated via Higgsfield / Nano Banana
  // tests per that doc's per-pack notes) — only id/label/description are new.
  // Ordered to match the doc's 3x4 grid (row-major: 2,4,5,6 / 8,12,15,26 /
  // 31,32,33,36).
  'pack-moonlit-shoujo': {
    id: 'pack-moonlit-shoujo',
    label: 'Moonlit Shoujo Romance',
    description: 'Refined shoujo-anime rendering under cool moonlit blue/violet/crimson light — elegant, dreamy, emotionally restrained.',
    stylePrompt: 'Maintain a luxurious romance-fantasy illustration style consistently across all frames.\nUse refined East Asian anime-inspired character rendering with delicate clean linework, elegant facial proportions, clear luminous skin, softly glossy flowing hair, and detailed but controlled eyes. Keep the rendering polished, graceful, and emotionally restrained.\nUse soft cinematic moonlit lighting with cool blue, violet, deep navy, silver, and muted crimson tones. Preserve gentle rim light, subtle reflected light, soft atmospheric glow, and a premium illustrated finish.\nThe image style should feel like a high-end romance fantasy webnovel cover: elegant, dreamy, dramatic, slightly melancholic, and visually rich, with clean character focus and softly painterly background treatment.\nKeep shading smooth and refined, with soft transitions rather than flat cel shading. Preserve a premium 2D illustrated look, not photorealistic and not 3D.\nMaintain style consistency across the entire shot, including line quality, facial rendering, hair treatment, shading, lighting mood, and color grading.',
    thumbnail: '/images/style-packs/visualpack_1.png',
    labelKey: 'trailer_stylepack_moonlit_shoujo_label',
    descriptionKey: 'trailer_stylepack_moonlit_shoujo_desc',
    pack: true,
  },
  'pack-original-cinematic-2d': {
    id: 'pack-original-cinematic-2d',
    label: 'Original Cinematic 2D',
    description: 'Fully original cinematic 2D animation — clean linework, layered shading, natural seasonal color and directional light, no IP references.',
    stylePrompt: 'Visual style: Original cinematic 2D animation with clean expressive linework, softly layered shading, detailed illustrated backgrounds, natural character proportions, delicate hair and fabric texture, refined seasonal colors, atmospheric depth, and natural directional lighting. Use subtle edge highlights, soft contact shadows, and clear visual separation between the character and environment. Maintain a completely original visual identity without referencing any existing artist, studio, film, series, franchise, or character.',
    thumbnail: '/images/style-packs/visualpack_2.png',
    labelKey: 'trailer_stylepack_original_cinematic_2d_label',
    descriptionKey: 'trailer_stylepack_original_cinematic_2d_desc',
    pack: true,
  },
  'pack-high-end-moonlit-romance': {
    id: 'pack-high-end-moonlit-romance',
    label: 'High-End Moonlit Romance Anime',
    description: 'Premium hand-drawn 2D romance-fantasy anime with strict frame-to-frame consistency — explicitly avoids 3D/CGI/2.5D rendering.',
    stylePrompt: 'Visual Style: Maintain a high-end 2D romance-fantasy anime animation style across all frames. Clean delicate linework, elegant facial proportions, clear luminous skin, flowing stylized hair, and refined controlled eyes. Soft cinematic moonlight with cool blue, violet, deep navy, silver, and muted crimson tones. Gentle rim light, subtle reflected light, soft atmospheric glow, and smooth refined 2D shading. Dreamy, elegant, dramatic, slightly melancholic mood. Preserve frame-to-frame consistency in face, hair, costume, line quality, lighting, and color grading. Premium hand-drawn 2D anime look, natural animated motion, softly painterly background. Avoid 3D rendering, CGI, game cinematic style, photorealism, plastic skin, realistic hair fibers, and 2.5D character rendering.',
    thumbnail: '/images/style-packs/visualpack_3.png',
    labelKey: 'trailer_stylepack_high_end_moonlit_romance_label',
    descriptionKey: 'trailer_stylepack_high_end_moonlit_romance_desc',
    pack: true,
  },
  'pack-shoujo-sparkle': {
    id: 'pack-shoujo-sparkle',
    label: 'Shoujo Sparkle Manga',
    description: 'Classic shoujo manga aesthetic — large luminous eyes, pastel palette, screentone flowers, sparkle and teardrop emotional effects.',
    stylePrompt: 'STYLE: shoujo romance manga aesthetic, large luminous sparkling eyes with detailed light reflections, soft flowing hair with wind movement, delicate pastel color palette (blush pink, lavender, ivory), screentone-style flower/light petal overlays, gentle rim lighting, soft focus background bokeh, teardrop and sparkle effects during emotional beats',
    thumbnail: '/images/style-packs/visualpack_4.png',
    labelKey: 'trailer_stylepack_shoujo_sparkle_label',
    descriptionKey: 'trailer_stylepack_shoujo_sparkle_desc',
    pack: true,
  },
  'pack-ghibli-watercolor-bg': {
    id: 'pack-ghibli-watercolor-bg',
    label: 'Ghibli Watercolor Backdrop',
    description: 'Ghibli-inspired watercolor background art with warm hand-painted brushwork — ideal for flashback and fantasy-memory scenes.',
    stylePrompt: 'STYLE: Ghibli-inspired watercolor background art, warm ambient natural lighting, soft painterly brushwork on architecture and foliage, hand-painted texture with visible brush strokes, muted warm color harmony, atmospheric depth haze, nostalgic warm morning light',
    thumbnail: '/images/style-packs/visualpack_5.png',
    labelKey: 'trailer_stylepack_ghibli_watercolor_bg_label',
    descriptionKey: 'trailer_stylepack_ghibli_watercolor_bg_desc',
    pack: true,
  },
  'pack-painterly-animation': {
    id: 'pack-painterly-animation',
    label: 'Painterly Animation',
    description: 'Cinematic painterly 2D style with visible brushwork, organic edges, and layered atmospheric depth.',
    stylePrompt: 'Create a cinematic painterly 2D animation style with refined visible brushwork, organic edges, softly blended forms, textured color transitions, and layered atmospheric depth. Use sophisticated natural colors, subtle haze, and soft cinematic illumination. Preserve cohesive brush texture and stable forms across the entire visual.',
    thumbnail: '/images/style-packs/visualpack_6.png',
    labelKey: 'trailer_stylepack_painterly_animation_label',
    descriptionKey: 'trailer_stylepack_painterly_animation_desc',
    pack: true,
  },
  'pack-retro-limited': {
    id: 'pack-retro-limited',
    label: 'Retro Limited Animation',
    description: 'Retro limited-animation look — flat color areas, restrained linework, and subtle analog print texture.',
    stylePrompt: 'Create a retro-inspired limited-animation style with simplified shapes, restrained linework, flat color areas, selective shadows, and a carefully limited palette. Add subtle analog print texture, gentle color variation, and slight handmade imperfections while maintaining a clean contemporary finish.',
    thumbnail: '/images/style-packs/visualpack_7.png',
    labelKey: 'trailer_stylepack_retro_limited_label',
    descriptionKey: 'trailer_stylepack_retro_limited_desc',
    pack: true,
  },
  'pack-comic-motion': {
    id: 'pack-comic-motion',
    label: 'Comic Motion',
    description: 'Bold comic-inspired style with strong linework, graphic shadows, halftone texture, and dynamic perspective.',
    stylePrompt: 'Create a dynamic comic-inspired visual style with bold linework, strong shape design, graphic shadows, selective halftone or print texture, dramatic perspective, and controlled accent colors. Maintain clear visual hierarchy, energetic composition, and strong readable silhouettes without resembling a static page.',
    thumbnail: '/images/style-packs/visualpack_8.png',
    labelKey: 'trailer_stylepack_comic_motion_label',
    descriptionKey: 'trailer_stylepack_comic_motion_desc',
    pack: true,
  },
  'pack-vintage-ink-manga': {
    id: 'pack-vintage-ink-manga',
    label: 'Vintage Ink Manga',
    description: 'Hand-inked vintage manga illustration — fine cross-hatching and muted print colors.',
    stylePrompt: 'Render in a hand-inked vintage manga illustration style, applied to the character exactly as already described elsewhere — do not alter their identity, gender, hairstyle, or design. Use delicate, slightly stylized East Asian anime-inspired facial proportions, larger expressive eyes, a small simplified nose, and a small softly defined mouth. Use dense fine ink linework, subtle hand-drawn irregularity, delicate cross-hatching, muted vintage print colors, warm paper-tone skin, and a softly aged print texture. Preserve a distinctly anime-style character design rather than a Western realistic portrait. Use a simple neutral background only.',
    thumbnail: '/images/style-packs/visualpack_9.png',
    labelKey: 'trailer_stylepack_vintage_ink_manga_label',
    descriptionKey: 'trailer_stylepack_vintage_ink_manga_desc',
    pack: true,
  },
  'pack-krw-webtoon-render': {
    id: 'pack-krw-webtoon-render',
    label: 'Korean RF Webtoon Render',
    description: 'Polished Korean romance-fantasy webtoon rendering — silver rim light, crisp cel-and-gradient shading. Style transfer only, no fixed character.',
    stylePrompt: 'Visual Style: Maintain a refined Korean romance-fantasy 2D webtoon animation style consistently across all frames. Use clean, precise linework, polished cel shading blended with soft gradients, refined adult anime-style facial proportions, clear expressive eyes, finely layered hair strands, and detailed fabric rendering. Keep crisp character silhouettes, smooth tonal transitions, controlled highlights, and sophisticated contrast. Use delicate silver rim light along the hair, face contour, shoulders, and silhouette, with soft frontal fill light to keep facial features and expressions clear. Maintain an elegant, dreamy, romantic, premium visual mood with the polished finish of a high-end Korean romance-fantasy webtoon. Preserve the same line quality, facial rendering, eye treatment, hair rendering, cel-shading balance, gradient treatment, contrast, and lighting language throughout the entire shot. Transfer only the visual rendering style. Do not inherit any specific character design, hairstyle, costume, props, architecture, background, pose, or composition. Avoid photorealism, 3D CGI, thick outlines, chibi proportions, plastic skin, rough painterly rendering, flat low-detail cel shading, or generic anime rendering.',
    thumbnail: '/images/style-packs/visualpack_10.png',
    labelKey: 'trailer_stylepack_krw_webtoon_render_label',
    descriptionKey: 'trailer_stylepack_krw_webtoon_render_desc',
    pack: true,
  },
  'pack-watercolor-shoujo-fantasy': {
    id: 'pack-watercolor-shoujo-fantasy',
    label: 'Watercolor Shoujo Fantasy',
    description: 'Soft watercolor fantasy blended with shoujo-anime rendering — transparent washes, visible paper texture, airy and light.',
    stylePrompt: 'Create the new image in a soft watercolor fantasy illustration style combined with refined shoujo-anime character rendering. Use thin, clean, delicate linework and build color with transparent layered watercolor washes. Let a subtle paper texture remain visible.\nKeep the rendering light, elegant, and airy. Skin should be soft and clean, hair should flow in delicate strands with gentle watercolor shading, and fabric should feel light and softly painted. Distinguish skin, cloth, leather, and metal clearly, but avoid heavy realism, oil-paint texture, glossy 3D rendering, or plastic-looking skin.',
    thumbnail: '/images/style-packs/visualpack_11.png',
    labelKey: 'trailer_stylepack_watercolor_shoujo_fantasy_label',
    descriptionKey: 'trailer_stylepack_watercolor_shoujo_fantasy_desc',
    pack: true,
  },
  'pack-semireal-portrait': {
    id: 'pack-semireal-portrait',
    label: 'Semi-Real Anime Portrait',
    description: 'High-polish semi-realistic anime portrait style — ultra-clean digital painting with silky glossy hair and a calm intimate mood.',
    stylePrompt: 'Create an original high-polish semi-realistic anime portrait style with ultra-clean digital painting, extremely fine delicate linework, smooth softly blended skin, refined facial proportions, elegant features, and silky hair rendered in glossy grouped strands with a few loose strands. Use soft gradients, gentle blush, subtle luminous shading, and a calm intimate beauty-portrait atmosphere.',
    thumbnail: '/images/style-packs/visualpack_12.png',
    labelKey: 'trailer_stylepack_semireal_portrait_label',
    descriptionKey: 'trailer_stylepack_semireal_portrait_desc',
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
  // 12-pack curated set — 3x4 grid order (row-major: 2,4,5,6 / 8,12,15,26 / 31,32,33,36)
  'pack-moonlit-shoujo',
  'pack-original-cinematic-2d',
  'pack-high-end-moonlit-romance',
  'pack-shoujo-sparkle',
  'pack-ghibli-watercolor-bg',
  'pack-painterly-animation',
  'pack-retro-limited',
  'pack-comic-motion',
  'pack-vintage-ink-manga',
  'pack-krw-webtoon-render',
  'pack-watercolor-shoujo-fantasy',
  'pack-semireal-portrait',
];

/**
 * Resolve a preset key to its internal Mithril style-prompt string.
 * Falls back to the 2D-anime default for unknown/legacy ids.
 */
export function resolveStylePrompt(id: string): string {
  const preset = GUIDED_STYLES[id as GuidedStyleId];
  return preset ? preset.stylePrompt : GUIDED_STYLES['anime-2d'].stylePrompt;
}

/** Strip a leading "STYLE:" label — callers prepend their own "STYLE:"/"Style:". */
export function normalizeStylePrompt(prompt: string | null | undefined): string {
  return (prompt ?? '').trim().replace(/^style\s*:\s*/i, '').trim();
}

/**
 * The visual-style prompt text chosen for a project, or '' when none was chosen.
 * Order: project.styleId (when it is a GUIDED_STYLES key) -> guidedSettings.stylePrompt -> ''.
 * Unlike resolveStylePrompt there is NO anime-2d fallback, so '' means "unselected".
 */
export function getProjectStylePrompt(
  project:
    | { styleId?: string | null; guidedSettings?: { stylePrompt?: string | null } | null }
    | null
    | undefined,
): string {
  const id = project?.styleId;
  if (id && Object.prototype.hasOwnProperty.call(GUIDED_STYLES, id)) {
    return normalizeStylePrompt(GUIDED_STYLES[id as GuidedStyleId].stylePrompt);
  }
  return normalizeStylePrompt(project?.guidedSettings?.stylePrompt);
}

/**
 * Style strings the app itself writes when nothing was chosen: each stage's hardcoded default and the
 * guided flow's default `stylePrompt`. A saved value equal to one of these is not something the director
 * typed, so it must never outrank the style pack chosen for the project.
 */
const AUTO_STYLE_TEXTS: string[] = [
  '2020 Japanese Anime Style, Pastel Color',
  'anime 2d style',
  '2D Anime, High Quality, Cinematic Lighting',
];

/** True for an app-written default or any preset's style prompt (never for text the director wrote). */
export function isAutoStyleText(text: string | null | undefined): boolean {
  const t = normalizeStylePrompt(text);
  if (!t) return false;
  const lower = t.toLowerCase();
  if (AUTO_STYLE_TEXTS.some((auto) => auto.toLowerCase() === lower)) return true;
  return Object.values(GUIDED_STYLES).some((preset) => normalizeStylePrompt(preset.stylePrompt).toLowerCase() === lower);
}

/**
 * Initial/fallback style text for an expert stage: text the director saved wins; when it is empty, the
 * stage's old hardcoded default, or a preset/default the app wrote on its own, the project style pack
 * (if any) is used. Without the last case a stale "2D Anime, High Quality…" saved by an earlier stage
 * silently beat the style chosen when the project was created.
 */
export function pickStageStyle(
  saved: string | null | undefined,
  projectStyle: string,
  stageDefault: string,
): string {
  const s = (saved ?? '').trim();
  if (s && s !== stageDefault.trim() && !(projectStyle && isAutoStyleText(s))) return saved as string;
  return projectStyle || (s ? (saved as string) : stageDefault);
}

/**
 * A prompt stored before the style was chosen (or while an app default was in force) still carries that old
 * style text. Swaps every app-written style string found in `prompt` for the project's style; a prompt the
 * director wrote, or one with no known style text, is returned unchanged.
 */
export function applyProjectStyle(prompt: string, projectStyle: string): string {
  const style = normalizeStylePrompt(projectStyle);
  if (!prompt || !style) return prompt;
  let out = prompt;
  const candidates = [
    ...AUTO_STYLE_TEXTS,
    ...Object.values(GUIDED_STYLES).map((preset) => normalizeStylePrompt(preset.stylePrompt)),
  ].filter((text) => text && text !== style);
  for (const old of candidates) {
    if (out.includes(old)) out = out.split(old).join(style);
  }
  return out;
}

/** Adds the project style to a prompt that does not mention it yet (video prompts, which carry no style of their own). */
export function withProjectStyleLine(prompt: string, projectStyle: string): string {
  const style = normalizeStylePrompt(projectStyle);
  if (!style || !prompt || prompt.includes(style)) return prompt;
  return `${prompt.trim()} ${style}`;
}
