/**
 * The Gemini image models, one constant per class (image-model audit IM-1, IM-2, IM-6, owner 2026-11-18).
 *
 * Google lists `gemini-3-pro-image-preview` and `gemini-3.1-flash-image-preview` as shut down (earliest date
 * June 25, 2026). Every frontend route that drew with them reads these constants, so the next model change is one
 * line here. Mirrors `mithril-backend/app/core/image_models.py`.
 *
 * `gemini-2.5-flash-image` (nano_banana, storyboard-editor remix, thumbnail; shutdown March 15, 2027) moves in a
 * later phase (IM-4).
 */

/** Pro class: character, background, prop and manga sheets, image remix. $0.134 per 1K/2K image. */
export const GEMINI_IMAGE_PRO_MODEL = 'gemini-3-pro-image';

/** Flash class: the bg-generator tool's z-image branch. $0.067 per 1K image. */
export const GEMINI_IMAGE_FLASH_MODEL = 'gemini-3.1-flash-image';

/** #1200: BytePlus Seedream 4.5, drawn when a picture task routes to "seedream". $0.04 per output picture. */
export const SEEDREAM_IMAGE_MODEL = 'seedream-4-5-251128';

/** Seedream 5.5, drawn when the project picks it. $0.02 per output picture at the size we ask, $0.008 per input picture. */
export const SEEDREAM_5_5_IMAGE_MODEL = 'dola-seedream-5-5-261028';
