import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import * as vue from 'vue'
import { parseLocalSrt, type LocalCue } from '../../preview/localCut.ts'
import type { LocalSubtitles } from '../../preview/localMediaPair.ts'
import type { runSpeech } from '../../preview/localSpeech.ts'
import * as transcript from '../../preview/speechTranscript.ts'
import { useSpeechBackup } from '../../preview/useSpeechBackup.ts'
import type { accessSpeechBackup } from '../../preview/speechBackup.ts'
import { parseTopicTime, topicTime } from '../topics.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

function cue(id: number, start_ms: number, text: string): LocalCue {
  return { id, start_ms, end_ms: start_ms + 1250, text }
}

async function mount(t: TestContext, access?: typeof accessSpeechBackup) {
  const root = hostNode('root')
  const file = new File(['video'], 'example.mp4')
  const model = { name: transcript.speechModel.name, size: transcript.speechModel.bytes } as File
  const applied: [number, File, LocalSubtitles][] = [], listened: number[][] = []
  const pause = t.mock.fn()
  const downloads: { blob: Blob; filename: string }[] = []
  // Control both settlement and late worker callbacks independently of the abort signal.
  const runs: { args: Parameters<typeof runSpeech>; result: PromiseWithResolvers<void> }[] = []
  const simulate: typeof runSpeech = (...args) => {
    const result = Promise.withResolvers<void>()
    runs.push({ args, result })
    return result.promise
  }
  const row = compileHostComponent(new URL('../../preview/SpeechBackupRow.vue', import.meta.url), {
    vue, '../src/topics': { topicTime }, './speechTranscript': transcript,
  })
  const component = compileHostComponent(new URL('../../preview/LocalSpeechPanel.vue', import.meta.url), {
    vue: { ...vue, vModelSelect: {}, vModelText: {} },
    '../src/topics': { parseTopicTime, topicTime },
    '../src/useMp4Export': { downloadBlob: (blob: Blob, filename: string) => downloads.push({ blob, filename }) },
    './speechTranscript': transcript, './localSpeech': { runSpeech: simulate }, './local-speech.css': {},
    './SpeechBackupRow.vue': row,
    './useSpeechBackup': { useSpeechBackup: (...args: Parameters<typeof useSpeechBackup>) =>
      useSpeechBackup(args[0], args[1], args[2], access) },
  })
  const props = { source: 7, file, durationMs: 73470, locale: 'en', position: 0, busy: false, playing: false,
    onApply: (source: number, video: File, result: LocalSubtitles) => applied.push([source, video, result]),
    onListen: (...args: number[]) => listened.push(args), onPause: pause }
  async function render(patch: Partial<typeof props> = {}) {
    Object.assign(props, patch)
    hostRenderer.render(vue.h(component, { ...props, key: props.source }), root)
    await flushHost()
  }
  t.after(() => hostRenderer.render(null, root))
  const nodes = () => allHostNodes(root)
  const find = (id: string) => nodes().find(n => n.props.id === 'speech-' + id)
  const line = (id: number) => nodes().find(n => n.props['data-speech-line'] === id)!
  const edit = async (id: number, value: string) => {
    line(id).props.onInput({ target: { value } })
    await flushHost()
  }
  async function click(id: string) {
    const button = find(id) ?? nodes().find(n => n.type === 'button' && hostText(n).trim() === id)
    assert.ok(button && !button.props.disabled, 'Expected enabled button ' + id)
    button.props.onClick()
    await flushHost()
  }
  async function start(id = 'start') {
    const index = runs.length
    await click(id)
    assert.equal(runs.length, index + 1)
    const { args: [video, chosen, language, windows, offset, signal, progress, commit], result } = runs[index]!
    assert.equal(video, props.file)
    assert.equal(chosen, model)
    return { language, windows, offset, signal, progress, commit, ...result }
  }
  await render()
  await click('open')
  assert.equal(find('start')!.props.disabled, true)
  find('model-file')!.props.onChange({ currentTarget: { files: { item: () => model }, value: model.name } })
  await flushHost()
  const completed = () => find('status')!.props['data-completed']
  return { file, model, applied, listened, pause, downloads, nodes, render, find, line, edit, click, start, completed }
}

