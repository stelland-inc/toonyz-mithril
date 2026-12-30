/**
 * Every browser request that can make a provider bill us (handoff §4.1, P0-1).
 *
 * The list is matched by path and method, so a new button that calls one of these endpoints is
 * covered without any change at the call site. Free actions on the same routers (cancel, edit,
 * status, accept, restore, readiness, ...) are deliberately absent.
 *
 * Estimates mirror the backend's p90 table (`mithril-backend/app/core/credit_limit.py`
 * `JOB_ESTIMATE_USD`, `FRAME_USD`). When the backend has no fixed estimate (clips, sheets, voice,
 * story preparation) the estimate is `null`: the dialog then says the price is not known
 * up front and never shows $0.
 */

import type { ImageModelChoice } from '@/components/Mithril/services/firestore/types';
import type { Rc3ServerConfig } from '@/lib/rc3/useRc3Config';

export type PaidKind =
  | 'story_prepare'
  | 'story_split'
  | 'script'
  | 'meaning_review'
  | 'direction'
  | 'storyboard'
  | 'keyframes'
  | 'video_plan'
  | 'clips'
  | 'music'
  | 'voice_design'
  | 'voice_sample'
  | 'sheet_draw'
  | 'character_cards'
  | 'image_draw'
  | 'picture_check'
  | 'picture_crop'
  | 'place_plan'
  | 'place_pictures'
  | 'story_guide'
  | 'final_export'
  | 'first_viewer'
  | 'scene_restage'
  | 'direction_rewrite'
  | 'scene_split';

/** Backend p90 estimates in USD (credit_limit.py). Keep in step with that file. */
export const PAID_ESTIMATE_USD = {
  script: 0.17,
  direction: 0.55,
  /** With the editor, the story review and each scene staged on its place plan ($1.5 for 6 scenes, measured 12-19). */
  direction_max: 2,
  storyboard: 0.09,
  video_plan: 0.13,
  music: 0.1,
  meaning_review: 0.1,
  story_guide: 0.1,
  /** One cut of the face and detail pictures (rc4_picture_crops). */
  picture_crop: 0.01,
  /** The character cards filled from the story, the whole cast in one call (rc3_character_cards). */
  character_cards: 0.15,
  /** One picture of a sheet: OpenAI's price (OPENAI_IMAGE_FLAT_USD), and Gemini's with its thinking (measured 12-19). */
  sheet: 0.08,
  sheet_max: 0.2,
  /** One reading of the script for what is in its places (rc3_place_plan). */
  place_plan: 0.2,
  /** One finished film watched by a first viewer and compared with the story (rc4_first_viewer): and for each second. */
  first_viewer: 0.2,
  first_viewer_second: 0.001,
  /** One keyframe (FRAME_USD). */
  frame: 0.17,
} as const;

/** #1200: one sheet picture by who draws it, and the most (credit records of 12-10 to 12-29; GPT Image's most is its flat price). */
const SHEET_USD: Record<ImageModelChoice, { sheet: number; sheetMax: number }> = {
  seedream: { sheet: 0.04, sheetMax: 0.04 },
  // $0.02 and $0.008 per input picture: four of them, and the ten it takes at most
  seedream_5_5: { sheet: 0.05, sheetMax: 0.1 },
  openai: { sheet: 0.04, sheetMax: 0.08 },
  nano_banana: { sheet: 0.17, sheetMax: 0.2 },
};

interface PicturePrices {
  frame: number;
  sheet: number;
  sheetMax: number;
}
/** When the model is not known: the higher figures. */
const UNKNOWN_MODEL: PicturePrices = {
  frame: PAID_ESTIMATE_USD.frame,
  sheet: PAID_ESTIMATE_USD.sheet,
  sheetMax: PAID_ESTIMATE_USD.sheet_max,
};
let prices = UNKNOWN_MODEL;

/** #1200: price pictures by the open project's model: its choice, else the server's own. A null config goes back to the higher figures. */
export function setPicturePrices(config: Pick<Rc3ServerConfig, 'frameUsd' | 'imageModels'> | null, choice?: ImageModelChoice): void {
  const drawnWith = choice ?? config?.imageModels?.default;
  prices = {
    ...UNKNOWN_MODEL,
    ...(config?.imageModels ? SHEET_USD[drawnWith as ImageModelChoice] : undefined),
    // The same figure as the Redraw button's.
    frame: (choice ? config?.imageModels?.frameUsd[choice] : config?.frameUsd) ?? UNKNOWN_MODEL.frame,
  };
}

