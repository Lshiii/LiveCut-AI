export const demoDurationMs = 25_000
export const demoMediaFilename = 'lesson.mp4'
const baseUrl = import.meta.env?.BASE_URL ?? '/'
export const demoVideo = baseUrl + 'sample/' + demoMediaFilename
export const demoPoster = baseUrl + 'sample/lesson.jpg'
type Translation = Record<'zh-CN' | 'en', string>

export const demoLines = [
  { id: 'cache-hit', start_ms: 0, end_ms: 4500, text: { 'zh-CN': '缓存命中且新鲜时，直接返回。', en: 'A fresh cache hit returns immediately.' } },
  { id: 'stale-while-refresh', start_ms: 4500, end_ms: 9000, text: { 'zh-CN': '缓存过期时，可以先返回旧值并在后台刷新。', en: 'A stale hit can return while the cache refreshes.' } },
  { id: 'background', start_ms: 9000, end_ms: 13_500, text: { 'zh-CN': '后台刷新时，当前请求无需等待。', en: 'A background refresh avoids blocking the request.' } },
  { id: 'same-schema', start_ms: 13_500, end_ms: 18_500, text: { 'zh-CN': '只有数据的结构版本一致，才允许复用旧值。', en: 'Only reuse a stale value if its schema version still matches.' } },
  { id: 'new-schema', start_ms: 18_500, end_ms: 25_000, text: { 'zh-CN': '版本变化时，先取最新数据再返回。', en: 'If the version changed, fetch a fresh value before replying.' } },
] as const

export type DemoLine = typeof demoLines[number]
export type DemoLineId = DemoLine['id']

export type DemoCandidate = {
  id: 'short' | 'complete' | 'agent'
  title: Translation
  description: Translation
  verdict: 'disputed' | 'supported'
  reason: Translation
  evidenceId: DemoLineId
  lineIds: readonly DemoLineId[]
}

export const agentReplay = {
  id: 'agent',
  title: { 'zh-CN': '回看 Agent 实测结果', en: 'Replay a recorded Agent cut' },
  description: {
    'zh-CN': '回看 DeepSeek Flash 实测保留的两句。可以沿原片核对、调整并导出。',
    en: 'Review the two sentences kept by DeepSeek Flash. Check the source, adjust the cut, or export it.',
  },
  verdict: 'supported',
  reason: {
    'zh-CN': '最初生成的方案保留了复用旧值的前提和版本变化时的处理。',
    en: 'The initial plan kept the prerequisite for reusing a stale value and what to do when the version changes.',
  },
  evidenceId: 'same-schema',
  lineIds: ['same-schema', 'new-schema'],
  brief: {
    'zh-CN': '剪一条 20 秒以内的片段，讲清何时可以复用过期缓存，以及结构版本变化时该怎么处理。保留完整解释。',
    en: 'Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation.',
  },
  durationMs: 11_500,
  recordUrl: 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/37-按需求检索与剪辑方案.md#first-cut-duration-run',
} as const satisfies DemoCandidate & { brief: Translation; durationMs: number; recordUrl: string }

export const demoCandidates: readonly DemoCandidate[] = [
  {
    id: 'short',
    title: { 'zh-CN': '缓存过期时怎么回', en: 'Serving stale cache data' },
    description: { 'zh-CN': '保留处理方式和后台刷新的好处。', en: 'Keep the response strategy and the benefit of background refresh.' },
    verdict: 'disputed',
    reason: {
      'zh-CN': '初选漏掉了复用旧值的前提。直接保留「可以先返回旧值」容易让人以为任何旧值都能用。',
      en: 'The candidate omits the prerequisite for reusing a stale value. It could leave viewers thinking that any stale value is safe to serve.',
    },
    evidenceId: 'same-schema',
    lineIds: ['stale-while-refresh', 'background'],
  },
  {
    id: 'complete',
    title: { 'zh-CN': '条件与例外', en: 'Condition and exception' },
    description: { 'zh-CN': '把复用条件和版本变化时的处理接在一起。', en: 'Keep the reuse condition and how to handle a schema change.' },
    verdict: 'supported',
    reason: {
      'zh-CN': '初选包含允许复用的条件，也保留了版本变化时应先取最新值的说明。',
      en: 'The candidate keeps the reuse condition and explains when to fetch a fresh value first.',
    },
    evidenceId: 'same-schema',
    lineIds: ['stale-while-refresh', 'same-schema', 'new-schema'],
  },
] as const

export function demoCandidate(id: DemoCandidate['id']): DemoCandidate {
  return id === agentReplay.id ? agentReplay : demoCandidates.find(candidate => candidate.id === id)!
}
