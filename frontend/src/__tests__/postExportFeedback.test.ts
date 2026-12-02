import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { compileScript, parse } from '@vue/compiler-sfc'
import { ModuleKind, ScriptTarget, transpileModule } from 'typescript'
import { defineComponent, h } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import { previewCopy } from '../../preview/previewCopy.ts'
import { allHostNodes, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const require = createRequire(import.meta.url)
function compile(code: string, modules: Record<string, unknown> = {}) {
  const exports: Record<string, any> = {}
  const compiled = transpileModule(code, { compilerOptions: { module: ModuleKind.CommonJS, target: ScriptTarget.ES2022 } }).outputText
  new Function('require', 'exports', compiled)((name: string) => modules[name] ?? require(name), exports)
  return exports
}

/** Isolate each actual app's post-export markup; exercise it with the production export lifecycle. */
function fragment(filename: string) {
  const descriptor = parse(readFileSync(new URL(`../../preview/${filename}`, import.meta.url), 'utf8')).descriptor
  const find = (node: any): any => node.type === 1 && node.props.some((prop: any) => prop.name === 'class' && prop.value?.content === 'preview-post-export')
    ? node : node.children?.map(find).find(Boolean)
  const node = find(descriptor.template!.ast)
  assert.ok(node, `Missing post-export group in ${filename}`)
  const component = parse(`<script setup lang="ts">defineProps<{ t: Record<string, string>; mp4Progress: number | null; mp4Feedback: {key: string; error?: boolean} | null; shareDemo?: () => void }>()</script><template>${node.loc.source}</template>`).descriptor
  const source = compileScript(component, { id: 'post-export-test', inlineTemplate: true }).content
  const copy = filename === 'PreviewApp.vue' ? previewCopy : new Function(
    transpileModule(descriptor.scriptSetup!.content.match(/const copy = (\{[\s\S]*?\n\}) as const/)![0] + '; return copy;',
      { compilerOptions: { target: ScriptTarget.ES2022 } }).outputText)()
  return { component: compile(source).default, copy }
}

function mount(t: TestContext, filename: string, locale: 'zh-CN' | 'en') {
  const downloads: string[] = [], revoked: (() => void)[] = []
  let resolve!: (blob: Blob) => void, reject!: (error: Error) => void, failDownload = false, shares = 0
  const globals = {
    window: { setTimeout: (callback: () => void) => { revoked.push(callback); return 0 } },
    document: { body: { append() {} }, createElement: () => ({ download: '', href: '', remove() {}, click() {
      if (failDownload) throw new Error('Download was blocked')
      downloads.push(this.download)
    } }) },
  }
  for (const [key, value] of Object.entries(globals)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { value, configurable: true })
    t.after(() => original ? Object.defineProperty(globalThis, key, original) : Reflect.deleteProperty(globalThis, key))
  }
  const useExport = compile(readFileSync(new URL('../../preview/useMp4Export.ts', import.meta.url), 'utf8'), {
    '../src/editTimeline': editTimeline,
    './localMp4': { localMp4Available: () => true, maxLocalMp4Ms: 180000, LocalMp4Error: class extends Error {},
      renderLocalMp4: () => new Promise<Blob>((a, b) => { resolve = a; reject = b }) },
  }).useMp4Export
  const { component, copy } = fragment(filename)
  const root = hostNode('root')
  let state: any
  hostRenderer.render(h(defineComponent({ setup() {
    state = useExport()
    return () => h(component, { t: copy[locale], mp4Progress: state.progress.value, mp4Feedback: state.feedback.value, shareDemo: () => { shares++ } })
  } })), root)
  t.after(() => { hostRenderer.render(null, root); revoked.forEach(callback => callback()) })
  const nodes = () => allHostNodes(root)
  return { state, downloads, resolve: () => resolve(new Blob(['encoded bytes'])), reject: () => reject(new Error('Encoder failed')),
    blockDownload: () => { failDownload = true },
    start: () => state.start({ source: new Blob(['source bytes']), parts: [{ start_ms: 0, end_ms: 1000 }], includeAudio: false, filename: 'cut.mp4' }),
    links: () => nodes().filter(node => node.type === 'a'), buttons: () => nodes().filter(node => node.type === 'button'), shares: () => shares, text: () => hostText(root) }
}

for (const filename of ['PreviewApp.vue', 'LocalCutApp.vue']) {
  for (const locale of ['zh-CN', 'en'] as const) {
    test(`${filename} ${locale}: links follow a real download initiation and clear for the next attempt`, async t => {
      const ui = mount(t, filename, locale)
      assert.equal(ui.links().length, 0)
      const first = ui.start(); await flushHost()
      assert.equal(ui.links().length, 0, 'Encoding is not successful export')
      ui.resolve(); await first; await flushHost()
      assert.deepEqual(ui.downloads, ['cut.mp4'])
      const labels = locale === 'zh-CN' ? ['查看 GitHub', '反馈问题'] : ['View GitHub', 'Report a problem']
      const hrefs = ['https://github.com/Lshiii/LiveCut-AI', 'https://github.com/Lshiii/LiveCut-AI/issues/new/choose']
      if (filename === 'PreviewApp.vue') {
        labels.push(locale === 'zh-CN' ? '用样片试跑 Agent' : 'Try an Agent rough cut')
        hrefs.push(locale === 'zh-CN' ? './start.html#first-agent-cut' : './start.en.html#first-agent-cut')
      }
      assert.deepEqual(ui.links().map(node => hostText(node)), labels)
      assert.deepEqual(ui.links().map(node => node.props.href), hrefs)
      for (const link of ui.links()) {
        assert.equal(link.props.target, '_blank')
        assert.equal(link.props.rel, 'noopener noreferrer')
        assert.equal(link.props.onClick, undefined, 'Ordinary user-operated links do not track or navigate automatically')
      }
      if (filename === 'PreviewApp.vue') {
        assert.equal(hostText(ui.buttons()[0]!), locale === 'zh-CN' ? '分享这个试剪' : 'Share this demo')
        ui.buttons()[0]!.props.onClick()
        assert.equal(ui.shares(), 1, 'The canned sample uses its existing public share action')
      } else {
        assert.equal(ui.buttons().length, 0, 'Private local media has no share action')
        assert.doesNotMatch(ui.text(), /分享|Share/)
      }
      const failed = ui.start(); await flushHost()
      assert.equal(ui.links().length, 0, 'The next attempt immediately retires the previous success')
      ui.reject(); await failed; await flushHost()
      assert.equal(ui.state.feedback.value.key, 'mp4Failed')
      assert.equal(ui.links().length, 0)
      const cancelled = ui.start()
      ui.state.cancel('mp4DraftChanged'); ui.resolve(); await cancelled; await flushHost()
      assert.equal(ui.links().length, 0, 'A late encode cannot revive success after edit/source cancellation')
      assert.deepEqual(ui.downloads, ['cut.mp4'])
    })
  }
}

test('a blocked browser download never exposes success links', async t => {
  const ui = mount(t, 'LocalCutApp.vue', 'en')
  ui.blockDownload()
  const task = ui.start(); ui.resolve(); await task; await flushHost()
  assert.equal(ui.state.feedback.value.key, 'mp4Failed')
  assert.equal(ui.links().length, 0)
})
