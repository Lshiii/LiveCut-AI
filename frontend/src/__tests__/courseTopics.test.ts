import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { h } from 'vue'
import * as localChatCut from '../../preview/localChatCut.ts'
import * as chatOutline from '../../preview/chatOutline.ts'
import * as quickCut from '../../preview/quickCut.ts'
import * as spellingHints from '../../preview/spellingHints.ts'
import { transcriptTime } from '../transcriptSearch.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

// Vue checks the root document when updating a text field.
class TestDocument { activeElement = null }
const globals = { Document: TestDocument, document: new TestDocument() }
for (const [key, value] of Object.entries(globals)) {
  const original = Object.getOwnPropertyDescriptor(globalThis, key)
  Object.defineProperty(globalThis, key, { value, configurable: true })
  test.after(() => {
    if (original) Object.defineProperty(globalThis, key, original)
    else Reflect.deleteProperty(globalThis, key)
  })
}

const picker = compileHostComponent(new URL('../../preview/ChatOutlinePicker.vue', import.meta.url), {
  './chatOutline': chatOutline, '../src/transcriptSearch': { transcriptTime },
})
const component = compileHostComponent(new URL('../../preview/LocalChatCut.vue', import.meta.url), {
  './quickCut': quickCut, './spellingHints': spellingHints, './localChatCut': localChatCut,
  './chatOutline': chatOutline, './ChatOutlinePicker.vue': { default: picker, __esModule: true },
  '../src/transcriptSearch': { transcriptTime }, './local-chat-cut.css': {}, '../src/useMp4Export': {},
})
const cues = ['Nested lists.', 'Sass inheritance.', 'Alternative text.', 'Flex wrap.', 'Grid template columns.',
  'Largest heading.', 'Unordered list.', 'Anchor tag.', 'ID is Foo.', 'Flip these around.']
  .map((text, index) => ({ id: index + 1, text, start_ms: 123 + index * 10000, end_ms: 2300 + index * 10000 }))

function trial(t: TestContext, initial: Record<string, unknown> = {}) {
  const root = hostNode('root')
  const apply = t.mock.fn()
  const options = { source: 0, sample: 'course', startWithTopics: true, freshCourse: true, locale: 'en',
    durationMs: 100000, ranges: [{ start_ms: 0, end_ms: 1000 }], cues, busy: false, canUndo: false, onApply: apply, ...initial }
  function update(changes = {}) { hostRenderer.render(h(component, Object.assign({}, options, changes)), root) }
  update()
  t.after(() => hostRenderer.render(null, root))
  const byId = (id: string) => allHostNodes(root).find(node => node.props.id === id)
  const cut = () => allHostNodes(root).filter(node => node.props['data-start-ms'] !== undefined)
    .map(node => [node.props['data-start-ms'], node.props['data-end-ms']])
  const click = async (id: string) => { byId(id)!.props.onClick(); await flushHost() }
  const select = async (value: string) => {
    byId('course-topic-preset')!.props.onChange({ target: { value } })
    await flushHost()
  }
  return { root, apply, update, byId, cut, click, select }
}

test('a fresh lecture trial computes matches from supplied cues and waits for explicit apply', async t => {
  const ui = trial(t)
  assert.deepEqual(ui.cut(), [[123, 2300], [10123, 12300]])
  assert.match(hostText(ui.root), /Nested lists\./)
  assert.equal(ui.byId('chat-cut-prompt'), undefined)
  assert.equal(ui.byId('course-topic-options')!.style.display, 'none')
  ui.update({ locale: 'zh-CN' })
  await flushHost()
  assert.equal(ui.cut().length, 2)
  assert.equal(ui.apply.mock.callCount(), 0)
  await ui.click('quick-cut-apply')
  assert.equal(ui.byId('quick-cut-replace'), undefined)
  assert.equal(ui.apply.mock.callCount(), 1)
  assert.equal(ui.apply.mock.calls[0]!.arguments[2].length, 2)
})

