/**
 * Which provider and model answers each AI task on the frontend (12-17, the OpenAI migration).
 *
 * This mirrors the backend router (`mithril-backend/app/core/model_routing.py`, CONTRACTS §1) so one set of env names
 * steers both sides:
 *
 * - `<TASK>_PROVIDER`: "openai" or "gemini"; "auto" or unset falls through. The frontend has no Anthropic client, so
 *   "anthropic" here is a configuration error.
 * - `<TASK>_MODEL`: the model. With `<TASK>_PROVIDER` unset or "auto" its family picks the provider (`gpt-*`/`o*` →
 *   OpenAI, `gemini-*` → Gemini); with an explicit `<TASK>_PROVIDER` of another family it is a configuration error.
 *   Unset: OpenAI uses the owner's model for the task, Gemini the model the route used before the migration.
 * - `<TASK>_REASONING_EFFORT`: OpenAI only; checked against what the model accepts, and a bad value is an error.
 * - `AI_DEFAULT_PROVIDER`: "auto" (the default: OpenAI when `OPENAI_API_KEY` is set, else Gemini), "openai", "gemini"
 *   or "anthropic". No frontend task accepts Anthropic (no client, and the routes read pictures), so "anthropic" moves
 *   only backend text tasks; here it means the auto rule. Any other value is an error.
 *
 * Provider order, as on the backend: text `<TASK>_PROVIDER` > the family of `<TASK>_MODEL` > the task's pin >
 * `AI_DEFAULT_PROVIDER` (when the task accepts it) > auto; pictures `<TASK>_PROVIDER` > the family of `<TASK>_MODEL` >
 * `IMAGE_DRAW_PROVIDER` (unless auto) > `AI_DEFAULT_PROVIDER` (when accepted) > auto.
 *
 * The owner's binding choice (MODEL_MAPPING_OWNER.md, 12-18 update): gpt-6.2-sol for story work, gemini-4-neon (fixed,
 * see `FIXED_TEXT_TASKS`) for direction, story reasoning and critical visual checks, gpt-6.1-terra for character/location/initial visual checks, gpt-image-2.6-sunburst for every
 * picture. A model is never swapped silently: a provider never falls back to the other one on an error (that could pay
 * twice), and a model id that does not belong to the chosen provider is a configuration error, not a quiet swap.
 *
 * Read on every call, server only.
 */

import { ADULT_HEADER } from '@/lib/ai/adultRequest';
import { GEMINI_IMAGE_PRO_MODEL, SEEDREAM_5_5_IMAGE_MODEL, SEEDREAM_IMAGE_MODEL } from '@/lib/ai/imageModels';
import { OPENAI_IMAGE_MODEL } from '@/lib/ai/openaiImage';

export { OPENAI_IMAGE_MODEL };

export type AiProvider = 'openai' | 'gemini';
/** Who can draw a picture. Seedream (#1200) draws only when a setting names it: never a default or auto. */
export type DrawProvider = AiProvider | 'seedream';

/** The owner's text models (MODEL_MAPPING_OWNER.md). */
export const SOL = 'gpt-6.2-sol';
export const ASTRA = 'gpt-6.3-astra';
export const TERRA = 'gpt-6.1-terra';
/** 12-18: the single high-reasoning model (the M-7 Direction trial's id), on Gemini. */
export const NEON = 'gemini-4-neon';

/**
 * Tasks that always run on Gemini 4 Neon (owner, 12-18), as on the backend (`FIXED_ROUTES`): no provider default,
 * `AI_DEFAULT_PROVIDER` or caller's Gemini model moves them, and `<TASK>_PROVIDER`/`<TASK>_MODEL` naming anything
 * else is a configuration error (never Astra, Hydrogen or 3.8 Flash in their place).
 */
export const FIXED_TEXT_TASKS: Record<string, { provider: AiProvider; model: string }> = {
  direction_analysis: { provider: 'gemini', model: NEON },
  story_reasoning: { provider: 'gemini', model: NEON },
  visual_qa_critical: { provider: 'gemini', model: NEON },
};

/** Reasoning effort each owner model accepts (API_PROBE.md: Sol and Astra reject "none"; "max" is not accepted). */
export const REASONING_EFFORTS: Record<string, readonly string[]> = {
  [SOL]: ['low', 'medium', 'high', 'xhigh'],
  [ASTRA]: ['low', 'medium', 'high', 'xhigh'],
  [TERRA]: ['none', 'low', 'medium', 'high', 'xhigh'],
};

