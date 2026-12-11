import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { h } from 'vue'
import * as executors from '../executors.ts'
import { type ExecutorState, parseExecutorSnapshot } from '../executors.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const component = compileHostComponent(new URL('../AnalysisReadiness.vue', import.meta.url), { './executors': executors })
type Readiness = NonNullable<executors.ExecutorSnapshot['analysis_readiness']>

function state(report?: Readiness, status: ExecutorState['status'] = 'fresh'): ExecutorState {
  const snapshot = parseExecutorSnapshot({
    generated_at: '2026-12-02T06:00:00Z', heartbeat_timeout_seconds: 35,
    online_workers: 1, total_slots: 1, busy_slots: 0, available_slots: 1,
    workers: [{ worker_id: 'analysis-worker', status: 'ONLINE', stage_types: [...executors.EXECUTOR_STAGES],
      slots: 1, busy_slots: 0, last_seen_at: '2026-12-02T06:00:00Z', target_job_id: null }],
    stages: executors.EXECUTOR_STAGES.map(stage_type => ({ stage_type, online_workers: 1, total_slots: 1,
      busy_slots: 0, available_slots: 1, reason: 'AVAILABLE' })),
    resources: ['FFMPEG', 'ASR', 'TEXT'].map(name => ({ name, limit: 1, in_use: 0 })),
    ...(report && { analysis_readiness: report }),
  })
  return { status, snapshot }
}

const configured: Readiness = { asr: 'CONFIGURED', text: 'CONFIGURED', ocr: 'CONFIGURED' }
const missing: Readiness = { asr: 'MISSING', text: 'MISSING', ocr: 'MISSING' }
const hostedTextGuide = 'https://github.com/Lshiii/LiveCut-AI#test-text-model'
const localTextGuide = 'https://lshiii.github.io/LiveCut-AI/start.html#local-text-model'
const localWhisperGuide = 'https://lshiii.github.io/LiveCut-AI/start.html#hosted-text-local-whisper'

function mount(t: TestContext, initial: Record<string, unknown> = {}) {
  const root = hostNode('root'), emitted: string[] = []
  let props = { state: state(configured), ...initial }
  const render = () => hostRenderer.render(h(component, { ...props,
    onUseSubtitles: () => emitted.push('use-subtitles'), onUseLocalWhisper: () => emitted.push('use-local-whisper'),
    onSkipOcr: () => emitted.push('skip-ocr') }), root)
  render()
  t.after(() => hostRenderer.render(null, root))
  const nodes = () => allHostNodes(root)
  const button = (label: string) => nodes().find(node => node.type === 'button' && hostText(node).trim() === label)
  const links = () => nodes().filter(node => node.type === 'a')
  const sections = () => nodes().filter(node => node.type === 'section' && node.props['aria-label'] === '分析前检查')
  return { root, emitted, nodes, button, links, sections, text: () => hostText(root),
    update: async (next: Record<string, unknown>) => { props = { ...props, ...next }; render(); await flushHost() } }
}

for (const status of ['MISSING', 'INVALID', 'NO_EXECUTOR'] as const) {
  test(`compact first-run check surfaces a fresh ${status} configuration without implicit actions`, t => {
    const ui = mount(t, { compact: true, state: state({ ...missing, text: status }), useOcr: true,
      canUseSubtitles: true, canSkipOcr: true })
    assert.equal(ui.sections().length, 1)
    assert.match(ui.text(), {
      MISSING: /请配置文本模型/, INVALID: /请核对文本模型配置/, NO_EXECUTOR: /请启动.*Worker/,
    }[status])
    if (status === 'NO_EXECUTOR') {
      assert.deepEqual(ui.links().map(link => link.props.href), ['https://github.com/Lshiii/LiveCut-AI#开发模式与计算-worker'])
    } else {
      assert.match(ui.text(), /启动目录.*--setup/)
      assert.match(ui.text(), /--local-model.*--select-local-model.*无需云端 API 密钥/)
      assert.deepEqual(ui.links().map(link => link.props.href), [hostedTextGuide, localTextGuide])
    }
    assert.equal(ui.button('使用已有字幕'), undefined)
    assert.equal(ui.button('仅使用转写'), undefined)
    assert.deepEqual(ui.emitted, [])
  })
}