test('preset changes recompute live intervals and switching back to CSS restores the AI example', async t => {
  const ui = trial(t)
  for (const [id, count, limit] of [['accessibility', 1, 60], ['layout', 2, 90], ['markup', 3, 120]] as const) {
    await ui.select(id)
    assert.equal(ui.cut().length, count)
    assert.equal(ui.byId('chat-cut-seconds')!.value, limit)
  }
  await ui.select('css')
  assert.equal(ui.cut().length, 0)
  assert.equal(ui.byId('chat-cut-seconds')!.value, 60)
  assert.equal(ui.byId('chat-cut-keywords')!.value, 'ID is Foo\nflip these around')
  await ui.click('chat-cut-prepare')
  assert.ok(ui.byId('chat-cut-example'))
  await ui.click('quick-cut-try')
  assert.equal(ui.byId('chat-cut-answer'), undefined)
  assert.equal(ui.cut().length, 2)
  assert.equal(ui.apply.mock.callCount(), 0)
})

test('lecture prompts can use exact selected intervals or the entire transcript, and keep user filters', async t => {
  const ui = trial(t)
  assert.equal(ui.byId('chat-cut-keywords')!.value, '')
  assert.ok(ui.byId('chat-cut-focus'))
  await ui.click('chat-cut-prepare')
  const prompt = () => ui.byId('chat-cut-prompt')!.props.value as string
  assert.match(prompt(), /candidate ranges are \[\[1,1\],\[2,2\]\]/)
  assert.match(prompt(), /Nested lists\./)
  assert.match(prompt(), /Sass inheritance\./)
  assert.doesNotMatch(prompt(), /Flip these around\./)
  await ui.click('quick-cut-suggest')
  ui.byId('chat-cut-focus')!.props['onUpdate:modelValue'](false)
  await ui.click('chat-cut-prepare')
  assert.doesNotMatch(prompt(), /candidate ranges/)
  assert.match(prompt(), /Flip these around\./)
  await ui.select('css')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue']('Alternative text')
  await flushHost()
  assert.equal(ui.byId('chat-cut-keywords')!.value, '')
  await ui.click('quick-cut-suggest')
  await ui.click('chat-cut-prepare')
  assert.match(prompt(), /Alternative text\./)
  await ui.select('css')
  ui.byId('chat-cut-keywords')!.props.onInput()
  ui.byId('chat-cut-keywords')!.props['onUpdate:modelValue']('Flex wrap')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue']('Explain layout')
  await flushHost()
  assert.equal(ui.byId('chat-cut-keywords')!.value, 'Flex wrap')
  assert.equal(ui.byId('chat-cut-focus'), undefined)
  await ui.click('chat-cut-prepare')
  assert.match(prompt(), /Flex wrap\./)
  assert.doesNotMatch(prompt(), /Flip these around\./)
})

test('choosing custom topics dismisses the old preview and keeps editable input', async t => {
  const ui = trial(t)
  await ui.select('custom')
  assert.deepEqual(ui.cut(), [])
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  assert.equal(ui.byId('chat-cut-brief')!.value, 'nested lists\nSass inheritance')
  await ui.click('quick-cut-suggest')
  await ui.click('quick-cut-apply')
  assert.ok(ui.byId('quick-cut-replace'))
})

test('confirmation is still required after changing a draft or switching the underlying selection', async t => {
  const ui = trial(t)
  ui.update({ freshCourse: false })
  await ui.click('quick-cut-apply')
  const stale = ui.byId('quick-cut-replace')!.props.onClick
  await ui.select('layout')
  stale()
  assert.equal(ui.apply.mock.callCount(), 0)
  ui.update({ ranges: [{ start_ms: 1000, end_ms: 2000 }] })
  await ui.click('quick-cut-apply')
  assert.equal(ui.apply.mock.callCount(), 0)
  await ui.click('quick-cut-replace')
  assert.equal(ui.apply.mock.callCount(), 1)
})

test('custom topics and incomplete examples cannot bypass replacement review', async t => {
  const ui = trial(t, { cues: cues.slice(0, 1) })
  await ui.click('quick-cut-apply')
  assert.ok(ui.byId('quick-cut-replace'))
  await ui.click('course-topic-edit')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue']('Nested lists')
  await ui.click('quick-cut-suggest')
  await ui.click('quick-cut-apply')
  assert.ok(ui.byId('quick-cut-replace'))
  assert.equal(ui.apply.mock.callCount(), 0)
})

