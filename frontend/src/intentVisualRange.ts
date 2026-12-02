import { parseTopicTime } from './topics.ts'

export interface VisualRangeInput { start: string; end: string }
export const visualRangeInputLimit = 16
export type VisualRangeIssue = 'conflict' | 'multiple' | 'format' | 'order' | 'durationMissing' | 'outOfDuration' | 'tooLong'

const rangeLabel = String.raw`(?:^|\n)\s*(?:画面核验范围|visual check range)\s*[:：]`
const declaration = new RegExp(rangeLabel, 'gi')
const workerTime = String.raw`[0-9]{1,3}:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,3})?`
const declaredTimes = new RegExp(String.raw`${rangeLabel}\s*(${workerTime})\s*(?:\bto\b|至|到|[-–—~～])\s*(${workerTime})\s*(?=$|\n)`, 'gi')
const workerClockLimitMs = 1000 * 3600000

function declarationCount(instruction: string) {
  return [...instruction.matchAll(declaration)].length
}

export function hasVisualRangeDeclaration(instruction: string): boolean {
  return declarationCount(instruction) !== 0
}

function fullTime(ms: number): string {
  const hours = Math.floor(ms / 3600000).toString().padStart(2, '0')
  const minutes = Math.floor(ms % 3600000 / 60000).toString().padStart(2, '0')
  const seconds = Math.floor(ms % 60000 / 1000).toString().padStart(2, '0')
  return `${hours}:${minutes}:${seconds}.${(ms % 1000).toString().padStart(3, '0')}`
}

/** Keep manually declared ranges verbatim. Structured ranges materialize only into the new request. */
export function visualRangeInstruction(instruction: string, input: VisualRangeInput | null, durationMs: number):
  { instruction: string; issue: VisualRangeIssue | null } {
  const legacy = declarationCount(instruction)
  if (input && legacy) return { instruction, issue: 'conflict' }
  let range = input
  if (legacy) {
    const pairs = [...instruction.matchAll(declaredTimes)]
    if (pairs.length !== legacy) return { instruction, issue: 'format' }
    const pair = pairs[0]!
    if (pairs.some(other => other[1] !== pair[1] || other[2] !== pair[2])) return { instruction, issue: 'multiple' }
    range = { start: pair[1]!, end: pair[2]! }
  }
  if (!range) return { instruction, issue: null }
  const start = parseTopicTime(range.start), end = parseTopicTime(range.end)
  if (start === null || end === null || end >= workerClockLimitMs) return { instruction, issue: 'format' }
  if (end <= start) return { instruction, issue: 'order' }
  if (!Number.isSafeInteger(durationMs) || durationMs <= 0) return { instruction, issue: 'durationMissing' }
  if (end > durationMs) return { instruction, issue: 'outOfDuration' }
  if (!input) return { instruction, issue: null }
  const result = `${instruction.trimEnd()}\n画面核验范围：${fullTime(start)} 到 ${fullTime(end)}`
  return result.trim().length <= 2000 ? { instruction: result, issue: null } : { instruction, issue: 'tooLong' }
}
