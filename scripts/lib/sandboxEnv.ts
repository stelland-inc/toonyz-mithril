/**
 * Pure env logic for `npm run dev:sandbox` (character-consistency sandbox frontend).
 *
 * Next.js reads `.env`, `.env.local`, `.env.development`, `.env.development.local`
 * and fills in ONLY the keys that are not already set in `process.env` (@next/env
 * `processEnv`: a file value is taken when the initial `process.env[key]` is
 * `undefined`). So the launcher injects `.env.sandbox` into the child's env and
 * blanks every other key those files define. A blank string counts as "set", so no
 * prod value can leak in through a key `.env.sandbox` forgot.
 */

export const PROD_FIREBASE_PROJECT_ID = 'toonyz-mithril';
export const PROD_BUCKETS = ['toonyzvideosbucket', 'toonyzbucket', 'toonyzwebtoonsbucket'];
export const PROD_CLOUDFRONT_DOMAIN = 'd3uvbun1kv4j3g.cloudfront.net';

/** Files Next.js loads in `next dev`, in its own precedence order. */
export const NEXT_DEV_ENV_FILES = [
  '.env.development.local',
  '.env.local',
  '.env.development',
  '.env',
];

export type EnvMap = Record<string, string>;

/**
 * Child env = parent env, overridden by the sandbox file, plus `""` for every key
 * another env file defines that the sandbox file does not.
 */
export function buildSandboxEnv(
  parentEnv: EnvMap,
  sandbox: EnvMap,
  otherFiles: EnvMap[],
): { env: EnvMap; blanked: string[] } {
  const env: EnvMap = { ...parentEnv, ...sandbox };
  const blanked = new Set<string>();
  for (const file of otherFiles) {
    for (const key of Object.keys(file)) {
      if (!(key in sandbox)) {
        env[key] = '';
        blanked.add(key);
      }
    }
  }
  return { env, blanked: [...blanked].sort() };
}

/**
 * Reasons the final env could reach prod. Empty array = safe to start.
 * `prodEnv` is the parsed `.env` (prod values) used to catch copied credentials.
 */
export function sandboxEnvProblems(env: EnvMap, prodEnv: EnvMap): string[] {
  const get = (k: string) => (env[k] ?? '').trim();
  const problems: string[] = [];

  const project = get('NEXT_PUBLIC_FIREBASE_PROJECT_ID');
  if (!project) problems.push('NEXT_PUBLIC_FIREBASE_PROJECT_ID is empty');
  else if (project === PROD_FIREBASE_PROJECT_ID) {
    problems.push(`NEXT_PUBLIC_FIREBASE_PROJECT_ID is prod (${project})`);
  }
  for (const k of ['NEXT_PUBLIC_FIREBASE_API_KEY', 'NEXT_PUBLIC_FIREBASE_APP_ID']) {
    if (!get(k)) problems.push(`${k} is empty`);
    else if (prodEnv[k] && get(k) === prodEnv[k].trim()) problems.push(`${k} equals prod's`);
  }

  for (const k of ['NEXT_PUBLIC_AWS_BUCKET_NAME', 'VIDEOS_BUCKET_NAME', 'AWS_S3_BUCKET']) {
    const v = get(k);
    if (!v) problems.push(`${k} is empty`);
    else if (PROD_BUCKETS.includes(v)) problems.push(`${k} is a prod bucket (${v})`);
  }

  // Host-style values: any mention of a prod bucket or the prod CDN is a leak.
  for (const k of ['NEXT_PUBLIC_VIDEOS_CLOUDFRONT', 'NEXT_PUBLIC_PICTURES_S3']) {
    const v = get(k).toLowerCase();
    if (!v) problems.push(`${k} is empty`);
    else if (v.includes(PROD_CLOUDFRONT_DOMAIN) || PROD_BUCKETS.some((b) => v.includes(b))) {
      problems.push(`${k} points at prod (${v})`);
    }
  }

  const accessKey = get('AWS_S3_ACCESS_KEY');
  if (!accessKey) problems.push('AWS_S3_ACCESS_KEY is empty');
  else if (prodEnv.AWS_S3_ACCESS_KEY && accessKey === prodEnv.AWS_S3_ACCESS_KEY.trim()) {
    problems.push("AWS_S3_ACCESS_KEY equals prod's; use the mithril-sandbox IAM user");
  }

  const secret = get('INTERNAL_SERVICE_SECRET');
  if (secret.length < 32) problems.push('INTERNAL_SERVICE_SECRET missing or short');
  else if (prodEnv.INTERNAL_SERVICE_SECRET && secret === prodEnv.INTERNAL_SERVICE_SECRET.trim()) {
    problems.push("INTERNAL_SERVICE_SECRET equals prod's");
  }

  // src/auth.ts signs an Apple client secret at import and middleware.ts imports it on
  // every request: an empty key 500s every page. JWT_SECRET is NextAuth's `secret`.
  for (const k of ['JWT_SECRET', 'AUTH_APPLE_SECRET']) {
    if (!get(k)) problems.push(`${k} is empty (src/auth.ts needs it or every page 500s)`);
    else if (prodEnv[k] && get(k) === prodEnv[k].trim()) problems.push(`${k} equals prod's`);
  }

  if (!get('MITHRIL_BACKEND_URL')) problems.push('MITHRIL_BACKEND_URL is empty');
  if (get('NEXT_PUBLIC_USE_FIRESTORE_EMULATOR') === 'true') {
    problems.push('NEXT_PUBLIC_USE_FIRESTORE_EMULATOR=true would bypass the sandbox project');
  }

  return problems;
}
