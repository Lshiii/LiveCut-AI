<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import CutScrubber from '../src/CutScrubber.vue'
import { editSpans, editToSource, sourceToEdit } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewState } from '../src/sequencePreview'
import { topicTime } from '../src/topics'
import { demoCandidates, demoDurationMs, demoLines, demoPoster, demoVideo, type DemoCandidate, type DemoLineId } from './demoFixture'
import './preview.css'

const firstCandidate = demoCandidates[0]!
const candidate = shallowRef(firstCandidate)
const kept = shallowRef<ReadonlySet<DemoLineId>>(new Set(firstCandidate.lineIds))
const player = ref<HTMLVideoElement | null>(null)
const sourceMs = ref(0), aspect = ref(0), ready = ref(false), mediaError = ref('')
const sourcePlaying = ref(false)
const sequence = shallowRef<SequencePreviewState | null>(null)
const feedback = ref('')
const draftTimeline = ref(0)
const playbackStart = ref(0), attainedEnd = ref(false)
const parts = computed(() => {
  const result: SequencePreviewPart[] = []
  for (const line of demoLines) {
    if (!kept.value.has(line.id)) continue
    const previous = result.at(-1)
    if (previous?.end_ms === line.start_ms) previous.end_ms = line.end_ms
    else result.push({ start_ms: line.start_ms, end_ms: line.end_ms })
  }
  return result
})
const spans = computed(() => editSpans(parts.value))
const total = computed(() => spans.value.at(-1)?.editEndMs ?? 0)
const positionMs = computed(() => attainedEnd.value ? total.value : sequence.value
  ? Math.min(total.value, playbackStart.value + sequence.value.played_ms)
  : sourceToEdit(parts.value, sourceMs.value))
const evidenceLine = computed(() => demoLines.find(line => line.id === candidate.value.evidenceId)!)
const touched = computed(() => demoLines.some(line => kept.value.has(line.id) !== candidate.value.lineIds.includes(line.id)))
const activeLine = computed(() => demoLines.find(line => sourceMs.value >= line.start_ms && sourceMs.value < line.end_ms)?.id)
const currentVerdict = computed(() => candidate.value.verdict === 'supported' ? '初选覆盖条件' : '初选有分歧')
const preview = new SequencePreview((state, reason) => {
  sequence.value = state
  if (reason === 'finished') { attainedEnd.value = true; feedback.value = '成片预览结束。' }
  else if (reason === 'failed') { mediaError.value = '暂时无法播放。请重新加载示例视频。' }
})

