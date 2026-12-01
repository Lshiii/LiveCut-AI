import { fileURLToPath } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  root: fileURLToPath(new URL('./preview/', import.meta.url)),
  base: './',
  plugins: [vue()],
  build: { license: { fileName: 'THIRD-PARTY-NOTICES.md' } },
})
