import assert from 'node:assert/strict'
import test from 'node:test'
import { defineComponent, h, ref, shallowRef } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import * as cutJoins from '../../preview/cutJoins.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { topicTime } from '../topics.ts'
import * as localCut from '../../preview/localCut.ts'
import * as localMediaPair from '../../preview/localMediaPair.ts'
import { localVideoMime } from '../localVideo.ts'
import { manualCutParts } from '../../preview/manualCut.ts'
import { useLocalOtioImport } from '../../preview/useLocalOtioImport.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

class ControlledPreview extends SequencePreview {
  constructor(changed: ConstructorParameters<typeof SequencePreview>[0]) {
    super(changed, { setTimeout: () => 1, clearTimeout: () => {} })
  }
}

const cutTimeline = defineComponent({
  props: { positionMs: Number },
  emits: ['seek'],
  setup(props, { emit }) {
    return () => h('button', {
      'data-cut-position': props.positionMs,
      onClick: () => emit('seek', 4500),
    }, 'Seek cut by test')
  },
})
const emptyPanel = defineComponent({ render: () => null })
const component = compileHostComponent(new URL('../../preview/LocalCutApp.vue', import.meta.url), {
  '../src/CutScrubber.vue': { default: cutTimeline, __esModule: true },
  '../src/editTimeline': editTimeline,
  '../src/sequencePreview': { SequencePreview: ControlledPreview },
  '../src/topics': { topicTime },
  './LocalDraftPanel.vue': { default: emptyPanel, __esModule: true },
  './LocalChatCut.vue': { default: emptyPanel, __esModule: true },
  './LocalProofPanel.vue': { default: emptyPanel, __esModule: true },
  './LocalSpeechPanel.vue': { default: emptyPanel, __esModule: true },
  './LocalManualRanges.vue': { default: emptyPanel, __esModule: true },
  './LocalJoinReview.vue': { default: emptyPanel, __esModule: true }, './cutJoins': cutJoins,
  './LocalOfflinePanel.vue': { default: emptyPanel, __esModule: true },
  './LocalOtioPanel.vue': { default: emptyPanel, __esModule: true },
  './demoOtio': {},
  './localCut': localCut,
  './localMediaPair': localMediaPair,
  './localDemoTransfer': { readCs50Timeline: () => null, readLocalDemoTransfer: () => null },
  '../src/localMp4': { maxLocalMp4Ms: 180_000 },
  '../src/localVideo': { localVideoMime },
  './manualCut': { manualCutParts },
  './useLocalOtioImport': { useLocalOtioImport },
  './useLocalBrowserDraft': {
    useLocalBrowserDraft: () => ({
      pending: shallowRef(null), reading: ref(false), feedback: shallowRef(null), progress: ref(0),
      cancel: () => {},
    }),
  },
  '../src/useMp4Export': {
    useMp4Export: () => ({ supported: false, progress: ref(null), stopping: ref(false), feedback: ref(null), cancel: () => {} }),
  },
  './preview.css': {},
  './local-cut.css': {},
})

test('local source navigation leaves the edited playback cursor independent', async t => {
  const browserGlobals = {
    window: { setTimeout, clearTimeout, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {} },
    location: { href: 'http://test/local.html?lang=en' },
    HTMLMediaElement: { HAVE_CURRENT_DATA: 2 },
    document: {
      documentElement: {},
      createElement: () => {
        const listeners = new Map<string, () => void>()
        return {
          src: '', duration: 25, videoHeight: 180, videoWidth: 320, readyState: 2,
          addEventListener: (name: string, listener: () => void) => listeners.set(name, listener),
          removeEventListener: (name: string) => listeners.delete(name),
          removeAttribute() { this.src = '' },
          load() { if (this.src) queueMicrotask(() => listeners.get('loadeddata')?.()) },
        }
      },
    },
  }
  for (const [key, value] of Object.entries(browserGlobals)) {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { value, configurable: true })
    t.after(() => descriptor ? Object.defineProperty(globalThis, key, descriptor) : Reflect.deleteProperty(globalThis, key))
  }
  const root = hostNode('root')
  const nodes = () => allHostNodes(root)
  const input = (id: string) => nodes().find(node => node.props.id === id)!
  const button = (label: string) => nodes().find(node => node.type === 'button' && hostText(node).trim() === label)!
  const cue = (number: number) => nodes().find(node => node.props['aria-label'] === 'Keep subtitle ' + number)!
  const cutMs = () => button('Seek cut by test').props['data-cut-position']
  const sourceVideo = () => nodes().find(node => node.type === 'video')!
  const choose = (id: string, file: File) => input(id).props.onChange({ currentTarget: { files: { item: () => file }, value: file.name } })

  try {
    hostRenderer.render(h(component), root)
    await choose('local-video', new File(['first source'], 'source.mp4', { type: 'video/mp4' }))
    await flushHost()
    const video = sourceVideo()
    Object.assign(video, {
      duration: 25, videoHeight: 180, videoWidth: 320, load: () => {},
      getAttribute: (name: string) => video.props[name],
      removeAttribute: (name: string) => { delete video.props[name] },
    })
    const mediaEvent = (type: string) => video.props['on' + type[0]!.toUpperCase() + type.slice(1)]({ currentTarget: video, type })
    mediaEvent('loadedmetadata')
    await choose('local-subtitles', new File([
      '1\n00:00:04,500 --> 00:00:08,500\nFirst\n\n2\n00:00:13,500 --> 00:00:18,500\nLater\n',
    ], 'test.srt'))
    await flushHost()
    cue(1).props.onChange({ currentTarget: { checked: true } })
    cue(2).props.onChange({ currentTarget: { checked: true } })
    await flushHost()
    const later = nodes().find(node => node.type === 'button' && node.props.class === 'preview-line-text' && hostText(node).includes('Later'))!
    later.props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 13.5)
    assert.equal(cutMs(), 0)
    button('Preview cut').props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 4.5)
    video.currentTime = 5.25
    mediaEvent('timeupdate')
    await flushHost()
    button('Pause cut').props.onClick()
    later.props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 13.5)
    assert.equal(cutMs(), 750)
    await button('Play source').props.onClick()
    video.currentTime = 16.25
    mediaEvent('timeupdate')
    await flushHost()
    assert.equal(cutMs(), 750)
    button('Preview cut').props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 5.25)
    button('Seek cut by test').props.onClick()
    await flushHost()
    assert.equal(cutMs(), 4500)
    assert.equal(video.currentTime, 14)
    button('Preview cut').props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 14)
    video.currentTime = 18.5
    mediaEvent('timeupdate')
    await flushHost()
    assert.equal(cutMs(), 9000)
    button('Preview cut').props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 4.5)
    cue(1).props.onChange({ currentTarget: { checked: false } })
    await flushHost()
    assert.equal(cutMs(), 0)
    button('Preview cut').props.onClick()
    await flushHost()
    assert.equal(video.currentTime, 13.5)

    button('Pause cut').props.onClick()
    await flushHost()
    const playNormally = video.play
    let finishStartingCut!: () => void
    video.play = () => {
      video.paused = false
      return new Promise<void>(resolve => { finishStartingCut = resolve })
    }
    button('Preview cut').props.onClick()
    await flushHost()
    video.play = playNormally
    await button('Play source').props.onClick()
    assert.equal(video.paused, false)
    finishStartingCut()
    await flushHost()
    assert.equal(video.paused, false, 'A late cut start must not pause the newly authorized source play.')
  } finally { hostRenderer.render(null, root) }
})