function readPlayer(event?: Event) {
  const video = player.value
  if (!video || (event && event.currentTarget !== video)) return
  sourceMs.value = Math.min(demoDurationMs, Math.max(0, Math.round(video.currentTime * 1000)))
  sourcePlaying.value = !video.paused && !video.ended
}
function metadata(event: Event) {
  const video = player.value
  if (!video || event.currentTarget !== video || !video.videoHeight) return
  aspect.value = video.videoWidth / video.videoHeight
  ready.value = true
  mediaError.value = ''
  readPlayer()
}
function stopPlayback() {
  preview.cancel()
  player.value?.pause()
  sourcePlaying.value = false
  attainedEnd.value = false
}
function seekSource(ms: number) {
  if (!ready.value || !player.value) return
  stopPlayback()
  mediaError.value = ''
  sourceMs.value = Math.max(0, Math.min(ms, demoDurationMs))
  player.value.currentTime = sourceMs.value / 1000
}
function seekCut(ms: number) {
  const position = editToSource(parts.value, ms)
  if (!position) return
  seekSource(position.sourceMs)
  attainedEnd.value = ms === total.value
}
function locateEvidence() {
  seekSource(evidenceLine.value.start_ms)
  player.value?.scrollIntoView({ block: 'nearest' })
}
async function playSource() {
  const video = player.value
  if (!ready.value || !video) return
  if (sourcePlaying.value && !sequence.value) { stopPlayback(); return }
  stopPlayback()
  mediaError.value = ''
  if (video.currentTime * 1000 >= demoDurationMs - 1) video.currentTime = 0
  try { await video.play() } catch { mediaError.value = '暂时无法播放原片。请重试。' }
}
async function playCut() {
  const video = player.value
  if (!ready.value || !video || !total.value) return
  if (sequence.value) { stopPlayback(); return }
  const start = positionMs.value === null || positionMs.value >= total.value ? 0 : positionMs.value
  const from = editToSource(parts.value, start)
  if (!from) return
  const remaining = parts.value.slice(from.partIndex)
  playbackStart.value = start
  attainedEnd.value = false
  mediaError.value = ''
  feedback.value = ''
  await preview.start(video, { id: 'static-cut', parkInsideEnd: true, parts: [
    { start_ms: from.sourceMs, end_ms: remaining[0]!.end_ms }, ...remaining.slice(1),
  ] })
}
function handleMedia(event: Event) {
  const video = player.value
  if (!video || event.currentTarget !== video) return
  switch (event.type) {
    case 'seeking': preview.seeking(video); break
    case 'seeked': preview.seeked(video); break
    case 'pause': preview.pause(video); break
    case 'ended': preview.ended(video); break
    default: preview.timeUpdate(video)
  }
  readPlayer(event)
}
function failed() {
  stopPlayback()
  ready.value = false
  mediaError.value = '示例视频未加载，请检查连接后重试。'
}
function tryAgain() {
  mediaError.value = ''
  player.value?.load()
}
function selectCandidate(value: DemoCandidate, announce = true) {
  if (announce && value.id === candidate.value.id) return
  stopPlayback()
  candidate.value = value
  kept.value = new Set(value.lineIds)
  draftTimeline.value++
  seekSource(0)
  feedback.value = announce ? `已打开候选「${value.title}」。` : ''
}
function changeLine(id: DemoLineId, enabled: boolean) {
  stopPlayback()
  const next = new Set(kept.value)
  if (enabled) next.add(id)
  else next.delete(id)
  kept.value = next
  const lineNumber = demoLines.findIndex(line => line.id === id) + 1
  feedback.value = enabled ? `已保留第 ${lineNumber} 句。` : `已移除第 ${lineNumber} 句。`
}
function resetDemo() {
  selectCandidate(firstCandidate, false)
  feedback.value = '已恢复演示初始草稿。'
}
function timeLabel(ms: number) {
  return topicTime(ms).replace('.000', '')
}
onBeforeUnmount(stopPlayback)
</script>

