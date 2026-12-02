import { readAnalysisSrt, type AnalysisSrt } from './srtAnalysis.ts'
import { validateUploadFile } from './upload.ts'

export function uploadSelection(files: readonly File[]): { video: File; subtitle: File | null } {
  const videos = files.filter(file => /\.mp4$/i.test(file.name))
  const subtitles = files.filter(file => /\.(?:srt|vtt)$/i.test(file.name))
  if (videos.length !== 1 || subtitles.length > 1 || videos.length + subtitles.length !== files.length) {
    throw new Error('请选择一个 MP4 视频，可同时选择一份 SRT 或 WebVTT 字幕。')
  }
  validateUploadFile(videos[0]!)
  return { video: videos[0]!, subtitle: subtitles[0] ?? null }
}

/** Match the analysis API's cue grammar without changing the bytes used by its receipt. */
export async function readUploadSubtitle(file: File): Promise<AnalysisSrt> {
  const subtitle = await readAnalysisSrt(file)
  const text = subtitle.text.replace(/^\uFEFF/, '')
  if (/[\u0000-\u0009\u000b\u000c\u000e-\u001f\u007f-\u009f\uFEFF]|\r(?!\n)/u.test(text)) {
    throw new Error('字幕包含不支持的控制字符，请使用 UTF-8 SRT 或 WebVTT。')
  }
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const clock = '([0-9]{2,4}):([0-5][0-9]):([0-5][0-9])[,.]([0-9]{3})'
  const timing = new RegExp(`^${clock} *--> *${clock}$`)
  const milliseconds = (match: RegExpMatchArray, start: number) =>
    Number(match[start]) * 3_600_000 + Number(match[start + 1]) * 60_000 + Number(match[start + 2]) * 1000 + Number(match[start + 3])
  let cursor = 0, count = 0, previousEnd = 0
  const invalid = () => new Error(`第 ${count + 1} 条字幕格式有误，请检查时间码、正文和空行分隔。`)
  while (cursor < lines.length) {
    if (!lines[cursor]!.trim()) { cursor++; continue }
    if (count === 10_000) throw new Error('分析最多支持 10,000 条字幕。')
    let line = lines[cursor++]!.trim()
    if (/^[0-9]+$/.test(line) && cursor < lines.length) line = lines[cursor++]!.trim()
    const match = line.match(timing)
    if (!match) throw invalid()
    const start = milliseconds(match, 1), end = milliseconds(match, 5)
    if (start < previousEnd || end <= start) throw new Error(`第 ${count + 1} 条字幕重叠、顺序有误或时长为空。`)
    const payload: string[] = []
    while (cursor < lines.length && lines[cursor]!.trim()) {
      const part = lines[cursor++]!
      if (timing.test(part.trim())) throw invalid()
      payload.push(part)
    }
    const content = payload.join('\n')
    if (!content.trim() || content.length > 2000) throw invalid()
    previousEnd = end; count++
  }
  if (!count) throw new Error('字幕文件没有可用条目。')
  return subtitle
}
