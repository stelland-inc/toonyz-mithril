import { describe, expect, it } from 'vitest';
import { buildSandboxEnv, sandboxEnvProblems, type EnvMap } from '../lib/sandboxEnv';

const PROD_ENV: EnvMap = {
  NEXT_PUBLIC_FIREBASE_PROJECT_ID: 'toonyz-mithril',
  NEXT_PUBLIC_FIREBASE_API_KEY: 'prod-api-key',
  NEXT_PUBLIC_FIREBASE_APP_ID: 'prod-app-id',
  AWS_S3_ACCESS_KEY: 'AKIAPROD',
  INTERNAL_SERVICE_SECRET: 'p'.repeat(64),
  NEXT_PUBLIC_AWS_BUCKET_NAME: 'toonyzbucket',
  STRIPE_SECRET_KEY: 'sk_live_x',
  JWT_SECRET: 'prod-jwt',
};

const SANDBOX: EnvMap = {
  NEXT_PUBLIC_FIREBASE_PROJECT_ID: 'toonyz-mithril-sandbox',
  NEXT_PUBLIC_FIREBASE_API_KEY: 'sandbox-api-key',
  NEXT_PUBLIC_FIREBASE_APP_ID: 'sandbox-app-id',
  NEXT_PUBLIC_AWS_BUCKET_NAME: 'toonyz-mithril-sandbox-media',
  VIDEOS_BUCKET_NAME: 'toonyz-mithril-sandbox-media',
  AWS_S3_BUCKET: 'toonyz-mithril-sandbox-media',
  NEXT_PUBLIC_VIDEOS_CLOUDFRONT: 'dob1slbr9kv4w.cloudfront.net',
  NEXT_PUBLIC_PICTURES_S3: 'dob1slbr9kv4w.cloudfront.net',
  AWS_S3_ACCESS_KEY: 'AKIASANDBOX',
  INTERNAL_SERVICE_SECRET: 's'.repeat(64),
  MITHRIL_BACKEND_URL: 'http://localhost:8000',
  NEXT_PUBLIC_USE_FIRESTORE_EMULATOR: 'false',
  JWT_SECRET: 'sandbox-jwt',
  AUTH_APPLE_SECRET: 'MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQg',
};

describe('buildSandboxEnv', () => {
  it('blanks keys other env files define that the sandbox file does not', () => {
    const { env, blanked } = buildSandboxEnv({ PATH: '/bin' }, SANDBOX, [PROD_ENV]);
    expect(env.STRIPE_SECRET_KEY).toBe('');
    expect(env.NEXT_PUBLIC_FIREBASE_PROJECT_ID).toBe('toonyz-mithril-sandbox');
    expect(env.PATH).toBe('/bin');
    expect(blanked).toEqual(['STRIPE_SECRET_KEY']);
  });

  it('sandbox values override the parent process env', () => {
    const { env } = buildSandboxEnv(
      { NEXT_PUBLIC_FIREBASE_PROJECT_ID: 'toonyz-mithril' },
      SANDBOX,
      [],
    );
    expect(env.NEXT_PUBLIC_FIREBASE_PROJECT_ID).toBe('toonyz-mithril-sandbox');
  });
});

describe('sandboxEnvProblems', () => {
  it('accepts a sandbox env', () => {
    expect(sandboxEnvProblems(SANDBOX, PROD_ENV)).toEqual([]);
  });

  it.each([
    [{ NEXT_PUBLIC_FIREBASE_PROJECT_ID: 'toonyz-mithril' }, 'is prod'],
    [{ NEXT_PUBLIC_FIREBASE_PROJECT_ID: '' }, 'NEXT_PUBLIC_FIREBASE_PROJECT_ID is empty'],
    [{ NEXT_PUBLIC_FIREBASE_API_KEY: 'prod-api-key' }, "API_KEY equals prod's"],
    [{ NEXT_PUBLIC_AWS_BUCKET_NAME: 'toonyzbucket' }, 'prod bucket'],
    [{ VIDEOS_BUCKET_NAME: 'toonyzvideosbucket' }, 'prod bucket'],
    [{ AWS_S3_BUCKET: '' }, 'AWS_S3_BUCKET is empty'],
    [{ NEXT_PUBLIC_VIDEOS_CLOUDFRONT: 'd3uvbun1kv4j3g.cloudfront.net' }, 'points at prod'],
    [{ NEXT_PUBLIC_PICTURES_S3: 'toonyzbucket.s3.ap-northeast-2.amazonaws.com' }, 'points at prod'],
    [{ AWS_S3_ACCESS_KEY: 'AKIAPROD' }, 'mithril-sandbox IAM user'],
    [{ INTERNAL_SERVICE_SECRET: 'short' }, 'INTERNAL_SERVICE_SECRET missing or short'],
    [{ INTERNAL_SERVICE_SECRET: 'p'.repeat(64) }, "INTERNAL_SERVICE_SECRET equals prod's"],
    [{ MITHRIL_BACKEND_URL: '' }, 'MITHRIL_BACKEND_URL is empty'],
    [{ NEXT_PUBLIC_USE_FIRESTORE_EMULATOR: 'true' }, 'EMULATOR'],
    [{ JWT_SECRET: '' }, 'JWT_SECRET is empty'],
    [{ JWT_SECRET: 'prod-jwt' }, "JWT_SECRET equals prod's"],
    [{ AUTH_APPLE_SECRET: '' }, 'AUTH_APPLE_SECRET is empty'],
  ])('refuses %o', (overrides, fragment) => {
    const problems = sandboxEnvProblems({ ...SANDBOX, ...overrides }, PROD_ENV);
    expect(problems.some((p) => p.includes(fragment))).toBe(true);
  });

  it('a key the sandbox file forgot is blanked and then refused, not filled from prod', () => {
    const { AWS_S3_BUCKET: _omitted, ...forgot } = SANDBOX;
    const { env } = buildSandboxEnv({}, forgot, [{ AWS_S3_BUCKET: 'toonyzbucket' }]);
    expect(env.AWS_S3_BUCKET).toBe('');
    expect(sandboxEnvProblems(env, PROD_ENV)).toContain('AWS_S3_BUCKET is empty');
  });
});
