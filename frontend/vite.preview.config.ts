import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

const lesson = readFileSync(new URL('./preview/public/sample/lesson.mp4', import.meta.url))

export default defineConfig({
  root: fileURLToPath(new URL('./preview/', import.meta.url)),
  input: ['index.html', 'local.html'],
  base: './',
  plugins: [vue()],
  define: {
    __DEMO_LESSON_SIZE__: lesson.byteLength,
    __DEMO_LESSON_SHA256__: JSON.stringify(createHash('sha256').update(lesson).digest('hex')),
  },
  build: {
    modulePreload: { polyfill: false },
    license: { fileName: 'THIRD-PARTY-NOTICES.md' },
  },
})
