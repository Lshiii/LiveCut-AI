import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import type { DemoLineId } from '../../preview/demoFixture.ts'
import { previewShareUrl, readPreviewLocation, usePreviewLocation } from '../../preview/previewLocation.ts'
import { flushHost, hostNode, hostRenderer } from './support/vueHost.ts'

const root = 'https://lshiii.github.io/LiveCut-AI/'
const short = ['stale-while-refresh', 'background']
const complete = ['stale-while-refresh', 'same-schema', 'new-schema']

test('the trial defaults to the browser language and accepts explicit shared presets', () => {
  assert.deepEqual(readPreviewLocation(root, 'zh-TW'), { locale: 'zh-CN', caseId: 'short', lineIds: short })
  assert.deepEqual(readPreviewLocation(root, 'en-US'), { locale: 'en', caseId: 'short', lineIds: short })
  assert.deepEqual(readPreviewLocation(root + '?lang=en&case=complete', 'zh-CN'),
    { locale: 'en', caseId: 'complete', lineIds: complete })
  assert.deepEqual(readPreviewLocation(root + '?lang=zh-CN&case=short', 'en-GB'),
    { locale: 'zh-CN', caseId: 'short', lineIds: short })
  assert.deepEqual(readPreviewLocation(root + '?lang=unknown&case=unrecognized', 'zh-CN'),
    { locale: 'zh-CN', caseId: 'short', lineIds: short })
})

test('the share URL retains the deployment path, and a baseline selection needs no keep parameter', () => {
  const url = previewShareUrl(root + '?campaign=example#original', { locale: 'en', caseId: 'complete' })
  assert.equal(url, root + '?lang=en&case=complete')
  assert.deepEqual(readPreviewLocation(url, 'zh-CN'), { locale: 'en', caseId: 'complete', lineIds: complete })
  assert.equal(previewShareUrl(url, {
    locale: 'en', caseId: 'complete', lineIds: ['new-schema', 'stale-while-refresh', 'same-schema'],
  }), url)
})

test('custom keeps and an explicit empty selection round-trip in fixture order', () => {
  const incoming = root + '?lang=en&case=short&keep=new-schema,background,cache-hit&secret=private#irrelevant'
  const selected = readPreviewLocation(incoming, 'zh-CN')
  assert.deepEqual(selected.lineIds, ['cache-hit', 'background', 'new-schema'])
  const share = previewShareUrl(incoming, selected)
  assert.equal(share, root + '?lang=en&case=short&keep=cache-hit%2Cbackground%2Cnew-schema')
  assert.deepEqual(readPreviewLocation(share, 'zh-CN'), selected)

  const empty = root + '?lang=en&case=complete&keep='
  assert.deepEqual(readPreviewLocation(empty, 'en-US').lineIds, [])
  assert.equal(previewShareUrl(root, { locale: 'en', caseId: 'complete', lineIds: [] }), empty)
})

test('malformed IDs, repeated IDs or keep keys fall back to the selected preset', () => {
  for (const query of [
    'keep', 'keep=cache-hit,private', 'keep=cache-hit,cache-hit', 'keep=cache-hit,', 'keep=,',
    'keep=%20cache-hit', 'keep=%FF', 'keep=cache-hit%26private%3Dsecret',
    'keep=cache-hit&keep=background', 'keep=cache-hit&k%65ep=background', 'keep=&keep=',
  ]) {
    assert.deepEqual(readPreviewLocation(root + '?lang=en&case=complete&' + query, 'en').lineIds, complete, query)
  }
  const forged = 'private-value' as DemoLineId
  assert.equal(previewShareUrl(root, { locale: 'en', caseId: 'short', lineIds: ['cache-hit', forged] }),
    root + '?lang=en&case=short')
})

test('edit replaces history, switching locale keeps the cut, and navigation and reset restore selections', async () => {
  const host = hostNode('root')
  const operations: string[] = []
  let href = root + '?lang=en&case=short'
  const events = new EventTarget()
  const globals = {
    location: { get href() { return href } },
    history: {
      replaceState(_state: unknown, _title: string, url: string) { operations.push('replace'); href = url },
      pushState(_state: unknown, _title: string, url: string) { operations.push('push'); href = url },
    },
    window: events,
  }
  const oldGlobals = Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)] as const)
  for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { value, configurable: true })
  let state!: ReturnType<typeof usePreviewLocation>
  try {
    hostRenderer.render(h({ setup() { state = usePreviewLocation(); return () => null } }), host)
    await flushHost()
    assert.deepEqual(state.lineIds.value, short)
    const edited = new Set<DemoLineId>(['new-schema', 'cache-hit'])
    state.selectLines(edited)
    assert.equal(href, root + '?lang=en&case=short&keep=cache-hit%2Cnew-schema')
    assert.deepEqual(state.lineIds.value, ['cache-hit', 'new-schema'])
    state.selectCase('short')
    assert.deepEqual(operations, ['replace'])

    const kept = state.lineIds.value
    state.selectLocale('zh-CN')
    assert.equal(state.lineIds.value, kept)
    const translated = href
    assert.equal(translated, root + '?lang=zh-CN&case=short&keep=cache-hit%2Cnew-schema')
    state.selectCase('complete')
    assert.deepEqual(state.lineIds.value, complete)
    state.selectLines(new Set())
    const empty = href
    assert.equal(empty, root + '?lang=zh-CN&case=complete&keep=')
    assert.deepEqual(state.lineIds.value, [])

    href = translated
    events.dispatchEvent(new Event('popstate'))
    assert.deepEqual(state.lineIds.value, ['cache-hit', 'new-schema'])
    state.resetCase()
    assert.equal(href, root + '?lang=zh-CN&case=short')
    assert.deepEqual(state.lineIds.value, short)
    href = empty
    events.dispatchEvent(new Event('popstate'))
    assert.equal(state.caseId.value, 'complete')
    assert.deepEqual(state.lineIds.value, [])
    state.resetCase()
    assert.equal(state.shareUrl.value, root + '?lang=zh-CN&case=short')
    assert.deepEqual(operations, ['replace', 'push', 'push', 'replace', 'replace', 'push'])
  } finally {
    hostRenderer.render(null, host)
    for (const [key, descriptor] of oldGlobals) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else Reflect.deleteProperty(globalThis, key)
    }
  }
})
