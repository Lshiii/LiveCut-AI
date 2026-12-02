import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { demoLines } from '../../preview/demoFixture.ts'
import { demoScreenTextSourceSha256, searchDemoScreenText } from '../../preview/demoScreenText.ts'

test('the demo screen samples bind the exact public source video', async () => {
  const video = await readFile(new URL('../../preview/public/sample/lesson.mp4', import.meta.url))
  assert.equal(createHash('sha256').update(video).digest('hex'), demoScreenTextSourceSha256)
})

test('screen search matches every normalized query word and keeps multiple frames in source order', () => {
  const matches = searchDemoScreenText('  cURRENT\t\nsCheMa  ')
  assert.deepEqual(matches.map(hit => [hit.timestampMs, hit.lineId]), [
    [17_500, 'same-schema'], [22_500, 'new-schema'],
  ])
  assert.deepEqual(searchDemoScreenText('schema CURRENT current'), matches)
  assert.deepEqual(searchDemoScreenText('current schema gate'), [matches[0]])
  assert.deepEqual(searchDemoScreenText('current schema write'), [])
})

test('verified slide labels point inside their associated source cues', () => {
  const queries = [
    ['Get key', 2500, 'cache-hit'], ['Serve and refresh', 7500, 'stale-while-refresh'],
    ['UPDATE CACHE', 12_500, 'background'], ['Version gate', 17_500, 'same-schema'],
    ['Versions differ', 22_500, 'new-schema'],
  ] as const
  for (const [query, timestampMs, lineId] of queries) {
    const [hit] = searchDemoScreenText(query)
    assert.ok(hit)
    assert.deepEqual(searchDemoScreenText(query).map(value => [value.timestampMs, value.lineId]), [[timestampMs, lineId]])
    const cue = demoLines.find(line => line.id === hit.lineId)
    assert.ok(cue && cue.start_ms <= hit.timestampMs && hit.timestampMs < cue.end_ms)
  }
})

test('a caption-only phrase and invalid bounded queries have no screen match', () => {
  assert.ok(demoLines.some(line => line.text.en.includes('avoids blocking the request')))
  for (const query of ['avoids blocking the request', '', ' \n\t ', 'cache\u0000', 'x'.repeat(121), 'a b c d e f g h cache']) {
    assert.deepEqual(searchDemoScreenText(query), [])
  }
})
