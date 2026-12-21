import { configDefaults, defineConfig } from 'vitest/config'
import tsconfigPaths from 'vite-tsconfig-paths'

export default defineConfig({
  plugins: [tsconfigPaths()],
  // tsconfig.json sets `jsx: preserve` for Next.js, which the transformer
  // cannot parse. Override it here so component tests (*.test.tsx) build,
  // using the automatic runtime so they need no explicit React import.
  oxc: { jsx: { runtime: 'automatic' } },
  test: {
    environment: 'node',
    globals: true,
    exclude: [...configDefaults.exclude, '.claude/**'],
    env: {
      MITHRIL_BACKEND_URL: 'http://mock-backend',
      INTERNAL_SERVICE_SECRET: 'test-secret',
      // 12-17: pictures default to OpenAI when a key is set; tests draw with their Gemini stand-ins.
      IMAGE_DRAW_PROVIDER: 'gemini',
      // 12-17 (migration): text and pictures route to OpenAI when its key is set; tests keep their Gemini stand-ins
      // unless a test names a provider itself.
      AI_DEFAULT_PROVIDER: 'gemini',
    },
  },
})
