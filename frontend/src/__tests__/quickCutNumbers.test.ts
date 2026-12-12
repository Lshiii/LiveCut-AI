import assert from 'node:assert/strict'
import test from 'node:test'
import { suggestQuickCut } from '../../preview/quickCut.ts'

function search(brief: string, lines: string[], seconds = 30) {
  const cues = lines.map((text, i) => ({ id: i + 1, start_ms: i * 2000, end_ms: i * 2000 + 2000, text }))
  return suggestQuickCut(cues, lines.length * 2000, brief, seconds)!.topics[0]!
}

function missed(brief: string, ...lines: string[]) {
  const result = search(brief, lines)
  assert.deepEqual(result.choices, [], brief)
  assert.equal(result.tooShort, false, brief)
  assert.deepEqual(result.related, [], brief)
}

test('a numeric topic requires the complete written value, not a substring or scattered digits', () => {
  for (const near of ['1154.9', '154.91', '1,154.9', '154.90', '154件再加9件', 'A154.9B']) {
    missed('154.9', near)
  }
  missed('154.9', '库存154', '还有9个')
  for (const part of ['9', '154', '4.9', '154.9']) missed(part, '１１５４．９')
  for (const part of ['3', '68']) missed(part, '3.68升')
  const [hit] = search('１５４．９', ['标价1154.9元。', '折后154.9元。']).choices
  assert.equal(hit!.evidence.id, 2)
  assert.deepEqual(hit!.terms, ['154.9'])
  assert.equal(search('154.9', ['１５４．９'], 1).tooShort, true)
})

test('units can be written in either script, but must be explicit when requested', () => {
  for (const [query, caption] of [
    ['3.68', '3.68L'], ['３．６８Ｌ', '3.68 升'], ['500毫升', '500 mL'], ['12斤', '12 斤'],
    ['500ml', '５００ＭＬ'], ['2kg', '2公斤'], ['154.9元', '￥154.9'], ['$19.99', '19.99 USD'],
  ] as const) assert.equal(search(query, [caption]).choices.length, 1, query)
  missed('3.68L', '3.68元', '3.68')
  missed('500ml', '500升', '1500ml', '500')
  missed('19.99元', '$19.99')
  missed('154.9元', '154.9')
})

test('every requested number must belong to the same sentence as the subject of a compound topic', () => {
  missed('柠檬茶 154.9', '柠檬茶1154.9元。', '咖啡154.9元。')
  missed('柠檬茶到手价154.9', '咖啡到手价154.9。')
  missed('柠檬茶 154.9 3.68L', '柠檬茶1154.9元，3.68升。')
  missed('154.9 3.68 2', '1154.9', '3.68升共2瓶')
  missed('154.9 3.68', '售价154.9。', '另一款为3.68。')
  missed('154.9 2瓶', '售价154.9，12瓶')
  const lines = ['柠檬茶1154.9元。', '柠檬茶容量3.68升，', '折后154.9元。']
  const [hit] = search('柠檬茶 154.9元 3.68L', lines).choices
  assert.equal(hit!.evidence.id, 3)
  assert.deepEqual(hit!.terms, ['柠檬', '檬茶', '154.9元', '3.68升'])
  assert.ok(hit!.first <= 2 && hit!.last === 3)
})

test('clip count and editing duration are optional instructions, unlike model names and amounts', () => {
  for (const query of ['剪出1–2个片段讲解水彩', '保留30秒水彩', '剪成2段水彩', '保留2个30秒片段讲解水彩']) {
    assert.equal(search(query, ['水彩。']).choices.length, 1, query)
  }
  for (const query of ['Make 2 clips about CS50', 'Keep 2 30-second clips about CS50', 'CS50']) {
    const [hit] = search(query, ['CS500.', 'Welcome to cs50.']).choices
    assert.equal(hit!.evidence.id, 2, query)
    assert.deepEqual(hit!.terms, ['cs50'])
  }
  const [price] = search('Keep 1-2 clips about coffee $19.99', ['Coffee $119.99.', 'Coffee $19.99.']).choices
  assert.equal(price!.evidence.id, 2)
  missed('50', 'CS50')
  missed('CS50', 'CS500')
  missed('Qwen3 embedding', 'Qwen2 embedding.')
  missed('CS50 19.99', 'CS50 119.99')
})

test('a price beyond the term limit cannot silently become an unconstrained text search', () => {
  const terms = Array.from({ length: 50 }, (_, i) => 'word' + String.fromCharCode(97 + Math.floor(i / 26), 97 + i % 26)).join(' ')
  missed(terms + ' 154.9', terms + ' 1154.9')
})