test('compact check stays hidden for configured, unknown, missing legacy metadata and irrelevant dependencies', async t => {
  const ui = mount(t, { compact: true })
  assert.equal(ui.sections().length, 0)
  for (const snapshot of [state({ asr: 'UNKNOWN', text: 'UNKNOWN', ocr: 'UNKNOWN' }), state()]) {
    await ui.update({ state: snapshot })
    assert.equal(ui.sections().length, 0)
  }
  await ui.update({ state: state({ ...configured, asr: 'MISSING', ocr: 'MISSING' }), reuseAsr: true, useOcr: false })
  assert.equal(ui.sections().length, 0, 'Uploaded subtitles and disabled OCR do not need ASR or OCR configuration')
})

test('first sample guidance checks its text model even without a cloud transcription key', async t => {
  const ui = mount(t, { compact: true, reuseAsr: true, state: state(missing) })
  assert.match(ui.text(), /请配置文本模型/)
  assert.doesNotMatch(ui.text(), /DASHSCOPE_API_KEY|语音转写/)
  await ui.update({ state: state({ ...configured, asr: 'MISSING' }) })
  assert.equal(ui.sections().length, 0)
})

for (const status of ['loading', 'stale', 'unavailable'] as const) {
  test(`cached missing values in a ${status} snapshot do not become fresh setup actions`, async t => {
    const ui = mount(t, { compact: true, state: state(missing, status), useOcr: true,
      canUseSubtitles: true, canSkipOcr: true })
    assert.equal(ui.sections().length, 0)
    await ui.update({ compact: false })
    assert.equal(ui.button('使用已有字幕'), undefined)
    assert.equal(ui.button('仅使用转写'), undefined)
    assert.equal(ui.nodes().filter(node => node.type === 'dd' && node.props['data-status'] === 'MISSING').length, 0)
    assert.equal(ui.links().length, 0)
    assert.match(ui.text(), /正在读取|待核实/)
  })
}

test('full checks follow the selected transcript and optional OCR modes', async t => {
  const ui = mount(t, { state: state(missing) })
  assert.match(ui.text(), /语音转写/)
  assert.match(ui.text(), /文本模型/)
  assert.doesNotMatch(ui.text(), /画面文字与文本模型/)
  await ui.update({ reuseAsr: true, useOcr: true })
  assert.doesNotMatch(ui.text(), /语音转写/)
  assert.match(ui.text(), /画面文字与文本模型/)
  assert.equal(ui.nodes().filter(node => node.type === 'dd').length, 2)
})

for (const scope of ['busy', 'no-matching-worker'] as const) {
  test(`a ${scope} capacity view does not replace the separate first-analysis configuration report`, async t => {
    const observed = state(configured), snapshot = observed.snapshot!
    snapshot.available_slots = 0
    if (scope === 'busy') {
      snapshot.busy_slots = 1
      snapshot.stages.forEach(stage => { stage.available_slots = 0; stage.busy_slots = 1; stage.reason = 'BUSY' })
    } else {
      snapshot.workers = []
      snapshot.online_workers = snapshot.total_slots = 0
      snapshot.stages.forEach(stage => {
        stage.online_workers = stage.total_slots = stage.available_slots = 0
        stage.reason = 'NO_EXECUTOR'
      })
    }
    const ui = mount(t, { compact: true, state: observed, canUseSubtitles: true, canSkipOcr: true })
    assert.equal(ui.sections().length, 0)
    await ui.update({ compact: false })
    assert.equal(ui.nodes().filter(node => node.type === 'dd' && node.props['data-status'] === 'CONFIGURED').length, 2)
    assert.equal(ui.button('使用已有字幕'), undefined)
    assert.equal(ui.button('仅使用转写'), undefined)
  })
}

for (const status of ['MISSING', 'INVALID'] as const) {
  test(`explicit ${status} ASR offers subtitles only when the parent permits it`, async t => {
    const ui = mount(t, { state: state({ ...configured, asr: status }) })
    assert.equal(ui.button('使用已有字幕'), undefined)
    const localGuide = () => ui.nodes().find(node => node.type === 'a' && hostText(node).trim() === '在本机生成字幕')
    assert.equal(localGuide()?.props.href, 'https://github.com/Lshiii/LiveCut-AI#local-subtitles')
    assert.deepEqual(ui.emitted, [])
    await ui.update({ canUseSubtitles: true })
    const action = ui.button('使用已有字幕')
    assert.ok(action)
    assert.equal(action.props.type, 'button')
    await action.props.onClick()
    assert.deepEqual(ui.emitted, ['use-subtitles'])
    await ui.update({ reuseAsr: true })
    assert.equal(ui.button('使用已有字幕'), undefined)
    assert.equal(localGuide(), undefined)
    await ui.update({ compact: true, reuseAsr: false })
    assert.equal(localGuide()?.props.href, 'https://github.com/Lshiii/LiveCut-AI#local-subtitles')
    assert.equal(ui.nodes().filter(node => node.type === 'a').length, 1)
    assert.deepEqual(ui.emitted, ['use-subtitles'])
  })
}

