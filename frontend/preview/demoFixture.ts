export const demoDurationMs = 25_000
export const demoVideo = import.meta.env.BASE_URL + 'sample/lesson.mp4'
export const demoPoster = import.meta.env.BASE_URL + 'sample/lesson.jpg'

export const demoLines = [
  { id: 'cache-hit', start_ms: 0, end_ms: 4500, text: '缓存命中且新鲜时，直接返回。', original: 'A fresh cache hit returns immediately.' },
  { id: 'stale-while-refresh', start_ms: 4500, end_ms: 9000, text: '缓存过期时，可以先返回旧值并在后台刷新。', original: 'A stale hit can return while the cache refreshes.' },
  { id: 'background', start_ms: 9000, end_ms: 13_500, text: '后台刷新时，当前请求无需等待。', original: 'A background refresh avoids blocking the request.' },
  { id: 'same-schema', start_ms: 13_500, end_ms: 18_500, text: '只有数据的结构版本一致，才允许复用旧值。', original: 'Only reuse a stale value if its schema version still matches.' },
  { id: 'new-schema', start_ms: 18_500, end_ms: 25_000, text: '版本变化时，先取最新数据再返回。', original: 'If the version changed, fetch a fresh value before replying.' },
] as const

export type DemoLine = typeof demoLines[number]
export type DemoLineId = DemoLine['id']

export const demoCandidates: readonly {
  id: string
  title: string
  description: string
  verdict: 'disputed' | 'supported'
  reason: string
  evidenceId: DemoLineId
  lineIds: readonly DemoLineId[]
}[] = [
  {
    id: 'short',
    title: '缓存过期时怎么回',
    description: '保留处理方式和后台刷新的好处。',
    verdict: 'disputed',
    reason: '初选漏掉了复用旧值的前提。直接保留「可以先返回旧值」容易让人以为任何旧值都能用。',
    evidenceId: 'same-schema',
    lineIds: ['stale-while-refresh', 'background'],
  },
  {
    id: 'complete',
    title: '条件与例外',
    description: '把复用条件和版本变化时的处理接在一起。',
    verdict: 'supported',
    reason: '初选包含允许复用的条件，也保留了版本变化时应先取最新值的说明。',
    evidenceId: 'same-schema',
    lineIds: ['stale-while-refresh', 'same-schema', 'new-schema'],
  },
] as const

export type DemoCandidate = typeof demoCandidates[number]