test('a trial keeps source times and edits when continuing through the remaining windows', async t => {
  const ui = await mount(t)
  ui.find('from')!.props['onUpdate:modelValue']('00:03')
  await flushHost()
  const trial = await ui.start('sample')
  assert.equal(trial.language, 'en')
  assert.equal(trial.offset, 0)
  assert.deepEqual(trial.windows, [{ startMs: 3000, endMs: 33000 }])
  trial.commit([cue(1, 3500, 'price 15')])
  trial.resolve()
  await flushHost()
  assert.equal(ui.completed(), 1)
  assert.equal(ui.find('status')!.props['data-total'], 3)
  assert.equal(ui.find('language')!.props.disabled, true)
  assert.equal(ui.find('sample'), undefined)
  await ui.edit(1, 'price 50')
  const rest = await ui.start()
  assert.deepEqual(rest.windows, [{ startMs: 33000, endMs: 63000 }, { startMs: 63000, endMs: 73470 }])
  assert.equal(rest.offset, 1)
  rest.commit([])
  rest.commit([cue(2, 64500, 'ending')])
  rest.resolve()
  await flushHost()
  assert.equal(ui.completed(), 3)
  assert.equal(ui.find('start'), undefined)
  assert.equal(ui.line(1).props.value, 'price 50')
  await ui.click('download')
  assert.equal(ui.applied.length, 0)
  const { blob, filename } = ui.downloads[0]!
  const text = await blob.text()
  const cues = [cue(1, 3500, 'price 50'), cue(2, 64500, 'ending')]
  assert.deepEqual(parseLocalSrt(text), cues)
  await ui.click('apply')
  assert.equal(ui.applied[0]![1], ui.file)
  assert.deepEqual(ui.applied, [[7, ui.file, { text, filename, cues }]])
})

test('stop and immediate retry ignore late progress, chunks, rejection and cleanup from the old run', async t => {
  const ui = await mount(t)
  const old = await ui.start()
  old.commit([cue(1, 0, 'keep')])
  await ui.click('stop')
  assert.ok(old.signal.aborted)
  const next = await ui.start()
  assert.equal(next.offset, 1)
  assert.deepEqual(next.windows, old.windows.slice(1))
  next.progress('listen')
  old.progress('load')
  old.commit([cue(2, 30000, 'stale')])
  old.reject(new Error('TIMEOUT'))
  await flushHost()
  assert.match(hostText(ui.find('status')!), /Transcribing/)
  assert.equal(ui.find('error'), undefined)
  assert.equal(ui.completed(), 1)
  assert.ok(ui.find('stop'))
  await ui.render({ busy: true })
  assert.ok(next.signal.aborted)
  next.commit([cue(2, 30000, 'late')])
  next.resolve()
  await flushHost()
  assert.equal(ui.completed(), 1)
  assert.equal(ui.find('start')!.props.disabled, true)
  assert.equal(ui.find('apply')!.props.disabled, true)
  assert.equal(ui.line(1).props.value, 'keep')
  assert.equal(ui.line(2), undefined)
})

test('review seeks to the exact source cue and offers pause only during playback', async t => {
  const ui = await mount(t)
  const trial = await ui.start('sample')
  trial.commit([cue(1, 0, 'intro'), cue(2, 4500, 'second line')])
  trial.resolve()
  await flushHost()
  assert.equal(ui.find('pause'), undefined)
  ui.nodes().find(n => n.props['data-speech-seek'] === 2)!.props.onClick()
  assert.deepEqual(ui.listened, [[7, 4500, 5750]])
  await ui.render({ playing: true })
  await ui.click('pause')
  assert.equal(ui.pause.mock.callCount(), 1)
  await ui.render({ playing: false })
  assert.equal(ui.find('pause'), undefined)
  assert.equal(ui.applied.length, 0)
})

test('retry after timeout skips silent chunks and keeps the cue offset independent of progress', async t => {
  const ui = await mount(t)
  const first = await ui.start()
  first.commit([])
  first.reject(new Error('TIMEOUT'))
  await flushHost()
  assert.equal(ui.completed(), 1)
  assert.match(hostText(ui.find('error')!), /retry/i)
  assert.equal(ui.find('apply'), undefined)
  const retry = await ui.start()
  assert.equal(ui.find('error'), undefined)
  assert.equal(retry.offset, 0)
  assert.deepEqual(retry.windows, first.windows.slice(1))
  retry.commit([])
  retry.commit([])
  retry.resolve()
  await flushHost()
  assert.equal(ui.completed(), 3)
  assert.equal(ui.find('download'), undefined)
  assert.equal(ui.find('apply'), undefined)
  assert.ok(ui.nodes().some(n => n.type === 'p' && /No speech recognized/.test(hostText(n))))
})

test('invalid time ranges and wrong-sized models cannot start either mode', async t => {
  const ui = await mount(t)
  ui.find('to')!.props['onUpdate:modelValue']('01:13.471')
  await flushHost()
  assert.equal(ui.find('start')!.props.disabled, true)
  assert.equal(ui.find('sample'), undefined)
  ui.find('to')!.props['onUpdate:modelValue']('01:13.470')
  const wrong = new File(['truncated'], transcript.speechModel.name)
  ui.find('model-file')!.props.onChange({ currentTarget: { files: { item: () => wrong }, value: wrong.name } })
  await flushHost()
  assert.match(hostText(ui.find('error')!), /verification/)
  assert.equal(ui.find('start')!.props.disabled, true)
  assert.equal(ui.find('sample')!.props.disabled, true)
})