interface TextTaskDefault {
  /** The OpenAI model when `<TASK>_MODEL` is unset. */
  model: string;
  /** The OpenAI reasoning effort when `<TASK>_REASONING_EFFORT` is unset. */
  effort: string;
  /** A provider this task stays on unless its own `<TASK>_PROVIDER` says otherwise; see the reason on each entry. */
  pinned?: AiProvider;
}

/**
 * Text tasks. The canonical ids and their defaults match the backend (Stream A); the frontend-only ids name a model
 * by the same rule the backend uses for tasks the owner's table does not cover: Sol (low) for text, Terra for reading
 * pictures. Those are marked "needs owner confirmation" in the migration report.
 */
export const TEXT_TASKS: Record<string, TextTaskDefault> = {
  // Owner-named (CONTRACTS §1), same defaults as the backend.
  story_understanding: { model: SOL, effort: 'medium' },
  story_adaptation: { model: SOL, effort: 'medium' },
  narrative_analysis: { model: SOL, effort: 'medium' },
  storyboard_writing: { model: SOL, effort: 'medium' },
  // direction_analysis, story_reasoning, visual_qa_critical: fixed on Gemini 4 Neon (FIXED_TEXT_TASKS).
  visual_qa: { model: TERRA, effort: 'low' },
  visual_qa_character: { model: TERRA, effort: 'low' },
  visual_qa_location: { model: TERRA, effort: 'low' },
  visual_qa_secondary: { model: SOL, effort: 'low' },
  // Backend extras that the frontend shares (Stream A's names).
  judge: { model: SOL, effort: 'low' },
  // Frontend-only (needs owner confirmation).
  character_analysis: { model: SOL, effort: 'low' },
  location_analysis: { model: SOL, effort: 'low' },
  prop_analysis: { model: SOL, effort: 'low' },
  image_analysis: { model: TERRA, effort: 'low' },
  prompt_translation: { model: SOL, effort: 'low' },
  prompt_rewrite: { model: SOL, effort: 'low' },
  // Pinned to Gemini: OpenAI's vision guide says it is weak at "precise spatial localization", and Gemini answers
  // bounding boxes natively. `CHARACTER_BBOX_PROVIDER=openai` moves it.
  character_bbox: { model: TERRA, effort: 'low', pinned: 'gemini' },
  // Pinned to Gemini: this route rewrites prompts for adult video, which OpenAI's usage policy refuses.
  // `NSFW_PROMPT_REWRITE_PROVIDER=openai` moves it.
  nsfw_prompt_rewrite: { model: TERRA, effort: 'low', pinned: 'gemini' },
  // Pinned to Gemini for the same reason: reading the pages of an adult (NSFW) project. A route whose request is
  // marked adult (`isAdultRequest`) runs this task instead of its usual one. `NSFW_ANALYSIS_PROVIDER=openai` moves it.
  nsfw_analysis: { model: TERRA, effort: 'low', pinned: 'gemini' },
};

/** Picture tasks (CONTRACTS §1); every one draws with gpt-image-2.6-sunburst on OpenAI. */
export const IMAGE_TASKS = [
  'keyframe_image',
  'character_sheet_image',
  'location_image',
  'prop_image',
  'background_image',
  'thumbnail_image',
  'final_asset_image',
] as const;
export type ImageTask = (typeof IMAGE_TASKS)[number];


/** A routing setting that cannot be followed (unknown task or provider, a model of the other provider, a bad effort). */
export class AiRoutingConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'AiRoutingConfigError';
  }
}

function envKey(task: string, suffix: string): string {
  return `${task.toUpperCase()}_${suffix}`;
}

function readEnv(name: string): string {
  return (process.env[name] || '').trim();
}

/** Every provider the shared env names (the backend's set); the frontend routes run on `AiProvider` only. */
export type AnyProvider = DrawProvider | 'anthropic';

/** "openai" | "gemini" for an explicit setting, undefined for unset or "auto"; anything else is an error. */
function explicitProvider(name: string): AiProvider | undefined {
  const value = readEnv(name).toLowerCase();
  if (!value || value === 'auto') return undefined;
  if (value === 'openai' || value === 'gemini') return value;
  if (value === 'anthropic') {
    throw new AiRoutingConfigError(
      `${name}="anthropic": the frontend routes have no Anthropic client; set openai, gemini or auto for this task.`
    );
  }
  throw new AiRoutingConfigError(`${name}="${value}" is not a frontend provider (openai, gemini or auto).`);
}

/** A picture setting: as `explicitProvider`, plus "seedream". */
function explicitDrawProvider(name: string): DrawProvider | undefined {
  return readEnv(name).toLowerCase() === 'seedream' ? 'seedream' : explicitProvider(name);
}

