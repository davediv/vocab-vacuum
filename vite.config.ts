// vitest/config re-exports Vite's defineConfig with the `test` block typed, so
// the build config and the test config stay in one file.
import { defineConfig } from 'vitest/config';

export default defineConfig({
  // Relative base so a production build can be served from any path — a tutor
  // dropping dist/ onto a USB stick or a subfolder should just work.
  base: './',
  server: { host: true, port: 5173 },
  build: {
    target: 'es2022',
    // The wasm runtime and the 7 MB model live in public/ and must stay as
    // separate files rather than being inlined into the JS bundle.
    assetsInlineLimit: 0,
  },
  test: {
    include: ['tests/**/*.test.ts'],
    environment: 'node',
  },
});
