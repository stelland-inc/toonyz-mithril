import { configDefaults, defineConfig } from 'vitest/config'
import tsconfigPaths from 'vite-tsconfig-paths'

export default defineConfig({
  plugins: [tsconfigPaths()],
  test: {
    environment: 'node',
    globals: true,
    exclude: [...configDefaults.exclude, '.claude/**'],
    env: {
      MITHRIL_BACKEND_URL: 'http://mock-backend',
      INTERNAL_SERVICE_SECRET: 'test-secret',
    },
  },
})