/** The auto rule: OpenAI when its server key is set, else Gemini. */
function autoProvider(): AiProvider {
  return process.env.OPENAI_API_KEY ? 'openai' : 'gemini';
}

/**
 * `AI_DEFAULT_PROVIDER` for a frontend task: "openai" or "gemini" as set; "auto", unset or "anthropic" (a provider no
 * frontend task accepts; it moves backend text tasks only) follow the auto rule. Any other value is an error.
 */
export function defaultProvider(): AiProvider {
  const value = readEnv('AI_DEFAULT_PROVIDER').toLowerCase();
  if (value === 'openai' || value === 'gemini') return value;
  if (!value || value === 'auto' || value === 'anthropic') return autoProvider();
  throw new AiRoutingConfigError(`AI_DEFAULT_PROVIDER="${value}" must be auto, openai, gemini or anthropic.`);
}

/** Which family a model id belongs to, when it can be told from the id (the backend's `_family`). */
export function modelFamily(model: string): AnyProvider | undefined {
  const id = model.toLowerCase();
  if (id.startsWith('gemini') || id.startsWith('imagen') || id.startsWith('veo')) return 'gemini';
  if (id.startsWith('gpt-') || /^o\d/.test(id) || id.startsWith('chatgpt')) return 'openai';
  if (id.startsWith('claude')) return 'anthropic';
  if (id.startsWith('seedream') || id.startsWith('dola-seedream')) return 'seedream';
  return undefined;
}

/** The family of `<TASK>_MODEL` when it names a provider the frontend runs (rule: unset/auto provider + a model). */
function familyProvider(model: string): AiProvider | undefined {
  const family = modelFamily(model);
  return family === 'openai' || family === 'gemini' ? family : undefined;
}

/** `<TASK>_MODEL` must belong to the provider the task runs on; another family is a configuration error. */
function checkFamily(task: string, model: string, provider: DrawProvider, explicit: boolean): void {
  const family = modelFamily(model);
  if (!family || family === provider) return;
  const name = envKey(task, 'MODEL');
  const how = explicit ? `${envKey(task, 'PROVIDER')}=${provider}` : `this task runs on ${provider}`;
  throw new AiRoutingConfigError(
    `${name}="${model}" is a ${family} model, but ${how}. Set ${envKey(task, 'PROVIDER')} and ${name} to the same provider.`
  );
}

export interface TextRoute {
  task: string;
  provider: AiProvider;
  model: string;
  /** OpenAI only; undefined for Gemini or when the model takes no setting. */
  reasoningEffort?: string;
}

/**
 * The provider, model and reasoning effort for a text task. `geminiModel` is the model the route used before the
 * migration; it is the Gemini default for this call.
 */
export function resolveTextRoute(task: string, geminiModel: string): TextRoute {
  const fixed = FIXED_TEXT_TASKS[task];
  if (fixed) {
    const envProvider = explicitProvider(envKey(task, 'PROVIDER'));
    const envModel = readEnv(envKey(task, 'MODEL'));
    if ((envProvider && envProvider !== fixed.provider) || (envModel && envModel !== fixed.model)) {
      throw new AiRoutingConfigError(
        `${task} always runs on ${fixed.model} (${fixed.provider}); unset ${envKey(task, 'PROVIDER')} / ${envKey(task, 'MODEL')}.`
      );
    }
    return { task, provider: fixed.provider, model: fixed.model };
  }
  const spec = TEXT_TASKS[task];
  if (!spec) throw new AiRoutingConfigError(`Unknown AI text task "${task}".`);
  const envModel = readEnv(envKey(task, 'MODEL'));
  const explicit = explicitProvider(envKey(task, 'PROVIDER'));
  const provider = explicit ?? familyProvider(envModel) ?? spec.pinned ?? defaultProvider();
  if (envModel) checkFamily(task, envModel, provider, explicit !== undefined);
  const model = envModel || (provider === 'openai' ? spec.model : geminiModel);
  if (!model) throw new AiRoutingConfigError(`No model for task "${task}" on ${provider}.`);
  if (provider === 'gemini') return { task, provider, model };

  const effortName = envKey(task, 'REASONING_EFFORT');
  const envEffort = readEnv(effortName).toLowerCase();
  const allowed = REASONING_EFFORTS[model];
  if (envEffort) {
    if (allowed && !allowed.includes(envEffort)) {
      throw new AiRoutingConfigError(`${effortName}="${envEffort}" is not accepted by ${model} (${allowed.join(', ')}).`);
    }
    return { task, provider, model, reasoningEffort: envEffort };
  }
  // The task default fits the owner's models; another model (set through env) gets no effort unless env names one.
  return { task, provider, model, reasoningEffort: allowed?.includes(spec.effort) ? spec.effort : undefined };
}

