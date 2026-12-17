/**
 * Which provider and model answers each AI task on the frontend (12-17, the OpenAI migration).
 *
 * This mirrors the backend router (`mithril-backend/app/core/model_routing.py`, CONTRACTS §1) so one set of env names
 * steers both sides:
 *
 * - `<TASK>_PROVIDER`: "openai" or "gemini"; "auto" or unset falls through to the global choice.
 * - `<TASK>_MODEL`: the model for whichever provider is chosen. Unset: OpenAI uses the owner's model for the task,
 *   Gemini uses the model the route used before the migration (the route passes it in).
 * - `<TASK>_REASONING_EFFORT`: OpenAI only; checked against what the model accepts, and a bad value is an error.
 * - `AI_DEFAULT_PROVIDER`: "openai", "gemini" or "auto" (the default): OpenAI when `OPENAI_API_KEY` is set, else Gemini.
 *
 * The owner's binding choice (MODEL_MAPPING_OWNER.md): gpt-6.2-sol for story work, gpt-6.3-astra for direction and
 * critical visual checks, gpt-6.1-terra for character/location/initial visual checks, gpt-image-2.6-sunburst for every
 * picture. A model is never swapped silently: a provider never falls back to the other one on an error (that could pay
 * twice), and a model id that does not belong to the chosen provider is a configuration error, not a quiet swap.
 *
 * Read on every call, server only.
 */

import { ADULT_HEADER } from '@/lib/ai/adultRequest';
import { OPENAI_IMAGE_MODEL } from '@/lib/ai/openaiImage';

export { OPENAI_IMAGE_MODEL };

export type AiProvider = 'openai' | 'gemini';

/** The owner's text models (MODEL_MAPPING_OWNER.md). */
export const SOL = 'gpt-6.2-sol';
export const ASTRA = 'gpt-6.3-astra';
export const TERRA = 'gpt-6.1-terra';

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
  direction_analysis: { model: ASTRA, effort: 'medium' },
  story_reasoning: { model: ASTRA, effort: 'medium' },
  visual_qa: { model: TERRA, effort: 'low' },
  visual_qa_character: { model: TERRA, effort: 'low' },
  visual_qa_location: { model: TERRA, effort: 'low' },
  visual_qa_critical: { model: ASTRA, effort: 'medium' },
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

/** "openai" | "gemini" for an explicit setting, undefined for unset or "auto"; anything else is an error. */
function explicitProvider(name: string): AiProvider | undefined {
  const value = readEnv(name).toLowerCase();
  if (!value || value === 'auto') return undefined;
  if (value === 'openai' || value === 'gemini') return value;
  throw new AiRoutingConfigError(`${name}="${value}" is not a frontend provider (openai, gemini or auto).`);
}

/** `AI_DEFAULT_PROVIDER`: explicit, else OpenAI when its key is set (the same "auto" rule as the image switch). */
export function defaultProvider(): AiProvider {
  return explicitProvider('AI_DEFAULT_PROVIDER') ?? (process.env.OPENAI_API_KEY ? 'openai' : 'gemini');
}

/** Which family a model id belongs to, when it can be told from the id. */
function modelFamily(model: string): AiProvider | undefined {
  const id = model.toLowerCase();
  if (id.startsWith('gemini') || id.startsWith('imagen') || id.startsWith('veo')) return 'gemini';
  if (id.startsWith('gpt-') || /^o\d/.test(id) || id.startsWith('chatgpt')) return 'openai';
  return undefined;
}

function checkFamily(name: string, model: string, provider: AiProvider): void {
  const family = modelFamily(model);
  if (family && family !== provider) {
    throw new AiRoutingConfigError(`${name}="${model}" is a ${family} model, but this task runs on ${provider}.`);
  }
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
  const spec = TEXT_TASKS[task];
  if (!spec) throw new AiRoutingConfigError(`Unknown AI text task "${task}".`);
  const provider = explicitProvider(envKey(task, 'PROVIDER')) ?? spec.pinned ?? defaultProvider();

  const modelName = envKey(task, 'MODEL');
  const envModel = readEnv(modelName);
  if (envModel) checkFamily(modelName, envModel, provider);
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
export function keyEnvName(provider: AiProvider): string {
  return provider === 'openai' ? 'OPENAI_API_KEY' : 'GEMINI_API_KEY';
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
  provider: AiProvider;
  model: string;
}

/**
 * The provider and model for a picture task: `<TASK>_PROVIDER`, else `IMAGE_DRAW_PROVIDER` (the switch #1163
 * shipped), else `AI_DEFAULT_PROVIDER` (auto: OpenAI when its key is set). `geminiModel` is the route's model before
 * the migration. An adult request follows `NSFW_IMAGE_PROVIDER`, default Gemini.
 */
export function resolveImageRoute(task: ImageTask, geminiModel: string, adult = false): ImageRoute {
  if (!(IMAGE_TASKS as readonly string[]).includes(task)) {
    throw new AiRoutingConfigError(`Unknown AI image task "${task}".`);
  }
  // An adult (NSFW) project's picture stays on Gemini (OpenAI refuses it) unless `NSFW_IMAGE_PROVIDER` says otherwise.
  const provider = adult
    ? explicitProvider('NSFW_IMAGE_PROVIDER') ?? 'gemini'
    : explicitProvider(envKey(task, 'PROVIDER')) ?? explicitProvider('IMAGE_DRAW_PROVIDER') ?? defaultProvider();
  const modelName = envKey(task, 'MODEL');
  const envModel = readEnv(modelName);
  if (envModel) checkFamily(modelName, envModel, provider);
  return { task, provider, model: envModel || (provider === 'openai' ? OPENAI_IMAGE_MODEL : geminiModel) };
}

/** The key for a route's provider: OpenAI's server key, or the caller's Gemini key before the server's. A caller's
 *  key is a Gemini key, so it never goes to OpenAI. */
export function providerApiKey(provider: AiProvider, customGeminiKey?: string | null): string | undefined {
  if (provider === 'openai') return process.env.OPENAI_API_KEY || undefined;
  return customGeminiKey || process.env.GEMINI_API_KEY || undefined;
}
