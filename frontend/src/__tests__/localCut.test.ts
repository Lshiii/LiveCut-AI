import assert from 'node:assert/strict'
import test from 'node:test'
import { LocalSrtError, localCutParts, maxSrtBytes, maxSrtCues, parseLocalSrt, type LocalCue } from '../../preview/localCut.ts'
import { editSpans } from '../editTimeline.ts'

test('SRT parsing preserves multilingual multiline text and orders overlapping cues by source time', () => {
  const srt = [
    '\uFEFF4', '01:02:03,004 --> 01:02:04,005', 'Later',
    '', '4', '00:00:02,123 --> 00:00:03,002', '你好', 'The next caption line',
    ' \t', '4', '00:00:02,123 --> 00:00:05,000', '<i>Same start</i>',
  ].join('\r\n')
  assert.deepEqual(parseLocalSrt(srt), [
    { id: 2, start_ms: 2123, end_ms: 3002, text: '你好\nThe next caption line' },
    { id: 3, start_ms: 2123, end_ms: 5000, text: '<i>Same start</i>' },
    { id: 1, start_ms: 3723004, end_ms: 3724005, text: 'Later' },
  ])
})

test('inline or omitted numbers and optional position fields do not change clip timing', () => {
  const srt = [
    '001 00:00:02.000 --> 00:00:02.001 X1:-1 X2:100 Y1:50 Y2:65',
    'One millisecond', '', '00:00:03,500-->00:00:05,250', 'Unnumbered',
  ].join('\r')
  assert.deepEqual(parseLocalSrt(srt), [
    { id: 1, start_ms: 2000, end_ms: 2001, text: 'One millisecond' },
    { id: 2, start_ms: 3500, end_ms: 5250, text: 'Unnumbered' },
  ])
})

test('invalid ranges, text and block separators fail with an actionable block number', () => {
  const first = '999\n00:00:00,000 --> 00:00:01,000\nA valid cue'
  for (const block of [
    '2\n00:00:01,000 --> 00:00:01,000\nZero length',
    '00:00:02,000 --> 00:00:01,000\nReversed',
    '00:00:60,000 --> 00:01:00,001\nBad seconds',
    '00:60:00,000 --> 01:00:00,001\nBad minutes',
    '00:00:01,00 --> 00:00:01,001\nBad millisecond width',
    '987654321987654:00:00,000 --> 987654321987654:00:01,000\nToo large',
    '00:00:01,000 --> 00:00:01,001',
    '00:00:01,000 --> 00:00:01,001 arbitrary setting\nUnexpected timing suffix',
    '00:00:01,000 --> 00:00:01,001\nSubtitle\n3\n00:00:01,002 --> 00:00:01,003\nNo blank separator',
  ]) {
    assert.throws(() => parseLocalSrt(first + '\n\n' + block), error =>
      error instanceof LocalSrtError && error.code === 'SRT_INVALID_CUE' && error.block === 2
        && /Check subtitle block 2/.test(error.message), block)
  }
  assert.throws(() => parseLocalSrt('\uFEFF\r\n  \n'), error =>
    error instanceof LocalSrtError && error.code === 'SRT_EMPTY')
})

test('decoded UTF-8 bytes and number of subtitle blocks are bounded independently', () => {
  for (const oversized of ['x'.repeat(maxSrtBytes + 1), '字'.repeat(Math.floor(maxSrtBytes / 3) + 1)]) {
    assert.throws(() => parseLocalSrt(oversized), error => error instanceof LocalSrtError && error.code === 'SRT_TOO_LARGE')
  }
  const tinyCue = '00:00:00,000 --> 00:00:00,001\ntiny'
  const within = Array<string>(maxSrtCues).fill(tinyCue).join('\n\n')
  assert.equal(parseLocalSrt(within).length, maxSrtCues)
  assert.throws(() => parseLocalSrt(within + '\n\n' + tinyCue), error =>
    error instanceof LocalSrtError && error.code === 'SRT_TOO_MANY_CUES')
})

test('selected cuts are sorted, clipped and merged as a union without changing subtitle data', () => {
  const cues: LocalCue[] = [
    { id: 5, start_ms: 7000, end_ms: 11000, text: 'Clips to the end' },
    { id: 1, start_ms: 1000, end_ms: 2000, text: 'First' },
    { id: 4, start_ms: 1999, end_ms: 3000, text: 'Overlap' },
    { id: 2, start_ms: 3000, end_ms: 4000, text: 'Adjacent' },
    { id: 3, start_ms: 5000, end_ms: 6000, text: 'Not selected' },
    { id: 6, start_ms: 10000, end_ms: 11000, text: 'Fully outside' },
    { id: 7, start_ms: -10, end_ms: 200, text: 'Clips to zero' },
    { id: 8, start_ms: -200, end_ms: -10, text: 'Before zero' },
    { id: 9, start_ms: 5000, end_ms: 6000.5, text: 'Malformed fraction' },
  ]
  const original = structuredClone(cues)
  const parts = localCutParts(cues, new Set([1, 2, 4, 5, 6, 7, 8, 9]), 10000)
  assert.deepEqual(parts, [
    { start_ms: 0, end_ms: 200 }, { start_ms: 1000, end_ms: 4000 }, { start_ms: 7000, end_ms: 10000 },
  ])
  assert.deepEqual(cues, original)
  assert.equal(editSpans(parts).at(-1)?.editEndMs, 6200)
  assert.deepEqual(localCutParts(cues, new Set([6, 8]), 10000), [])
  assert.deepEqual(localCutParts(cues, new Set(), 10000), [])
  for (const invalid of [0, NaN, Infinity, 10000.5]) assert.deepEqual(localCutParts(cues, new Set([1]), invalid), [])
})