test('course aliases and duration map to actual cues, manual limits apply, and missing topics stay visible', async t => {
  const ui = trial(t, { locale: 'zh-CN', initialBrief: '用一分钟讲清图片替代文字，跳过猫的例子。' })
  await flushHost()
  assert.deepEqual(ui.cut(), [[20123, 22300]])
  assert.match(hostText(ui.byId('course-search-terms')!), /alternative text/)
  assert.match(hostText(ui.byId('quick-cut-exclusions')!), /cat/)
  assert.equal(ui.byId('chat-cut-seconds')!.value, 60)
  await ui.click('quick-cut-apply')
  assert.ok(ui.byId('quick-cut-replace'))
  await ui.click('course-topic-edit')
  const input = async (text: string) => {
    ui.byId('chat-cut-brief')!.props['onUpdate:modelValue'](text)
    await flushHost()
  }
  await input('用两分钟讲清标题、无序列表和超链接')
  assert.equal(ui.byId('chat-cut-seconds')!.value, 120)
  await ui.click('quick-cut-suggest')
  assert.deepEqual(ui.cut(), [[50123, 52300], [60123, 62300], [70123, 72300]])
  ui.byId('chat-cut-seconds')!.props.onInput()
  ui.byId('chat-cut-seconds')!.props['onUpdate:modelValue'](15)
  await input('讲讲 Flex 换行和网格列宽，90秒以内')
  assert.equal(ui.byId('chat-cut-seconds')!.value, 15)
  await ui.click('quick-cut-suggest')
  assert.deepEqual(ui.cut(), [[30123, 32300], [40123, 42300]])
  await ui.click('chat-cut-prepare')
  assert.match(ui.byId('chat-cut-prompt')!.props.value, /最多 15 秒/)
  await input('讲清嵌套列表和量子计算，成片 10 秒')
  await ui.click('quick-cut-suggest')
  assert.match(hostText(ui.byId('course-unresolved')!), /量子计算/)
  assert.match(hostText(ui.byId('quick-cut-apply')!), /只应用已匹配/)
  assert.equal(ui.byId('chat-cut-focus'), undefined)
  await ui.click('chat-cut-prepare')
  assert.match(ui.byId('chat-cut-prompt')!.props.value, /最多 10 秒/)
  await input('量子计算')
  await ui.click('quick-cut-suggest')
  assert.deepEqual(ui.cut(), [])
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  await input('讲清嵌套列表，成片 181 秒')
  assert.equal(ui.byId('quick-cut-suggest')!.props.disabled, true)
  assert.equal(ui.byId('chat-cut-prepare')!.props.disabled, true)
})

test('a local video keeps Chinese subjects literal and uses the same explicit duration in the AI prompt', async t => {
  const ui = trial(t, { sample: false, locale: 'zh-CN',
    cues: [...cues, { id: 11, start_ms: 97000, end_ms: 99000, text: '这是嵌套列表。' }] })
  await ui.click('chat-cut-open')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue']('嵌套列表，成片不要超过5秒')
  await ui.click('quick-cut-suggest')
  assert.deepEqual(ui.cut(), [[97000, 99000]])
  assert.equal(ui.byId('course-search-terms'), undefined)
  await ui.click('chat-cut-prepare')
  assert.match(ui.byId('chat-cut-prompt')!.props.value, /最多 5 秒/)
  assert.doesNotMatch(ui.byId('chat-cut-prompt')!.props.value, /超过5秒/)
})

