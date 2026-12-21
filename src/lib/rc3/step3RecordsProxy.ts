/**
 * Stream G wave 1 (K-2): how the Step 3 records proxy (`src/app/api/rc3-step3-records`) speaks to the backend
 * (`app/api/routes/rc3_step3_records.py`): its own field names, and nothing else the page sent. Who asks is never in it.
 */

type Body = Record<string, unknown>;

// S3-207 (G-03): `cast`, which records share which scenes of one run's script.
// Owner decision 2026-12-19: `carry`, the people an earlier episode decided already.
const READS = new Set(["", "record", "cast", "carry"]);

const recordKeys = (b: Body): Body => (Array.isArray(b.recordKeys) ? { record_keys: b.recordKeys } : {});

/** The backend's body for each write, in its own field names. Unknown fields of the page are never passed on. */
const WRITES: Record<string, (b: Body) => Body> = {
  // First records (M1V-D1, CD-79): the project's first records, made by the server from what the project has. Only the
  // project is passed on: what is read and who writes are the server's.
  start: (b) => ({ project_id: b.projectId }),
  change: (b) => ({
    project_id: b.projectId,
    record_key: b.recordKey,
    request_id: b.requestId,
    decisions: b.decisions,
    ops: b.ops,
    reason: b.reason,
  }),
  approve: (b) => ({
    project_id: b.projectId,
    record_key: b.recordKey,
    request_id: b.requestId,
    decisions: b.decisions,
    version: b.version,
    named: b.named,
    reason: b.reason ?? "",
  }),
  answer: (b) => {
    const reply = (b.reply ?? {}) as Body;
    return {
      project_id: b.projectId,
      request_id: b.requestId,
      question_ids: b.questionIds,
      reply: {
        answer: reply.answer,
        record_key: reply.recordKey ?? null,
        states: reply.states ?? null,
        ids: reply.ids ?? null,
        name: reply.name ?? null,
      },
      // CD-103: the page's run, whose script may name people the glossary does not; the server reads it, never a run.
      // Without one, the body is as before.
      ...(typeof b.runId === "string" && b.runId ? { run_id: b.runId } : {}),
    };
  },
  // Owner decision 2026-12-19: which version of a person this episode uses; the cards of earlier episodes brought in;
  // the cards filled from the story (the one paid action here, asked about first by `paidActions`); its kept guesses.
  use: (b) => ({ project_id: b.projectId, record_key: b.recordKey, state_key: b.stateKey, request_id: b.requestId }),
  carry: (b) => ({ project_id: b.projectId, ...recordKeys(b) }),
  fill: (b) => ({
    project_id: b.projectId,
    ...(typeof b.runId === "string" && b.runId ? { run_id: b.runId } : {}),
    ...recordKeys(b),
    guess: b.guess === true,
  }),
  guesses: (b) => ({
    project_id: b.projectId,
    ...(b.recordKey ? { record_key: b.recordKey } : {}),
    ...(b.stateKey ? { state_key: b.stateKey } : {}),
  }),
};

/** The backend's query for a read, or null for an action that is no read. */
export function step3RecordsBackendQuery(action: string, params: URLSearchParams): URLSearchParams | null {
  if (!READS.has(action)) return null;
  const query = new URLSearchParams({ project_id: params.get("projectId") || "" });
  if (action === "record") query.set("record_key", params.get("recordKey") || "");
  if (action === "cast") query.set("run_id", params.get("runId") || "");
  // CD-103: the list asks about the people the page's run adds to the glossary; without a run, as before.
  if (action === "" && params.get("runId")) query.set("run_id", params.get("runId") as string);
  return query;
}

/** The backend's body for a write, or null for an action that is no write. */
export function step3RecordsBackendBody(action: string, body: unknown): Body | null {
  const build = Object.prototype.hasOwnProperty.call(WRITES, action) ? WRITES[action] : null;
  if (!build) return null;
  return build((body && typeof body === "object" ? body : {}) as Body);
}