test('a failed chunk leaves explicitly partial actions and validates corrections before applying', async t => {
  const ui = await mount(t)
  const task = await ui.start()
  task.commit([cue(1, 100, 'intro'), cue(2, 4000, 'remove me')])
  task.reject(new Error('INFERENCE'))
  await flushHost()
  assert.match(hostText(ui.find('error')!), /Earlier chunks/)
  assert.match(hostText(ui.find('apply')!), /completed part only/i)
  assert.match(hostText(ui.find('download')!), /partial/i)
  await ui.edit(2, '')
  await ui.edit(1, '00:00:01,000 --> 00:00:02,000')
  await ui.click('apply')
  assert.equal(ui.applied.length, 0)
  assert.match(hostText(ui.find('error')!), /timecode/)
  await ui.edit(1, 'corrected')
  assert.equal(ui.find('error'), undefined)
  await ui.click('download')
  assert.equal(ui.applied.length, 0)
  assert.equal(ui.completed(), 1)
  const cues = [cue(1, 100, 'corrected')]
  assert.deepEqual(parseLocalSrt(await ui.downloads[0]!.blob.text()), cues)
  await ui.click('apply')
  assert.deepEqual(ui.applied[0]![2].cues, cues)
})

test('changing settings needs confirmation and only discard clears corrections and progress', async t => {
  const ui = await mount(t)
  const task = await ui.start('sample')
  task.commit([cue(1, 0, 'old')])
  task.resolve()
  await flushHost()
  await ui.edit(1, 'edited')
  await ui.click('Change settings')
  assert.equal(ui.find('apply'), undefined)
  await ui.click('Cancel')
  assert.equal(ui.line(1).props.value, 'edited')
  assert.equal(ui.completed(), 1)
  await ui.click('Change settings')
  await ui.click('discard')
  assert.equal(ui.completed(), 0)
  assert.equal(ui.line(1), undefined)
  assert.equal(ui.find('from')!.props.disabled, false)
  const fresh = await ui.start()
  assert.equal(fresh.offset, 0)
  assert.equal(fresh.windows[0]!.startMs, 0)
  await ui.render({ source: 8, file: new File(['other'], 'other.mp4') })
  assert.ok(fresh.signal.aborted)
  fresh.commit([cue(1, 0, 'wrong source')])
  fresh.resolve()
  await ui.click('open')
  assert.equal(ui.completed(), 0)
  assert.equal(ui.find('apply'), undefined)
  assert.equal(ui.find('start')!.props.disabled, true)
})

function memoryStore() {
  const saved = new Map<string, string>()
  const access: typeof accessSpeechBackup = async (key, change) => {
    if (change) {
      if (change.expected !== saved.get(key)) throw new Error('CONFLICT')
      if (change.next === undefined) saved.delete(key)
      else saved.set(key, change.next)
    }
    return saved.get(key)
  }
  return { saved, access }
}

async function settle() {
  await new Promise<void>(resolve => setImmediate(resolve))
  await flushHost()
}

test('saving is opt-in and recovery keeps the same window boundaries, silent chunks, edits and cleared rows', async t => {
  const { access, saved } = memoryStore()
  const ui = await mount(t, access)
  ui.find('from')!.props['onUpdate:modelValue']('00:08')
  ui.find('language')!.props['onUpdate:modelValue']('zh')
  const first = await ui.start()
  first.commit([cue(1, 8300, 'wrong'), cue(2, 11000, 'clear')])
  first.commit([])
  await ui.click('stop')
  assert.equal(saved.size, 0)
  await ui.click('backup')
  await settle()
  await ui.edit(1, 'Reranker 50')
  await ui.edit(2, '')
  await settle()
  assert.equal(saved.size, 1)
  assert.doesNotMatch(Array.from(saved.values())[0]!, /example.mp4|wrong/)
  const fresh = await mount(t, access)
  await fresh.click('backup')
  await settle()
  assert.equal(fresh.completed(), 0)
  assert.equal(fresh.find('start')!.props.disabled, true)
  await fresh.click('restore')
  assert.equal(fresh.completed(), 2)
  assert.equal(fresh.line(1).props.value, 'Reranker 50')
  assert.equal(fresh.line(2).props.value, '')
  const rest = await fresh.start()
  assert.equal(rest.language, 'zh')
  assert.equal(rest.offset, 2)
  assert.deepEqual(rest.windows, [{ startMs: 68000, endMs: 73470 }])
  rest.commit([cue(3, 68800, 'end')])
  rest.resolve()
  await settle()
  await fresh.click('remove')
  await fresh.click('Cancel')
  assert.equal(saved.size, 1)
  await fresh.click('remove')
  await fresh.click('delete')
  assert.equal(saved.size, 0)
  assert.equal(fresh.completed(), 3)
  await fresh.click('apply')
  assert.deepEqual(fresh.applied[0]![2].cues, [cue(1, 8300, 'Reranker 50'), cue(2, 68800, 'end')])
})

