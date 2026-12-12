import assert from 'node:assert/strict'
import test from 'node:test'
import type { LocalCue } from '../../preview/localCut.ts'
import { soundAlikes, soundAlikeTopics, soundAlikeTopicsAsync } from '../../preview/soundAlikes.ts'

function cues(...texts: string[]): LocalCue[] {
  return texts.map((text, id) => ({ id, text, start_ms: id * 1000, end_ms: (id + 1) * 1000 }))
}

test('suggestions are exact source substrings, preserving spelling and leaving all cue data alone', () => {
  const source = cues('上架玉米配鸭油，玉米配鸭油。', '玉米胚芽油', '玉米配鴨油和玉米配鸭油')
  const before = structuredClone(source)
  assert.deepEqual(soundAlikes(source, '玉米胚芽油'), [
    { word: '玉米配鸭油', count: 3 }, { word: '玉米配鴨油', count: 1 },
  ])
  assert.deepEqual(source, before)
})

test('whole syllables cannot merge, span separators, or continue in the next cue', () => {
  // xin/an and xi/nan would collide if romanized without syllable boundaries.
  const source = cues('西南 心安 心 安 欣，安 信\n安 新a安 新1安 信', '安', '🙂欣安')
  assert.deepEqual(soundAlikes(source, '心安'), [{ word: '欣安', count: 1 }])
  assert.deepEqual(soundAlikes(cues('吕布'), '路布'), [])
})

test('uses dictionary phrase readings while allowing polyphonic surnames and traditional forms', () => {
  const source = cues('中庆，崇庆，重慶', '银杏，银航，銀行', '山甜方，曾明，音樂')
  assert.deepEqual(soundAlikes(source, '重庆'), [{ word: '崇庆', count: 1 }, { word: '重慶', count: 1 }])
  assert.deepEqual(soundAlikes(source, '银行'), [{ word: '银航', count: 1 }, { word: '銀行', count: 1 }])
  assert.deepEqual(soundAlikes(source, '单田芳'), [{ word: '山甜方', count: 1 }])
  assert.deepEqual(soundAlikes(source, '增明'), [{ word: '曾明', count: 1 }])
  assert.deepEqual(soundAlikes(source, '音乐'), [{ word: '音樂', count: 1 }])
})

test('ranks by occurrence count then source order, and returns at most three distinct alternatives', () => {
  const source = cues('章三，张三，丈散，掌伞，账三，仗伞', '掌伞，账三，账三，仗伞')
  assert.deepEqual(soundAlikes(source, '张三'), [
    { word: '账三', count: 3 }, { word: '掌伞', count: 2 }, { word: '仗伞', count: 2 },
  ])
  assert.deepEqual(soundAlikes(cues('饰饰饰', '饰饰饰饰'), '试试'), [{ word: '饰饰', count: 3 }])
  assert.deepEqual(soundAlikes(cues('饰事市'), '试试'), [{ word: '饰事', count: 1 }, { word: '事市', count: 1 }])
})

test('a fingerprint collision never merges literal spellings or counts the original', () => {
  // These two spellings share a base-31 fingerprint.
  const source = cues('世时，仕仕，世时')
  assert.deepEqual(soundAlikes(source, '试试'), [{ word: '世时', count: 2 }, { word: '仕仕', count: 1 }])
  assert.deepEqual(soundAlikes(source, '仕仕'), [{ word: '世时', count: 2 }])
})

test('accepts 2–12 Han characters, retaining original UTF-16 offsets even for rare name characters', () => {
  const source = cues('𠅤安'.repeat(6))
  assert.deepEqual(soundAlikes(source, '西安'.repeat(6)), [{ word: '𠅤安'.repeat(6), count: 1 }])
  assert.deepEqual(soundAlikes(source, ' 西安 '), [{ word: '𠅤安', count: 6 }])
  for (const term of ['', ' ', '西', '西安'.repeat(6) + '西', '西 安', '西-安', 'xian', '西安2', '📌西安']) {
    assert.deepEqual(soundAlikes(source, term), [])
  }
  assert.deepEqual(soundAlikes(cues('𠮷安'), '𠮷安'), [])
})

test('batched queries preserve input positions, even for missing, invalid and duplicate topics', () => {
  const source = cues('鱼米，晓密，余米，晓密，玉米，雨米')
  const terms = ['玉米', '', '不存在', '小米', '玉米']
  const results = soundAlikeTopics(source, terms)
  assert.deepEqual(results, terms.map(term => soundAlikes(source, term)))
  assert.deepEqual(results[3], [{ word: '晓密', count: 2 }])
  assert.deepEqual(soundAlikeTopics([], terms), [[], [], [], [], []])
  assert.deepEqual(soundAlikeTopics(source, []), [])
})

test('UI batches preserve partial matches across checkpoints, including a single oversized cue', async () => {
  const source = cues('。'.repeat(1023) + '𠅤安' + '晓密'.repeat(3000), '晓密', '玉米配鸭油')
  const terms = ['西安', '玉米胚芽油', '', '小米']
  const result = await soundAlikeTopicsAsync(source, terms)
  assert.deepEqual(result, soundAlikeTopics(source, terms))
  assert.deepEqual(result[0], [{ word: '𠅤安', count: 1 }])
  assert.deepEqual(result[3], [{ word: '晓密', count: 3001 }])
})

test('UI cancellation avoids reading stale cues and discards partial counts mid-cue', async () => {
  const terms = ['西安', '小米']
  const stale = { ...cues('old')[0]!, get text(): string { throw Error('read stale cue') } }
  assert.deepEqual(await soundAlikeTopicsAsync([stale], terms, () => false), [[], []])
  let checks = 0
  const source = [...cues('晓密'.repeat(3000)), stale]
  assert.deepEqual(await soundAlikeTopicsAsync(source, terms, () => ++checks < 2), [[], []])
  assert.equal(checks, 2)
})
