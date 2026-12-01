import assert from 'node:assert/strict'
import test from 'node:test'
import { parseLocalSrt } from '../../preview/localCut.ts'
import { webVttToSrt, WebVttError } from '../webVtt.ts'

const convert = (body: string, maxCues = 3000) => webVttToSrt(`WEBVTT\n\n${body}`, { maxCues })

test('WebVTT presentation metadata becomes plain subtitle text without changing cue times', () => {
  const text = convert([
    'NOTE Captions aligned to the original media', 'The note disappears.', '',
    'STYLE', '::cue { color: lime }', '',
    'REGION', 'id:main', 'width:40%', '',
    'speaker-093', '00:01.250 --> 00:04.500 line:90%,start position:25% align:start region:main',
    '<lang en><v Presenter>Move <00:02.000><c.accent><i>slowly</i></c> &amp; stop.</v></lang>',
    'Use &lt;Enter&gt; to close.', '',
    '00:03.750 --> 00:06.000', 'Overlapping text',
  ].join('\n'))
  assert.deepEqual(parseLocalSrt(text), [
    { id: 1, start_ms: 1250, end_ms: 4500, text: 'Move slowly & stop.\nUse <Enter> to close.' },
    { id: 2, start_ms: 3750, end_ms: 6000, text: 'Overlapping text' },
  ])
})

test('WebVTT rejects ambiguous blocks, unsupported remapping and oversized input', () => {
  const cue = '00:00.000 --> 00:02.000\nOriginal sentence.'
  const invalid = [
    '00:00.000-->00:02.000\nMissing spacing',
    '00:00.000 --> 00:00.000\nEmpty time range',
    '00:00.000 --> 00:02.000\n<ruby>字<rt>ji</rt></ruby>',
    '00:00.000 --> 00:02.000\n<00:03.000>Outside cue',
    '00:00.000 --> 00:02.000\n00:00:03,000 --&gt; 00:00:04,000',
    'STYLE\n::cue { color: lime }\n' + cue,
  ]
  for (const body of invalid) assert.throws(() => convert(body), { code: 'VTT_INVALID_CUE' })
  assert.throws(() => webVttToSrt('WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:900000\n\n' + cue, { maxCues: 10 }), WebVttError)
  assert.throws(() => convert('NOTE metadata only'), { code: 'VTT_EMPTY' })
  assert.throws(() => convert(`${cue}\n\n${cue}`, 1), { code: 'VTT_TOO_MANY_CUES', block: 2 })
  assert.throws(() => convert('X'.repeat(1024 * 1024)), { code: 'VTT_TOO_LARGE' })
})
