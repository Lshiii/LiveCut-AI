<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import CutScrubber from '../src/CutScrubber.vue'
import { editSpans, editToSource } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewState } from '../src/sequencePreview'
import { topicTime } from '../src/topics'
import { agentReplay, demoCandidate, demoCandidates, demoDurationMs, demoLines, demoPoster, demoVideo, type DemoCandidate, type DemoLineId } from './demoFixture'
import { loadVerifiedDemoVideo, prepareDemoHandoff } from './demoHandoff'
import { searchDemoScreenText } from './demoScreenText'
import { localDemoTransferUrl } from './localDemoTransfer'
import { previewCopy } from './previewCopy'
import { downloadBlob, useMp4Export } from '../src/useMp4Export'
import PreviewShareFeedback from './PreviewShareFeedback.vue'
import { usePreviewLocation } from './previewLocation'
import './preview.css'

const { locale, caseId, lineIds, screenMode, shareUrl, otherModeUrl, selectLocale, selectCase, selectLines, resetCase } = usePreviewLocation()
const t = computed(() => previewCopy[locale.value])
const candidate = computed(() => demoCandidate(caseId.value))
const replayingAgent = computed(() => caseId.value === agentReplay.id && !screenMode.value)
const agentEvidence = demoLines.filter(line => agentReplay.lineIds.some(id => id === line.id))
const kept = computed(() => new Set(lineIds.value))
const localRefineUrl = computed(() => localDemoTransferUrl(locale.value, lineIds.value))
const player = ref<HTMLVideoElement | null>(null)
const sourceMs = ref(0), aspect = ref(0), ready = ref(false)
const mediaError = ref<'unavailable' | 'failedSource' | 'failedCut' | null>(null)
const sourcePlaying = ref(false)
const sequence = shallowRef<SequencePreviewState | null>(null)
type Feedback = { type: 'finished' | 'resetDone' } | { type: 'opened'; candidate: DemoCandidate }
  | { type: 'lineChanged'; number: number; enabled: boolean } | { type: 'screenKept'; text: string }
