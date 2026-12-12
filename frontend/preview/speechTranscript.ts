import { localSrtForParts, maxSrtBytes, maxSrtCues, parseLocalSrt, type LocalCue } from './localCut.ts'
import type { LocalSubtitles } from './localMediaPair.ts'

export const speechModel = {
  name: 'ggml-base-q5_1.bin',
  bytes: 59707625,
  sha256: '422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898',
  url: 'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base-q5_1.bin?download=true',
}
export type SpeechLanguage = 'en' | 'zh' | 'auto'
export type SpeechSegment = { startMs: number; endMs: number; text: string }
export type SpeechSpan = { startMs: number; endMs: number }
export const speechWindowMs = 30_000

export function speechWindows(span: SpeechSpan, durationMs: number) {
  const { startMs, endMs } = span
  if (![startMs, endMs, durationMs].every(Number.isSafeInteger)
    || startMs < 0 || endMs > durationMs || startMs >= endMs || endMs - startMs > 150 * 60_000) return []
  const windows: SpeechSpan[] = []
  for (let at = startMs; at < endMs; at += speechWindowMs) {
    windows.push({ startMs: at, endMs: Math.min(endMs, at + speechWindowMs) })
  }
  // Avoid asking Whisper to infer an entire fragment from a few milliseconds
  // of trailing audio. Move one boundary, keeping an exact gapless partition.
  const last = windows.at(-1)!, previous = windows.at(-2)
  if (previous && last.endMs - last.startMs < 5000) {
    last.startMs = previous.endMs = endMs - 5000
  }
  return windows
}

export function cleanSpeechText(value: string) {
  return value.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim()
}

// Commit the whole window or none. A retry starts at the first uncommitted
// window. A silent window advances the cursor without inventing a subtitle.
export function speechCues(span: SpeechSpan, segments: readonly SpeechSegment[], offset: number): LocalCue[] {
  if (!Array.isArray(segments) || segments.length > maxSrtCues) throw new Error('INFERENCE')
  const cues: LocalCue[] = []
  let edge = span.startMs
  for (const item of segments) {
    if (!item || !Number.isSafeInteger(item.startMs) || !Number.isSafeInteger(item.endMs)
      || typeof item.text !== 'string' || item.startMs < 0 || item.endMs < item.startMs) throw new Error('INFERENCE')
    const text = cleanSpeechText(item.text)
    if (!text || /^\[(?:BLANK_AUDIO|_?SILENCE_?)\]$/i.test(text)) continue
    const start = Math.max(edge, span.startMs + item.startMs)
    const end = Math.min(span.endMs, span.startMs + item.endMs)
    if (end <= start) continue
    if (offset + cues.length >= maxSrtCues) throw new Error('LIMIT')
    cues.push({ id: offset + cues.length + 1, start_ms: start, end_ms: end, text })
    edge = end
  }
  return cues
}

function speechSource(cues: readonly LocalCue[], durationMs: number) {
  const clean = cues.map(c => ({ ...c, text: cleanSpeechText(c.text) })).filter(c => c.text)
  const text = localSrtForParts(clean, [{ start_ms: 0, end_ms: durationMs }])
  return { clean, text }
}

export function appendSpeech(cues: readonly LocalCue[], additions: readonly LocalCue[], durationMs: number) {
  const next = [...cues, ...additions]
  if (next.length > maxSrtCues || new TextEncoder().encode(speechSource(next, durationMs).text).length > maxSrtBytes) {
    throw new Error('LIMIT')
  }
  return next
}

export function speechSubtitles(cues: readonly LocalCue[], durationMs: number): LocalSubtitles {
  const { clean, text } = speechSource(cues, durationMs)
  if (!clean.length) throw new Error('EMPTY')
  // Round trip through the same parser as a file import, including byte
  // and cue limits. Edited text must never inject a second timing row.
  const parsed = parseLocalSrt(text)
  if (parsed.length !== clean.length || parsed.some((c, i) => c.start_ms !== clean[i]!.start_ms
    || c.end_ms !== clean[i]!.end_ms || c.text !== clean[i]!.text)) throw new Error('INVALID')
  return { filename: 'livecut-transcript.srt', text, cues: parsed }
}