test('Whisper setup links to the installation recipe until a compatible Worker is ready', async t => {
  const ui = mount(t, { state: state({ ...configured, asr: 'MISSING' }), canUseSubtitles: true })
  const link = () => ui.links().find(node => node.props.href === localWhisperGuide)
  const action = () => ui.button('改用本地 Whisper')
  assert.equal(link(), undefined)
  assert.equal(action(), undefined)
  await ui.update({ localWhisper: 'setup' })
  assert.match(ui.text(), /--setup-local-asr/)
  assert.match(ui.text(), /云端自动语音转写需要.*DASHSCOPE_API_KEY/)
  assert.ok(link())
  assert.equal(action(), undefined)
  await ui.update({ localWhisper: 'ready' })
  assert.equal(link(), undefined)
  assert.deepEqual(ui.emitted, [])
  assert.ok(ui.button('使用已有字幕'))
  const click = action()?.props.onClick
  assert.equal(typeof click, 'function')
  await click()
  assert.deepEqual(ui.emitted, ['use-local-whisper'])
  for (const unavailable of [
    { state: state({ ...configured, asr: 'MISSING' }, 'stale') },
    { state: state(configured) }, { reuseAsr: true }, { compact: true }, { localWhisper: undefined },
  ]) {
    await ui.update({ state: state({ ...configured, asr: 'MISSING' }), localWhisper: 'ready', reuseAsr: false, compact: false, ...unavailable })
    assert.equal(action(), undefined)
    await click()
    assert.deepEqual(ui.emitted, ['use-local-whisper'])
  }
})

for (const status of ['MISSING', 'INVALID', 'NO_EXECUTOR'] as const) {
  test(`selected OCR with ${status} can be removed only by an explicit allowed action`, async t => {
    const ui = mount(t, { state: state({ ...configured, ocr: status }), useOcr: true })
    assert.match(ui.text(), /\.env\.workbench|--env-file/)
    assert.match(ui.text(), /LIVECUT_WORKBENCH_OCR=1/)
    assert.match(ui.text(), /原生运行/)
    assert.equal(ui.button('仅使用转写'), undefined)
    await ui.update({ canSkipOcr: true })
    const action = ui.button('仅使用转写')
    assert.ok(action)
    assert.equal(action.props.type, 'button')
    await action.props.onClick()
    assert.deepEqual(ui.emitted, ['skip-ocr'])
    await ui.update({ useOcr: false })
    assert.equal(ui.button('仅使用转写'), undefined)
    assert.doesNotMatch(ui.text(), /LIVECUT_WORKBENCH_OCR|查看 Docker OCR 设置/)
  })
}

test('OCR-only compact guidance links to Docker setup while configured and unknown states remain advisory', async t => {
  const ui = mount(t, { compact: true, useOcr: true, state: state({ ...configured, ocr: 'MISSING' }) })
  const links = ui.nodes().filter(node => node.type === 'a')
  assert.deepEqual(links.map(link => new URL(link.props.href).hash), ['#docker-local-ocr'])
  for (const ocr of ['CONFIGURED', 'UNKNOWN'] as const) {
    await ui.update({ state: state({ ...configured, ocr }) })
    assert.equal(ui.sections().length, 0)
    await ui.update({ compact: false })
    assert.doesNotMatch(ui.text(), /LIVECUT_WORKBENCH_OCR|查看 Docker OCR 设置/)
    await ui.update({ compact: true })
  }
})

for (const status of ['MISSING', 'INVALID'] as const) {
  test(`detailed ${status} text setup offers hosted and local models with existing subtitles`, async t => {
    const ui = mount(t, { state: state({ ...configured, text: status }), reuseAsr: true, useOcr: true,
      canUseSubtitles: true, canSkipOcr: true })
    assert.equal(ui.button('使用已有字幕'), undefined)
    assert.equal(ui.button('仅使用转写'), undefined)
    assert.match(ui.text(), status === 'MISSING' ? /缺少配置/ : /配置有误/)
    assert.match(ui.text(), /无需云端 API 密钥.*--local-model.*--select-local-model/)
    assert.deepEqual(ui.links().map(link => link.props.href), [hostedTextGuide, localTextGuide])
    assert.deepEqual(ui.emitted, [])
    await ui.update({ state: state(configured) })
    assert.ok(!ui.links().some(link => link.props.href === localTextGuide))
  })
}

