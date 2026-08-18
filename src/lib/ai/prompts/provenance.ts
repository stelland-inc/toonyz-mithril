/**
 * Prompt provenance for direct (frontend) routes — #712, the frontend half of
 * the backend's #716 stamping.
 *
 * Why this exists at all: `logAICall` is a no-op in production (deliberate,
 * per the #166 policy that backend logs are authoritative), so a `promptVersion`
 * passed in call `meta` reaches nothing durable. Direct routes are the
 * pipeline's only fully unversioned edge — a prompt regression shipped through
 * one of them is not attributable after the fact by any means.
 *
 * Shape mirrors the backend's `promptProvenance` entry (camelCase, same field
 * names) so the two sides can be read with one query shape. Where it *lands*
 * differs: the backend appends to the job doc, and a direct route has no job
 * doc, so this rides back in the route's response body and the client appends
 * it to a per-project ledger (see
 * `src/components/Mithril/services/firestore/promptProvenance.ts`).
 *
 * The hash comes from `prompts.lock.json` rather than being computed at
 * runtime: frontend hashing is source-file based and Node-only by design (see
 * `lockHash.ts`), because a `render.toString()` hash changes under
 * minification and would differ between dev and a production build. The
 * lockfile is CI-guarded against the source (#715), so reading it here is
 * equivalent and safe to bundle.
 */
import lockfile from '../../../../prompts.lock.json';

import type { PromptTemplate } from './types';

const LOCK: Record<string, { version: string; hash: string }> = lockfile;

export interface PromptProvenance {
  promptId: string;
  promptVersion: string;
  /** From prompts.lock.json. Absent if the template is not registered there. */
  promptHash?: string;
  /**
   * The model actually passed to the provider call, never
   * `PromptTemplate.model` — several routes hardcode a different model than
   * the template declares, and the declared default would be a lie. Same rule
   * as the backend's `resolved_model` (#716).
   */
  promptModel: string;
  /** Matches the `stage` already passed in call `meta`. */
  stage: string;
  /** Flat `"{id}@{version}"` so one equality query answers "everything from X@Y". */
  promptStamp: string;
}

/**
 * Builds the provenance entry for one LLM call.
 *
 * `resolvedModel` must be the same expression handed to
 * `callGeminiText`/`callGeminiImage` — pass the variable, not the template's
 * declared model.
 */
export function buildPromptProvenance(
  template: Pick<PromptTemplate<never>, 'id' | 'version'>,
  resolvedModel: string,
  stage: string,
): PromptProvenance {
  const locked = LOCK[template.id];

  return {
    promptId: template.id,
    promptVersion: template.version,
    // A template missing from the lockfile is a #715 guard failure, not
    // something to throw over here — a generation must not fail because
    // bookkeeping is behind.
    ...(locked ? { promptHash: locked.hash } : {}),
    promptModel: resolvedModel,
    stage,
    promptStamp: `${template.id}@${template.version}`,
  };
}