<template>
  <div class="preview-shell">
    <nav class="preview-header" aria-label="项目链接">
      <div class="preview-brand"><span class="preview-mark" aria-hidden="true">L</span><strong>LiveCut AI</strong><span class="preview-brand-note">浏览器演示</span></div>
      <a href="https://github.com/Lshiii/LiveCut-AI" class="preview-link">查看源码</a>
    </nav>

    <main class="preview-main">
      <header class="preview-intro">
        <div>
          <p class="preview-kicker">静音合成素材 · {{ demoDurationMs / 1000 }} 秒</p>
          <h1>核对自动剪辑候选</h1>
          <p class="preview-description">找出初选漏掉的条件，回看原片，调整保留句，再预览成片。</p>
        </div>
        <button type="button" class="preview-button preview-reset" @click="resetDemo">重置演示</button>
      </header>

      <div class="preview-workbench">
        <section class="preview-panel preview-watch" aria-labelledby="preview-watch-heading">
          <header class="preview-panel-heading"><h2 id="preview-watch-heading">预览监视器</h2><span class="preview-current-mode">{{ sequence ? '预览成片' : '原片' }}</span></header>
          <div class="preview-monitor">
            <video ref="player" :src="demoVideo" :poster="demoPoster" aria-label="缓存课程样例视频" preload="metadata" playsinline
              @loadedmetadata="metadata" @error="failed" @timeupdate="handleMedia" @playing="handleMedia" @seeking="handleMedia"
              @seeked="handleMedia" @pause="handleMedia" @ended="handleMedia" @ratechange="handleMedia" />
          </div>
          <div class="preview-transport">
            <button type="button" class="preview-button preview-primary" :disabled="!ready || !total" @click="playCut">{{ sequence ? '暂停成片' : '预览成片' }}</button>
            <button type="button" class="preview-button" :disabled="!ready" @click="playSource">{{ sourcePlaying && !sequence ? '暂停原片' : '播放原片' }}</button>
            <span class="preview-clock"><b>{{ topicTime(sourceMs) }}</b> / {{ timeLabel(demoDurationMs) }}</span>
          </div>
          <div v-if="mediaError" class="preview-media-error" role="alert">{{ mediaError }} <button class="preview-button" type="button" @click="tryAgain">重新加载视频</button></div>
        </section>

        <section class="preview-panel preview-review" aria-labelledby="preview-review-heading">
          <header class="preview-panel-heading"><h2 id="preview-review-heading">剪辑候选</h2><span class="preview-panel-count">{{ demoCandidates.length }} 个</span></header>
          <div class="preview-candidate-list" role="group" aria-label="选择剪辑候选">
            <button v-for="item in demoCandidates" :key="item.id" type="button" class="preview-candidate"
              :aria-pressed="candidate.id === item.id" @click="selectCandidate(item)">
              <span class="preview-candidate-title">{{ item.title }}</span>
              <span class="preview-verdict" :data-verdict="item.verdict">{{ item.verdict === 'disputed' ? '有分歧' : '覆盖条件' }}</span>
              <span class="preview-candidate-description">{{ item.description }}</span>
            </button>
          </div>
          <div class="preview-evidence" :data-verdict="candidate.verdict">
            <h3>示例复核记录</h3>
            <div class="preview-evidence-verdict">{{ currentVerdict }}</div>
            <p>{{ candidate.reason }}</p>
            <button class="preview-evidence-link" type="button" :disabled="!ready" @click="locateEvidence">
              <time>{{ topicTime(evidenceLine.start_ms) }}</time><span>{{ evidenceLine.text }}</span>
            </button>
            <button v-if="!kept.has(evidenceLine.id)" type="button" class="preview-button preview-add-evidence" @click="changeLine(evidenceLine.id, true)">保留这条原句</button>
            <span v-else class="preview-included">已保留这条原句</span>
          </div>
        </section>

        <section class="preview-panel preview-transcript" aria-labelledby="preview-transcript-heading">
          <header class="preview-panel-heading"><h2 id="preview-transcript-heading">原片台词</h2><span class="preview-panel-count">保留 {{ kept.size }} / {{ demoLines.length }} 句</span></header>
          <ol class="preview-lines">
            <li v-for="line in demoLines" :key="line.id" class="preview-line" :class="{ 'line-current': activeLine === line.id, 'line-kept': kept.has(line.id) }">
              <button type="button" :disabled="!ready" class="preview-line-text" :title="line.original"
                :aria-current="activeLine === line.id ? 'true' : undefined" @click="seekSource(line.start_ms)">
                <time>{{ topicTime(line.start_ms) }}</time><span>{{ line.text }}</span>
              </button>
              <label class="preview-keep"><input type="checkbox" :checked="kept.has(line.id)" :aria-label="'保留原句 ' + line.text"
                @change="changeLine(line.id, ($event.target as HTMLInputElement).checked)"><span aria-hidden="true">保留</span></label>
            </li>
          </ol>
        </section>

        <section class="preview-panel preview-timeline">
          <header class="preview-panel-heading"><h2>成片时间轴</h2><span v-if="touched" class="preview-panel-count">人工已调整</span><span v-else class="preview-panel-count">候选草稿</span></header>
          <div class="preview-timeline-body">
            <CutScrubber v-if="total" :key="draftTimeline" :parts="parts" :position-ms="positionMs" :disabled="!ready"
              :video-url="demoVideo" :source-aspect="aspect" @seek="seekCut" />
            <p v-else class="preview-empty">勾选一条原句，时间轴就会显示对应片段。</p>
          </div>
        </section>
      </div>

      <p class="preview-screen-reader" role="status" aria-live="polite">{{ feedback }}</p>
      <footer class="preview-footer">
        <p>演示的候选与复核结果均为固定样例，剪选和视频定位在浏览器内执行。</p>
        <a class="preview-link" href="https://github.com/Lshiii/LiveCut-AI#%E5%85%8D%E6%A8%A1%E5%9E%8B%E5%AF%86%E9%92%A5%E6%BC%94%E7%A4%BA">用 Docker 启动免密钥演示并导出 MP4</a>
      </footer>
    </main>
  </div>
</template>
