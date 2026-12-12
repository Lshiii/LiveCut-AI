import { demoLines, demoMediaFilename, type DemoLineId } from './demoFixture.ts'
import { courseCutOtio, readCourseCut } from './cs50Cut.ts'
import { parseLocalOtio } from './localOtio.ts'
import type { LocalCue } from './localCut.ts'

export { demoDurationMs as localDemoDurationMs } from './demoFixture.ts'

declare const __DEMO_LESSON_SIZE__: number
declare const __DEMO_LESSON_SHA256__: string
declare const __CS50_ROUGH_CUT_OTIO__: string

/** Stage the recorded source and any validated replay edits for explicit local verification. */
export function readCs50Timeline(href: string): File | null {
  const search = new URL(href).searchParams
  const timeline = search.getAll('timeline')
  if (timeline.length !== 1 || timeline[0] !== 'cs50' || search.has('sample') || search.has('keep') || search.has('chat') || search.has('proof')) return null
  if (search.has('cut')) {
    try {
      const recorded = parseLocalOtio(__CS50_ROUGH_CUT_OTIO__)
      const parts = readCourseCut(search, recorded.source.durationMs)
      if (!parts || !recorded.source.sha256) return null
      return new File([courseCutOtio(recorded, parts)], 'cs50-refined-cut.otio', { type: 'application/json' })
    } catch { return null }
  }
  return new File([__CS50_ROUGH_CUT_OTIO__], 'cs50-rough-cut.otio', { type: 'application/json' })
}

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

// The URL can only name the shipped lesson, a walkthrough or an ordered subset of its cues.
// It never supplies file paths, timestamps, subtitles, or user media.
export function readLocalDemoTransfer(href: string): readonly LocalCue[] | null {
  const search = new URL(href).searchParams
  if (search.has('timeline') || search.has('cut')) return null
  const sample = search.getAll('sample'), keep = search.getAll('keep')
  if (search.has('proof')) {
    return sample.length === 1 && sample[0] === 'lesson' && !keep.length && !search.has('chat')
      && search.getAll('proof').length === 1 && search.get('proof') === '1' ? [] : null
  }
  // The chat walkthrough starts with the bundled lesson and an empty timeline.
  if (search.has('chat')) {
    return sample.length === 1 && sample[0] === 'lesson' && !keep.length
      && search.getAll('chat').length === 1 && search.get('chat') === '1' ? [] : null
  }
  if (sample.length !== 1 || sample[0] !== 'lesson' || keep.length !== 1 || !keep[0]
    || keep[0].length > maxSelectionLength) return null
  const ids = keep[0].split(',')
  const selected = cueIds.filter(id => ids.includes(id))
  if (selected.length !== ids.length || selected.some((id, index) => id !== ids[index])) return null
  return sampleCues.filter((_, index) => selected.includes(cueIds[index]!))
}

// An explicitly labeled exercise with two authored mistakes, never ASR output.
export function practiceCues(language: 'en' | 'zh-CN'): LocalCue[] {
  return demoLines.map((line, i) => ({
    id: i + 1, start_ms: line.start_ms, end_ms: line.end_ms,
    text: language === 'en' ? line.text.en.replace('version', 'verison') : line.text['zh-CN'].replace('版本', '板本'),
  }))
}

function srtTime(ms: number): string {
  const value = new Date(ms).toISOString()
  return value.slice(11, 23).replace('.', ',')
}

export async function loadLocalDemoTransfer(signal: AbortSignal, practice?: 'en' | 'zh-CN'): Promise<{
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
  const cues = practice ? practiceCues(practice) : sampleCues
  const text = cues.map(cue => `${cue.id}\n${srtTime(cue.start_ms)} --> ${srtTime(cue.end_ms)}\n${cue.text}`).join('\n\n') + '\n'
  return {
    file: new File([bytes], demoMediaFilename, { type: 'video/mp4' }),
    subtitles: { filename: practice ? 'practice.srt' : 'lesson.srt', text, cues },
  }
}
