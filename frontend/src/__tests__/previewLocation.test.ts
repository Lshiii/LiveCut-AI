import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import type { DemoLineId } from '../../preview/demoFixture.ts'
import { previewShareUrl, readPreviewLocation, usePreviewLocation } from '../../preview/previewLocation.ts'
import { flushHost, hostNode, hostRenderer } from './support/vueHost.ts'

const root = 'https://lshiii.github.io/LiveCut-AI/'
const short = ['stale-while-refresh', 'background']
const complete = ['stale-while-refresh', 'same-schema', 'new-schema']
const agent = ['same-schema', 'new-schema']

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

test('the Agent replay shares exactly the two verified baseline cues and strips unrelated keys', () => {
  const incoming = root + '?lang=zh-CN&case=agent&keep=new-schema,same-schema&campaign=example#unrelated'
  const selection = { locale: 'zh-CN' as const, caseId: 'agent' as const, lineIds: agent }
  assert.deepEqual(readPreviewLocation(root + '?lang=zh-CN&case=agent', 'en'), selection)
  assert.deepEqual(readPreviewLocation(incoming, 'en'), selection)
  assert.equal(previewShareUrl(incoming, selection), root + '?lang=zh-CN&case=agent')
  for (const keep of ['keep=new-schema,bad-id', 'keep=new-schema,new-schema', 'keep=new-schema&keep=cache-hit']) {
    assert.deepEqual(readPreviewLocation(root + '?lang=zh-CN&case=agent&' + keep, 'en'), selection)
  }
})

test('explicit Agent replay edits and OCR selections remain shareable independently of the verified baseline', () => {
  const edited = root + '?lang=en&case=agent&keep=new-schema,cache-hit&unrelated=value#fragment'
  const selection = readPreviewLocation(edited, 'zh-CN')
  assert.deepEqual(selection, { locale: 'en', caseId: 'agent', lineIds: ['cache-hit', 'new-schema'] })
  const share = previewShareUrl(edited, selection)
  assert.equal(share, root + '?lang=en&case=agent&keep=cache-hit%2Cnew-schema')
  assert.deepEqual(readPreviewLocation(share, 'zh-CN'), selection)

  const empty = root + '?lang=en&case=agent&keep='
  assert.deepEqual(readPreviewLocation(empty, 'zh-CN').lineIds, [])
  assert.equal(previewShareUrl(root, { locale: 'en', caseId: 'agent', lineIds: [] }), empty)

  const ocr = root + '?lang=en&case=agent&mode=screen'
  const screen = readPreviewLocation(ocr, 'zh-CN')
  assert.deepEqual(screen, { locale: 'en', caseId: 'agent', screenMode: true, lineIds: [] })
  assert.equal(previewShareUrl(root, screen), ocr)
  const ocrSelection = readPreviewLocation(ocr + '&keep=same-schema&unrelated=value', 'zh-CN')
  assert.deepEqual(ocrSelection, { ...screen, lineIds: ['same-schema'] })
  assert.equal(previewShareUrl(root, ocrSelection), ocr + '&keep=same-schema')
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

test('a screen search edit shares only the supported mode and selected fixture interval', () => {
  const fresh = readPreviewLocation(root + '?mode=screen', 'en-US')
  assert.deepEqual(fresh, { locale: 'en', caseId: 'short', screenMode: true, lineIds: [] })
  assert.equal(previewShareUrl(root, fresh), root + '?lang=en&case=short&mode=screen')
  const incoming = root + '?lang=en&mode=screen&keep=same-schema&query=private#fragment'
  const selected = readPreviewLocation(incoming, 'zh-CN')
  assert.deepEqual(selected, {
    locale: 'en', caseId: 'short', screenMode: true, lineIds: ['same-schema'],
  })
  const share = previewShareUrl(incoming, selected)
  assert.equal(share, root + '?lang=en&case=short&mode=screen&keep=same-schema')
  assert.deepEqual(readPreviewLocation(share, 'zh-CN'), selected)
  for (const mode of ['screen&mode=screen', 'screen&mode=other', 'unknown', '']) {
    assert.deepEqual(readPreviewLocation(root + '?mode=' + mode, 'en'), {
      locale: 'en', caseId: 'short', lineIds: short,
    })
  }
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
    assert.deepEqual(readPreviewLocation(state.otherModeUrl.value, 'en-US').lineIds, short)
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

    href = root + '?lang=en&case=short&mode=screen&keep=same-schema'
    events.dispatchEvent(new Event('popstate'))
    assert.equal(state.screenMode.value, true)
    state.selectLocale('zh-CN')
    assert.equal(href, root + '?lang=zh-CN&case=short&mode=screen&keep=same-schema')
    state.selectCase('complete')
    assert.equal(href, root + '?lang=zh-CN&case=complete&mode=screen')
    assert.deepEqual(state.lineIds.value, [])
    state.resetCase()
    assert.equal(href, root + '?lang=zh-CN&case=short&mode=screen')
    state.selectLines(new Set(['same-schema']))
    assert.equal(href, root + '?lang=zh-CN&case=short&mode=screen&keep=same-schema')
    assert.equal(state.otherModeUrl.value, root + '?lang=zh-CN&case=short&keep=same-schema')

    href = root + '?lang=zh-CN&case=agent'
    events.dispatchEvent(new Event('popstate'))
    assert.equal(state.caseId.value, 'agent')
    assert.equal(state.screenMode.value, false)
    assert.deepEqual(state.lineIds.value, agent)
    state.selectLines(new Set(['new-schema']))
    assert.equal(href, root + '?lang=zh-CN&case=agent&keep=new-schema')
    state.resetCase()
    assert.equal(href, root + '?lang=zh-CN&case=agent')
    assert.deepEqual(state.lineIds.value, agent)

    href = state.otherModeUrl.value
    events.dispatchEvent(new Event('popstate'))
    assert.equal(href, root + '?lang=zh-CN&case=agent&mode=screen&keep=same-schema%2Cnew-schema')
    assert.equal(state.caseId.value, 'agent')
    assert.equal(state.screenMode.value, true)
    state.resetCase()
    assert.equal(href, root + '?lang=zh-CN&case=short&mode=screen')
    assert.deepEqual(state.lineIds.value, [])
  } finally {
    hostRenderer.render(null, host)
    for (const [key, descriptor] of oldGlobals) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else Reflect.deleteProperty(globalThis, key)
    }
  }
})