test('a stale tab cannot replace or delete a newer transcript, even on reset or retry', async t => {
  const { access, saved } = memoryStore()
  const first = await mount(t, access), second = await mount(t, access)
  await first.click('backup')
  await second.click('backup')
  await settle()
  const start = await first.start('sample')
  start.commit([cue(1, 1200, 'original')])
  start.resolve()
  await settle()
  const late = await second.start('sample')
  late.commit([cue(1, 2000, 'stale')])
  late.resolve()
  await settle()
  assert.equal(second.find('backup-state')!.props['data-state'], 'conflict')
  assert.equal(second.line(1).props.value, 'stale')
  await second.click('backup')
  await settle()
  assert.equal(second.find('restore'), undefined)
  await second.click('remove')
  await first.edit(1, 'current')
  await settle()
  await second.click('delete')
  assert.equal(second.find('backup-state')!.props['data-state'], 'conflict')
  await second.click('Change settings')
  await second.click('discard')
  assert.match([...saved.values()][0]!, /current/)
})

test('storage failure does not block transcription, SRT backup or applying the current lines', async t => {
  const ui = await mount(t, async (_, change) => {
    if (change) throw new Error('storage full')
    return undefined
  })
  await ui.click('backup')
  await settle()
  const run = await ui.start()
  run.commit([cue(1, 1300, 'keep')])
  run.commit([])
  run.commit([])
  run.resolve()
  await settle()
  assert.equal(ui.find('backup-state')!.props['data-state'], 'failed')
  await ui.click('download')
  assert.equal(ui.downloads.length, 1)
  await ui.click('apply')
  assert.equal(ui.applied[0]![2].cues[0]!.text, 'keep')
})

test('stopping a slow lookup or switching videos ignores late reads', async t => {
  const pending = Promise.withResolvers<string | undefined>()
  const ui = await mount(t, () => pending.promise)
  await ui.click('backup')
  await settle()
  assert.equal(ui.find('start')!.props.disabled, true)
  await ui.click('Cancel')
  assert.equal(ui.find('start')!.props.disabled, false)
  await ui.click('backup')
  await settle()
  await ui.render({ source: 9, file: new File(['another'], 'example.mp4') })
  pending.resolve('corrupt')
  await ui.click('open')
  await settle()
  assert.equal(ui.find('backup-state')!.props['data-state'], 'off')
  assert.equal(ui.completed(), 0)
})

test('corrections arriving during a write are saved before reporting success', async t => {
  const wait = Promise.withResolvers<void>(), { access, saved } = memoryStore()
  const ui = await mount(t, async (key, change) => {
    if (change) await wait.promise
    return access(key, change)
  })
  await ui.click('backup')
  await settle()
  const run = await ui.start('sample')
  run.commit([cue(1, 1250, 'first')])
  run.resolve()
  await settle()
  await ui.edit(1, 'interim')
  await ui.edit(1, 'last write')
  assert.equal(ui.find('backup-state')!.props['data-state'], 'saving')
  wait.resolve()
  await settle()
  assert.equal(ui.find('backup-state')!.props['data-state'], 'saved')
  assert.match([...saved.values()][0]!, /last write/)
})

test('retry saves the new edits after a transient error and reset never overwrites another session', async t => {
  let fail = false
  const { access, saved } = memoryStore()
  const ui = await mount(t, async (key, change) => {
    if (change && fail) throw new Error('storage full')
    return access(key, change)
  })
  await ui.click('backup')
  await settle()
  const run = await ui.start('sample')
  run.commit([cue(1, 1100, 'first')])
  run.resolve()
  await settle()
  fail = true
  await ui.edit(1, 'corrected')
  assert.equal(ui.find('backup-state')!.props['data-state'], 'failed')
  fail = false
  await ui.click('backup')
  await settle()
  assert.equal(ui.find('backup-state')!.props['data-state'], 'saved')
  assert.match([...saved.values()][0]!, /corrected/)
  await ui.click('Change settings')
  await ui.click('discard')
  await ui.click('backup')
  await settle()
  assert.equal(ui.find('backup-state')!.props['data-state'], 'found')
  assert.ok(ui.find('restore'))
})
