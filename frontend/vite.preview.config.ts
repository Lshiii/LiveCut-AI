import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig, type Plugin } from 'vite'
import { replayPages } from './scripts/replayPages'

const lesson = readFileSync(new URL('./preview/public/sample/lesson.mp4', import.meta.url))
const speechWorkerName = /^local\.html\.speech\.worker-[\w-]+\.js$/

function featuredPlayers(): Plugin {
  return {
    name: 'livecut-featured-players',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        if (req.url) req.url = req.url.replace(/^\/(?:course|minute)(?:\.en)?\.html(?=\?|$)/, '/replay.html')
        next()
      })
    },
    generateBundle: {
      order: 'post',
      handler(_options, bundle) {
        const replay = bundle['replay.html']
        if (replay?.type !== 'asset' || typeof replay.source !== 'string') throw new Error('Missing course player.')
        for (const entry of replayPages(replay.source)) this.emitFile({ type: 'asset', ...entry })
      },
    },
  }
}

function localOfflineWorker(): Plugin {
  return {
    name: 'livecut-local-offline-worker',
    apply: 'build',
    generateBundle: {
      order: 'post',
      handler(_options, bundle) {
        const html = bundle['local.html']
        if (html?.type !== 'asset' || typeof html.source !== 'string') throw new Error('The local editor HTML is missing.')
        // The speech runtime lives in a separately built worker, outside
        // the page's license scan. Include its notices in the verified file.
        const notices = bundle['THIRD-PARTY-NOTICES.md']
        if (notices?.type !== 'asset' || typeof notices.source !== 'string') throw new Error('Missing license file.')
        notices.source += '\n\n' + readFileSync(new URL('./preview/whisper.NOTICE.md', import.meta.url), 'utf8')

        const initialAssets = [...html.source.matchAll(/\b(?:src|href)="\.\/(assets\/[^"?]+\.(?:js|css))"/g)]
          .map(match => match[1]!)
        if (!initialAssets.some(path => path.endsWith('.js'))) throw new Error('The local editor entry script is missing.')

        const files = new Map<string, string>()
        const visit = (path: string) => {
          if (files.has(path)) return
          if (!/^(?:local\.html|THIRD-PARTY-NOTICES\.md|assets\/[\w.-]+\.(?:js|css))$/.test(path) && !speechWorkerName.test(path)) {
            throw new Error(`Unexpected local editor asset: ${path}`)
          }
          const output = bundle[path]
          if (!output) throw new Error(`Missing local editor asset: ${path}`)
          const bytes = output.type === 'chunk' ? output.code : output.source
          files.set(path, createHash('sha256').update(bytes).digest('hex'))
          if (output.type === 'chunk') {
            for (const asset of [...output.imports, ...output.dynamicImports,
              ...(output.viteMetadata?.importedCss ?? []), ...(output.viteMetadata?.importedAssets ?? [])]) visit(asset)
          }
        }
        for (const path of ['local.html', 'THIRD-PARTY-NOTICES.md', ...initialAssets]) visit(path)
        files.set('sample/lesson.jpg', createHash('sha256').update(
          readFileSync(new URL('./preview/public/sample/lesson.jpg', import.meta.url)),
        ).digest('hex'))
        const speechWorkers = Object.keys(bundle).filter(path => speechWorkerName.test(path))
        if (speechWorkers.length !== 1) throw new Error('Missing standalone speech worker.')
        const worker = bundle[speechWorkers[0]!]!
        const code = worker.type === 'chunk' ? worker.code : Buffer.from(worker.source).toString()
        if (!code.includes('data:application/wasm;base64,')) throw new Error('Speech worker needs embedded WebAssembly.')
        visit(speechWorkers[0]!)

        const template = readFileSync(new URL('./preview/local-offline-worker.template.js', import.meta.url), 'utf8')
        const marker = '/*__LIVECUT_OFFLINE_CONFIG__*/'
        if (template.split(marker).length !== 2) throw new Error('The local offline worker must have one config marker.')
        const manifest = [...files.keys()].sort().map(path => ({ path, sha256: files.get(path)! }))
        const revision = createHash('sha256').update(template).update(JSON.stringify(manifest)).digest('hex')
        this.emitFile({ type: 'asset', fileName: 'local-offline-worker.js',
          source: template.replace(marker, JSON.stringify({ revision, files: manifest })) })
      },
    },
  }
}

export default defineConfig({
  root: fileURLToPath(new URL('./preview/', import.meta.url)),
  input: ['index.html', 'local.html', 'replay.html', 'start.html', 'start.en.html'],
  base: './',
  plugins: [vue(), featuredPlayers(), localOfflineWorker()],
  // The initial fetch of a dedicated worker is scoped by its own URL. Keep
  // it within the local.html prefix without taking control of other pages.
  worker: { rolldownOptions: { output: {
    entryFileNames: chunk => chunk.name === 'speech.worker' ? 'local.html.[name]-[hash].js' : 'assets/[name]-[hash].js',
  } } },
  define: {
    __DEMO_LESSON_SIZE__: lesson.byteLength,
    __DEMO_LESSON_SHA256__: JSON.stringify(createHash('sha256').update(lesson).digest('hex')),
    __DEMO_LESSON_BASE64__: JSON.stringify(lesson.toString('base64')),
    __CS50_ROUGH_CUT_OTIO__: JSON.stringify(readFileSync(
      new URL('./preview/public/sample/cs50-rough-cut.otio', import.meta.url), 'utf8',
    )),
  },
  build: {
    assetsInlineLimit: path => path.endsWith('/whisper-node.wasm') ? true : undefined,
    modulePreload: { polyfill: false },
    license: { fileName: 'THIRD-PARTY-NOTICES.md' },
  },
})
