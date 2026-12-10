import { fileURLToPath, URL } from 'node:url'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'

function packagedMediabunny(): Plugin {
  const npmRoot = resolve(createRequire(import.meta.url).resolve('mediabunny'), '../../..')
  const digest = '42d6f069c9a96836f97be3a93a5c4fdceb3695217e04a07bf345ae597c0dc9c4'
  const fileName = `assets/mediabunny-${digest.slice(0, 12)}.js`
  const notice = 'assets/mediabunny-NOTICE.md'
  return {
    name: 'livecut-packaged-mediabunny',
    apply: 'build',
    enforce: 'pre',
    resolveId(id) {
      if (id === 'mediabunny') return { id: '/' + fileName, external: true }
    },
    generateBundle() {
      const source = readFileSync(resolve(npmRoot, 'dist/bundles/mediabunny.min.mjs'))
      if (createHash('sha256').update(source).digest('hex') !== digest) throw new Error('Unexpected Mediabunny bundle digest')
      this.emitFile({ type: 'asset', fileName, source })
      this.emitFile({ type: 'asset', fileName: notice, source: '# Mediabunny 1.66.5\n\n'
        + 'Distributed unmodified under MPL 2.0. [Corresponding source](https://github.com/Vanilagy/mediabunny/tree/52ca0157194bad6ae3f2a4238cf7cffaa7b8449a).\n\n'
        + readFileSync(resolve(npmRoot, 'LICENSE'), 'utf8') })
    },
    transformIndexHtml: {
      order: 'post',
      handler: () => [{ tag: 'link', attrs: { rel: 'license', href: '/' + notice } }],
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue(), packagedMediabunny()],
  server: {
    host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:8080', '/actuator': 'http://127.0.0.1:8080' },
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
})