test('an absent ASR executor is a Worker issue rather than a promise that subtitle upload fixes execution', t => {
  const ui = mount(t, { state: state({ ...configured, asr: 'NO_EXECUTOR' }), canUseSubtitles: true })
  assert.equal(ui.button('使用已有字幕'), undefined)
  assert.match(ui.text(), /暂无执行器|Worker/)
})

test('late action handlers recheck freshness, selected mode and parent permission', async t => {
  const ui = mount(t, { state: state(missing), useOcr: true, canUseSubtitles: true, canSkipOcr: true })
  const subtitles = ui.button('使用已有字幕')!.props.onClick
  const skipOcr = ui.button('仅使用转写')!.props.onClick
  for (const change of [
    { state: state(missing, 'stale') },
    { canUseSubtitles: false, canSkipOcr: false },
    { reuseAsr: true, useOcr: false },
    { state: state(configured) },
  ]) {
    await ui.update({ state: state(missing), useOcr: true, reuseAsr: false, canUseSubtitles: true, canSkipOcr: true, ...change })
    await subtitles()
    await skipOcr()
    assert.deepEqual(ui.emitted, [], 'A detached old button must not mutate current analysis settings')
  }
})

test('configuration and Worker setup guidance remains accessible as real documentation links', t => {
  const ui = mount(t, { state: state(missing), useOcr: true })
  const links = ui.links()
  for (const [label, hostname, pathname, anchor] of [
    ['配置云端文本模型', 'github.com', '/Lshiii/LiveCut-AI', '#test-text-model'],
    ['使用本地 GGUF 模型', 'lshiii.github.io', '/LiveCut-AI/start.html', '#local-text-model'],
    ['查看语音转写配置', 'github.com', '/Lshiii/LiveCut-AI', '#本地启动'],
    ['查看 Worker 启动方法', 'github.com', '/Lshiii/LiveCut-AI', '#开发模式与计算-worker'],
    ['查看 Docker OCR 设置', 'github.com', '/Lshiii/LiveCut-AI', '#docker-local-ocr'],
  ]) {
    const link = links.find(node => hostText(node).trim() === label)
    assert.ok(link, `Missing documentation link: ${label}`)
    const href = new URL(link.props.href)
    assert.equal(href.protocol, 'https:')
    assert.equal(href.hostname, hostname)
    assert.equal(decodeURIComponent(href.pathname), pathname)
    assert.equal(decodeURIComponent(href.hash), anchor)
    if (link.props.target === '_blank') assert.match(link.props.rel, /noopener/)
  }
  assert.match(ui.text(), /Docker/)
  assert.match(ui.text(), /--setup/)
  assert.match(ui.text(), /LIVECUT_TEXT_API_STYLE=openai/)
  assert.match(ui.text(), /\.env\.workbench/)
  assert.match(ui.text(), /原生运行/)
  assert.equal(ui.sections()[0]!.props['aria-live'], 'polite')
})

test('a locally configured text service offers an explicit test guide without claiming an online check', async t => {
  const ui = mount(t, { state: state(configured), reuseAsr: true })
  const testLink = () => ui.nodes().find(node => node.type === 'a' && hostText(node).trim() === '测试文本模型连接')
  assert.equal(testLink()?.props.href, 'https://github.com/Lshiii/LiveCut-AI#test-text-model')
  assert.equal(testLink()?.props.target, '_blank')
  assert.match(testLink()!.props.rel, /noopener/)
  assert.match(ui.text(), /检查 Worker 的本地配置.*模型服务在分析时连接/)
  assert.deepEqual(ui.emitted, [])
  for (const status of ['loading', 'stale', 'unavailable'] as const) {
    await ui.update({ state: state(configured, status) })
    assert.equal(testLink(), undefined)
  }
  for (const text of ['MISSING', 'INVALID', 'UNKNOWN', 'NO_EXECUTOR'] as const) {
    await ui.update({ state: state({ ...configured, text }) })
    assert.equal(testLink(), undefined)
  }
  await ui.update({ state: state(configured), compact: true })
  assert.equal(testLink(), undefined)
  assert.equal(ui.sections().length, 0)
})