/** The env name of a provider's server key, for "not configured" messages that name the provider actually chosen. */
export function keyEnvName(provider: DrawProvider): string {
  return { openai: 'OPENAI_API_KEY', seedream: 'ARK_API_KEY', gemini: 'GEMINI_API_KEY' }[provider];
}

/** The header a page of an adult (NSFW) project may send instead of a body flag (`adultRequest.ts`, client-safe). */
export { ADULT_HEADER };

/**
 * Whether a request is for an adult (NSFW) project: the body's `isNsfw: true` (the flag the manga pages already
 * send), or the `X-Mithril-Adult` header set to "1"/"true". OpenAI's usage policy refuses that material, so such a
 * request runs on a task pinned to Gemini.
 */
export function isAdultRequest(headers: Headers | null | undefined, body?: unknown): boolean {
  if (body && typeof body === 'object' && (body as { isNsfw?: unknown }).isNsfw === true) return true;
  const value = (headers?.get(ADULT_HEADER) || '').trim().toLowerCase();
  return value === '1' || value === 'true';
}

export interface ImageRoute {
  task: ImageTask;
  provider: DrawProvider;
  model: string;
}

/**
 * The provider and model for a picture task: `<TASK>_PROVIDER`, else the family of `<TASK>_MODEL`, else
 * `IMAGE_DRAW_PROVIDER` unless auto (the switch #1163 shipped), else `AI_DEFAULT_PROVIDER` when it is openai or gemini,
 * else auto (OpenAI when its key is set). `geminiModel` is the route's model before
 * the migration. An adult request follows `NSFW_IMAGE_PROVIDER`, default Gemini. `choice` is the project's picture
 * model (#1200, D5): the task's own settings outrank it, and it outranks the server's.
 */
export function resolveImageRoute(
  task: ImageTask,
  geminiModel: string,
  adult = false,
  choice?: string
): ImageRoute {
  if (!(IMAGE_TASKS as readonly string[]).includes(task)) {
    throw new AiRoutingConfigError(`Unknown AI image task "${task}".`);
  }
  const envModel = readEnv(envKey(task, 'MODEL'));
  if (adult) {
    // An adult (NSFW) project's picture stays on Gemini (OpenAI refuses it) unless `NSFW_IMAGE_PROVIDER` says
    // otherwise. The task's own model is used only when it belongs to that provider (the backend's `route_on`).
    const provider = explicitProvider('NSFW_IMAGE_PROVIDER') ?? 'gemini';
    const fits = envModel && (modelFamily(envModel) ?? provider) === provider;
    return { task, provider, model: fits ? envModel : provider === 'openai' ? OPENAI_IMAGE_MODEL : geminiModel };
  }
  const explicit = explicitDrawProvider(envKey(task, 'PROVIDER'));
  if (!explicit && !envModel) {
    if (choice === 'seedream') return { task, provider: 'seedream', model: SEEDREAM_IMAGE_MODEL };
    if (choice === 'seedream_5_5') return { task, provider: 'seedream', model: SEEDREAM_5_5_IMAGE_MODEL };
    if (choice === 'openai') return { task, provider: 'openai', model: OPENAI_IMAGE_MODEL };
    if (choice === 'nano_banana') return { task, provider: 'gemini', model: GEMINI_IMAGE_PRO_MODEL };
  }
  const provider =
    explicit ??
    (modelFamily(envModel) === 'seedream' ? 'seedream' : familyProvider(envModel)) ??
    explicitDrawProvider('IMAGE_DRAW_PROVIDER') ??
    defaultProvider();
  if (envModel) checkFamily(task, envModel, provider, explicit !== undefined);
  const fallback = { openai: OPENAI_IMAGE_MODEL, seedream: SEEDREAM_IMAGE_MODEL, gemini: geminiModel }[provider];
  return { task, provider, model: envModel || fallback };
}

/** The key for a route's provider: OpenAI's server key, or the caller's Gemini key before the server's. A caller's
 *  key is a Gemini key, so it never goes to OpenAI. */
export function providerApiKey(provider: DrawProvider, customGeminiKey?: string | null): string | undefined {
  if (provider === 'openai') return process.env.OPENAI_API_KEY || undefined;
  if (provider === 'seedream') return process.env.ARK_API_KEY || undefined;
  return customGeminiKey || process.env.GEMINI_API_KEY || undefined;
}
