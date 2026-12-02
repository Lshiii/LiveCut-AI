import assert from 'node:assert/strict'
import test from 'node:test'
import { hasVisualRangeDeclaration, visualRangeInstruction } from '../intentVisualRange.ts'

const brief = '保留展示浏览器背景从红色变成蓝色的讲解。'
const duration = 7411625

test('optional structured timestamps serialize to the existing worker directive with original-source precision', () => {
  assert.deepEqual(visualRangeInstruction(brief, null, 0), { instruction: brief, issue: null })
  assert.deepEqual(visualRangeInstruction(brief, { start: '89:35', end: '01:29:55.5' }, duration), {
    instruction: `${brief}\n画面核验范围：01:29:35.000 到 01:29:55.500`, issue: null,
  })
  assert.equal(visualRangeInstruction(brief, { start: '00:00', end: '02:03:31.625' }, duration).issue, null)
})

test('invalid, reversed, unreadable, out-of-bounds and overlong ranges keep the original brief untouched', () => {
  for (const [input, actualDuration, issue] of [
    [{ start: '', end: '' }, duration, 'format'],
    [{ start: '80:55.0', end: '80:65' }, duration, 'format'],
    [{ start: '1000:00:00', end: '1000:00:01' }, Number.MAX_SAFE_INTEGER, 'format'],
    [{ start: '89:55', end: '89:35' }, duration, 'order'],
    [{ start: '89:55', end: '01:29:55.000' }, duration, 'order'],
    [{ start: '89:35', end: '89:55' }, 0, 'durationMissing'],
    [{ start: '89:35', end: '02:03:31.626' }, duration, 'outOfDuration'],
  ] as const) assert.deepEqual(visualRangeInstruction(brief, input, actualDuration), { instruction: brief, issue })
  const long = '字'.repeat(2000)
  assert.deepEqual(visualRangeInstruction(long, { start: '0:00', end: '0:01' }, duration), { instruction: long, issue: 'tooLong' })
})

test('legacy visual range lines retain exact punctuation, whitespace and CRLF; incompatible forms block fresh submission', () => {
  const manual = `${brief}\r\n  Visual check range: 1:29:35 to 01:29:55.50  `
  assert.equal(hasVisualRangeDeclaration(manual), true)
  assert.equal(hasVisualRangeDeclaration(`${brief} 提到画面核验范围：`), false)
  assert.deepEqual(visualRangeInstruction(manual, null, duration), { instruction: manual, issue: null })
  const multiline = `${brief}\n画面核验范围：\n  01:29:35 到\n  01:29:55.50`
  assert.deepEqual(visualRangeInstruction(multiline, null, duration), { instruction: multiline, issue: null })
  assert.deepEqual(visualRangeInstruction(manual, { start: '89:35', end: '89:55' }, duration), { instruction: manual, issue: 'conflict' })
  assert.equal(visualRangeInstruction(`${manual}\n画面核验范围：1:29:35 到 01:29:55.50`, null, duration).issue, null)
  assert.equal(visualRangeInstruction(`${manual}\n画面核验范围：01:29:36 到 01:29:56`, null, duration).issue, 'multiple')
  assert.equal(visualRangeInstruction(`${manual}\n画面核验范围：89:35 到 89:55`, null, duration).issue, 'format')
  assert.equal(visualRangeInstruction(`${brief}\n画面核验范围：02:03:31.626 到 02:03:33`, null, duration).issue, 'outOfDuration')
  assert.equal(visualRangeInstruction(`${brief}\n画面核验范围：01:30:00 至 01:29:50`, null, duration).issue, 'order')
})