const feedback = shallowRef<Feedback | null>(null)
const feedbackMessage = computed(() => {
  const event = feedback.value
  if (!event) return ''
  if (event.type === 'opened') return t.value.opened(event.candidate.title[locale.value])
  if (event.type === 'lineChanged') return t.value.lineChanged(event.number, event.enabled)
  if (event.type === 'screenKept') return t.value.screenKept(event.text)
  return t.value[event.type]
})
type ShareLocation = 'intro' | 'export'
const shareResult = shallowRef<({ state: 'copied' } | { state: 'manual'; focusLink: boolean }) & { location: ShareLocation } | null>(null)
let shareOpener: HTMLButtonElement | null = null
const evidenceArea = ref<HTMLElement | null>(null)
const evidenceExportLink = ref<HTMLAnchorElement | null>(null)
const screenArea = ref<HTMLElement | null>(null)
const exportArea = ref<HTMLElement | null>(null)
type ScreenHits = ReturnType<typeof searchDemoScreenText>
const screenQuery = ref('')
const screenHits = shallowRef<ScreenHits | null>(null)
let shareAttempt = 0
const handoffStatus = ref<'handoffPreparing' | 'handoffStarted' | 'handoffFailed' | null>(null)
let handoffJob: AbortController | null = null
const {
  supported: mp4Supported, progress: mp4Progress, loadingSource: mp4Loading, stopping: mp4Stopping,
  feedback: mp4Feedback, start: startMp4, cancel: cancelMp4,
} = useMp4Export()
const draftTimeline = ref(0)
const positionMs = ref(0)
let playbackStart = 0
let playbackAttempt = 0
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
const evidenceLine = computed(() => demoLines.find(line => line.id === candidate.value.evidenceId)!)
const introduction = computed(() => {
  if (screenMode.value) return t.value.screenIntroduction
  if (replayingAgent.value) return t.value.recordedIntroduction
  return caseId.value === 'short' && !kept.value.has(evidenceLine.value.id)
    ? t.value.firstEvidenceStep(topicTime(evidenceLine.value.start_ms))
    : t.value.introduction
})
const touched = computed(() => demoLines.some(line => kept.value.has(line.id) !== candidate.value.lineIds.includes(line.id)))
const activeLine = computed(() => demoLines.find(line => sourceMs.value >= line.start_ms && sourceMs.value < line.end_ms)?.id)
const preview = new SequencePreview((state, reason) => {
  sequence.value = state
  if (state) positionMs.value = Math.min(total.value, playbackStart + state.played_ms)
  else if (reason === 'finished') { positionMs.value = total.value; feedback.value = { type: 'finished' } }
  else if (reason === 'failed') { mediaError.value = 'failedCut' }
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
  mediaError.value = null
  if (replayingAgent.value) seekSource(evidenceLine.value.start_ms)
  else readPlayer()
}
function stopPlayback() {
  playbackAttempt++
  preview.cancel()
  player.value?.pause()
  sourcePlaying.value = false
}
function seekSource(ms: number) {
  stopPlayback()
  if (!ready.value || !player.value) return
  mediaError.value = null
  sourceMs.value = Math.max(0, Math.min(ms, demoDurationMs))
  player.value.currentTime = sourceMs.value / 1000
}
function seekCut(ms: number) {
  if (!ready.value || !player.value) return
  const position = editToSource(parts.value, ms)
  if (!position) return
  seekSource(position.sourceMs)
  positionMs.value = ms
}
function locateEvidence(startMs: number) {
  seekSource(startMs)
  player.value?.scrollIntoView({ block: 'nearest' })
}
async function playSource() {
  const video = player.value
  if (!ready.value || !video) return
  if (sourcePlaying.value && !sequence.value) { stopPlayback(); return }
  stopPlayback()
  mediaError.value = null
  if (video.currentTime * 1000 >= demoDurationMs - 1) video.currentTime = 0
  const attempt = playbackAttempt
  try { await video.play() } catch {
    if (attempt === playbackAttempt) mediaError.value = 'failedSource'
  }
}
async function playCut() {
  const video = player.value
  if (!ready.value || !video || !total.value) return
  if (sequence.value) { stopPlayback(); return }
  const start = positionMs.value >= total.value ? 0 : positionMs.value
  const from = editToSource(parts.value, start)
  if (!from) return
  const remaining = parts.value.slice(from.partIndex)
  playbackAttempt++
  playbackStart = start
  positionMs.value = start
  mediaError.value = null
  feedback.value = null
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
  mediaError.value = 'unavailable'
}
function tryAgain() {
  mediaError.value = null
  player.value?.load()
}
function resetPreview() {
  seekSource(replayingAgent.value ? evidenceLine.value.start_ms : 0)
  positionMs.value = 0
  draftTimeline.value++
}
const keptKey = computed(() => lineIds.value.join(','))
watch([caseId, keptKey], ([nextCase], [previousCase]) => {
  cancelMp4('mp4DraftChanged')
  if (nextCase !== previousCase) {
    resetPreview()
    feedback.value = { type: 'opened', candidate: candidate.value }
  } else {
    stopPlayback()
    positionMs.value = 0
    feedback.value = null
  }
}, { flush: 'sync' })
function changeLine(id: DemoLineId, enabled: boolean) {
  const next = new Set(kept.value)
  if (enabled) next.add(id)
  else next.delete(id)
  selectLines(next)
  const number = demoLines.findIndex(line => line.id === id) + 1
  feedback.value = { type: 'lineChanged', number, enabled }
}
async function keepEvidence() {
  changeLine(evidenceLine.value.id, true)
  await nextTick()
  evidenceExportLink.value?.focus()
}
function findScreenText() {
  const query = screenQuery.value.trim()
  screenHits.value = query ? searchDemoScreenText(query) : null
}
function useScreenExample() {
  screenQuery.value = 'Version gate'
  findScreenText()
}
function keepScreenScene(hit: ScreenHits[number]) {
  if (!ready.value || !screenMode.value || !screenHits.value?.includes(hit)) return
  selectLines(new Set([hit.lineId]))
  seekSource(hit.timestampMs)
  feedback.value = { type: 'screenKept', text: hit.text.split('\n', 1)[0] ?? hit.text }
}
function resetDemo() {
  const previousCase = caseId.value
  resetCase()
  if (caseId.value === previousCase) resetPreview()
  screenQuery.value = ''
  screenHits.value = null
  feedback.value = { type: 'resetDone' }
}
async function shareDemo(location: ShareLocation, event: MouseEvent) {
  const attempt = ++shareAttempt
  const url = shareUrl.value
  const focusAtClick = document.activeElement
  shareOpener = event.currentTarget instanceof HTMLButtonElement ? event.currentTarget : null
  shareResult.value = null
  try {
    await navigator.clipboard.writeText(url)
    if (attempt !== shareAttempt) return
    shareResult.value = { location, state: 'copied' }
  } catch {
    if (attempt !== shareAttempt) return
    const focusLink = document.activeElement === shareOpener || document.activeElement === focusAtClick
    shareResult.value = { location, state: 'manual', focusLink }
  }
}
function clearShare() {
  shareAttempt++
  shareResult.value = null
  shareOpener = null
}
function preserveOpenIntroShare() {
  if (shareResult.value?.location === 'intro' && shareResult.value.state === 'manual') return
  clearShare()
}
function closeShare() {
  const opener = shareOpener
  clearShare()
  if (opener?.isConnected) opener.focus({ preventScroll: true })
}
function focusSection(event: MouseEvent, section: HTMLElement | null) {
  if (!section || event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  event.preventDefault()
  section.focus({ preventScroll: true })
  section.scrollIntoView({ block: 'start' })
}
watch(shareUrl, preserveOpenIntroShare, { flush: 'sync' })
watch([locale, screenMode, replayingAgent], ([value, withScreen, recorded]) => {
  document.documentElement.lang = value
  document.title = 'LiveCut AI · ' + (withScreen ? previewCopy[value].screenLink : recorded ? agentReplay.title[value] : previewCopy[value].demo)
}, { immediate: true })
async function downloadTimeline() {
  if (handoffJob || !parts.value.length) return
  const selection = parts.value.map(part => ({ start_ms: part.start_ms, end_ms: part.end_ms }))
  const title = screenMode.value ? t.value.screenTimelineTitle : candidate.value.title[locale.value]
  const job = new AbortController()
  handoffJob = job
  handoffStatus.value = 'handoffPreparing'
  try {
    const zip = await prepareDemoHandoff(selection, title, job.signal)
    if (handoffJob !== job || job.signal.aborted) return

    downloadBlob(zip, 'livecut-demo.zip')
    handoffStatus.value = 'handoffStarted'
  } catch {
    if (handoffJob === job && !job.signal.aborted) handoffStatus.value = 'handoffFailed'
  } finally {
    if (handoffJob === job) handoffJob = null
  }
}
function renderMp4() {
  preserveOpenIntroShare()
  return startMp4({
    source: async signal => new Blob([await loadVerifiedDemoVideo(signal)], { type: 'video/mp4' }),
    parts: parts.value,
    includeAudio: false,
    filename: 'livecut-demo.mp4',
  })
}
function timeLabel(ms: number) {
  return topicTime(ms).replace('.000', '')
}
onBeforeUnmount(() => {
  clearShare()
  handoffJob?.abort()
  handoffJob = null
  stopPlayback()
})
</script>

<template>
  <div class="preview-shell">
    <nav class="preview-header" :aria-label="t.projectLinks">
      <div class="preview-brand"><span class="preview-mark" aria-hidden="true">L</span><strong>LiveCut AI</strong><span class="preview-brand-note">{{ t.demo }}</span></div>
      <div class="preview-header-actions">
        <div class="preview-languages" role="group" :aria-label="t.language">
          <button type="button" lang="zh-CN" :aria-pressed="locale === 'zh-CN'" @click="selectLocale('zh-CN')">中文</button>
          <button type="button" lang="en" :aria-pressed="locale === 'en'" @click="selectLocale('en')">English</button>
        </div>
        <a href="https://github.com/Lshiii/LiveCut-AI" class="preview-link">{{ t.repository }}</a>
      </div>
    </nav>

    <main class="preview-main">
      <header class="preview-intro">
        <div>
          <p class="preview-kicker">{{ t.sample(demoDurationMs / 1000) }}</p>
          <h1>{{ screenMode ? t.screenHeading : replayingAgent ? agentReplay.title[locale] : t.heading }}</h1>
          <p class="preview-description">{{ introduction }}</p>
          <p v-if="!screenMode && !replayingAgent" class="preview-intro-note">
            {{ t.demoBoundary }} <a class="preview-link" :href="'./?lang=' + locale + '&case=agent'">{{ agentReplay.title[locale] }}</a>
          </p>
          <nav class="preview-intro-note preview-next-links" :aria-label="t.nextSteps">
            <a class="preview-link" :href="'./replay.html?lang=' + locale">{{ t.courseReplay }}</a>
            <a id="preview-own-video-ai" class="preview-link" :href="t.overviewUrl + '#own-video-ai'">{{ t.ownVideoAgent }}</a>
          </nav>
        </div>
        <div class="preview-intro-actions">
          <a v-if="screenMode" class="preview-button preview-primary preview-link" href="#preview-screen-search" @click="focusSection($event, screenArea)">{{ t.screenLink }}</a>
          <a v-else class="preview-button preview-primary preview-link" href="#preview-evidence" @click="focusSection($event, evidenceArea)">{{ t.reviewLink }}</a>
          <a class="preview-button preview-link" :href="otherModeUrl">{{ screenMode ? t.transcriptLink : t.screenLink }}</a>
          <a class="preview-button preview-link" href="#preview-export" @click="focusSection($event, exportArea)">{{ t.exportLink }}</a>
          <button type="button" class="preview-button" @click="shareDemo('intro', $event)">{{ t.share }}</button>
          <button type="button" class="preview-button" @click="resetDemo">{{ t.reset }}</button>
          <a class="preview-button preview-link" :href="'./local.html?lang=' + locale">{{ t.editLocal }}</a>
        </div>
      </header>
      <PreviewShareFeedback id="preview-share-url" :url="shareUrl" :copy="t"
        :result="shareResult?.location === 'intro' ? shareResult : null" @close="closeShare" />
      <p class="preview-screen-reader" role="status">{{ feedbackMessage }}</p>

      <div class="preview-workbench" :class="{ 'preview-screen-mode': screenMode }">
        <section v-if="screenMode" id="preview-screen-search" ref="screenArea" class="preview-panel preview-review preview-screen-search"
          aria-labelledby="preview-screen-heading" tabindex="-1">
          <header class="preview-panel-heading"><h2 id="preview-screen-heading">{{ t.screenLink }}</h2></header>
          <div class="preview-screen-body">
            <form role="search" aria-labelledby="preview-screen-heading" class="preview-screen-form" @submit.prevent="findScreenText">
              <label for="preview-screen-query">{{ t.screenLabel }}</label>
              <input id="preview-screen-query" v-model="screenQuery" type="search" maxlength="96" autocomplete="off" spellcheck="false"
                aria-describedby="preview-screen-index-note" @input="screenHits = null">
              <button type="submit" class="preview-button preview-primary" :disabled="!screenQuery.trim()">{{ t.screenSearch }}</button>
            </form>
            <button type="button" class="preview-screen-example" @click="useScreenExample">{{ t.screenExample }}</button>
            <p id="preview-screen-index-note" class="preview-screen-note">{{ t.screenIndexNote }}</p>
            <p class="preview-screen-result-status" role="status">{{ screenHits ? (screenHits.length ? t.screenCount(screenHits.length) : t.screenEmpty) : '' }}</p>
            <ul v-if="screenHits?.length" class="preview-screen-results">
              <li v-for="hit in screenHits" :key="`${hit.timestampMs}:${hit.text}`">
                <strong>{{ hit.text }}</strong>
                <button type="button" class="preview-screen-locate" :aria-label="t.screenLocate(topicTime(hit.timestampMs))"
                  :disabled="!ready" @click="seekSource(hit.timestampMs)">
                  <time>{{ topicTime(hit.timestampMs) }}</time>
                </button>
                <button type="button" class="preview-button preview-screen-keep" :aria-pressed="kept.size === 1 && kept.has(hit.lineId)"
                  :disabled="!ready" @click="keepScreenScene(hit)">{{ t.screenKeepOnly }}</button>
              </li>
            </ul>
          </div>
        </section>
        <section class="preview-panel preview-watch" aria-labelledby="preview-watch-heading">
          <header class="preview-panel-heading"><h2 id="preview-watch-heading">{{ t.monitor }}</h2><span class="preview-current-mode">{{ sequence ? t.playCut : t.source }}</span></header>
          <div class="preview-monitor">
            <video ref="player" :src="demoVideo" :poster="demoPoster" :aria-label="t.video" preload="metadata" playsinline
              @loadedmetadata="metadata" @error="failed" @timeupdate="handleMedia" @playing="handleMedia" @seeking="handleMedia"
              @seeked="handleMedia" @pause="handleMedia" @ended="handleMedia" @ratechange="handleMedia" />
          </div>
          <div class="preview-transport">
            <button type="button" class="preview-button preview-primary" :disabled="!ready || !total" @click="playCut">{{ sequence ? t.pauseCut : t.playCut }}</button>
            <button type="button" class="preview-button" :disabled="!ready" @click="playSource">{{ sourcePlaying && !sequence ? t.pauseSource : t.playSource }}</button>
            <span class="preview-clock"><b>{{ topicTime(sourceMs) }}</b> / {{ timeLabel(demoDurationMs) }}</span>
          </div>
          <div v-if="mediaError" class="preview-media-error" role="alert">{{ t[mediaError] }} <button class="preview-button" type="button" @click="tryAgain">{{ t.reload }}</button></div>
        </section>

        <section v-if="replayingAgent" id="preview-evidence" ref="evidenceArea" class="preview-panel preview-review preview-recorded"
          aria-labelledby="preview-recorded-heading" tabindex="-1">
          <header class="preview-panel-heading"><h2 id="preview-recorded-heading">{{ t.recordedRun }}</h2></header>
          <div class="preview-recorded-body">
            <div><h3>{{ t.recordedBrief }}</h3><p>{{ agentReplay.brief[locale] }}</p></div>
            <div>
              <h3>{{ t.recordedEvidence }}</h3>
              <p>{{ agentReplay.reason[locale] }}</p>
              <button v-for="line in agentEvidence" :key="line.id" class="preview-evidence-link" type="button"
                :disabled="!ready" @click="locateEvidence(line.start_ms)">
                <time>{{ topicTime(line.start_ms) }}–{{ topicTime(line.end_ms) }}</time><span>{{ line.text[locale] }}</span>
              </button>
            </div>
            <div class="preview-evidence-next">
              <span class="preview-included">{{ t.cutDuration(timeLabel(total)) }}</span>
              <a class="preview-link preview-evidence-export" href="#preview-export" @click="focusSection($event, exportArea)">{{ t.goToExport }}</a>
            </div>
            <div class="preview-recorded-links">
              <a class="preview-link" :href="agentReplay.recordUrl" target="_blank" rel="noopener noreferrer">{{ t.recordedSource }}</a>
              <a class="preview-link" :href="'./?lang=' + locale + '&case=short'">{{ t.recordedPractice }}</a>
            </div>
          </div>
        </section>

        <section v-else-if="!screenMode" class="preview-panel preview-review" aria-labelledby="preview-review-heading">
          <header class="preview-panel-heading"><h2 id="preview-review-heading">{{ t.candidates }}</h2><span class="preview-panel-count">{{ t.candidateCount(demoCandidates.length) }}</span></header>
          <div class="preview-candidate-list" role="group" :aria-label="t.chooseCandidate">
            <button v-for="item in demoCandidates" :key="item.id" type="button" class="preview-candidate"
              :aria-pressed="candidate.id === item.id" @click="selectCase(item.id)">
              <span class="preview-candidate-title">{{ item.title[locale] }}</span>
              <span class="preview-verdict" :data-verdict="item.verdict">{{ t.verdict[item.verdict] }}</span>
              <span class="preview-candidate-description">{{ item.description[locale] }}</span>
            </button>
          </div>
          <div id="preview-evidence" ref="evidenceArea" class="preview-evidence" role="group" aria-labelledby="preview-evidence-heading"
            :data-verdict="candidate.verdict" tabindex="-1">
            <h3 id="preview-evidence-heading">{{ t.review }}</h3>
            <div class="preview-evidence-verdict">{{ t.reviewVerdict[candidate.verdict] }}</div>
            <p>{{ candidate.reason[locale] }}</p>
            <button class="preview-evidence-link" type="button" :disabled="!ready" @click="locateEvidence(evidenceLine.start_ms)">
              <time>{{ topicTime(evidenceLine.start_ms) }}</time><span>{{ evidenceLine.text[locale] }}</span>
            </button>
            <button v-if="!kept.has(evidenceLine.id)" type="button" class="preview-button preview-add-evidence" @click="keepEvidence">{{ t.keepEvidence }}</button>
            <div v-else class="preview-evidence-next">
              <span class="preview-included">{{ t.evidenceKept }}</span>
              <span id="preview-evidence-duration">{{ t.cutDuration(timeLabel(total)) }}</span>
              <a ref="evidenceExportLink" class="preview-link preview-evidence-export" href="#preview-export"
                aria-describedby="preview-evidence-duration" @click="focusSection($event, exportArea)">{{ t.goToExport }}</a>
            </div>
          </div>
        </section>

        <section class="preview-panel preview-transcript" aria-labelledby="preview-transcript-heading">
          <header class="preview-panel-heading"><h2 id="preview-transcript-heading">{{ t.transcript }}</h2><span class="preview-panel-count">{{ t.retained(kept.size, demoLines.length) }}</span></header>
          <ol class="preview-lines">
            <li v-for="line in demoLines" :key="line.id" class="preview-line" :class="{ 'line-current': activeLine === line.id, 'line-kept': kept.has(line.id) }">
              <button type="button" :disabled="!ready" class="preview-line-text" :title="locale === 'zh-CN' ? line.text.en : undefined"
                :aria-current="activeLine === line.id ? 'true' : undefined" @click="seekSource(line.start_ms)">
                <time>{{ topicTime(line.start_ms) }}</time><span>{{ line.text[locale] }}</span>
              </button>
              <label class="preview-keep"><input type="checkbox" :checked="kept.has(line.id)" :aria-label="t.keepLine(line.text[locale])"
                @change="changeLine(line.id, ($event.target as HTMLInputElement).checked)"><span aria-hidden="true">{{ t.keep }}</span></label>
            </li>
          </ol>
        </section>

        <section class="preview-panel preview-timeline" aria-labelledby="preview-cut-heading">
          <header class="preview-panel-heading"><h2 id="preview-cut-heading">{{ t.timeline }}</h2><span v-if="!screenMode" class="preview-panel-count">{{ touched ? t.edited : replayingAgent ? t.recordedSelection : t.draft }}</span></header>
          <div class="preview-timeline-body">
            <CutScrubber v-if="total" :key="draftTimeline" :parts="parts" :position-ms="positionMs" :disabled="!ready" :locale="locale"
              :video-url="demoVideo" :source-aspect="aspect" @seek="seekCut" />
            <p v-else class="preview-empty">{{ screenMode ? t.screenTimelineEmpty : t.empty }}</p>
          </div>
          <div id="preview-export" ref="exportArea" class="preview-handoff" role="group" aria-labelledby="preview-export-heading" tabindex="-1">
            <div class="preview-handoff-copy">
              <h3 id="preview-export-heading">{{ t.exportGroup }}</h3>
              <p id="preview-handoff-instructions">{{ t.handoffInstructions }}</p>
              <p class="preview-handoff-status" :data-error="handoffStatus === 'handoffFailed'" role="status"
                :class="{ 'preview-screen-reader': !handoffStatus }">{{ handoffStatus ? t[handoffStatus] : '' }}</p>
              <p v-if="!mp4Supported" id="preview-mp4-unavailable" class="preview-export-note">{{ t.mp4Unavailable }}</p>
              <div v-if="mp4Progress !== null" class="preview-mp4-progress">
                <p role="status">{{ mp4Stopping ? t.mp4Stopping : mp4Loading ? t.mp4LoadingSource : t.mp4Rendering }}</p>
                <progress :aria-label="t.mp4Progress" max="100" :value="mp4Progress"></progress>
                <span aria-hidden="true">{{ mp4Progress }}%</span>
              </div>
              <p v-else-if="mp4Feedback" class="preview-handoff-status" :data-error="!!mp4Feedback.error" role="status">
                {{ t[mp4Feedback.key] }}
              </p>
              <div v-if="mp4Progress === null && mp4Feedback?.key === 'mp4Downloaded' && !mp4Feedback.error"
                class="preview-post-export" role="group" :aria-label="t.postExportLinks">
                <a class="preview-link" :href="'./local.html?lang=' + locale">{{ t.editLocal }}</a>
                <a class="preview-link" :href="t.overviewUrl + '#own-video-ai'">{{ t.ownVideoAgent }}</a>
                <a class="preview-link" href="https://github.com/Lshiii/LiveCut-AI" target="_blank" rel="noopener noreferrer">{{ t.postExportGithub }}</a>
                <a class="preview-link" href="https://github.com/Lshiii/LiveCut-AI/issues/new/choose" target="_blank" rel="noopener noreferrer">{{ t.postExportFeedback }}</a>
                <button id="preview-post-export-share" type="button" class="preview-link" @click="shareDemo('export', $event)">{{ t.postExportShare }}</button>
              </div>
              <PreviewShareFeedback id="preview-export-share-url" :url="shareUrl" :copy="t"
                :result="shareResult?.location === 'export' ? shareResult : null" @close="closeShare" />
            </div>
            <div class="preview-handoff-actions">
              <a v-if="localRefineUrl" id="preview-refine-sample" class="preview-button preview-link"
                :href="localRefineUrl">{{ t.refineSample }}</a>
              <button type="button" class="preview-button preview-primary" :disabled="!total || !mp4Supported"
                :aria-disabled="mp4Progress !== null || undefined" :aria-busy="mp4Progress !== null"
                :aria-describedby="mp4Supported ? undefined : 'preview-mp4-unavailable'" @click="renderMp4">{{ t.renderMp4 }}</button>
              <button v-if="mp4Progress !== null" type="button" class="preview-button" :disabled="mp4Stopping" @click="cancelMp4()">{{ t.cancelMp4 }}</button>
              <button type="button" class="preview-button" :disabled="!total"
                :aria-disabled="handoffStatus === 'handoffPreparing' || undefined" :aria-busy="handoffStatus === 'handoffPreparing'"
                aria-describedby="preview-handoff-instructions" @click="downloadTimeline">
                {{ handoffStatus === 'handoffFailed' ? t.handoffRetry : t.handoffDownload }}
              </button>
            </div>
          </div>
        </section>
      </div>

      <footer class="preview-footer">
        <p>{{ screenMode ? t.screenFooter : replayingAgent ? t.recordedOriginal(timeLabel(agentReplay.durationMs)) : t.footer }}</p>
        <div class="preview-footer-links">
          <a class="preview-link" :href="t.overviewUrl">{{ t.overview }}</a>
          <a class="preview-link" :href="t.dockerUrl">{{ t.docker }}</a>
          <a class="preview-link" href="./THIRD-PARTY-NOTICES.md">{{ t.notices }}</a>
          <a class="preview-link" href="https://github.com/Vanilagy/mediabunny/tree/52ca0157194bad6ae3f2a4238cf7cffaa7b8449a">{{ t.mediabunny }}</a>
        </div>
      </footer>
    </main>
  </div>
</template>
