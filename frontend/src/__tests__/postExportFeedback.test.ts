import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { compileScript, parse } from '@vue/compiler-sfc'
import { ModuleKind, ScriptTarget, transpileModule } from 'typescript'
import { defineComponent, h, reactive } from 'vue'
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
  const component = parse(`<script setup lang="ts">defineProps<{ t: Record<string, string>; locale: string; mp4Progress: number | null; mp4Feedback: {key: string; error?: boolean} | null; shareDemo?: (location: string, event: Event) => void; saveDraft?: (postExport?: boolean) => void; draftReady?: boolean; hasDraftEdits?: boolean; readingDraft?: boolean; draftProgress?: unknown; pendingVideo?: boolean; postExportDraftSaving?: boolean; postExportDraftMessage?: string; postExportDraftError?: boolean }>()</script><template>${node.loc.source}</template>`).descriptor
  const source = compileScript(component, { id: 'post-export-test', inlineTemplate: true }).content
  const copy = filename === 'PreviewApp.vue' ? previewCopy : new Function(
    transpileModule(descriptor.scriptSetup!.content.match(/const copy = (\{[\s\S]*?\n\})(?: as const)?/)![0] + '; return copy;',
      { compilerOptions: { target: ScriptTarget.ES2022 } }).outputText)()
  return { component: compile(source).default, copy }
}

function mount(t: TestContext, filename: string, locale: 'zh-CN' | 'en') {
  const downloads: string[] = [], revoked: (() => void)[] = []
  let resolve!: (blob: Blob) => void, reject!: (error: Error) => void, failDownload = false, saves = 0
  const shares: string[] = []
  const draft = reactive({ busy: false, message: '', error: false })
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
  const useExport = compile(readFileSync(new URL('../useMp4Export.ts', import.meta.url), 'utf8'), {
    './editTimeline': editTimeline,
    './localMp4': { localMp4Available: () => true, maxLocalMp4Ms: 180000, LocalMp4Error: class extends Error {},
      renderLocalMp4: () => new Promise<Blob>((a, b) => { resolve = a; reject = b }) },
  }).useMp4Export
  const { component, copy } = fragment(filename)
  const root = hostNode('root')
  let state: any
  hostRenderer.render(h(defineComponent({ setup() {
    state = useExport()
    return () => h(component, { t: copy[locale], locale, mp4Progress: state.progress.value, mp4Feedback: state.feedback.value,
      shareDemo: (location: string) => { shares.push(location) }, saveDraft: () => { saves++ },
      draftReady: true, hasDraftEdits: true, readingDraft: false, draftProgress: draft.busy ? {} : null, pendingVideo: false,
      postExportDraftSaving: draft.busy, postExportDraftMessage: draft.message, postExportDraftError: draft.error })
  } })), root)
  t.after(() => { hostRenderer.render(null, root); revoked.forEach(callback => callback()) })
  const nodes = () => allHostNodes(root)
  return { state, downloads, resolve: () => resolve(new Blob(['encoded bytes'])), reject: () => reject(new Error('Encoder failed')),
    blockDownload: () => { failDownload = true },
    start: () => state.start({ source: new Blob(['source bytes']), parts: [{ start_ms: 0, end_ms: 1000 }], includeAudio: false, filename: 'cut.mp4' }),
    links: () => nodes().filter(node => node.type === 'a'), buttons: () => nodes().filter(node => node.type === 'button'),
    shares: () => shares, saves: () => saves, draft, nodes, copy: copy[locale], text: () => hostText(root) }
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
        labels.unshift(...(locale === 'zh-CN' ? ['手动剪自己的视频', '用 AI 粗剪自己的视频']
          : ['Edit your own video manually', 'Use AI to cut your own video']))
        hrefs.unshift(`./local.html?lang=${locale}`, locale === 'zh-CN' ? './start.html#own-video-ai' : './start.en.html#own-video-ai')
      }
      assert.deepEqual(ui.links().map(node => hostText(node)), labels)
      assert.deepEqual(ui.links().map(node => node.props.href), hrefs)
      for (const link of ui.links()) {
        const external = link.props.href.startsWith('https://')
        assert.equal(link.props.target, external ? '_blank' : undefined)
        assert.equal(link.props.rel, external ? 'noopener noreferrer' : undefined)
        assert.equal(link.props.onClick, undefined, 'Ordinary user-operated links do not track or navigate automatically')
      }
      if (filename === 'PreviewApp.vue') {
        assert.equal(hostText(ui.buttons()[0]!), locale === 'zh-CN' ? '分享这个试剪' : 'Share this demo')
        ui.buttons()[0]!.props.onClick(new Event('click'))
        assert.deepEqual(ui.shares(), ['export'], 'Copy feedback belongs to the export area')
      } else {
        assert.equal(ui.buttons().length, 1)
        assert.equal(hostText(ui.buttons()[0]!), locale === 'zh-CN' ? '保存剪辑草稿' : 'Save an editable draft')
        assert.equal(ui.buttons()[0]!.props.disabled, false)
        ui.buttons()[0]!.props.onClick()
        assert.equal(ui.saves(), 1, 'Continue editing via the private local draft')
        assert.doesNotMatch(ui.text(), /分享|Share/)
      }
      const failed = ui.start(); await flushHost()
      assert.equal(ui.links().length, 0, 'The next attempt immediately retires the previous success')
      assert.equal(ui.buttons().length, 0)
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

for (const locale of ['zh-CN', 'en'] as const) {
  test(`local post-export draft feedback is described in place without a second live announcement (${locale})`, async t => {
    const ui = mount(t, 'LocalCutApp.vue', locale)
    const task = ui.start(); ui.resolve(); await task; await flushHost()
    ui.draft.busy = true
    ui.draft.message = ui.copy.postExportDraftSaving
    await flushHost()
    assert.equal(ui.buttons()[0]!.props.disabled, true)
    assert.equal(ui.buttons()[0]!.props['aria-busy'], true)
    assert.equal(ui.buttons()[0]!.props['aria-describedby'], 'local-post-export-draft-status')
    const message = () => ui.nodes().find(node => node.props.id === 'local-post-export-draft-status')!
    assert.equal(hostText(message()), ui.copy.postExportDraftSaving)
    assert.equal(message().props.role, undefined)
    assert.equal(message().props['aria-live'], undefined)
    ui.draft.busy = false
    ui.draft.message = ui.copy.postExportDraftSaved
    await flushHost()
    assert.equal(ui.buttons()[0]!.props.disabled, false)
    assert.equal(ui.buttons()[0]!.props['aria-busy'], undefined)
    assert.equal(hostText(message()), ui.copy.postExportDraftSaved)
    ui.draft.message = ui.copy.postExportDraftFailed
    ui.draft.error = true
    await flushHost()
    assert.equal(message().props['data-error'], true)
    ui.draft.message = ''
    await flushHost()
    assert.equal(message(), undefined)
    assert.equal(ui.buttons()[0]!.props['aria-describedby'], undefined)
  })
}
