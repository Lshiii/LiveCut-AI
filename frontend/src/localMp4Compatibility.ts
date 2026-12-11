type Compatibility = 'supported' | 'unsupported' | 'unknown'
type Box = { type: string; start: number; end: number }

// Match the Workbench upload's MP4 major brands. Container and codec checks are separate.
const MP4_BRANDS = new Set(['isom', 'iso2', 'iso3', 'iso4', 'iso5', 'iso6', 'mp41', 'mp42', 'avc1', 'M4V ', 'MSNV', 'dash'])
const AVC_ENTRIES = new Set(['avc1', 'avc2', 'avc3', 'avc4', 'dva1', 'dvav'])
const OTHER_VIDEO = new Set(['hvc1', 'hev1', 'dvh1', 'dvhe', 'av01', 'dav1', 'vp08', 'vp09'])
const OTHER_AUDIO = new Set(['ac-3', 'ec-3', 'Opus', 'fLaC', 'alac', '.mp3'])
const AAC_TYPES = new Set([1, 2, 3, 4, 5, 17, 19, 23, 29, 39])
const NON_AAC_OBJECT_TYPES = new Set([0x69, 0x6b, 0xad])

const MAX_READS = 128
const MAX_DESCRIPTOR_BYTES = 4096

class Mp4Metadata {
  private reads = 0
  private readonly file: File

  constructor(file: File) {
    this.file = file
  }

  async read(start: number, size: number, end: number) {
    if (++this.reads > MAX_READS || size < 1 || size > MAX_DESCRIPTOR_BYTES || start + size > end) {
      throw new Error('MP4 metadata bounds')
    }
    const buffer = await this.file.slice(start, start + size).arrayBuffer()
    if (buffer.byteLength !== size) throw new Error('Truncated MP4 metadata')
    return new DataView(buffer)
  }

  async boxes(start: number, end: number, topLevel = false) {
    const children: Box[] = []
    while (start < end) {
      const header = await this.read(start, 8, end)
      const type = fourCC(header, 4)
      let length = header.getUint32(0), headerSize = 8
      if (length === 1) {
        length = Number((await this.read(start + 8, 8, end)).getBigUint64(0))
        headerSize = 16
      } else if (length === 0 && topLevel) {
        length = end - start
      }
      if (type === 'uuid') headerSize += 16
      if (!Number.isSafeInteger(length) || length < headerSize || length > end - start) {
        throw new Error('Invalid MP4 box bounds')
      }
      children.push({ type, start: start + headerSize, end: start + length })
      start += length
    }
    return children
  }

  children(box: Box) {
    return this.boxes(box.start, box.end)
  }
}

function fourCC(bytes: DataView, offset: number) {
  return String.fromCharCode(bytes.getUint8(offset), bytes.getUint8(offset + 1),
    bytes.getUint8(offset + 2), bytes.getUint8(offset + 3))
}

function oneBox(boxes: Box[], type: string) {
  const found = boxes.filter(box => box.type === type)
  if (found.length !== 1) throw new Error('Missing or ambiguous MP4 metadata')
  return found[0]!
}

// MPEG-4 Systems descriptors use one to four 7-bit length bytes.
function descriptor(bytes: DataView, start: number, limit: number, tag: number) {
  if (start >= limit || bytes.getUint8(start++) !== tag) throw new Error('Unexpected MPEG descriptor')
  let size = 0
  for (let count = 0; count < 4 && start < limit; count++) {
    const byte = bytes.getUint8(start++)
    size = size * 128 + (byte & 127)
    if (byte < 128 && size <= limit - start) return { start, end: start + size }
    if (byte < 128) break
  }
  throw new Error('Invalid MPEG descriptor length')
}

