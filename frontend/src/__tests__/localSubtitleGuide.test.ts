import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import * as vue from 'vue'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

// vueHost has no native select.options; invoke the compiled model-update binding below.
const component = compileHostComponent(new URL('../LocalSubtitleGuide.vue', import.meta.url), {
  vue: { ...vue, vModelSelect: {} },
})

function mount(t: TestContext, writeText?: (value: string) => Promise<void>) {
  const root = hostNode('root'), emitted: string[] = [], focusCalls: string[] = []
  const focused = { id: 'another-control' }
  const nodes = () => allHostNodes(root)
  for (const [key, value] of Object.entries({
    navigator: writeText ? { clipboard: { writeText } } : {},
    document: { activeElement: focused, getElementById: (id: string) => nodes().find(n => n.props.id === id) },
  })) {
    const prior = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { configurable: true, value })
    t.after(() => prior ? Object.defineProperty(globalThis, key, prior) : Reflect.deleteProperty(globalThis, key))
  }
  hostRenderer.render(vue.h(component, { originalUrl: '/api/videos/source/content',
    onChooseSubtitles: () => emitted.push('choose-subtitles') }), root)
  for (const node of nodes()) node.focus = () => { focusCalls.push(node.props.id ?? node.type) }
  t.after(() => hostRenderer.render(null, root))
  const byId = (id: string) => nodes().find(n => n.props.id === id)!
  return {
    emitted, focusCalls, nodes, byId,
    copy: () => byId('local-subtitle-copy').props.onClick(),
    system: async (value: string) => { byId('local-subtitle-os').props['onUpdate:modelValue'](value); await flushHost() },
    status: () => hostText(byId('local-subtitle-copy-feedback')),
    command: () => byId('local-subtitle-command').props.value,
  }
}

for (const mode of ['missing', 'denied'] as const) {
  test(`${mode} clipboard leaves a selectable manual command without moving focus`, async t => {
    const ui = mount(t, mode === 'denied' ? async () => { throw new Error('Denied') } : undefined)
    assert.equal(ui.status(), '')
    await ui.copy(); await flushHost()
    assert.equal(ui.status(), '未能复制命令。请在命令框中手动选择并复制。')
    assert.equal(Object.hasOwn(ui.byId('local-subtitle-command').props, 'readonly'), true)
    assert.equal(ui.byId('local-subtitle-command').props.disabled, undefined)
    assert.equal(ui.command(), "py -3.11 scripts/transcribe-local.py 'C:\\path\\video.mp4' --docker --download-model")
    assert.equal(ui.nodes().filter(n => n.props.role === 'status').length, 1)
    assert.deepEqual(ui.focusCalls, [])
    assert.equal(globalThis.document.activeElement.id, 'another-control')
    assert.deepEqual(ui.emitted, [])
  })
}

for (const outcome of ['resolve', 'reject'] as const) {
  test(`A→B→A invalidates a delayed clipboard ${outcome}, even when the command matches again`, async t => {
    let resolve!: () => void, reject!: (error: Error) => void
    const pending = new Promise<void>((a, b) => { resolve = a; reject = b })
    const copied: string[] = []
    const ui = mount(t, value => { copied.push(value); return copied.length === 1 ? pending : Promise.resolve() })
    const original = ui.command(), first = ui.copy()
    await flushHost()
    assert.equal(ui.status(), '正在复制命令…')
    assert.equal(ui.byId('local-subtitle-copy').props['aria-disabled'], true)
    await ui.copy()
    assert.equal(copied.length, 1, 'Busy controls do not dispatch another clipboard write')
    await ui.system('unix')
    assert.match(ui.command(), /^python3 .*'\/path\/video\.mp4'/)
    await ui.system('windows')
    assert.equal(ui.command(), original)
    if (outcome === 'resolve') resolve()
    else reject(new Error('Delayed denial'))
    await first; await flushHost()
    assert.equal(ui.status(), '', 'An obsolete result must not announce success or manual fallback')
    assert.deepEqual(ui.focusCalls, [])
    assert.equal(globalThis.document.activeElement.id, 'another-control')
    await ui.copy(); await flushHost()
    assert.equal(ui.status(), '命令已复制。运行前请替换示例原片路径。')
    assert.deepEqual(copied, [original, original])
  })
}

test('choosing subtitles is an explicit event independent of copying the command', t => {
  const ui = mount(t)
  assert.deepEqual(ui.emitted, [])
  ui.byId('local-subtitle-next').props.onClick()
  assert.deepEqual(ui.emitted, ['choose-subtitles'])
  assert.equal(ui.status(), '')
})
