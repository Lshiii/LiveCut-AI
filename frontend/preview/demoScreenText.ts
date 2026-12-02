import { AgentScreenSearchError, screenSearchTokens } from '../src/agentScreenSearch.ts'
import type { DemoLineId } from './demoFixture.ts'

export interface DemoScreenTextHit {
  readonly text: string
  readonly timestampMs: number
  readonly lineId: DemoLineId
}

export const demoScreenTextSourceSha256 = '1ae04ea82aed61bbc344195ba2264869ef17c0113ffaeb6d393df08235e5282e'

// The five samples contain selected slide lines from local RapidOCR 3.10.0 output.
// Regenerate ocr-state.json from the repository root, then select lines outside the caption strip:
// uv run --frozen --extra ocr python -m livecut ocr frontend/preview/public/sample/lesson.mp4 \
//   --interval-ms 5000 --max-frames 5 --ocr-sampling uniform \
//   --output-dir data/demo-screen-text/evidence --cache-root data/demo-screen-text/cache
const screenText = ([
  { timestampMs: 2500, lineId: 'cache-hit', text: 'Fresh hit\nSERVE CACHE\nGet key\nFresh value' },
  { timestampMs: 7500, lineId: 'stale-while-refresh', text: 'SERVE AND REFRESH\nStale hit\nStale value\nRefresh queued' },
  { timestampMs: 12_500, lineId: 'background', text: 'UPDATE CACHE\nBackground\nrefresh\nWrite value' },
  { timestampMs: 17_500, lineId: 'same-schema', text: 'Version gate\nCURRENT SCHEMA\nVersions match- allow reuse' },
  { timestampMs: 22_500, lineId: 'new-schema', text: 'Version changed\nCURRENT SCHEMA\nVersions differ- fetch first' },
] satisfies DemoScreenTextHit[]).map(hit => Object.freeze(hit))

export function searchDemoScreenText(query: string): readonly DemoScreenTextHit[] {
  let tokens: string[]
  try { tokens = screenSearchTokens(query) }
  catch (error) {
    if (error instanceof AgentScreenSearchError) return []
    throw error
  }
  return screenText.filter(hit => {
    const text = hit.text.toLowerCase()
    return tokens.every(token => text.includes(token))
  })
}
