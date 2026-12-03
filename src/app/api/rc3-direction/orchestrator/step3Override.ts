/**
 * E-04b (S3-110): the optional `step3_override` field of the direction submit proxy. A manual start past the
 * character approval check carries the person's written reason and the script IDs the page showed them. Anything
 * else is dropped (`undefined`, so JSON leaves the key out and the backend body is exactly today's). The backend
 * checks the reason's length and the IDs again; this only keeps the shape.
 */
export function step3OverrideField(value: unknown): { reason: string; ids: string[] } | undefined {
  if (!value || typeof value !== "object") return undefined;
  const { reason, ids } = value as { reason?: unknown; ids?: unknown };
  if (typeof reason !== "string" || !Array.isArray(ids)) return undefined;
  return { reason, ids: ids.filter((id): id is string => typeof id === "string") };
}
