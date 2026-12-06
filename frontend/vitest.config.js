import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import path from 'path'

// Unit tests for pure logic modules (data-layer helpers, layout engine) and for presentational
// components rendered to a string (no browser: node environment, Vue SSR).
export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'node',
    include: ['src/**/*.test.js'],
  },
  resolve: {
    alias: { '@': path.resolve(__dirname, 'src') },
  },
})