test('a local caption hint keeps the original brief and skips, and can be undone before applying', async t => {
  const lines = ['CSS selectors.', 'CSS selectors again.', 'CSS sponsor.', 'CSS sponsor.', 'Sass.']
    .map((text, i) => ({ id: i + 1, start_ms: i * 10000, end_ms: i * 10000 + 2000, text }))
  const ui = trial(t, { sample: false, locale: 'zh-CN', cues: lines, ranges: [] })
  const brief = '一分钟讲清 CSS 选择器，跳过 sponsor\nSass'
  const hint = () => allHostNodes(ui.root).find(n => n.props['data-quick-cut-rephrase'] === 'CSS selectors')
  await ui.click('chat-cut-open')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue'](brief)
  await ui.click('quick-cut-suggest')
  const original = ui.cut()
  assert.deepEqual(original, [[40000, 42000]])
  hint()!.props.onClick()
  await flushHost()
  assert.equal(ui.byId('chat-cut-brief')!.value, brief)
  assert.equal(ui.byId('chat-cut-seconds')!.value, 60)
  assert.match(hostText(ui.byId('local-search-terms')!), /CSS selectors \/ Sass/)
  assert.match(hostText(ui.byId('quick-cut-exclusions')!), /sponsor/)
  assert.ok(ui.cut().some(([start]) => start < 20000))
  assert.ok(ui.cut().some(([start]) => start === 40000))
  assert.ok(ui.cut().every(([start, end]) => end <= 20000 || start >= 40000))
  assert.equal(ui.apply.mock.callCount(), 0)
  await ui.click('quick-cut-restore-terms')
  assert.deepEqual(ui.cut(), original)
  hint()!.props.onClick()
  await flushHost()
  await ui.click('chat-cut-prepare')
  const prompt = ui.byId('chat-cut-prompt')!.props.value
  assert.match(prompt, /讲清 CSS 选择器/)
  assert.match(prompt, /最多 60 秒/)
  assert.doesNotMatch(prompt, /sponsor/)
  assert.equal(ui.apply.mock.callCount(), 0)
})

test('a local list exposes a missed item even when there is enough evidence for the other one', async t => {
  const lines = ['鱼排去骨。', '玉米油的烟点比较高。', '跳过广告。']
    .map((text, i) => ({ id: i + 1, start_ms: i * 30000, end_ms: i * 30000 + 2000, text }))
  const ui = trial(t, { sample: false, locale: 'zh-CN', cues: lines, ranges: [] })
  await ui.click('chat-cut-open')
  const input = (value: string) => ui.byId('chat-cut-brief')!.props['onUpdate:modelValue'](value)
  const brief = '把玉米油和鱼柳剪到一起，跳过广告'
  input(brief)
  await ui.click('quick-cut-suggest')
  assert.match(hostText(ui.byId('quick-cut-groups')!), /玉米油 \/ 鱼柳/)
  assert.match(hostText(ui.byId('quick-cut-apply')!), /只应用已匹配/)
  assert.deepEqual(ui.cut(), [[30000, 32000]])
  await ui.click('quick-cut-grouping')
  assert.match(hostText(ui.byId('quick-cut-groups')!), /每行一个主题/)
  await ui.click('quick-cut-grouping')
  const fish = () => allHostNodes(ui.root).find(n => n.props['data-quick-cut-rephrase'] === '鱼排')
  const retry = fish()!.props.onClick
  retry()
  await flushHost()
  assert.deepEqual(ui.cut(), [[0, 2000], [30000, 32000]])
  assert.match(hostText(ui.byId('quick-cut-apply')!), /^应用到时间线$/)
  assert.equal(ui.byId('chat-cut-brief')!.value, brief)
  await ui.click('quick-cut-restore-terms')
  input('玉米油 500ml 和鱼柳')
  await ui.click('quick-cut-suggest')
  retry()
  await flushHost()
  assert.equal(ui.byId('quick-cut-groups'), undefined)
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  assert.equal(ui.apply.mock.callCount(), 0)
})

