import assert from 'node:assert/strict'
import test from 'node:test'
import { checkWorkbenchMp4 } from '../localMp4Compatibility.ts'

function word(value: number) {
  const bytes = Buffer.alloc(4)
  bytes.writeUInt32BE(value)
  return bytes
}

const text = (value: string) => Buffer.from(value, 'ascii')
const box = (type: string, ...payload: Buffer[]) =>
  Buffer.concat([word(8 + payload.reduce((sum, part) => sum + part.length, 0)), text(type), ...payload])
const ftyp = box('ftyp', text('isom'), word(0), text('isommp42'))
const mdat = box('mdat', Buffer.alloc(24))
const makeFile = (...parts: Buffer[]) => new File(parts.map(part => Uint8Array.from(part)), 'video.mp4')
const descriptor = (tag: number, payload: Buffer) => Buffer.concat([
  Buffer.from([tag, 0x80, 0x80, 0x80, payload.length]), payload,
])

function decoder(oti: number, objectType = 2) {
  const config = Buffer.alloc(13)
  config.set([oti, 0x15])
  const specific = descriptor(5, Buffer.from([objectType << 3 | 2, 0x10]))
  return box('esds', word(0), descriptor(3, Buffer.concat([
    Buffer.from([0, 1, 0]), descriptor(4, Buffer.concat([config, specific])),
  ])))
}

function entry(kind: 'vide' | 'soun', type: string, ...config: Buffer[]) {
  const fields = Buffer.alloc(kind === 'vide' ? 78 : 28)
  fields.writeUInt16BE(1, 6)
  return box(type, fields, ...config)
}

function track(kind: string, ...entries: Buffer[]) {
  return box('trak', box('mdia', box('hdlr', word(0), word(0), text(kind), Buffer.alloc(12)),
    box('minf', box('stbl', box('stsd', word(0), word(entries.length), ...entries)))))
}

test('identifies normal AVC sample entries and AAC with MPEG-4 or MPEG-2 identifiers', async () => {
  for (const video of ['avc1', 'avc3', 'dva1']) {
    for (const oti of [0x40, 0x67]) {
      const movie = box('moov', track('vide', entry('vide', video)), track('soun', entry('soun', 'mp4a', decoder(oti))))
      assert.equal(await checkWorkbenchMp4(makeFile(ftyp, movie, mdat)), 'supported')
    }
  }
  const silent = box('moov', track('vide', entry('vide', 'avc1')), track('text', box('tx3g')))
  assert.equal(await checkWorkbenchMp4(makeFile(ftyp, mdat, silent)), 'supported')
})

test('rejects known video families and non-AAC audio when a normal MP4 names them unambiguously', async () => {
  for (const codec of ['hvc1', 'hev1', 'dvh1', 'av01', 'vp09']) {
    const movie = box('moov', track('vide', entry('vide', codec)))
    assert.equal(await checkWorkbenchMp4(makeFile(ftyp, mdat, movie)), 'unsupported')
  }
  const video = track('vide', entry('vide', 'avc1'))
  for (const audio of [entry('soun', 'Opus'), entry('soun', 'mp4a', decoder(0x6b))]) {
    assert.equal(await checkWorkbenchMp4(makeFile(ftyp, box('moov', video, track('soun', audio)), mdat)), 'unsupported')
  }
})

test('leaves fragmentation, ambiguity and undocumented audio object types for normal worker probing', async () => {
  const hevc = entry('vide', 'hvc1')
  const avc = entry('vide', 'avc1')
  const cases = [
    makeFile(ftyp, box('moov', track('vide', hevc), box('mvex')), mdat),
    makeFile(ftyp, box('moov', track('vide', hevc)), box('moof'), mdat),
    makeFile(ftyp, box('moov', track('vide', hevc, avc)), mdat),
    makeFile(ftyp, box('moov', track('vide', hevc), track('vide', avc)), mdat),
    makeFile(ftyp, box('moov', track('vide', hevc), track('soun', entry('soun', 'enca'))), mdat),
    makeFile(ftyp, box('moov', track('vide', entry('vide', 'encv'))), mdat),
    makeFile(ftyp, box('moov', track('vide', avc), track('soun', entry('soun', 'mp4a', decoder(0x40, 8)))), mdat),
    makeFile(ftyp, box('moov', track('vide', avc), track('soun', entry('soun', 'mp4a'))), mdat),
    makeFile(ftyp, box('moov', track('vide', avc), track('soun', entry('soun', 'mp4a', box('esds', word(0), text('x'))))), mdat),
    makeFile(ftyp, box('moov', track('vide', hevc)), mdat, Buffer.from([0])),
    makeFile(ftyp, mdat, box('moov', track('vide', hevc)).subarray(0, -1)),
    makeFile(ftyp, box('moov', track('vide', hevc)), box('free', mdat)),
    makeFile(box('ftyp', text('qt  '), word(0)), mdat, box('moov', track('vide', hevc))),
  ]
  for (const file of cases) assert.equal(await checkWorkbenchMp4(file), 'unknown')
})

test('skips a multi-gigabyte mdat and reads the trailing movie from small metadata slices', async () => {
  const mdatSize = 5 * 2 ** 30
  const mdatHeader = Buffer.concat([word(1), text('mdat'), Buffer.alloc(8)])
  mdatHeader.writeBigUInt64BE(BigInt(mdatSize), 8)
  const head = Buffer.concat([ftyp, mdatHeader])
  const movieOffset = ftyp.length + mdatSize
  const movie = box('moov', track('vide', entry('vide', 'hvc1')))
  let calls = 0, bytes = 0
  const file = {
    size: movieOffset + movie.length,
    slice(start: number, end: number) {
      calls++
      bytes += end - start
      if (end <= head.length) return new Blob([Uint8Array.from(head.subarray(start, end))])
      assert.ok(start >= movieOffset, 'mdat payload must not be read')
      return new Blob([Uint8Array.from(movie.subarray(start - movieOffset, end - movieOffset))])
    },
  } as File
  assert.equal(await checkWorkbenchMp4(file), 'unsupported')
  assert.ok(calls < 30 && bytes < 512)
})

test('caps traversal of pathological metadata and leaves unreadable files to the uploader', async () => {
  const movie = box('moov', ...Array.from({ length: 200 }, () => box('free')), track('vide', entry('vide', 'hvc1')))
  const source = makeFile(ftyp, mdat, movie)
  let reads = 0
  const file = { size: source.size, slice(start: number, end: number) { reads++; return source.slice(start, end) } } as File
  assert.equal(await checkWorkbenchMp4(file), 'unknown')
  assert.equal(reads, 128)
  const unreadable = { size: source.size, slice() { throw new DOMException('Unavailable') } } as unknown as File
  assert.equal(await checkWorkbenchMp4(unreadable), 'unknown')
  const hugeDescriptor = makeFile(ftyp, mdat, box('moov', track('vide', entry('vide', 'avc1')),
    track('soun', entry('soun', 'mp4a', box('esds', Buffer.alloc(5000))))))
  assert.equal(await checkWorkbenchMp4(hugeDescriptor), 'unknown')
})