async function mp4AudioCodec(reader: Mp4Metadata, esds: Box): Promise<Compatibility> {
  const data = await reader.read(esds.start, esds.end - esds.start, esds.end)
  if (data.getUint32(0) !== 0) return 'unknown'
  const stream = descriptor(data, 4, data.byteLength, 3)
  if (stream.end - stream.start < 3) return 'unknown'
  const flags = data.getUint8(stream.start + 2)
  let configStart = stream.start + 3
  if (flags & 0x80) configStart += 2
  if (flags & 0x40) {
    if (configStart >= stream.end) return 'unknown'
    configStart += 1 + data.getUint8(configStart)
  }
  if (flags & 0x20) configStart += 2
  const config = descriptor(data, configStart, stream.end, 4)
  if (config.end - config.start < 13 || (data.getUint8(config.start + 1) >> 2) !== 5) return 'unknown'
  const codec = data.getUint8(config.start)
  if (codec === 0x66 || codec === 0x67 || codec === 0x68) return 'supported'
  if (NON_AAC_OBJECT_TYPES.has(codec)) return 'unsupported'
  if (codec !== 0x40) return 'unknown'
  const specific = descriptor(data, config.start + 13, config.end, 5)
  if (specific.end - specific.start < 2) return 'unknown'
  const first = data.getUint8(specific.start), second = data.getUint8(specific.start + 1)
  const object = first >> 3
  const audioType = object === 31 ? 32 + ((first & 7) << 3) + (second >> 5) : object
  return AAC_TYPES.has(audioType) ? 'supported' : 'unknown'
}

async function trackCodec(reader: Mp4Metadata, media: Box[], handler: string): Promise<Compatibility> {
  const info = await reader.children(oneBox(media, 'minf'))
  const table = await reader.children(oneBox(info, 'stbl'))
  const description = oneBox(table, 'stsd')
  const header = await reader.read(description.start, 8, description.end)
  if (header.getUint32(0) !== 0 || header.getUint32(4) !== 1) return 'unknown'
  const entries = await reader.boxes(description.start + 8, description.end)
  if (entries.length !== 1) return 'unknown'
  const entry = entries[0]!
  const video = handler === 'vide'
  const fixedSize = video ? 78 : 28
  const fields = await reader.read(entry.start, fixedSize, entry.end)
  if (!fields.getUint16(6) || (!video && fields.getUint16(8) !== 0)) return 'unknown'
  if (video) {
    if (AVC_ENTRIES.has(entry.type)) return 'supported'
    return OTHER_VIDEO.has(entry.type) ? 'unsupported' : 'unknown'
  }
  if (OTHER_AUDIO.has(entry.type)) return 'unsupported'
  if (entry.type !== 'mp4a') return 'unknown'
  const children = await reader.boxes(entry.start + fixedSize, entry.end)
  return mp4AudioCodec(reader, oneBox(children, 'esds'))
}

/** Inspect only bounded MP4 metadata. The worker remains responsible for probing the media. */
export async function checkWorkbenchMp4(file: File): Promise<Compatibility> {
  if (!Number.isSafeInteger(file.size) || file.size < 16) return 'unknown'
  const reader = new Mp4Metadata(file)
  try {
    const topLevel = await reader.boxes(0, file.size, true)
    const ftyp = oneBox(topLevel, 'ftyp')
    const brand = await reader.read(ftyp.start, 8, ftyp.end)
    if (topLevel[0] !== ftyp || !MP4_BRANDS.has(fourCC(brand, 0))
      || !topLevel.some(box => box.type === 'mdat' && box.start < box.end)
      || topLevel.some(box => box.type === 'moof')) return 'unknown'
    const movie = await reader.children(oneBox(topLevel, 'moov'))
    if (movie.some(box => box.type === 'mvex')) return 'unknown'
    const video: Compatibility[] = [], audio: Compatibility[] = []
    for (const track of movie.filter(box => box.type === 'trak')) {
      const media = await reader.children(oneBox(await reader.children(track), 'mdia'))
      const handler = oneBox(media, 'hdlr')
      const descriptor = await reader.read(handler.start, 12, handler.end)
      if (descriptor.getUint32(0) !== 0) return 'unknown'
      const type = fourCC(descriptor, 8)
      if (type === 'vide') video.push(await trackCodec(reader, media, type))
      if (type === 'soun') audio.push(await trackCodec(reader, media, type))
    }
    if (video.length !== 1 || audio.length > 1 || video[0] === 'unknown' || audio[0] === 'unknown') return 'unknown'
    return video[0] === 'unsupported' || audio[0] === 'unsupported' ? 'unsupported' : 'supported'
  } catch {
    // Corrupt, fragmented, unfamiliar and unreadable files use normal server probing.
    return 'unknown'
  }
}