test('in a long local recording both chat steps are explicit, checked and safe to revisit', async t => {
  const cues = Array.from({ length: 750 }, (_, i) => ({
    id: i + 1, text: 'An example of a rule ' + i + '.', start_ms: i * 4000, end_ms: i * 4000 + 3000,
  }))
  const ui = trial(t, { sample: false, startWithTopics: false, durationMs: 3_000_000, ranges: [], cues })
  const input = async (id: string, value: string) => {
    ui.byId(id)!.props['onUpdate:modelValue'](value)
    await flushHost()
  }
  const token = (id: string) => JSON.parse(ui.byId(id)!.props.value.split('\n').find((s: string) => s.startsWith('{'))).id
  await ui.click('chat-mode')
  await input('chat-cut-brief', 'Explain the rule in 45 seconds.')
  assert.equal(ui.byId('chat-cut-seconds')!.value, 45)
  await ui.click('chat-outline')
  const id = token('outline-prompt')
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  await input('outline-reply', JSON.stringify({ id, sections: [100] }))
  await ui.click('outline-review')
  assert.ok(ui.byId('outline-inspect')!.props.disabled)
  await input('outline-reply', JSON.stringify({ id, sections: [1] }))
  await ui.click('outline-review')
  assert.equal(ui.byId('chat-cut-prompt'), undefined)
  assert.equal(ui.apply.mock.callCount(), 0)
  await ui.click('outline-inspect')
  assert.notEqual(token('chat-cut-prompt'), id)
  await ui.click('chat-outline-back')
  assert.match(hostText(ui.byId('outline-selected')!), /Selected 1/)
  await ui.click('outline-inspect')
  await input('chat-cut-answer', JSON.stringify({ id, ranges: [[1, 2]] }))
  await ui.click('chat-cut-review')
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  assert.match(hostText(ui.byId('chat-outline-back')!), /Clear clip reply/)
  await ui.click('chat-outline-back')
  assert.match(hostText(ui.byId('outline-selected')!), /Selected 1/)
  await ui.click('outline-inspect')
  assert.equal(ui.byId('chat-cut-answer')!.value, '')
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  await input('chat-cut-answer', JSON.stringify({ id: token('chat-cut-prompt'), ranges: [[1, 2]] }))
  await ui.click('chat-cut-review')
  assert.ok(ui.byId('chat-cut-apply'))
  assert.equal(ui.apply.mock.callCount(), 0)
  const apply = ui.byId('chat-cut-apply')!.props.onClick
  ui.update({ source: 1, cues: [...cues] })
  await flushHost()
  await apply()
  assert.equal(ui.apply.mock.callCount(), 0)
  assert.equal(ui.byId('outline-prompt'), undefined)
  assert.equal(ui.byId('chat-cut-prompt'), undefined)
})

test('local sample and normal course paths do not activate the preset trial', t => {
  for (const options of [{ sample: true }, { sample: false }, { startWithTopics: false }]) {
    const ui = trial(t, options)
    assert.equal(ui.byId('course-topic-preset'), undefined)
    assert.deepEqual(ui.cut(), [])
  }
})

test('skip clauses affect suggestions, prompt scope and replacement confirmation together', async t => {
  const ui = trial(t)
  await ui.select('custom')
  ui.byId('chat-cut-brief')!.props['onUpdate:modelValue']('Nested lists, skip Sass')
  await ui.click('quick-cut-suggest')
  assert.deepEqual(ui.cut(), [[123, 2300]])
  assert.match(hostText(ui.byId('quick-cut-exclusions')!), /1 cue skipped/)
  await ui.click('quick-cut-apply')
  const stale = ui.byId('quick-cut-replace')!.props.onClick
  ui.byId('chat-cut-exclude')!.props['onUpdate:modelValue']('alternative text')
  await flushHost()
  stale()
  assert.equal(ui.apply.mock.callCount(), 0)
  assert.equal(ui.byId('quick-cut-replace'), undefined)
  await ui.click('chat-cut-prepare')
  assert.doesNotMatch(ui.byId('chat-cut-prompt')!.props.value, /Sass|alternative text/i)
  assert.match(hostText(ui.byId('chat-cut-filtered')!), /2 cues skipped/)
  ui.byId('chat-cut-exclude')!.props['onUpdate:modelValue']('absent phrase')
  await flushHost()
  assert.equal(ui.byId('chat-cut-prompt'), undefined)
  await ui.click('chat-cut-prepare')
  assert.match(hostText(ui.root), /Unmatched exclusions/)
})

test('switching back to the recorded CSS prompt clears exclusions, editing it disables sample replies', async t => {
  const ui = trial(t, { locale: 'zh-CN' })
  await ui.select('selectors')
  assert.equal(ui.byId('chat-cut-exclude')!.value, 'Bootstrap\norange\nred instead')
  await ui.select('css')
  assert.equal(ui.byId('chat-cut-exclude')!.value, '')
  await ui.click('chat-cut-prepare')
  assert.ok(ui.byId('chat-cut-example'))
  assert.match(ui.byId('chat-cut-prompt')!.props.value, /删掉重复讲解/)
  ui.byId('chat-cut-exclude')!.props['onUpdate:modelValue']('Nested lists')
  await ui.click('chat-cut-prepare')
  assert.equal(ui.byId('chat-cut-example'), undefined)
  assert.doesNotMatch(ui.byId('chat-cut-prompt')!.props.value, /Nested lists/)
})