export interface PaidActionInfo {
  kind: PaidKind;
  /** Request path, e.g. `/api/rc3-script/orchestrator/submit`. */
  endpoint: string;
  /** Total estimate for this request, or null when no reliable estimate exists. */
  estimateUsd: number | null;
  /** The most it may cost, when that is more than `estimateUsd` (a spoken line can need several tries). */
  estimateMaxUsd?: number;
  /** How many items the request makes (frames, clips, ...), when the body says so. */
  quantity: number | null;
  /** A cost limit carried by the request itself (video plan budget), when present. */
  capUsd: number | null;
  /** The project the request is for, when the body names it. */
  projectId: string | null;
  /** Same endpoint + same targets = the same work; used to refuse a second identical request in flight. */
  dedupeKey: string;
}

type Body = Record<string, unknown>;

interface Rule {
  kind: PaidKind;
  path: RegExp;
  /** Extra body test, for routers that put the action in the body. */
  when?: (body: Body) => boolean;
  estimate?: (body: Body) => number | null;
  /** The most it may cost, when the body does not say. */
  estimateMax?: (body: Body) => number | null;
  quantity?: (body: Body) => number | null;
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

function shotCount(body: Body): number | null {
  if (Array.isArray(body.shotIds)) return body.shotIds.length;
  // A clip chain makes this shot and every later one without a clip: the page sends that count; without it the
  // dialog says the number is not known rather than "1".
  if (typeof body.shotId === 'string' && body.chain === true) return num(body.chainCount);
  if (typeof body.shotId === 'string') return body.redrawFollowing ? null : 1;
  return num(body.count);
}

/** A character's sheet is two pictures: the sheet, and the one with its head cut for the frames (`prop_head_crop`). */
const sheetPictures = (body: Body) => (body.category === 'character' ? 2 : 1);

const RULES: Rule[] = [
  { kind: 'story_prepare', path: /^\/api\/id-converter\/orchestrator\/submit$/ },
  { kind: 'story_split', path: /^\/api\/story-splitter\/orchestrator\/submit$/ },
  { kind: 'script', path: /^\/api\/rc3-script\/orchestrator\/submit$/, estimate: () => PAID_ESTIMATE_USD.script },
  {
    kind: 'meaning_review',
    path: /^\/api\/rc3-semantic-review\/orchestrator\/submit$/,
    estimate: () => PAID_ESTIMATE_USD.meaning_review,
  },
  { kind: 'direction', path: /^\/api\/rc3-direction\/orchestrator\/submit$/, estimate: () => PAID_ESTIMATE_USD.direction, estimateMax: () => PAID_ESTIMATE_USD.direction_max },
  { kind: 'storyboard', path: /^\/api\/rc3-storyboard\/orchestrator\/submit$/, estimate: () => PAID_ESTIMATE_USD.storyboard },
  {
    kind: 'keyframes',
    path: /^\/api\/rc3-frame\/orchestrator\/(submit|start)$/,
    quantity: shotCount,
    estimate: (b) => {
      const n = shotCount(b);
      return n === null ? null : round2(n * prices.frame);
    },
  },
  {
    kind: 'video_plan',
    path: /^\/api\/rc3-video-request\/orchestrator\/submit$/,
    estimate: () => PAID_ESTIMATE_USD.video_plan,
  },
  // The page works the clips out from the server's own rate and sends the sum, for this dialog only.
  { kind: 'clips', path: /^\/api\/rc3-clip\/orchestrator\/submit$/, quantity: shotCount, estimate: (b) => num(b.estimateUsd) },
  { kind: 'music', path: /^\/api\/rc3-music\/orchestrator\/submit$/, estimate: () => PAID_ESTIMATE_USD.music },
  // The export lays the sound bed, Foley and voices when those are on (rc3_sound.lay_sound books the ElevenLabs
  // cost); sounds made before are reused. The cost is not known before it runs.
  // The page sends `free` when the server says those are off (`exportFree`); without it the export asks.
  { kind: 'final_export', path: /^\/api\/rc3-cut\/orchestrator\/submit$/, when: (b) => b.free !== true },
  { kind: 'first_viewer', path: /^\/api\/rc3-cut\/orchestrator\/first-viewer$/, estimate: (b) => firstViewerUsd(num(b.durationSec)) },
  // Stages 4B to 4D: the server's own price for this scene, as its free preview gave it.
  {
    kind: 'scene_split',
    path: /^\/api\/rc3-approvals\/direction\/scene-restaging\/start$/,
    when: (b) => b.part === 'split',
    estimate: (b) => num(b.estimateUsd),
    estimateMax: (b) => num(b.maxUsd),
  },
  {
    kind: 'direction_rewrite',
    path: /^\/api\/rc3-approvals\/direction\/scene-restaging\/start$/,
    when: (b) => b.part === 'direction',
    estimate: (b) => num(b.estimateUsd),
    estimateMax: (b) => num(b.maxUsd),
  },
  {
    kind: 'scene_restage',
    path: /^\/api\/rc3-approvals\/direction\/scene-restaging\/start$/,
    estimate: (b) => num(b.estimateUsd),
    estimateMax: (b) => num(b.maxUsd),
  },
  { kind: 'voice_design', path: /^\/api\/rc3-voice-bible\/orchestrator$/, when: (b) => b.action === 'design' },
  { kind: 'voice_sample', path: /^\/api\/rc3-voice-bible\/orchestrator$/, when: (b) => b.action === 'reference' },
  { kind: 'voice_sample', path: /^\/api\/audio\/tts\/synthesize$/ },
  {
    kind: 'character_cards',
    path: /^\/api\/rc3-step3-records\/fill$/,
    estimate: () => PAID_ESTIMATE_USD.character_cards,
  },
  {
    kind: 'sheet_draw',
    path: /^\/api\/prop-design\/orchestrator\/submit$/,
    estimate: (b) => round2(sheetPictures(b) * prices.sheet),
    estimateMax: (b) => round2(sheetPictures(b) * prices.sheetMax),
  },
  { kind: 'sheet_draw', path: /^\/api\/prop-design\/orchestrator\/batch$/ },
  {
    kind: 'sheet_draw',
    path: /^\/api\/generate_bg_sheet\/generate-image$/,
    estimate: () => prices.sheet,
    estimateMax: () => prices.sheetMax,
  },
  // #1161: Step 3 draws a place as a job marked `source: "rc3"`: one picture, priced like the sheet. The other callers
  // (Stage 6, the bg tool) send no `source` and keep no estimate (a batch makes many).
  {
    kind: 'sheet_draw',
    path: /^\/api\/bg\/orchestrator\/submit$/,
    estimate: (b) => (b.source === 'rc3' ? prices.sheet : null),
    estimateMax: (b) => (b.source === 'rc3' ? prices.sheetMax : null),
  },
  {
    kind: 'image_draw',
    path: /^\/api\/rc3-world\/orchestrator$/,
    // The router's sub-action travels as `decision`; "draw" and the ability's "draw_effect" make a picture
    // (rc3_world.py: both pass enforce_spend before a paid image call). Any later draw_* counts too.
    when: (b) =>
      ['stateSheets', 'abilities', 'backgroundViews'].includes(String(b.action)) && /^draw(_|$)/.test(String(b.decision)),
  },
  { kind: 'image_draw', path: /^\/api\/rc3-bible\/views\/draw$/ },
  { kind: 'picture_crop', path: /^\/api\/rc3-identity\/crops$/, estimate: () => PAID_ESTIMATE_USD.picture_crop },
  // Step 3 approved crops: cutting reads the pinned picture with a paid vision call (rc4_picture_pins.cut_crops);
  // deciding on a cut and sending the whole picture are free.
  {
    kind: 'picture_crop',
    path: /^\/api\/rc4-picture-pins\/crops$/,
    when: (b) => b.action === 'cut',
    estimate: () => PAID_ESTIMATE_USD.picture_crop,
  },
  { kind: 'picture_check', path: /^\/api\/rc3-places\/(read|people)$/ },
  // Step 3 places: working them out is one text call; a correction (PATCH) is free. The pictures' price is the server's
  // own rate times how many, sent by the page for this dialog only.
  { kind: 'place_plan', path: /^\/api\/rc3-place-plan$/, estimate: (b) => num(b.estimateUsd) ?? PAID_ESTIMATE_USD.place_plan },
  {
    kind: 'place_pictures',
    path: /^\/api\/rc3-place-plan\/pictures$/,
    quantity: (b) => num(b.count),
    estimate: (b) => num(b.estimateUsd),
    // A picture that misses its layout is drawn once more (rc3_place_plan.draw_one), so twice at most.
    estimateMax: (b) => (num(b.estimateUsd) === null ? null : round2(2 * (num(b.estimateUsd) as number))),
  },
  { kind: 'story_guide', path: /^\/api\/series-video-guide(\/.*)?\/(generate|regenerate|submit)$/, estimate: () => PAID_ESTIMATE_USD.story_guide },
];

/** Body fields that say which item a request works on (never free text). */
const TARGET_FIELDS = [
  'action',
  'decision',
  'projectId',
  'runId',
  'partIndex',
  'directionId',
  'storyboardId',
  'planId',
  'shotId',
  'shotIds',
  'entityId',
  'characterId',
  'backgroundId',
  // Step 3 sheets: each card is its own item, so one sheet still starting never holds the Draw of another.
  'propId',
  'bgId',
  'speakerId',
  'stageKey',
  'kind',
  'trackId',
  'place',
] as const;

/** What showing one film to the first viewer costs, by its length (the server's `estimate_usd`). */
export function firstViewerUsd(durationSec: number | null): number {
  return round2(PAID_ESTIMATE_USD.first_viewer + PAID_ESTIMATE_USD.first_viewer_second * Math.max(durationSec ?? 0, 0));
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

function pathOf(url: string): string {
  try {
    return new URL(url, 'http://local').pathname;
  } catch {
    return url.split('?')[0];
  }
}

export function parseBody(body: unknown): Body {
  if (typeof body !== 'string' || !body) return {};
  try {
    const parsed = JSON.parse(body);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Body) : {};
  } catch {
    return {};
  }
}

export function dedupeKeyFor(endpoint: string, body: Body): string {
  const parts: string[] = [endpoint];
  for (const field of TARGET_FIELDS) {
    if (body[field] === undefined || body[field] === null) continue;
    const value = Array.isArray(body[field]) ? [...(body[field] as unknown[])].map(String).sort().join('+') : String(body[field]);
    parts.push(`${field}=${value}`);
  }
  return parts.join('|');
}

/** The paid action a request would start, or null for a free request. Only POST and PUT are paid. */
export function matchPaidRequest(url: string, method: string | undefined, rawBody: unknown): PaidActionInfo | null {
  const verb = (method ?? 'GET').toUpperCase();
  if (verb !== 'POST' && verb !== 'PUT') return null;
  const endpoint = pathOf(url);
  const body = parseBody(rawBody);
  const rule = RULES.find((r) => r.path.test(endpoint) && (!r.when || r.when(body)));
  if (!rule) return null;
  const estimateUsd = rule.estimate ? rule.estimate(body) : null;
  const most = num(body.estimateMaxUsd) ?? rule.estimateMax?.(body) ?? null;
  return {
    kind: rule.kind,
    endpoint,
    estimateUsd,
    ...(estimateUsd !== null && most !== null && most > estimateUsd ? { estimateMaxUsd: most } : {}),
    quantity: rule.quantity ? rule.quantity(body) : null,
    capUsd: num(body.budgetUsd) ?? num(body.capUsd),
    projectId: typeof body.projectId === 'string' ? body.projectId : null,
    dedupeKey: dedupeKeyFor(endpoint, body),
  };
}

/** Several requests of one kind asked about together: one dialog with their number and their total. */
export function totalOf(infos: PaidActionInfo[]): PaidActionInfo {
  const known = infos.every((info) => info.estimateUsd !== null);
  const most = round2(infos.reduce((sum, info) => sum + (info.estimateMaxUsd ?? info.estimateUsd ?? 0), 0));
  return {
    ...infos[0],
    estimateUsd: known ? round2(infos.reduce((sum, info) => sum + (info.estimateUsd ?? 0), 0)) : null,
    ...(known && infos.some((info) => info.estimateMaxUsd !== undefined) ? { estimateMaxUsd: most } : {}),
    quantity: infos.length,
    dedupeKey: infos.map((info) => info.dedupeKey).join('&'),
  };
}

/** Exposed for tests and for the coverage list in the report. */
export function paidEndpointPatterns(): { kind: PaidKind; pattern: string }[] {
  return RULES.map((r) => ({ kind: r.kind, pattern: r.path.source }));
}
