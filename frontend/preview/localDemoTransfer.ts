import { demoLines, demoMediaFilename, type DemoLineId } from './demoFixture.ts'
import type { LocalCue } from './localCut.ts'

export { demoDurationMs as localDemoDurationMs } from './demoFixture.ts'

declare const __DEMO_LESSON_SIZE__: number
declare const __DEMO_LESSON_SHA256__: string

const cueIds = demoLines.map(line => line.id)
const maxSelectionLength = cueIds.join(',').length
const sampleCues: readonly LocalCue[] = demoLines.map((line, index) => ({
  id: index + 1, start_ms: line.start_ms, end_ms: line.end_ms, text: line.text.en,
}))

export function localDemoTransferUrl(locale: 'en' | 'zh-CN', ids: readonly DemoLineId[]): string | null {
  const selected = cueIds.filter(id => ids.includes(id))
  if (!selected.length || selected.length !== ids.length) return null
  return './local.html?' + new URLSearchParams({ lang: locale, sample: 'lesson', keep: selected.join(',') })
}

// The URL can only name the shipped lesson and a nonempty, ordered subset of its cues.
// It never supplies file paths, timestamps, subtitles, or user media.
export function readLocalDemoTransfer(href: string): readonly LocalCue[] | null {
  const search = new URL(href).searchParams
  const sample = search.getAll('sample'), keep = search.getAll('keep')
  if (sample.length !== 1 || sample[0] !== 'lesson' || keep.length !== 1 || !keep[0]
    || keep[0].length > maxSelectionLength) return null
  const ids = keep[0].split(',')
  const selected = cueIds.filter(id => ids.includes(id))
  if (selected.length !== ids.length || selected.some((id, index) => id !== ids[index])) return null
  return sampleCues.filter((_, index) => selected.includes(cueIds[index]!))
}

function srtTime(ms: number): string {
  const value = new Date(ms).toISOString()
  return value.slice(11, 23).replace('.', ',')
}

export async function loadLocalDemoTransfer(signal: AbortSignal): Promise<{
  file: File; subtitles: { filename: string; text: string; cues: readonly LocalCue[] }
}> {
  signal.throwIfAborted()
  const { demoLessonBase64 } = await import('./localDemoTransferSource')
  signal.throwIfAborted()
  const bytes = Uint8Array.from(atob(demoLessonBase64), byte => byte.charCodeAt(0))
  if (bytes.byteLength !== __DEMO_LESSON_SIZE__) throw new Error('The bundled lesson is incomplete.')
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  const hash = Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('')
  signal.throwIfAborted()
  if (hash !== __DEMO_LESSON_SHA256__) throw new Error('The bundled lesson is not the source of this cut.')
  const text = sampleCues.map(cue => `${cue.id}\n${srtTime(cue.start_ms)} --> ${srtTime(cue.end_ms)}\n${cue.text}`).join('\n\n') + '\n'
  return {
    file: new File([bytes], demoMediaFilename, { type: 'video/mp4' }),
    subtitles: { filename: 'lesson.srt', text, cues: sampleCues },
  }
}
