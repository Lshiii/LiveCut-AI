import assert from 'node:assert/strict'
import test from 'node:test'
import { LocalSrtError, indexLocalCaptions, localCaptionTimeMs, localCutParts, localCutSrt, maxSrtBytes, maxSrtCues, parseLocalSrt, type LocalCue } from '../../preview/localCut.ts'
import { editSpans } from '../editTimeline.ts'

test('media clock precision preserves an exact subtitle seek without rounding early', () => {
  assert.equal(localCaptionTimeMs(1.000999), 1001)
  assert.equal(localCaptionTimeMs(1.000998), 1000)
  assert.equal(localCaptionTimeMs(1.001), 1001)
})

test('indexed playback finds overlapping lines across seeks, gaps and exclusive end times', () => {
  const cues = parseLocalSrt([
    '00:00:01,000 --> 00:00:02,000\nOne',
    '00:00:00,500 --> 00:00:04,000\nFull',
    '00:00:01,000 --> 00:00:02,500\nTwo',
    '00:00:05,000 --> 00:00:07,000\nLast',
  ].join('\n\n'))
  const at = indexLocalCaptions(cues)
  for (const time of [0, 500, 1500, 3000, 7000, 5000, 4999, 4000, 1000, 2000, 2500, 1001]) {
    assert.deepEqual(at(time), cues.filter(cue => cue.start_ms <= time && time < cue.end_ms))
  }
  assert.equal(at(1000)[1], cues[1])
  assert.deepEqual(indexLocalCaptions([])(1000), [])
})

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

test('retimed SRT follows the three output spans and retains overlapping selected cues separately', () => {
  const cues: LocalCue[] = [
    { id: 1, start_ms: 8000, end_ms: 9500, text: 'Clipped tail' },
    { id: 7, start_ms: 1000, end_ms: 2200, text: '你好\n<i>Opening dialogue</i>' },
    { id: 9, start_ms: 1600, end_ms: 1700, text: 'Unselected inside kept media' },
    { id: 12, start_ms: 4900, end_ms: 5100, text: 'Second overlap' },
    { id: 2, start_ms: 9000, end_ms: 9100, text: 'Outside at video end' },
    { id: 5, start_ms: 1000, end_ms: 2500, text: 'Same start' },
    { id: 4, start_ms: 4500, end_ms: 5000, text: 'Second beginning' },
    { id: 6, start_ms: 3100, end_ms: 4100, text: 'Unselected gap' },
    { id: 8, start_ms: 2200, end_ms: 3000, text: 'Adjacent opening cue' },
    { id: 3, start_ms: 3000, end_ms: 3000, text: 'Zero duration' },
  ]
  const kept = new Set([1, 2, 3, 4, 5, 7, 8, 12])
  const duration = 9000
  const srt = localCutSrt(cues, kept, duration)
  assert.deepEqual(localCutParts(cues, kept, duration), [
    { start_ms: 1000, end_ms: 3000 }, { start_ms: 4500, end_ms: 5100 }, { start_ms: 8000, end_ms: 9000 },
  ])
  assert.deepEqual(srt.match(/^\d+$/gm), ['1', '2', '3', '4', '5', '6'])
  assert.deepEqual(parseLocalSrt(srt), [
    { id: 1, start_ms: 0, end_ms: 1500, text: 'Same start' },
    { id: 2, start_ms: 0, end_ms: 1200, text: '你好\n<i>Opening dialogue</i>' },
    { id: 3, start_ms: 1200, end_ms: 2000, text: 'Adjacent opening cue' },
    { id: 4, start_ms: 2000, end_ms: 2500, text: 'Second beginning' },
    { id: 5, start_ms: 2400, end_ms: 2600, text: 'Second overlap' },
    { id: 6, start_ms: 2600, end_ms: 3600, text: 'Clipped tail' },
  ])
  assert.doesNotMatch(srt, /Unselected|Outside|Zero duration/)
})

test('retimed SRT formats standard timestamps and omits empty or unavailable selections', () => {
  const cues = [{ id: 1, start_ms: 1, end_ms: 3723005, text: 'A long passage' }]
  assert.equal(localCutSrt(cues, new Set([1]), 3723005),
    '1\n00:00:00,000 --> 01:02:03,004\nA long passage\n\n')
  assert.equal(localCutSrt(cues, new Set(), 3723005), '')
  assert.equal(localCutSrt(cues, new Set([1]), 1), '')
  assert.equal(localCutSrt(cues, new Set([1]), Number.NaN), '')
  assert.equal(localCutSrt([{ ...cues[0]!, text: ' \t' }], new Set([1]), 3723005), '')
})
