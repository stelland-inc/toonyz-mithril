/**
 * Gemini `responseSchema` → OpenAI Structured Outputs (12-17, the OpenAI migration).
 *
 * The routes describe their JSON with Gemini's schema (`Type.OBJECT`, `nullable`, an optional `required`). OpenAI's
 * strict mode needs every property in `required` and `additionalProperties: false` (API_PROBE.md). A property the
 * Gemini schema left optional:
 * - a list stays a required, non-null list, so the model answers `[]` when it has nothing: a missing or null list
 *   would crash a reader that maps over it (`backgrounds`, `modes`, `characters`);
 * - anything else becomes "this type or null", and `dropOptionalNulls` takes the null away again, so the route sees
 *   the missing key it saw from Gemini.
 *
 * A schema strict mode cannot express (an object with no listed properties, an unknown type) is sent non-strict:
 * OpenAI still follows it, it just does not guarantee it, which is what Gemini's schema gave before.
 */

type GeminiSchema = {
  type?: unknown;
  properties?: Record<string, GeminiSchema>;
  required?: string[];
  items?: GeminiSchema;
  enum?: unknown[];
  nullable?: boolean;
  description?: string;
  anyOf?: GeminiSchema[];
  [key: string]: unknown;
};

type JsonSchema = Record<string, unknown>;

const TYPES: Record<string, string> = {
  OBJECT: 'object',
  ARRAY: 'array',
  STRING: 'string',
  NUMBER: 'number',
  INTEGER: 'integer',
  BOOLEAN: 'boolean',
  NULL: 'null',
};

/** Keywords strict mode accepts that carry over unchanged. Gemini-only ones (propertyOrdering, example, ...) drop. */
const KEPT = ['description', 'title', 'format', 'pattern', 'minimum', 'maximum', 'minItems', 'maxItems'];

function jsonType(type: unknown): string | undefined {
  if (typeof type !== 'string') return undefined;
  return TYPES[type.toUpperCase()] ?? undefined;
}

/** `schema` made nullable: `["string","null"]`, and null added to an enum (strict mode checks enum values too). */
function withNull(schema: JsonSchema): JsonSchema {
  if (Array.isArray(schema.anyOf)) {
    const branches = schema.anyOf as JsonSchema[];
    return branches.some((b) => b.type === 'null') ? schema : { ...schema, anyOf: [...branches, { type: 'null' }] };
  }
  const out: JsonSchema = { ...schema };
  const type = out.type;
  if (typeof type === 'string' && type !== 'null') out.type = [type, 'null'];
  if (Array.isArray(out.enum) && !out.enum.includes(null)) out.enum = [...out.enum, null];
  return out;
}

function convert(schema: GeminiSchema, state: { strict: boolean }): JsonSchema {
  const out: JsonSchema = {};
  for (const key of KEPT) if (schema[key] !== undefined) out[key] = schema[key];
  // Gemini sends these as strings ("1"); JSON Schema wants numbers.
  for (const key of ['minItems', 'maxItems', 'minimum', 'maximum']) {
    if (typeof out[key] === 'string' && out[key] !== '') out[key] = Number(out[key]);
  }

  if (Array.isArray(schema.anyOf) && schema.anyOf.length) {
    out.anyOf = schema.anyOf.map((branch) => convert(branch, state));
    return schema.nullable ? withNull(out) : out;
  }

  const type = jsonType(schema.type);
  if (!type) {
    state.strict = false;
  } else {
    out.type = type;
  }
  if (Array.isArray(schema.enum)) out.enum = [...schema.enum];

  if (type === 'object') {
    const properties = schema.properties || {};
    const names = Object.keys(properties);
    if (!names.length) {
      // A free-form object: strict mode needs its keys listed, so this schema goes non-strict.
      state.strict = false;
    } else {
      const required = new Set(schema.required || []);
      const props: Record<string, JsonSchema> = {};
      for (const name of names) {
        const child = convert(properties[name], state);
        // An optional list stays required and non-null (the model answers []); see the module comment.
        props[name] = required.has(name) || child.type === 'array' ? child : withNull(child);
      }
      out.properties = props;
      out.required = names;
      out.additionalProperties = false;
    }
  } else if (type === 'array') {
    if (schema.items) out.items = convert(schema.items, state);
    else state.strict = false;
  }
  return schema.nullable ? withNull(out) : out;
}

/** The key a non-object root is wrapped in: Structured Outputs wants an object at the root. */
export const ROOT_KEY = 'result';

/**
 * The JSON Schema for a Gemini schema, and whether strict mode can hold it. Structured Outputs needs an object at the
 * root, so any other root (a list of prompts, say) is sent as `{ "result": <schema> }` and `wrapped` says to unwrap
 * the answer.
 */
export function toOpenAISchema(schema: unknown): { schema: JsonSchema; strict: boolean; wrapped: boolean } {
  const state = { strict: true };
  const converted = convert((schema || {}) as GeminiSchema, state);
  if (converted.type === 'object') return { schema: converted, strict: state.strict, wrapped: false };
  return {
    schema: { type: 'object', properties: { [ROOT_KEY]: converted }, required: [ROOT_KEY], additionalProperties: false },
    strict: state.strict,
    wrapped: true,
  };
}

/**
 * `value` with the nulls taken out that strict mode forced on properties the Gemini schema left optional (not in
 * `required`, not `nullable`), so the route sees a missing key, as it did with Gemini. A null the schema allows stays.
 */
export function dropOptionalNulls(value: unknown, schema: unknown): unknown {
  const s = (schema || {}) as GeminiSchema;
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) {
    return s.items ? value.map((item) => dropOptionalNulls(item, s.items)) : value;
  }
  if (Array.isArray(s.anyOf)) {
    // Which branch matched is not known; a branch that is an object with properties is the useful guess.
    const objectBranch = s.anyOf.find((b) => jsonType(b.type) === 'object' && b.properties);
    return objectBranch ? dropOptionalNulls(value, objectBranch) : value;
  }
  const properties = s.properties;
  if (!properties) return value;
  const required = new Set(s.required || []);
  const out: Record<string, unknown> = {};
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    const child = properties[key];
    if (item === null && child && !required.has(key) && !child.nullable) continue;
    out[key] = child ? dropOptionalNulls(item, child) : item;
  }
  return out;
}
