<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowReactive, shallowRef, watch, type Component } from 'vue'
import { api, ApiError, post, type AnalysisJob, type Page, type VideoAsset } from './api'
import type { AnswerClipSelection } from './answerClip'
import UploadPanel from './UploadPanel.vue'
import SourceImportPanel from './SourceImportPanel.vue'
import SourceStudio from './SourceStudio.vue'
import EditStartPanel from './EditStartPanel.vue'
import DeferredRoughCutShortcut from './DeferredRoughCutShortcut.vue'
import WaitingRoughCutBriefPanel from './WaitingRoughCutBrief.vue'
import FailureDiagnostic from './FailureDiagnostic.vue'
import TextRequestProgress from './TextRequestProgress.vue'
import ExecutorStatus from './ExecutorStatus.vue'
import AnalysisReadiness from './AnalysisReadiness.vue'
import AnalysisStartReviewPanel from './AnalysisStartReview.vue'
import AnalysisRoughCutSetup from './AnalysisRoughCutSetup.vue'
import LocalSubtitleGuide from './LocalSubtitleGuide.vue'
import type { ExecutorState } from './executors'
import VideoAliasEditor from './VideoAliasEditor.vue'
import { createVideoAliases, videoSearchName } from './videoAliases'
import { DEFAULT_OCR_MAX_FRAMES, newAnalysisConfig, samplingLabel } from './sampling'
import { CHUNKED_ASR_CAPABILITY, CHUNKED_ASR_MAX_MINUTES, CHUNKED_ASR_MAX_SUBMISSIONS, CHUNKED_ASR_STRATEGY,
  chunkedAsrReceiptKey, cloudAnalysisResponseMatches, cloudAnalysisSettings, estimateChunkedAsr, supportsChunkedAsr,
  type CloudAnalysisSettings } from './chunkedAsr'
import { LOCAL_WHISPER_CAPABILITY, LOCAL_WHISPER_STRATEGY, localWhisperResponseMatches, localWhisperSettings,
  localWhisperStorageKey, parseLocalWhisperCapability, parseLocalWhisperReceipt, type LocalWhisperReceipt } from './localWhisper'
import { SnapshotError, SnapshotStream, isAnalysisTerminal, parseAnalysisSnapshot, streamLabels, type StreamMode } from './snapshotStream'
import { analysisCanResume, analysisResumeInput, analysisResumeReceipt, analysisRetryExplanation, analysisSubtitleRecovery,
  matchingAnalysisReceipt, newestAnalysisSnapshot, parseResumedAnalysisSnapshot, type AnalysisResumeReceipt } from './analysisResume'
import { analysisStartIssues, type AnalysisStartReview } from './analysisStart'
import { ANALYSIS_WITH_ROUGH_CUT, QUICK_CUT_CAPABILITY, quickCutAvailable, quickCutConfig, TRANSCRIPT_INDEX,
  analysisRoughCutReservation, analysisRoughCutSnapshotMatches, analysisRoughCutStorageKey,
  analysisRoughCutSubmission, parseAnalysisRoughCutReceipt, type AnalysisRoughCutReceipt } from './analysisRoughCut'
import { DEFERRED_ROUGH_CUT_MIN_CALLS, type AssetRoughCut, type DeferredRoughCut } from './deferredRoughCut'
import { parseResumeRoughCutReceipt, parseResumedRoughCutAnalysis, resumeRoughCutBody, resumeRoughCutReceipt,
  resumeRoughCutStorageKey, verifyResumedRoughCutReservation, type ResumeRoughCutReceipt } from './resumeRoughCut'
import { DetailRecovery, isConnectionErrorCode } from './connectionRecovery'
import { continuationForVideo, workbenchTasks, type TaskListScope } from './workbenchTasks'
import { parseSrtAnalysisReceipt, readAnalysisSrt, srtAnalysisResponseMatches, srtAnalysisStorageKey, SRT_TRANSCRIPT_SOURCE,
  supportsSrtAnalysis, type AnalysisSrt, type SrtAnalysisReceipt } from './srtAnalysis'
import { parseImportedSubtitle, readImportedSubtitle, type ImportedSubtitle } from './importedSubtitle'
import { isWorkbenchSampleAnalysis, isWorkbenchSampleVideo, loadWorkbenchSample, sampleBriefForUpload, workbenchSampleSubtitle, workbenchSampleSubtitleIdentity } from './workbenchSample'
import { BrowserDraftStore } from './browserDrafts'
import { latestWaitingRoughCutBrief, waitingRoughCutSource, waitingRoughCutText, type WaitingRoughCutBrief,
  type WaitingRoughCutSource } from './waitingRoughCutBrief'
import sampleSubtitleText from '../preview/public/sample/lesson.srt?raw'
import './style.css'
import './workbench.css'

const videos = ref<VideoAsset[]>([]), jobs = ref<AnalysisJob[]>([])
const videoAliases = createVideoAliases(() => window.localStorage)
watch(() => videos.value.map(video => video.id), ids => videoAliases.load(ids), { flush: 'sync' })
function videoStorageChanged(event: StorageEvent) {
  videoAliases.storageChanged(event.key)
  if (event.key === null || event.key === srtAnalysisStorageKey(selectedVideoId.value)) syncSrtReceipt()
  if (event.key === null || event.key === localWhisperStorageKey(selectedVideoId.value)) syncLocalWhisperReceipt()
  if (event.key === null || event.key === analysisRoughCutStorageKey(selectedVideoId.value)) syncAnalysisRoughCutReceipt()
  if (event.key === null || (selectedJob.value && event.key === resumeRoughCutStorageKey(selectedJob.value.id))) syncResumeRoughCutReceipt()
}
const selectedVideoId = ref(''), selectedJob = ref<AnalysisJob | null>(null)
const executorScope = ref<{ jobId: string | null; state: ExecutorState }>()
const setupExecutorState = computed<ExecutorState>(() => {
  const current = executorScope.value
  return current && current.jobId === (selectedJob.value?.id ?? null)
    ? current.state : { status: 'loading', snapshot: null }
})
function updateExecutorState(jobId: string | null, state: ExecutorState) {
  if (jobId === (selectedJob.value?.id ?? null)) executorScope.value = { jobId, state }
}
const pending = ref(''), errorMessage = ref(''), listConnectionError = ref(''), detailConnectionError = ref(''), notice = ref('')
const connectionError = computed(() => detailConnectionError.value || listConnectionError.value)
const online = ref(false), loading = ref(true), query = ref(''), filter = ref('ALL')
const demoMode = ref<boolean | null>(null)
const fullWorkbench = computed(() => demoMode.value === false)
const workbenchModeRequest = new AbortController()
const visualProvider = ref<'ocr' | 'none'>('none'), maxTextCalls = ref(24), maxOcrFrames = ref(DEFAULT_OCR_MAX_FRAMES)
const transcriptMode = ref<'asr' | 'srt' | 'local'>('asr')
const splitAsr = ref(false)
const selectedSourceVideo = computed(() => videos.value.find(video => video.id === selectedVideoId.value))
const srtFileInput = ref<HTMLInputElement | null>(null)
const selectedSrt = shallowRef<AnalysisSrt | null>(null), srtReceipt = shallowRef<SrtAnalysisReceipt | null>(null)
const srtReading = ref(false), srtError = ref(''), absentSrtKey = ref('')
const localWhisperCapability = shallowRef<ReturnType<typeof parseLocalWhisperCapability>>(null)
let localWhisperProbe: AbortController | null = null
const localWhisperReceipt = shallowRef<LocalWhisperReceipt | null>(null), absentLocalWhisperKey = ref('')
const roughCutInstruction = ref(''), roughCutBudget = ref<number | ''>(DEFERRED_ROUGH_CUT_MIN_CALLS)
const setupMode = ref<'cut' | 'analysis'>('cut')
const quickAvailable = ref(false), quickChecked = ref(false), useChapters = ref(false)
const indexedStart = computed(() => quickAvailable.value && !useChapters.value && visualProvider.value === 'none')
const quickStart = computed(() => indexedStart.value && setupMode.value === 'cut')
const editingSetup = computed(() => fullWorkbench.value && !!currentVideo.value && !selectedJob.value
  && (!continuation.value || newRunSettings.value) && !srtReceipt.value && !localWhisperReceipt.value && !analysisRoughCutReceipt.value)
let quickProbe: AbortController | null = null
const analysisRoughCutReceipt = shallowRef<AnalysisRoughCutReceipt | null>(null), absentAnalysisRoughCutKey = ref('')
const importedSubtitle = shallowRef<ImportedSubtitle | null>(null)
const importedSubtitleRead = shallowRef<AbortController | null>(null), importedSubtitleFailed = ref(false)
let srtReadVersion = 0
const canReplaySrt = computed(() => !!srtReceipt.value && absentSrtKey.value === srtReceipt.value.key
  && selectedSrt.value?.sha256 === srtReceipt.value.subtitle_sha256 && !srtReading.value)
watch(transcriptMode, () => {
  if (!selectedSrt.value) cancelImportedSubtitleRead()
}, { flush: 'sync' })
watch([selectedVideoId, () => selectedSourceVideo.value?.content_hash], (_current, _previous, onCleanup) => {
  srtReadVersion++; selectedSrt.value = null; srtError.value = ''; srtReading.value = false; transcriptMode.value = 'asr'
  splitAsr.value = false
  setupMode.value = 'cut'; useChapters.value = false
  syncSrtReceipt()
  syncLocalWhisperReceipt()
  roughCutInstruction.value = ''; roughCutBudget.value = DEFERRED_ROUGH_CUT_MIN_CALLS
  syncAnalysisRoughCutReceipt()
  cancelImportedSubtitleRead()
  importedSubtitle.value = null; importedSubtitleFailed.value = false
  const video = selectedSourceVideo.value
  if (!video) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  void discoverImportedSubtitle(video, controller.signal)
}, { flush: 'sync' })
const recoveryBudget = ref(12)
const pendingResumes = new Map<string, AnalysisResumeReceipt>()
const pendingResumeRoughCut = shallowRef<ResumeRoughCutReceipt | null>(null)
const absentResumeRoughCutKey = ref('')
const uploadPanel = ref<{ chooseFile(): void; uploadFiles(files: readonly File[]): Promise<void> } | null>(null)
const sampleVideoUrl = new URL('../preview/public/sample/lesson.mp4', import.meta.url)
const sampleLoading = ref(false), sampleError = ref('')
let sampleRead: AbortController | null = null
const dragOver = ref(false)
const sourceImportPanel = ref<{ open: () => void } | null>(null)
const reviewEditor = ref<{ dirty: boolean; pending: boolean } | null>(null)
const intentEditor = ref<{ dirty: boolean; pending: boolean; openComposer(): boolean; openRoughCutComposer(): boolean; openSampleRoughCutComposer(): boolean; openPreparedRoughCutComposer(value: string): boolean; openReview(): boolean; openScheduledRequest(id: string): void; prefillInstruction(value: string): boolean; prefillAnswerClip(value: AnswerClipSelection): boolean } | null>(null)
const agentEditor = ref<{ dirty: boolean; pending: boolean } | null>(null)
const transcriptEditor = ref<{ dirty: boolean; pending: boolean; openRangeSelection(): void } | null>(null)
type WorkbenchTab = 'agent' | 'transcript' | 'topics' | 'clips' | 'task'
interface ScheduledRoughCutEntry { clipRequestId: string }
type EditorEntry = 'compose' | 'rough-cut' | 'sample-rough-cut' | 'range' | 'review' | WaitingRoughCutBrief | ScheduledRoughCutEntry
const activeTab = ref<WorkbenchTab>('task'), mobileTasksOpen = ref(false)
// Keep the library and ingest controls available before any editing code loads.
const editorLoaders = {
  agent: () => import('./VideoAgentPanel.vue'),
  clips: () => import('./IntentClipPanel.vue'),
  transcript: () => import('./TranscriptSearchPanel.vue'),
  topics: () => import('./TopicReviewPanel.vue'),
  products: () => import('./ReviewPanel.vue'),
}
type EditorPane = keyof typeof editorLoaders
const editorComponents = shallowReactive<Partial<Record<EditorPane, Component>>>({})
const editorLoads = new Map<EditorPane, Promise<boolean>>()
const editorLoadErrors = shallowReactive<Partial<Record<EditorPane, boolean>>>({})
const openedEditors = ref<Partial<Record<EditorPane, string>>>({})
const compactLayout = ref(window.matchMedia('(max-width: 1100px)').matches)
const sidebarCollapsed = ref(new URL(location.href).searchParams.has('job'))
const historyExpanded = ref(new URL(location.href).searchParams.has('job'))
const taskListScope = ref<TaskListScope>('recent')
const newRunSettings = ref(false)
const continuation = computed(() => continuationForVideo(jobs.value, selectedVideoId.value))
watch(selectedVideoId, () => { newRunSettings.value = false }, { flush: 'sync' })
const taskListExpanded = computed(() => compactLayout.value ? mobileTasksOpen.value : !sidebarCollapsed.value)
const compactQuery = window.matchMedia('(max-width: 1100px)')
function updateCompactLayout() {
  const focusInTasks = !!document.activeElement?.closest('#workbench-tasks')
  compactLayout.value = compactQuery.matches; mobileTasksOpen.value = false
  if (focusInTasks && (compactLayout.value || sidebarCollapsed.value)) void nextTick(() => document.getElementById('workbench-task-toggle')?.focus())
}
function toggleTasks() {
  if (!taskListExpanded.value && selectedJob.value) historyExpanded.value = true
  // A bookmarked historical analysis should still be visible when opening its library.
  if (!taskListExpanded.value && selectedJob.value && !query.value.trim() && taskListScope.value === 'recent'
      && !workbenchTasks(jobs.value, 'recent', '', 'ALL', videoName).some(job => job.id === selectedJob.value?.id)) taskListScope.value = 'all'
  if (compactLayout.value) {
    mobileTasksOpen.value = !mobileTasksOpen.value
    if (mobileTasksOpen.value) void nextTick(() => document.getElementById('workbench-task-close')?.focus())
  }
  else sidebarCollapsed.value = !sidebarCollapsed.value
}
function taskDrawerKey(event: KeyboardEvent) {
  if (!compactLayout.value || !mobileTasksOpen.value || event.key !== 'Tab') return
  const elements = [...document.querySelectorAll<HTMLElement>('#workbench-tasks a, #workbench-tasks button:not(:disabled), #workbench-tasks input, #workbench-tasks select')]
    .filter(element => element.getClientRects().length)
  const first = elements[0], last = elements.at(-1)
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
}
const sourcePlayheads = new Map<string, number>()
const covers = ref(new Map<string, string>()), libraryExpanded = ref(false)
const libraryVideos = computed(() => libraryExpanded.value ? videos.value : videos.value.slice(0, 4))
function rememberCover(url: string, image: string) {
  if (covers.value.size >= 32 && !covers.value.has(url)) covers.value.delete(covers.value.keys().next().value!)
  covers.value.set(url, image)
}
function pickAsset(video: VideoAsset) {
  if (pending.value || editorsPending.value || editorsDirty.value) { selectVideo(); return }
  selectedVideoId.value = video.id
  selectVideo(); activeTab.value = 'task'; closeTasks()
}
const editorsDirty = computed(() => !!reviewEditor.value?.dirty || !!intentEditor.value?.dirty || !!agentEditor.value?.dirty || !!transcriptEditor.value?.dirty)
const editorsPending = computed(() => !!reviewEditor.value?.pending || !!intentEditor.value?.pending || !!agentEditor.value?.pending || !!transcriptEditor.value?.pending)
const canStageImportedSubtitle = computed(() => online.value && !pending.value && !selectedJob.value && activeTab.value === 'task'
  && (!continuation.value || newRunSettings.value) && !editorsDirty.value && !editorsPending.value
  && !selectedSrt.value && !srtReceipt.value && !localWhisperReceipt.value
  && (!analysisRoughCutReceipt.value || analysisRoughCutReceipt.value.analysis.mode === 'srt'))
const canUseSampleSubtitle = computed(() => fullWorkbench.value && canStageImportedSubtitle.value
  && !srtReading.value && !sampleLoading.value && isWorkbenchSampleVideo(selectedSourceVideo.value))
const existingSample = computed(() => videos.value.find(isWorkbenchSampleVideo))
const canImportSample = computed(() => fullWorkbench.value && online.value && !loading.value && !pending.value
  && !editorsDirty.value && !editorsPending.value
  && !selectedSrt.value && !srtReceipt.value && !localWhisperReceipt.value && !analysisRoughCutReceipt.value && !srtReading.value)
const canResumeFromAsr = computed(() => analysisCanResume(selectedJob.value, editorsDirty.value, !!pending.value || editorsPending.value))
const streamMode = ref<StreamMode>('idle')
let timer: number | undefined, refreshing = false, stopped = false, selectionVersion = 0
let uploadSelectionVersion = 0
const detailRecovery = new DetailRecovery()
const taskStream = new SnapshotStream<AnalysisJob>({
  kind: 'job', parse: (raw, id) => {
    const snapshot = parseAnalysisSnapshot(raw, id)
    // Reject changed lineage/accounting before the stream can adopt it internally.
    latestSnapshot(snapshot)
    return snapshot
  }, terminal: isAnalysisTerminal,
  fetchSnapshot: (id, signal) => api<unknown>(`/api/jobs/${id}`, { signal }),
  onMode: mode => { streamMode.value = mode },
  onSnapshot: snapshot => {
    if (stopped || selectedJob.value?.id !== snapshot.id) return
    applySelectedSnapshot(snapshot)
  },
})
const names: Record<string, string> = {
  QUEUED: '等待执行', RUNNING: '正在分析', REVIEW_READY: '待人工审核', FAILED: '执行失败',
  CANCELLED: '已取消', READY: '等待领取', BLOCKED: '等待前序', SUCCEEDED: '已完成', RETRY_WAIT: '等待重试', SKIPPED: '已跳过',
}
const stageNames: Record<string, string> = { MEDIA: '媒体探测', ASR: '语音转写', SEGMENT: '商品分段', TIMELINE: '结果校验' }
const stageOrder = ['MEDIA', 'ASR', 'SEGMENT', 'TIMELINE']
const orderedStages = computed(() => [...(selectedJob.value?.stages ?? [])].sort((a, b) => stageOrder.indexOf(a.stage_type) - stageOrder.indexOf(b.stage_type)))
const activeCount = computed(() => jobs.value.filter(j => ['QUEUED', 'RUNNING'].includes(j.status)).length)
const reviewCount = computed(() => jobs.value.filter(j => j.status === 'REVIEW_READY').length)
const visibleJobs = computed(() => workbenchTasks(jobs.value, taskListScope.value, query.value, filter.value, videoSearchText))
const currentVideo = computed(() => videos.value.find(v => v.id === (selectedJob.value?.video_id || selectedVideoId.value)))
const taskStudio = ref<InstanceType<typeof SourceStudio> | null>(null)
const asrEstimate = computed(() => {
  const video = currentVideo.value
  return video ? estimateChunkedAsr(taskStudio.value?.sourceDuration(video.id, video.content_url) ?? 0) : null
})
const analysisStartReview = shallowRef<AnalysisStartReview | null>(null)
const localWhisperReady = computed(() => localWhisperCapability.value?.workerAvailable === true)
const canCreateAnalysis = computed(() => !!selectedVideoId.value && !pending.value && online.value
  && !srtReceipt.value && !localWhisperReceipt.value && !analysisRoughCutReceipt.value && !analysisStartReview.value
  && (transcriptMode.value !== 'srt' || !!selectedSrt.value && !srtReading.value)
  && (transcriptMode.value !== 'local' || localWhisperReady.value))
const canReplayAnalysisRoughCut = computed(() => {
  const receipt = analysisRoughCutReceipt.value
  return !!receipt && absentAnalysisRoughCutKey.value === receipt.key
    && (receipt.analysis.mode !== 'srt' || !srtReading.value && selectedSrt.value?.sha256 === receipt.analysis.subtitle_sha256)
})
const resumeUsesOcr = computed(() => (selectedJob.value?.config?.visual_provider ?? 'ocr') === 'ocr')
const analysisIssues = computed(() => analysisStartIssues(setupExecutorState.value,
  selectedJob.value ? resumeUsesOcr.value : visualProvider.value === 'ocr',
  !!selectedJob.value || transcriptMode.value !== 'asr'))
let analysisSetupVersion = 0
// Getters keep ordinary refreshes with the same input and issues from clearing the review.
watch([selectedVideoId, () => currentVideo.value?.content_hash, () => selectedJob.value?.id,
  () => selectedJob.value?.state_version, activeTab, fullWorkbench, online, transcriptMode, splitAsr, visualProvider,
  maxOcrFrames, maxTextCalls, recoveryBudget, () => selectedSrt.value, srtReading, () => srtReceipt.value, editorsDirty, editorsPending,
  setupMode, quickStart, roughCutInstruction, roughCutBudget, analysisRoughCutReceipt,
  () => transcriptMode.value === 'local' ? localWhisperReady.value : true,
  () => JSON.stringify(analysisIssues.value)], () => {
  analysisSetupVersion++
  analysisStartReview.value = null
}, { flush: 'sync' })

function allowAnalysisStart(operation: AnalysisStartReview['operation'], input: string,
  reviewed: AnalysisStartReview | undefined, retrying = false) {
  if (reviewed) {
    if (reviewed !== analysisStartReview.value || reviewed.operation !== operation || reviewed.input !== input) return false
  } else if (!retrying && analysisIssues.value.length) {
    analysisStartReview.value = { operation, input, issues: analysisIssues.value,
      usesAsr: operation !== 'resume' && operation !== 'resume-rough-cut' && transcriptMode.value === 'asr' }
    return false
  }
  analysisStartReview.value = null
  return true
}

function confirmAnalysisStart(review: AnalysisStartReview) {
  if (review === analysisStartReview.value) {
    if (review.operation === 'resume') void resumeFromAsr(review)
    else if (review.operation === 'resume-rough-cut') void recoverWithRoughCut('create', review)
    else if (review.operation === 'rough-cut') void reserveWithAnalysis(review)
    else void createJob(review)
  }
}

function dismissAnalysisStart(review: AnalysisStartReview) {
  if (review !== analysisStartReview.value) return
  analysisStartReview.value = null
  const version = analysisSetupVersion
  void nextTick(() => {
    if (!stopped && version === analysisSetupVersion && activeTab.value === 'task' && !document.hidden) {
      document.getElementById(review.operation === 'resume' ? 'analysis-resume-button'
        : review.operation === 'resume-rough-cut' ? 'analysis-resume-with-rough-cut'
          : review.operation === 'rough-cut' ? 'analysis-create-and-reserve-button' : 'analysis-create-button')?.focus()
    }
  })
}

const canChangeAnalysisSetup = computed(() => fullWorkbench.value && activeTab.value === 'task' && !!currentVideo.value && !selectedJob.value && online.value
  && !pending.value && !srtReceipt.value && !localWhisperReceipt.value && !analysisRoughCutReceipt.value
  && !editorsDirty.value && !editorsPending.value)
const localWhisperAlternative = computed(() => {
  if (!canChangeAnalysisSetup.value || transcriptMode.value === 'srt' || selectedSrt.value || srtReading.value
    || !localWhisperCapability.value) return undefined
  if (!localWhisperReady.value) return 'setup'
  if (transcriptMode.value === 'asr') return 'ready'
})
const canProbeLocalWhisper = computed(() => fullWorkbench.value && online.value && activeTab.value === 'task'
  && !!currentVideo.value && !selectedJob.value)
function checkQuickCut() {
  if (!canProbeLocalWhisper.value || document.hidden || quickProbe || quickAvailable.value) return
  const probe = new AbortController()
  quickProbe = probe
  void api<unknown>(QUICK_CUT_CAPABILITY, { signal: probe.signal }).then(raw => {
    if (quickProbe === probe && canProbeLocalWhisper.value && !document.hidden)
      quickAvailable.value = quickCutAvailable(raw)
  }).catch(() => { /* Older servers still support analysis with a reservation. */ })
    .finally(() => { if (quickProbe === probe) { quickChecked.value = true; quickProbe = null } })
}
function probeLocalWhisper() {
  if (!canProbeLocalWhisper.value || document.hidden || localWhisperProbe) return
  const probe = new AbortController()
  localWhisperProbe = probe
  void api<unknown>(LOCAL_WHISPER_CAPABILITY, { signal: probe.signal }).then(raw => {
    if (localWhisperProbe === probe && canProbeLocalWhisper.value && !document.hidden) localWhisperCapability.value = parseLocalWhisperCapability(raw)
  }).catch(() => {
    // Legacy backends and transient errors must not offer a fresh local submission.
    if (localWhisperProbe === probe) localWhisperCapability.value = null
  }).finally(() => { if (localWhisperProbe === probe) localWhisperProbe = null })
}
function syncLocalWhisperProbe() {
  if (canProbeLocalWhisper.value && !document.hidden) { probeLocalWhisper(); checkQuickCut(); return }
  quickProbe?.abort(); quickProbe = null
  // Losing connectivity must not turn a quick cut into a paid chapter run.
  if (!currentVideo.value || selectedJob.value) { quickAvailable.value = false; quickChecked.value = false }
  localWhisperProbe?.abort()
  localWhisperProbe = null
  localWhisperCapability.value = null
}
watch(canProbeLocalWhisper, syncLocalWhisperProbe, { flush: 'sync' })
function useExistingSubtitles() {
  if (!canChangeAnalysisSetup.value || transcriptMode.value === 'srt') return
  const videoId = selectedVideoId.value
  transcriptMode.value = 'srt'
  void nextTick(() => {
    if (canChangeAnalysisSetup.value && selectedVideoId.value === videoId && transcriptMode.value === 'srt')
      document.getElementById('analysis-srt-picker')?.focus()
  })
}
function focusSubtitlePicker() {
  if (!canChangeAnalysisSetup.value) return
  if (transcriptMode.value !== 'srt') useExistingSubtitles()
  else document.getElementById('analysis-srt-picker')?.focus()
}
function useLocalWhisper() {
  if (localWhisperAlternative.value !== 'ready' || document.hidden) return
  const version = selectionVersion
  transcriptMode.value = 'local'
  void nextTick(() => {
    if (!stopped && selectionVersion === version && canChangeAnalysisSetup.value && localWhisperReady.value
      && transcriptMode.value === 'local' && !document.hidden) document.getElementById('analysis-local-whisper')?.focus()
  })
}
function skipAnalysisOcr() {
  if (!canChangeAnalysisSetup.value || visualProvider.value !== 'ocr') return
  const videoId = selectedVideoId.value
  visualProvider.value = 'none'
  void nextTick(() => {
    if (canChangeAnalysisSetup.value && selectedVideoId.value === videoId && visualProvider.value === 'none')
      document.getElementById('analysis-options-toggle')?.focus()
  })
}
const topicMode = computed(() => selectedJob.value?.config?.analysis_mode === 'topics')
const srtAnalysisJob = computed(() => selectedJob.value?.config?.transcript_source === SRT_TRANSCRIPT_SOURCE)
const splitAsrJob = computed(() => selectedJob.value?.config?.asr_strategy === CHUNKED_ASR_STRATEGY)
const localWhisperJob = computed(() => selectedJob.value?.config?.asr_strategy === LOCAL_WHISPER_STRATEGY)
const splitAsrFailed = computed(() => splitAsrJob.value && selectedJob.value?.stages.some(stage => stage.stage_type === 'ASR' && stage.status === 'FAILED'))
const localWhisperSavedOnFailure = computed(() => localWhisperJob.value && selectedJob.value?.stages.some(stage =>
  stage.stage_type === 'ASR' && stage.status === 'FAILED' && stage.asr_chunk_progress))
const subtitleRecovery = computed(() => analysisSubtitleRecovery(selectedJob.value))
const completeCount = computed(() => selectedJob.value?.stages.filter(s => ['SUCCEEDED', 'SKIPPED'].includes(s.status)).length ?? 0)
const retryExplanation = computed(() => analysisRetryExplanation(selectedJob.value))
const resultsAvailable = computed(() => selectedJob.value?.status === 'REVIEW_READY' && !!currentVideo.value)
const topicResultsAvailable = computed(() => resultsAvailable.value && topicMode.value)
const toolSource = computed(() => selectedJob.value ?? continuation.value)
const toolsAvailable = computed(() => !!currentVideo.value && toolSource.value?.status === 'REVIEW_READY')
const topicToolsAvailable = computed(() => toolsAvailable.value && toolSource.value?.config?.analysis_mode === 'topics')
const sampleRoughCutAvailable = computed(() => fullWorkbench.value && isWorkbenchSampleAnalysis(currentVideo.value, toolSource.value))
const waitingRoughCutScope = computed(() => fullWorkbench.value ? waitingRoughCutSource(selectedJob.value, currentVideo.value) : null)
const waitingBriefPanel = ref<{ reservationId?: string | null; editing: boolean; canContinue: boolean; continueRoughCut(): void; scheduledClipId: string | null;
  awaitingScheduledClip: boolean; openScheduled(): void; waitingReservation: DeferredRoughCut | null } | null>(null)
// Follow only a freshly acknowledged submission on this screen. A history
// visit, receipt lookup, editor change or cancelled reservation must not
// steal focus when a delayed planner starts.
const followCut = shallowRef<{ job: string; reservation: string; version: number; tab: number } | null>(null)
function stopFollowingCut() { followCut.value = null }
watch([followCut, () => waitingBriefPanel.value?.scheduledClipId, () => waitingBriefPanel.value?.reservationId,
  topicResultsAvailable, activeTab, () => selectedJob.value?.id, () => selectedJob.value?.status,
  () => taskStudio.value?.playing, () => waitingBriefPanel.value?.editing,
  pending, online, editorsDirty, editorsPending], () => {
  const target = followCut.value, panel = waitingBriefPanel.value
  if (!target) return
  if (stopped || document.hidden || activeTab.value !== 'task' || requestedTab !== target.tab
    || selectionVersion !== target.version || selectedJob.value?.id !== target.job
    || ['FAILED', 'CANCELLED'].includes(selectedJob.value.status) || !online.value
    || taskStudio.value?.playing || panel?.editing || editorsDirty.value || editorsPending.value
    || (panel?.reservationId && panel.reservationId !== target.reservation)) {
    stopFollowingCut()
    return
  }
  if (!pending.value && topicResultsAvailable.value && panel?.reservationId === target.reservation && panel.scheduledClipId) {
    stopFollowingCut()
    notice.value = ''
    void setTab('clips', { clipRequestId: panel.scheduledClipId })
  }
}, { flush: 'post' })
const recoverableReservation = computed(() => selectedJob.value?.status === 'FAILED' && selectedJob.value.actions?.can_resume_from_asr
  ? waitingBriefPanel.value?.waitingReservation ?? null : null)
watch([() => waitingRoughCutScope.value?.jobId, () => waitingRoughCutScope.value?.videoHash], syncResumeRoughCutReceipt, { flush: 'sync' })
watch(() => recoverableReservation.value?.id, () => {
  if (analysisStartReview.value?.operation === 'resume-rough-cut') analysisStartReview.value = null
}, { flush: 'sync' })
const waitingBriefStore = new BrowserDraftStore(() => localStorage)
const activeEditor = computed<EditorPane | null>(() => {
  if (!resultsAvailable.value || activeTab.value === 'task') return null
  if (activeTab.value === 'topics') return topicMode.value ? 'topics' : 'products'
  return topicMode.value ? activeTab.value : null
})
let requestedTab = 0, openingTool = false
let editorEntry: { id: string; request: number; selection: number; mode: EditorEntry } | null = null
watch(() => selectedJob.value?.id, (id, previous) => {
  if (id === previous) return
  openedEditors.value = {}
  if (!openingTool) {
    const ready = selectedJob.value?.status === 'REVIEW_READY'
    const scope = waitingRoughCutScope.value
    const brief = ready && scope ? latestWaitingRoughCutBrief(waitingBriefStore, scope) : ''
    activeTab.value = ready && !brief ? topicMode.value ? 'clips' : 'topics' : 'task'
  }
  closeTasks()
})
function loadEditor(pane: EditorPane): Promise<boolean> {
  if (editorComponents[pane]) return Promise.resolve(true)
  const existing = editorLoads.get(pane)
  if (existing) return existing
  editorLoadErrors[pane] = false
  const loading = editorLoaders[pane]().then(module => {
    editorComponents[pane] = module.default
    return true
  }).catch(() => {
    editorLoadErrors[pane] = true
    return false
  }).finally(() => editorLoads.delete(pane))
  editorLoads.set(pane, loading)
  return loading
}
function editorOpened(pane: EditorPane) {
  return resultsAvailable.value && openedEditors.value[pane] === selectedJob.value?.id
}
async function openVisibleEditor() {
  const pane = activeEditor.value, id = selectedJob.value?.id, selection = selectionVersion
  if (!pane || !id) return
  const current = () => !stopped && activeEditor.value === pane && selectedJob.value?.id === id && selectionVersion === selection
  if (!await loadEditor(pane) || !current()) return
  openedEditors.value[pane] = id
  const entry = editorEntry
  if (!entry || entry.id !== id || entry.request !== requestedTab || entry.selection !== selection) return
  editorEntry = null
  await nextTick()
  if (!current() || entry.request !== requestedTab) return
  if (entry.mode === 'rough-cut') intentEditor.value?.openRoughCutComposer()
  else if (entry.mode === 'sample-rough-cut') {
    if (sampleRoughCutAvailable.value && !document.hidden) intentEditor.value?.openSampleRoughCutComposer()
  } else if (entry.mode === 'compose') intentEditor.value?.openComposer()
  else if (entry.mode === 'review') intentEditor.value?.openReview()
  else if (typeof entry.mode === 'object') {
    if (!topicResultsAvailable.value || pending.value || document.hidden) return
    if ('clipRequestId' in entry.mode) intentEditor.value?.openScheduledRequest(entry.mode.clipRequestId)
    else {
      const scope = waitingRoughCutScope.value
      const instruction = scope && waitingRoughCutText(entry.mode, scope)
      if (instruction) intentEditor.value?.openPreparedRoughCutComposer(instruction)
    }
  } else transcriptEditor.value?.openRangeSelection()
}
watch([activeEditor, () => selectedJob.value?.id], openVisibleEditor)
function reloadWorkbench() {
  if (!editorsDirty.value && !editorsPending.value && !pending.value) window.location.reload()
}
async function setTab(tab: WorkbenchTab, entry?: EditorEntry) {
  if (!fullWorkbench.value && (tab === 'agent' || entry === 'compose' || entry === 'rough-cut')) return
  if (entry === 'sample-rough-cut' && !sampleRoughCutAvailable.value) return
  if (typeof entry === 'object') {
    const scope = waitingRoughCutScope.value
    if (tab !== 'clips' || activeTab.value !== 'task' || !topicResultsAvailable.value || pending.value || document.hidden || !scope) return
    if (!('clipRequestId' in entry) && !waitingRoughCutText(entry, scope)) return
  }
  const request = ++requestedTab
  editorEntry = null
  if (tab === 'task' && openingTool) { selectionVersion++; openingTool = false }
  if (!selectedJob.value && tab !== 'task') {
    const id = continuation.value?.id
    if (!id || !toolsAvailable.value || (tab !== 'topics' && !topicToolsAvailable.value)) return
    openingTool = true
    await loadDetail(id)
    await nextTick()
    if (request !== requestedTab) return
    openingTool = false
    if (!resultsAvailable.value || toolSource.value?.id !== id) return
  }
  openingTool = false
  if ((tab === 'agent' || tab === 'transcript' || tab === 'clips') && !topicResultsAvailable.value) return
  if (tab === 'topics' && !resultsAvailable.value) return
  if (entry && selectedJob.value) editorEntry = { id: selectedJob.value.id, request, selection: selectionVersion, mode: entry }
  activeTab.value = tab
  if (entry) await openVisibleEditor()
}
function tabKey(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  const tabs: WorkbenchTab[] = topicToolsAvailable.value
    ? fullWorkbench.value ? ['clips', 'agent', 'transcript', 'topics', 'task'] : ['clips', 'transcript', 'topics', 'task']
    : toolsAvailable.value ? ['topics', 'task'] : ['task']
  event.preventDefault()
  const index = tabs.indexOf(activeTab.value)
  const next = event.key === 'Home' ? tabs[0]! : event.key === 'End' ? tabs.at(-1)! : tabs[(index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length]!
  setTab(next)
  void nextTick(() => document.getElementById(`workbench-tab-${next}`)?.focus())
}
function openNewAnalysis(useSrt = false) {
  if (!fullWorkbench.value) return
  closeTasks()
  selectVideo()
  if (selectedJob.value) return
  activeTab.value = 'task'; newRunSettings.value = true; closeTasks()
  splitAsr.value = false
  if (useSrt) {
    const videoId = selectedVideoId.value
    transcriptMode.value = 'srt'
    void nextTick(() => {
      if (selectedVideoId.value === videoId && !selectedJob.value && activeTab.value === 'task' && transcriptMode.value === 'srt')
        document.getElementById('analysis-srt-picker')?.focus()
    })
  }
}
function openTask(id: string) {
  requestedTab++; openingTool = false
  closeTasks()
  void loadDetail(id)
}
async function openAssetRoughCut({ request: reservation }: AssetRoughCut) {
  const { job_id, video_id, video_sha256, generation, clip_request_id } = reservation
  const assetSelected = () => !stopped && fullWorkbench.value && online.value && !document.hidden
    && activeTab.value === 'task' && !newRunSettings.value && !pending.value && !editorsDirty.value && !editorsPending.value
    && currentVideo.value?.id === video_id && currentVideo.value.content_hash === video_sha256
  if (selectedJob.value || !assetSelected()) return
  const request = ++requestedTab
  editorEntry = null
  openingTool = true
  const matches = (job: AnalysisJob | null) => {
    const source = waitingRoughCutSource(job, currentVideo.value)
    return source?.jobId === job_id && source.videoId === video_id
      && source.videoHash === video_sha256 && source.generation === generation
  }
  await loadDetail(job_id, false, false, job => {
    if (request !== requestedTab || !assetSelected()) return false
    if (!matches(job)) throw new SnapshotError()
    return true
  })
  // Keep the task pane active while the default selected-job watcher runs.
  await nextTick()
  if (request !== requestedTab) return
  openingTool = false
  if (!assetSelected() || !matches(selectedJob.value)) return
  const tab = clip_request_id && topicResultsAvailable.value ? 'clips' : 'task'
  if (tab === 'clips' && clip_request_id) await setTab('clips', { clipRequestId: clip_request_id })
  if (matches(selectedJob.value) && activeTab.value === tab && document.activeElement === document.body) {
    document.getElementById(`workbench-tab-${tab}`)?.focus()
  }
}
async function chooseUpload() {
  if (!fullWorkbench.value) return
  cancelSampleRead()
  closeTasks()
  // The file input lives in main, which is inert while the task drawer is open.
  await nextTick()
  uploadPanel.value?.chooseFile()
}
function dropVideo(event: DragEvent) {
  dragOver.value = false
  const files = event.dataTransfer?.files
  if (!fullWorkbench.value || !files?.length || pending.value) return
  cancelSampleRead()
  void uploadPanel.value?.uploadFiles(Array.from(files))
}
async function chooseSourceImport() {
  if (!fullWorkbench.value) return
  cancelSampleRead()
  closeTasks()
  await nextTick()
  sourceImportPanel.value?.open()
}
function closeTasks() {
  if (!mobileTasksOpen.value) return
  mobileTasksOpen.value = false
  void nextTick(() => document.getElementById('workbench-task-toggle')?.focus())
}
function latestSnapshot(incoming: AnalysisJob) {
  const candidates = [selectedJob.value, jobs.value.find(job => job.id === incoming.id)]
  // Equal versions remain refreshable: a Java restart may change the current
  // max_attempts configuration without changing this persisted job version.
  return candidates.reduce<AnalysisJob>((latest, known) => newestAnalysisSnapshot(known, latest), incoming)
}
function applySelectedSnapshot(snapshot: AnalysisJob) {
  const latest = latestSnapshot(snapshot)
  const index = jobs.value.findIndex(job => job.id === latest.id)
  if (index >= 0) jobs.value[index] = latest
  // Updating status must never unmount an editor with unsaved or in-flight changes.
  if (selectedJob.value?.id === latest.id && selectedJob.value.status === 'REVIEW_READY'
      && latest.status !== 'REVIEW_READY' && (editorsDirty.value || editorsPending.value)) return
  selectedJob.value = latest; selectedVideoId.value = latest.video_id
}
function adoptHttpSnapshot(snapshot: AnalysisJob) {
  const latest = latestSnapshot(snapshot)
  if (taskStream.resourceId !== latest.id) {
    applySelectedSnapshot(latest); taskStream.select(latest.id, latest)
  } else {
    const accepted = taskStream.acceptHttp(latest)
    if (accepted) applySelectedSnapshot(accepted)
  }
}
function originalVideoName(id: string) { return videos.value.find(v => v.id === id)?.original_filename ?? `视频 ${id.slice(0, 8)}` }
function videoName(id: string) { return videoAliases.names.get(id) || originalVideoName(id) }
const importVideoTitles = computed(() => new Map(videos.value.map(video => [video.id, videoName(video.id)])))
function videoSearchText(id: string) { return videoSearchName(originalVideoName(id), videoAliases.names.get(id)) }
function stageLabel(type: string) {
  if (selectedJob.value?.config?.topic_strategy === TRANSCRIPT_INDEX) {
    if (type === 'SEGMENT') return '建立原句索引'
    if (type === 'TIMELINE') return '核对原句时间线'
  }
  if (selectedJob.value?.resumed_from_job_id && type === 'MEDIA') return srtAnalysisJob.value ? '复用媒体准备' : '复用音频'
  if (type === 'ASR' && srtAnalysisJob.value) return selectedJob.value?.resumed_from_job_id ? '复用已导入字幕' : '导入已有字幕'
  if (selectedJob.value?.resumed_from_job_id && type === 'ASR') return '复用语音转写'
  if (type === 'ASR' && localWhisperJob.value) return '本地 Whisper 转写'
  return type === 'SEGMENT' && topicMode.value ? '话题解析' : stageNames[type] ?? type
}
function date(value: string) { return new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) }
function formatError(error: unknown) {
  const code = error instanceof ApiError ? error.code : error instanceof SnapshotError ? 'INVALID_SERVER_RESPONSE' : 'CLIENT_ERROR'
  const translated: Record<string, string> = {
    NETWORK_UNAVAILABLE: '无法连接服务，请检查 Java 服务是否正在运行。',
    REQUEST_TIMEOUT: '请求超时。创建任务可再次点击，系统会复用幂等键。',
    ATTEMPTS_EXHAUSTED: '阶段执行次数已耗尽，请创建新的分析任务。新任务使用独立的模型调用预算。',
    TEXT_RECOVERY_EXHAUSTED: '本次文本请求的恢复次数或等待窗口已耗尽。请使用“复用转写重新分析”，设置新的文本请求预算。',
    RESUME_REQUIRES_TOPICS: '只有话题分析任务支持复用转写重新分析。',
    JOB_NOT_RESUMABLE: '仅失败、已取消或已完成话题分析的任务可以复用转写，请刷新状态。',
    PREPARATION_NOT_READY: '原任务的音频或转写尚未完成，暂时无法复用。',
    PREPARATION_SOURCE_INVALID: '原任务的音频或转写来源校验未通过，请检查源文件和已保存产物。',
    JOB_NOT_RETRYABLE: '任务当前不可重试，请刷新状态。',
    JOB_NOT_CANCELLABLE: '任务当前不可取消，请刷新状态。',
    INVALID_SERVER_RESPONSE: '任务返回的数据不完整或不匹配，已保留上次有效状态。',
    JOB_SRT_UNAVAILABLE: '当前服务未提供字幕分析。可保留已选字幕，更新服务后重试。',
    JOB_CHUNKED_ASR_UNAVAILABLE: '当前服务未提供分段转写。可更新工作台后重试，也可取消勾选改用整段转写。',
    LOCAL_WHISPER_UNAVAILABLE: '未检测到可执行本地 Whisper 转写的 Worker。启动已安装本地模型的 Worker 后再试。',
    LOCAL_WHISPER_RECEIPT_PENDING: '这条视频的本地 Whisper 分析有一笔提交待核对，请先处理原提交。',
    JOB_SRT_RECEIPT_PENDING: '这条素材有待核对的字幕分析提交，请先核对原提交。',
    ANALYSIS_ROUGH_CUT_RECEIPT_PENDING: '这条素材有一笔分析与粗剪预约待核对。请先处理原提交。',
    INVALID_ANALYSIS_ROUGH_CUT_RECEIPT: '未能核对原分析与粗剪预约，已保留原提交。',
    INVALID_RESUME_ROUGH_CUT: '无法重新分析并接续粗剪，请核对新上限和原预约。',
    RESUME_ROUGH_CUT_RECEIPT_PENDING: '这次分析有一笔接续粗剪提交待核对。请先核对原提交。',
    RESUME_ROUGH_CUT_UNAVAILABLE: '当前服务暂不支持联动恢复。可更新服务，或仅复用转写重新分析。',
    RESUME_ROUGH_CUT_REPLAY_UNAVAILABLE: '当前服务无法重试。原提交已保留，可在更新服务后核对。',
    DEFERRED_ROUGH_CUT_NOT_WAITING: '原粗剪预约已经变化，请刷新后核对。',
    DEFERRED_ROUGH_CUT_SCOPE_CHANGED: '粗剪预约与当前原片或任务不匹配。',
    INVALID_DEFERRED_ROUGH_CUT: '请填写粗剪要求，并选择 2～24 次文本模型调用上限。',
    INVALID_SUBTITLE_SRT: '这份字幕未通过校验。请检查 UTF-8 编码和时间码，确保字幕按时间排列、各段互不重叠。',
  }
  const message = translated[code] ?? `操作未完成：${code}`
  return error instanceof ApiError && error.requestId ? `${message}（请求 ${error.requestId}）` : message
}
function showError(error: unknown) { errorMessage.value = formatError(error) }
function connectionFailure(error: unknown) { return error instanceof ApiError && isConnectionErrorCode(error.code) }
function dismissErrors() { errorMessage.value = ''; listConnectionError.value = ''; detailConnectionError.value = '' }
async function handoffAgentClip(prefill: (editor: NonNullable<typeof intentEditor.value>) => boolean, failure: string, success: string) {
  const id = selectedJob.value?.id, version = selectionVersion, request = ++requestedTab
  if (!id) return
  const current = () => !stopped && selectionVersion === version && requestedTab === request
    && selectedJob.value?.id === id && topicResultsAvailable.value && activeTab.value === 'agent'
  if (!current()) return
  const loaded = await loadEditor('clips')
  if (!current()) return
  if (!loaded) { errorMessage.value = '剪辑工具加载失败，请重试送到剪辑要求。'; return }
  openedEditors.value.clips = id
  // Mount briefly in the background so its prefill guard can read its own pending receipt.
  await nextTick()
  if (!current()) return
  if (!intentEditor.value || !prefill(intentEditor.value)) { errorMessage.value = failure; return }
  activeTab.value = 'clips'
  notice.value = success
}
function useAgentClipInstruction(value: string) {
  void handoffAgentClip(editor => editor.prefillInstruction(value), '剪辑区域有未提交内容或正在提交，请先处理后再填入助手建议。',
    '剪辑要求已填入，请核对后点击“查找片段”。')
}
function useAgentClipAnchor(value: AnswerClipSelection) {
  if (value.binding.job_id !== selectedJob.value?.id || value.binding.video_id !== currentVideo.value?.id || value.binding.source_hash !== currentVideo.value?.content_hash) {
    errorMessage.value = '原句来源与当前视频不匹配。'
    return
  }
  void handoffAgentClip(editor => editor.prefillAnswerClip(value), '剪辑区域有未提交内容或来源变动，请先核对并处理当前草稿。',
    '所选原句与回答来源已填入单目标剪辑要求，请核对后手动查找片段。')
}
async function loadDetail(id: string, background = false, allowPending = false, accept?: (result: AnalysisJob) => boolean) {
  if (stopped || !canSelect(id, allowPending)) return
  const version = background ? selectionVersion : ++selectionVersion
  if (!background) { detailRecovery.cancel(); detailConnectionError.value = '' }
  if (selectedJob.value?.id !== id) taskStream.select(null)
  try {
    const raw = await api<unknown>(`/api/jobs/${encodeURIComponent(id)}`)
    if (stopped || version !== selectionVersion || !canSelect(id, allowPending)) return
    const result = parseAnalysisSnapshot(raw, id)
    if (accept && (!accept(result) || !accept(latestSnapshot(result)))) return
    if (!background && selectedJob.value?.id !== result.id) notice.value = ''
    adoptHttpSnapshot(result)
    if (!background) {
      try { localStorage.setItem('livecut.last-video', result.video_id) } catch { /* optional local preference */ }
    }
    const url = new URL(location.href); url.searchParams.set('job', id); history.replaceState({}, '', url)
    if (!videos.value.some(v => v.id === result.video_id)) {
      const video = await api<VideoAsset>(`/api/videos/${encodeURIComponent(result.video_id)}`)
      if (!stopped && !videos.value.some(v => v.id === video.id)) videos.value.push(video)
    }
    if (stopped || version !== selectionVersion) return
    detailConnectionError.value = ''; detailRecovery.cancel()
  } catch (error) {
    if (version === selectionVersion) {
      if (connectionFailure(error)) {
        detailConnectionError.value = formatError(error)
        if (!background && !accept) detailRecovery.queue(id, version)
      } else {
        detailConnectionError.value = ''; detailRecovery.cancel(); showError(error)
      }
    }
  } finally {
    if (!stopped && version === selectionVersion && selectedJob.value && taskStream.resourceId === null) taskStream.select(selectedJob.value.id, selectedJob.value)
  }
}
function canSelect(id: string, allowPending = false) {
  if (pending.value && !allowPending) { errorMessage.value = '请等待当前操作完成，再切换任务。'; return false }
  if (selectedJob.value?.id === id) return true
  if (editorsPending.value) { errorMessage.value = '审核、剪辑方案或对话正在提交，请稍后再切换任务。'; return false }
  if (editorsDirty.value) { errorMessage.value = '审核、剪辑方案或对话有未提交内容，请先保存或在相应区域放弃修改。'; return false }
  return true
}
async function refresh() {
  if (refreshing || stopped) return
  refreshing = true
  const selectedAtStart = selectedJob.value?.id, versionAtStart = selectionVersion
  try {
    const [videoPage, jobPage] = await Promise.all([api<Page<VideoAsset>>('/api/videos?limit=100&offset=0'), api<Page<AnalysisJob>>('/api/jobs?limit=100&offset=0')])
    if (stopped) return
    const selected = currentVideo.value
    videos.value = videoPage.items
    if (selected && !videos.value.some(v => v.id === selected.id)) videos.value.push(selected)
    jobs.value = jobPage.items.map(item => latestSnapshot(parseAnalysisSnapshot(item, item.id))); online.value = true; listConnectionError.value = ''
    if (!selectedVideoId.value && videos.value[0]) {
      let previous = ''
      try { previous = localStorage.getItem('livecut.last-video') ?? '' } catch { /* optional local preference */ }
      selectedVideoId.value = videos.value.find(video => video.id === previous)?.id ?? videos.value[0].id
    }
    if (selectedAtStart && selectedJob.value?.id === selectedAtStart && selectionVersion === versionAtStart) {
      const snapshot = jobs.value.find(job => job.id === selectedAtStart)
      if (snapshot) adoptHttpSnapshot(snapshot)
    }
    const recoveryId = detailRecovery.next(selectionVersion, !!pending.value || editorsDirty.value || editorsPending.value)
    if (recoveryId) await loadDetail(recoveryId, true)
  } catch (error) {
    online.value = false
    if (connectionFailure(error)) listConnectionError.value = formatError(error)
    else { listConnectionError.value = ''; showError(error) }
  }
  finally { refreshing = false; loading.value = false }
}
function selectVideo() {
  if (pending.value) {
    selectedVideoId.value = selectedJob.value?.video_id ?? selectedVideoId.value
    errorMessage.value = '请等待当前操作完成，再新建或切换分析。'; return
  }
  if (editorsPending.value) {
    selectedVideoId.value = selectedJob.value?.video_id ?? selectedVideoId.value
    errorMessage.value = '审核、剪辑方案或对话正在提交，请稍后再切换任务。'; return
  }
  if (editorsDirty.value) {
    selectedVideoId.value = selectedJob.value?.video_id ?? selectedVideoId.value
    errorMessage.value = '审核、剪辑方案或对话有未提交内容，请先保存或在相应区域放弃修改。'; return
  }
  requestedTab++; openingTool = false
  detailRecovery.cancel(); detailConnectionError.value = ''
  notice.value = ''
  selectedJob.value = null; selectionVersion++; taskStream.select(null)
  newRunSettings.value = false
  const url = new URL(location.href); url.searchParams.delete('job'); history.replaceState({}, '', url)
}
function canStartUpload() {
  if (!fullWorkbench.value) return false
  if (pending.value && pending.value !== 'upload') { errorMessage.value = '请等待当前操作完成，再上传视频。'; return false }
  if (editorsPending.value) { errorMessage.value = '请等待审核、剪辑方案或对话提交完成，再上传新视频。'; return false }
  if (editorsDirty.value) { errorMessage.value = '请先保存或放弃审核、剪辑方案修改或对话输入，再上传新视频。'; return false }
  return true
}
function uploadBusy(value: boolean) {
  if (value) pending.value = 'upload'
  else if (pending.value === 'upload') pending.value = ''
}
function canStartSourceImport() {
  if (!fullWorkbench.value) return false
  if (pending.value && pending.value !== 'source-import') { errorMessage.value = '请等待当前操作完成，再导入链接。'; return false }
  if (editorsPending.value) { errorMessage.value = '请等待审核、剪辑方案或对话提交完成，再使用导入视频。'; return false }
  if (editorsDirty.value) { errorMessage.value = '请先保存或放弃审核、剪辑方案修改或对话输入，再使用导入视频。'; return false }
  return true
}
function sourceImportBusy(value: boolean) {
  if (value) pending.value = 'source-import'
  else if (pending.value === 'source-import') pending.value = ''
}
function cancelSampleRead() {
  sampleRead?.abort(); sampleRead = null; sampleLoading.value = false
}
watch([selectedVideoId, () => selectedJob.value?.id, fullWorkbench, online, () => existingSample.value?.id,
  pending, editorsDirty, editorsPending, selectedSrt, srtReceipt, srtReading], () => {
  if (sampleRead) cancelSampleRead()
  sampleError.value = ''
}, { flush: 'sync' })
async function importWorkbenchSample() {
  if (sampleLoading.value || !canImportSample.value || !uploadPanel.value || !canStartUpload()) return
  sampleError.value = ''
  if (existingSample.value) {
    pickAsset(existingSample.value)
    if (!continuation.value) await useSampleSubtitle()
    return
  }
  closeTasks()
  const version = selectionVersion, controller = new AbortController()
  sampleRead = controller; sampleLoading.value = true
  let timedOut = false
  const timeout = window.setTimeout(() => { timedOut = true; controller.abort() }, 15000)
  try {
    const files = await loadWorkbenchSample(sampleVideoUrl, sampleSubtitleText, controller.signal)
    if (stopped || sampleRead !== controller || controller.signal.aborted || version !== selectionVersion
      || !canImportSample.value || !uploadPanel.value || !canStartUpload()) return
    sampleRead = null; sampleLoading.value = false; window.clearTimeout(timeout)
    await uploadPanel.value.uploadFiles(files)
  } catch (error) {
    if (!stopped && sampleRead === controller && version === selectionVersion && canImportSample.value
      && (timedOut || !controller.signal.aborted)) sampleError.value = timedOut
        ? '读取样片超时，请重试或上传自己的视频。' : '无法读取内置样片，请重试或上传自己的视频和字幕。'
  } finally {
    window.clearTimeout(timeout)
    if (sampleRead === controller) { sampleRead = null; sampleLoading.value = false }
  }
}
function uploadStarted() { cancelSampleRead(); uploadSelectionVersion = selectionVersion; errorMessage.value = ''; notice.value = '' }
async function uploaded(video: VideoAsset, subtitle?: AnalysisSrt) {
  if (stopped) return
  if (!videos.value.some(item => item.id === video.id)) videos.value.unshift(video)
  // A delayed upload must not replace a task the user opened or edited while it ran.
  if (selectionVersion === uploadSelectionVersion && !editorsDirty.value && !editorsPending.value
    && !(subtitle && (selectedSrt.value || srtReceipt.value || srtReading.value))) {
    selectedVideoId.value = video.id; selectVideo()
    activeTab.value = 'task'
    notice.value = '视频已保存。'
    const reservation = analysisRoughCutReceipt.value
    if (subtitle && !srtReceipt.value && (!reservation || reservation.analysis.mode === 'srt' && subtitle.sha256 === reservation.analysis.subtitle_sha256)) {
      srtReadVersion++; cancelImportedSubtitleRead(); importedSubtitleFailed.value = false
      selectedSrt.value = subtitle; srtError.value = ''; transcriptMode.value = 'srt'; newRunSettings.value = true
      notice.value = '已配对视频与字幕，跳过语音转写。'
      void nextTick(() => document.getElementById('analysis-rough-cut-instruction')?.focus())
    } else if (subtitle) notice.value = '视频已保存。这条视频的分析提交待核对，配套字幕未替换原提交。'
    else void nextTick(() => (document.getElementById('analysis-rough-cut-instruction') ?? document.getElementById('source-video'))?.focus())
  } else notice.value = '视频已保存。当前审核和任务选择保持不变，可在视频来源中选择新视频。'
  await refresh()
}
function getSrtReceipt(video: VideoAsset): SrtAnalysisReceipt | null {
  const raw = localStorage.getItem(srtAnalysisStorageKey(video.id))
  try { return parseSrtAnalysisReceipt(raw ? JSON.parse(raw) : null, video) }
  catch { return null }
}
function syncSrtReceipt() {
  let value: SrtAnalysisReceipt | null = null
  try { if (selectedSourceVideo.value) value = getSrtReceipt(selectedSourceVideo.value) } catch { /* The create action checks storage before a POST. */ }
  srtReceipt.value = value
  if (value) {
    cancelImportedSubtitleRead()
    transcriptMode.value = 'srt'
  }
  if (value?.key !== absentSrtKey.value) absentSrtKey.value = ''
}
function getLocalWhisperReceipt(video: VideoAsset) {
  const raw = localStorage.getItem(localWhisperStorageKey(video.id))
  if (!raw) return null
  try { return parseLocalWhisperReceipt(JSON.parse(raw), video) } catch { return null }
}
function syncLocalWhisperReceipt() {
  const video = selectedSourceVideo.value
  let value: LocalWhisperReceipt | null = null
  try { if (video) value = getLocalWhisperReceipt(video) } catch { /* Required storage is checked again before writing. */ }
  const previousKey = localWhisperReceipt.value?.key
  localWhisperReceipt.value = value
  if (value) transcriptMode.value = 'local'
  else if (previousKey && transcriptMode.value === 'local') transcriptMode.value = srtReceipt.value ? 'srt' : 'asr'
  if (value?.key !== absentLocalWhisperKey.value) absentLocalWhisperKey.value = ''
}
function sameLocalWhisperReceipt(left: LocalWhisperReceipt | null, right: LocalWhisperReceipt) {
  return !!left && JSON.stringify(left) === JSON.stringify(right)
}
async function clearLocalWhisperReceipt(video: VideoAsset, receipt: LocalWhisperReceipt) {
  const cleared = await withSrtReceiptLock(video, () => {
    const current = getLocalWhisperReceipt(video)
    if (!current) return true
    if (!sameLocalWhisperReceipt(current, receipt)) return false
    localStorage.removeItem(localWhisperStorageKey(video.id))
    return true
  })
  syncLocalWhisperReceipt()
  return cleared
}
function localWhisperScopeCurrent(video: VideoAsset, version: number) {
  return srtScopeCurrent(video, version) && activeTab.value === 'task' && !document.hidden && !selectedJob.value
}
async function acceptLocalWhisperJob(raw: unknown, video: VideoAsset, receipt: LocalWhisperReceipt, version: number) {
  if (!localWhisperScopeCurrent(video, version)) return
  if (!raw || typeof raw !== 'object' || !('id' in raw) || typeof raw.id !== 'string') throw new SnapshotError()
  const job = parseAnalysisSnapshot(raw, raw.id)
  if (!localWhisperResponseMatches(job, receipt)) throw new SnapshotError()
  const accepted = latestSnapshot(job)
  const index = jobs.value.findIndex(value => value.id === accepted.id)
  if (index >= 0) jobs.value[index] = accepted
  else jobs.value.unshift(accepted)
  const cleared = await clearLocalWhisperReceipt(video, receipt)
  if (!localWhisperScopeCurrent(video, version)) return
  if (cleared && !localWhisperReceipt.value && !editorsDirty.value && !editorsPending.value) {
    adoptHttpSnapshot(accepted)
    const url = new URL(location.href); url.searchParams.set('job', accepted.id); history.replaceState({}, '', url)
  }
  notice.value = '已核对本地 Whisper 分析任务。语音转写在 Worker 上运行，云端 ASR 调用为 0 次。'
  await refresh()
}
async function submitLocalWhisperJob(reviewed?: AnalysisStartReview, replay = false) {
  const video = selectedSourceVideo.value
  if (stopped || !video || !fullWorkbench.value || !online.value || pending.value || activeTab.value !== 'task' || document.hidden || selectedJob.value) return
  const original = localWhisperReceipt.value
  if (replay ? !original || absentLocalWhisperKey.value !== original.key : !!original || !!srtReceipt.value) return
  let config: LocalWhisperReceipt['config']
  if (original) config = original.config
  else {
    if (!Number.isInteger(maxTextCalls.value) || maxTextCalls.value < 1 || maxTextCalls.value > 100) {
      errorMessage.value = '文本请求上限须为 1～100 的整数。'; return
    }
    if (!localWhisperReady.value) { showError(new ApiError('LOCAL_WHISPER_UNAVAILABLE')); return }
    try { config = localWhisperSettings(newAnalysisConfig(visualProvider.value, maxTextCalls.value, maxOcrFrames.value)) }
    catch (error) { errorMessage.value = error instanceof RangeError ? error.message : '画面取样配置无效。'; return }
    if (!allowAnalysisStart('create', JSON.stringify({ video_id: video.id, config }), reviewed)) return
  }
  const afterGeneration = jobs.value.reduce((latest, job) => job.video_id === video.id ? Math.max(latest, job.generation) : latest, 0)
  const setupVersion = analysisSetupVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  const version = ++selectionVersion
  pending.value = 'create'; errorMessage.value = ''; notice.value = ''
  try {
    const capability = parseLocalWhisperCapability(await api<unknown>(LOCAL_WHISPER_CAPABILITY))
    if (!localWhisperScopeCurrent(video, version)) return
    if (!capability?.workerAvailable) throw new ApiError('LOCAL_WHISPER_UNAVAILABLE')
    const receipt = await withSrtReceiptLock(video, () => {
      if (!localWhisperScopeCurrent(video, version)) return null
      if (!original && setupVersion !== analysisSetupVersion) {
        notice.value = '分析前检查或输入已变化，请核对后重新创建任务。'
        return null
      }
      const stored = getLocalWhisperReceipt(video)
      if (original ? !sameLocalWhisperReceipt(stored, original) : !!stored || !!getSrtReceipt(video) || !!getAnalysisRoughCutReceipt(video)) {
        throw new ApiError('LOCAL_WHISPER_RECEIPT_PENDING')
      }
      if (original) return original
      const value = parseLocalWhisperReceipt({ key: crypto.randomUUID(), video_id: video.id, video_sha256: video.content_hash,
        after_generation: afterGeneration, config }, video)
      if (!value) throw new SnapshotError()
      localStorage.setItem(localWhisperStorageKey(video.id), JSON.stringify(value))
      if (!sameLocalWhisperReceipt(getLocalWhisperReceipt(video), value)) throw new ApiError('LOCAL_WHISPER_RECEIPT_PENDING')
      return value
    })
    if (!receipt || !localWhisperScopeCurrent(video, version)) return
    localWhisperReceipt.value = receipt; absentLocalWhisperKey.value = ''
    const raw = await post<unknown>('/api/jobs', { video_id: video.id, config: receipt.config }, { 'Idempotency-Key': receipt.key })
    await acceptLocalWhisperJob(raw, video, receipt, version)
  } catch (error) {
    if (localWhisperScopeCurrent(video, version)) {
      syncLocalWhisperReceipt()
      showError(error instanceof ApiError && error.status === 404 && !localWhisperReceipt.value
        ? new ApiError('LOCAL_WHISPER_UNAVAILABLE') : error)
    }
  } finally { if (version === selectionVersion) pending.value = '' }
}
async function reconcileLocalWhisperJob(discard = false) {
  const video = selectedSourceVideo.value, receipt = localWhisperReceipt.value
  if (!video || !receipt || stopped || pending.value || !online.value || activeTab.value !== 'task' || document.hidden || selectedJob.value
    || discard && absentLocalWhisperKey.value !== receipt.key) return
  const version = ++selectionVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  pending.value = 'local-whisper-check'; errorMessage.value = ''; notice.value = ''; absentLocalWhisperKey.value = ''
  try {
    const raw = await api<unknown>(`/api/jobs/submissions/${receipt.key}`)
    await acceptLocalWhisperJob(raw, video, receipt, version)
  } catch (error) {
    if (!localWhisperScopeCurrent(video, version)) return
    if (error instanceof ApiError && error.status === 404 && error.code === 'JOB_SUBMISSION_NOT_FOUND') {
      try {
        if (!sameLocalWhisperReceipt(getLocalWhisperReceipt(video), receipt)) {
          syncLocalWhisperReceipt(); throw new ApiError('LOCAL_WHISPER_RECEIPT_PENDING')
        }
        if (discard) {
          const cleared = await clearLocalWhisperReceipt(video, receipt)
          if (cleared && localWhisperScopeCurrent(video, version)) notice.value = '已放弃原本地 Whisper 分析设置。'
        } else absentLocalWhisperKey.value = receipt.key
      } catch (failure) { if (localWhisperScopeCurrent(video, version)) showError(failure) }
    } else showError(error)
  } finally { if (version === selectionVersion) pending.value = '' }
}
async function selectSrtFile(event: Event) {
  const input = event.currentTarget as HTMLInputElement, file = input.files?.[0]
  input.value = ''
  if (file) await stageSrtFile(file)
}
async function useSampleSubtitle() {
  if (!canUseSampleSubtitle.value) return
  const version = selectionVersion, videoId = selectedVideoId.value
  const current = () => !stopped && version === selectionVersion && selectedVideoId.value === videoId
    && fullWorkbench.value && activeTab.value === 'task' && !selectedJob.value && !pending.value && !srtReceipt.value
    && !editorsDirty.value && !editorsPending.value && isWorkbenchSampleVideo(selectedSourceVideo.value)
  transcriptMode.value = 'srt'
  await stageSrtFile(workbenchSampleSubtitle(sampleSubtitleText), { ...workbenchSampleSubtitleIdentity, current })
  await nextTick()
  if (current() && !document.hidden && selectedSrt.value?.sha256 === workbenchSampleSubtitleIdentity.sha256)
    document.getElementById('analysis-srt-picker')?.focus()
}
async function stageSrtFile(file: File, expected?: { sha256: string; sizeBytes: number; current(): boolean }) {
  if (pending.value) return
  const version = ++srtReadVersion
  cancelImportedSubtitleRead()
  importedSubtitleFailed.value = false
  selectedSrt.value = null; srtReading.value = true; srtError.value = ''
  try {
    const value = await readAnalysisSrt(file)
    if (stopped || version !== srtReadVersion) return
    if (expected && !expected.current()) return
    if (expected && (file.size !== expected.sizeBytes || value.sha256 !== expected.sha256))
      throw new Error('配套样片字幕校验失败，请选择自己的字幕文件。')
    selectedSrt.value = value
    const combined = analysisRoughCutReceipt.value?.analysis
    const originalHash = srtReceipt.value?.subtitle_sha256 ?? (combined?.mode === 'srt' ? combined.subtitle_sha256 : undefined)
    if (originalHash && value.sha256 !== originalHash) srtError.value = '这份字幕与原提交不同。请重新选择原字幕文件。'
  } catch (error) {
    if (!stopped && version === srtReadVersion) srtError.value = error instanceof Error ? error.message : '无法读取这份字幕。'
  } finally {
    if (!stopped && version === srtReadVersion) srtReading.value = false
  }
}
async function discoverImportedSubtitle(video: VideoAsset, signal: AbortSignal) {
  try {
    const raw = await api<unknown>(`/api/videos/${encodeURIComponent(video.id)}/imported-subtitle`, { signal })
    if (!signal.aborted && !stopped && selectedSourceVideo.value?.id === video.id
      && selectedSourceVideo.value.content_hash === video.content_hash) importedSubtitle.value = parseImportedSubtitle(raw, video)
  } catch { /* Imported subtitles are optional, including on earlier servers. */ }
}
function cancelImportedSubtitleRead() {
  const controller = importedSubtitleRead.value
  if (!controller) return
  importedSubtitleRead.value = null
  srtReading.value = false
  controller.abort()
}
async function stageImportedSubtitle() {
  const video = selectedSourceVideo.value, descriptor = importedSubtitle.value
  if (!video || !descriptor || descriptor.video_id !== video.id || descriptor.video_sha256 !== video.content_hash
    || !canStageImportedSubtitle.value || srtReading.value) return
  syncSrtReceipt()
  if (srtReceipt.value) return

  const version = selectionVersion, readVersion = ++srtReadVersion, mode = transcriptMode.value
  const controller = new AbortController()
  importedSubtitleRead.value = controller
  importedSubtitleFailed.value = false; srtReading.value = true; srtError.value = ''
  const current = () => srtScopeCurrent(video, version) && srtReadVersion === readVersion
    && importedSubtitleRead.value === controller && importedSubtitle.value === descriptor
    && canStageImportedSubtitle.value && transcriptMode.value === mode
  try {
    const raw = await api<unknown>(`/api/videos/${encodeURIComponent(video.id)}/imported-subtitle/content`, { signal: controller.signal })
    if (!current()) return
    const subtitle = await readImportedSubtitle(raw, descriptor)
    if (!current()) return
    await withSrtReceiptLock(video, () => {
      if (!current()) return
      if (getSrtReceipt(video)) { syncSrtReceipt(); return }
      const combined = analysisRoughCutReceipt.value?.analysis
      if (combined?.mode === 'srt' && subtitle.sha256 !== combined.subtitle_sha256) {
        srtError.value = '随链接导入的字幕与原提交不同。请选择原字幕文件。'
        return
      }
      selectedSrt.value = subtitle
      transcriptMode.value = 'srt'
    })
  } catch {
    if (current()) importedSubtitleFailed.value = true
  } finally {
    if (!stopped && importedSubtitleRead.value === controller) { importedSubtitleRead.value = null; srtReading.value = false }
  }
}
function srtScopeCurrent(video: VideoAsset, version: number) {
  return !stopped && version === selectionVersion && selectedSourceVideo.value?.id === video.id
    && selectedSourceVideo.value.content_hash === video.content_hash
}
function sameSrtReceipt(left: SrtAnalysisReceipt | null, right: SrtAnalysisReceipt) {
  return !!left && JSON.stringify(left) === JSON.stringify(right)
}
async function withSrtReceiptLock<T>(video: VideoAsset, change: () => T): Promise<T> {
  return navigator.locks ? navigator.locks.request(srtAnalysisStorageKey(video.id), change) : change()
}
async function clearSrtReceipt(video: VideoAsset, receipt: SrtAnalysisReceipt) {
  const cleared = await withSrtReceiptLock(video, () => {
    const current = getSrtReceipt(video)
    if (!current) return true
    if (!sameSrtReceipt(current, receipt)) return false
    localStorage.removeItem(srtAnalysisStorageKey(video.id))
    return true
  })
  syncSrtReceipt()
  return cleared
}
async function acceptSrtJob(raw: unknown, video: VideoAsset, receipt: SrtAnalysisReceipt, version: number) {
  if (!srtScopeCurrent(video, version)) return
  if (!raw || typeof raw !== 'object' || !('id' in raw) || typeof raw.id !== 'string') throw new SnapshotError()
  const job = parseAnalysisSnapshot(raw, raw.id)
  if (!srtAnalysisResponseMatches(job, receipt)) throw new SnapshotError()
  const accepted = latestSnapshot(job)
  const index = jobs.value.findIndex(value => value.id === accepted.id)
  if (index >= 0) jobs.value[index] = accepted
  else jobs.value.unshift(accepted)
  const cleared = await clearSrtReceipt(video, receipt)
  if (!srtScopeCurrent(video, version)) return
  if (cleared && !srtReceipt.value) {
    selectedSrt.value = null; transcriptMode.value = 'asr'; srtError.value = ''
    if (!editorsDirty.value && !editorsPending.value) {
      adoptHttpSnapshot(accepted)
      const url = new URL(location.href); url.searchParams.set('job', accepted.id); history.replaceState({}, '', url)
    }
  }
  notice.value = '已核对字幕分析任务。使用已提交的字幕，ASR 调用为 0 次。'
  await refresh()
}
async function submitSrtJob(replay = false, reviewed?: AnalysisStartReview) {
  if (stopped || !fullWorkbench.value) return
  const video = selectedSourceVideo.value, subtitle = selectedSrt.value
  const original = replay ? srtReceipt.value : null
  if (!video || !subtitle || srtReading.value || pending.value || !online.value || (replay && (!original || !canReplaySrt.value))) return
  let config: SrtAnalysisReceipt['config']
  if (original) config = original.config
  else {
    if (!Number.isInteger(maxTextCalls.value) || maxTextCalls.value < 1 || maxTextCalls.value > 100) {
      errorMessage.value = '文本请求上限须为 1～100 的整数。'; return
    }
    try { config = { ...newAnalysisConfig(visualProvider.value, maxTextCalls.value, maxOcrFrames.value), max_asr_submissions: 0 } }
    catch (error) { errorMessage.value = error instanceof RangeError ? error.message : '画面取样配置无效。'; return }
    const input = JSON.stringify({ video_id: video.id, config, subtitle_sha256: subtitle.sha256 })
    if (!allowAnalysisStart('create', input, reviewed)) return
  }
  const setupVersion = analysisSetupVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  const version = ++selectionVersion
  pending.value = 'create'; errorMessage.value = ''; notice.value = ''
  try {
    const capability = await api<unknown>('/api/job-capabilities/srt-transcript')
    if (!srtScopeCurrent(video, version)) return
    if (!supportsSrtAnalysis(capability)) throw new ApiError('JOB_SRT_UNAVAILABLE')
    const receipt = await withSrtReceiptLock(video, () => {
      if (!srtScopeCurrent(video, version)) return null
      if (!original && setupVersion !== analysisSetupVersion) {
        notice.value = '分析前检查或输入已变化，请核对后重新创建任务。'
        return null
      }
      const stored = getSrtReceipt(video)
      if (original ? !sameSrtReceipt(stored, original) : !!stored) throw new ApiError('JOB_SRT_RECEIPT_PENDING')
      if (!original && getLocalWhisperReceipt(video)) throw new ApiError('LOCAL_WHISPER_RECEIPT_PENDING')
      if (!original && getAnalysisRoughCutReceipt(video)) throw new ApiError('ANALYSIS_ROUGH_CUT_RECEIPT_PENDING')
      if (original) return original
      const value = { key: crypto.randomUUID(), video_id: video.id, video_sha256: video.content_hash, subtitle_sha256: subtitle.sha256, config }
      localStorage.setItem(srtAnalysisStorageKey(video.id), JSON.stringify(value))
      if (!sameSrtReceipt(getSrtReceipt(video), value)) throw new ApiError('JOB_SRT_RECEIPT_PENDING')
      return value
    })
    if (!receipt || !srtScopeCurrent(video, version)) return
    srtReceipt.value = receipt; absentSrtKey.value = ''
    const raw = await post<unknown>('/api/jobs', { video_id: video.id, config, subtitle_srt: subtitle.text }, { 'Idempotency-Key': receipt.key })
    await acceptSrtJob(raw, video, receipt, version)
  } catch (error) {
    if (srtScopeCurrent(video, version)) {
      syncSrtReceipt()
      syncLocalWhisperReceipt()
      showError(error instanceof ApiError && error.status === 404 && !srtReceipt.value ? new ApiError('JOB_SRT_UNAVAILABLE') : error)
    }
  } finally { if (version === selectionVersion) pending.value = '' }
}
async function reconcileSrtJob(discard = false) {
  const video = selectedSourceVideo.value, receipt = srtReceipt.value
  if (!video || !receipt || pending.value || !online.value || discard && absentSrtKey.value !== receipt.key) return
  const version = ++selectionVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  pending.value = 'srt-check'; errorMessage.value = ''; notice.value = ''; absentSrtKey.value = ''
  try {
    const raw = await api<unknown>(`/api/jobs/submissions/${receipt.key}`)
    await acceptSrtJob(raw, video, receipt, version)
  } catch (error) {
    if (!srtScopeCurrent(video, version)) return
    if (error instanceof ApiError && error.status === 404 && error.code === 'JOB_SUBMISSION_NOT_FOUND') {
      try {
        if (!sameSrtReceipt(getSrtReceipt(video), receipt)) { syncSrtReceipt(); throw new ApiError('JOB_SRT_RECEIPT_PENDING') }
        if (discard) {
          const cleared = await clearSrtReceipt(video, receipt)
          if (!srtScopeCurrent(video, version)) return
          if (cleared) notice.value = '已放弃这次未提交的字幕分析设置。'
        } else absentSrtKey.value = receipt.key
      } catch (failure) { showError(failure) }
    } else showError(error)
  } finally { if (version === selectionVersion) pending.value = '' }
}
function getAnalysisRoughCutReceipt(video: VideoAsset) {
  const raw = localStorage.getItem(analysisRoughCutStorageKey(video.id))
  if (!raw) return null
  try { return parseAnalysisRoughCutReceipt(JSON.parse(raw), video) } catch { return null }
}
function syncAnalysisRoughCutReceipt() {
  const video = selectedSourceVideo.value
  let receipt: AnalysisRoughCutReceipt | null = null
  try { if (video) receipt = getAnalysisRoughCutReceipt(video) } catch { /* Required storage is checked before sending. */ }
  analysisRoughCutReceipt.value = receipt
  if (receipt) transcriptMode.value = receipt.analysis.mode
  if (receipt?.key !== absentAnalysisRoughCutKey.value) absentAnalysisRoughCutKey.value = ''
}
function combinedAnalysisScope(video: VideoAsset, version: number) {
  return srtScopeCurrent(video, version) && activeTab.value === 'task' && !selectedJob.value
    && !editorsDirty.value && !editorsPending.value
}
async function clearAnalysisRoughCutReceipt(video: VideoAsset, receipt: AnalysisRoughCutReceipt) {
  const cleared = await withSrtReceiptLock(video, () => {
    const current = getAnalysisRoughCutReceipt(video)
    if (!current) return true
    if (JSON.stringify(current) !== JSON.stringify(receipt)) return false
    localStorage.removeItem(analysisRoughCutStorageKey(video.id))
    return true
  })
  syncAnalysisRoughCutReceipt()
  return cleared
}
async function acceptAnalysisRoughCut(raw: unknown, video: VideoAsset, receipt: AnalysisRoughCutReceipt, version: number, follow = false) {
  if (!combinedAnalysisScope(video, version)) return
  if (!raw || typeof raw !== 'object' || !('id' in raw) || typeof raw.id !== 'string') throw new SnapshotError()
  const job = parseAnalysisSnapshot(raw, raw.id)
  if (!analysisRoughCutSnapshotMatches(job, receipt)) throw new SnapshotError()
  const accepted = latestSnapshot(job)
  const result = await api<unknown>(`/api/jobs/submissions/${receipt.key}/rough-cut`)
  if (!combinedAnalysisScope(video, version)) return
  const reservation = analysisRoughCutReservation(result, accepted, video, receipt)
  const cleared = await clearAnalysisRoughCutReceipt(video, receipt)
  if (!combinedAnalysisScope(video, version) || !cleared || analysisRoughCutReceipt.value) return
  if (!jobs.value.some(value => value.id === accepted.id)) jobs.value.unshift(accepted)
  adoptHttpSnapshot(accepted)
  try { localStorage.setItem('livecut.last-video', video.id) } catch { /* optional local preference */ }
  const url = new URL(location.href); url.searchParams.set('job', accepted.id); history.replaceState({}, '', url)
  roughCutInstruction.value = ''; roughCutBudget.value = DEFERRED_ROUGH_CUT_MIN_CALLS
  if (follow && activeTab.value === 'task' && !document.hidden && reservation.status === 'WAITING') {
    followCut.value = { job: accepted.id, reservation: reservation.id, version, tab: requestedTab }
  }
  notice.value = reservation.status === 'WAITING'
    ? '分析与粗剪预约已保存。可以关闭网页，分析完成后工作台会开始粗剪。'
    : '已核对原分析与粗剪预约。可在任务详情查看当前状态。'
  await refresh()
}
async function reserveWithAnalysis(reviewed?: AnalysisStartReview, replay = false) {
  const video = selectedSourceVideo.value
  if (stopped || !video || !fullWorkbench.value || !online.value || pending.value || activeTab.value !== 'task'
    || document.hidden || selectedJob.value || editorsDirty.value || editorsPending.value) return
  syncAnalysisRoughCutReceipt()
  const existing = analysisRoughCutReceipt.value
  if (replay ? !existing || absentAnalysisRoughCutKey.value !== existing.key
    : !!existing || !!srtReceipt.value || !!localWhisperReceipt.value) return
  const subtitle = selectedSrt.value
  let receipt = existing
  if (!receipt) {
    const mode = transcriptMode.value
    if (mode === 'srt' && (!subtitle || srtReading.value) || mode === 'local' && !localWhisperReady.value) return
    if (!quickStart.value && (!Number.isInteger(maxTextCalls.value) || maxTextCalls.value < 1 || maxTextCalls.value > 100)) {
      errorMessage.value = '文本请求上限须为 1～100 的整数。'; return
    }
    try {
      const config = quickStart.value ? quickCutConfig() : newAnalysisConfig(visualProvider.value, maxTextCalls.value, maxOcrFrames.value)
      const analysis = mode === 'srt' ? { mode, config: { ...config, max_asr_submissions: 0 }, subtitle_sha256: subtitle?.sha256 }
        : mode === 'local' ? { mode, config: localWhisperSettings(config),
          after_generation: jobs.value.reduce((latest, job) => job.video_id === video.id ? Math.max(latest, job.generation) : latest, 0) }
          : { mode, config: cloudAnalysisSettings(config, splitAsr.value) }
      receipt = parseAnalysisRoughCutReceipt({ key: crypto.randomUUID(), video_id: video.id, video_sha256: video.content_hash, analysis,
        rough_cut: { instruction: roughCutInstruction.value.trim(), max_text_calls: roughCutBudget.value } }, video)
    } catch (error) { errorMessage.value = error instanceof RangeError ? error.message : '分析设置无效。'; return }
    if (!receipt) { showError(new ApiError('INVALID_DEFERRED_ROUGH_CUT')); return }
    if (!allowAnalysisStart('rough-cut', JSON.stringify({ analysis: receipt.analysis, rough_cut: receipt.rough_cut }), reviewed)) return
  }
  const payload = analysisRoughCutSubmission(receipt, subtitle)
  if (!payload) return
  const frozen = receipt
  const setupVersion = analysisSetupVersion
  const version = ++selectionVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  pending.value = 'rough-cut-create'; errorMessage.value = ''; notice.value = ''
  try {
    const stored = await withSrtReceiptLock(video, () => {
      if (!combinedAnalysisScope(video, version) || document.hidden || setupVersion !== analysisSetupVersion) return false
      const current = getAnalysisRoughCutReceipt(video)
      if ((existing ? JSON.stringify(current) !== JSON.stringify(existing) : !!current) || getSrtReceipt(video) || getLocalWhisperReceipt(video))
        throw new ApiError('ANALYSIS_ROUGH_CUT_RECEIPT_PENDING')
      localStorage.setItem(analysisRoughCutStorageKey(video.id), JSON.stringify(frozen))
      return true
    })
    if (!stored || !combinedAnalysisScope(video, version)) return
    syncAnalysisRoughCutReceipt(); absentAnalysisRoughCutKey.value = ''
    if (document.hidden) return
    const raw = await post<unknown>(ANALYSIS_WITH_ROUGH_CUT, payload, { 'Idempotency-Key': frozen.key })
    await acceptAnalysisRoughCut(raw, video, frozen, version, !replay)
  } catch (error) {
    if (!combinedAnalysisScope(video, version)) return
    if (error instanceof ApiError && error.status === 404 && ['HTTP_404', 'RESOURCE_NOT_FOUND'].includes(error.code)) {
      errorMessage.value = '当前服务暂未提供联动预约。可核对原提交，再更新服务或只创建分析。'
    } else if (error instanceof ApiError && error.code === 'QUICK_CUT_UNAVAILABLE') {
      errorMessage.value = '快速粗剪执行器已离线。核对原提交后可重试，或放弃原提交并选择完整分析。'
    } else showError(error instanceof Error && error.message === 'INVALID_ANALYSIS_ROUGH_CUT_RECEIPT'
      ? new ApiError(error.message) : error)
  } finally { if (version === selectionVersion) pending.value = '' }
}
async function reconcileAnalysisRoughCut(discard = false) {
  const video = selectedSourceVideo.value, receipt = analysisRoughCutReceipt.value
  if (stopped || !video || !receipt || !fullWorkbench.value || !online.value || pending.value || activeTab.value !== 'task'
    || document.hidden || selectedJob.value || discard && absentAnalysisRoughCutKey.value !== receipt.key) return
  const version = ++selectionVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  pending.value = 'rough-cut-check'; errorMessage.value = ''; notice.value = ''; absentAnalysisRoughCutKey.value = ''
  try {
    const raw = await api<unknown>(`/api/jobs/submissions/${receipt.key}`).catch(error => {
      if (error instanceof ApiError && error.status === 404 && error.code === 'JOB_SUBMISSION_NOT_FOUND') return null
      throw error
    })
    if (!combinedAnalysisScope(video, version)) return
    if (raw) { await acceptAnalysisRoughCut(raw, video, receipt, version); return }
    if (discard) {
      if (await clearAnalysisRoughCutReceipt(video, receipt) && combinedAnalysisScope(video, version)) {
        roughCutInstruction.value = receipt.rough_cut.instruction; roughCutBudget.value = receipt.rough_cut.max_text_calls
        notice.value = '已放弃这次未提交的分析与预约。'
      }
    } else absentAnalysisRoughCutKey.value = receipt.key
  } catch (error) {
    if (combinedAnalysisScope(video, version)) showError(error instanceof Error && error.message === 'INVALID_ANALYSIS_ROUGH_CUT_RECEIPT'
      ? new ApiError(error.message) : error)
  } finally { if (version === selectionVersion) pending.value = '' }
}
async function createJob(reviewed?: AnalysisStartReview) {
  if (stopped || !fullWorkbench.value || !online.value || activeTab.value !== 'task' || selectedJob.value
    || !selectedVideoId.value || pending.value) return
  cancelImportedSubtitleRead()
  syncSrtReceipt()
  if (srtReceipt.value) { showError(new ApiError('JOB_SRT_RECEIPT_PENDING')); return }
  syncLocalWhisperReceipt()
  if (localWhisperReceipt.value) { showError(new ApiError('LOCAL_WHISPER_RECEIPT_PENDING')); return }
  syncAnalysisRoughCutReceipt()
  if (analysisRoughCutReceipt.value) { showError(new ApiError('ANALYSIS_ROUGH_CUT_RECEIPT_PENDING')); return }
  if (transcriptMode.value === 'local') { await submitLocalWhisperJob(reviewed); return }
  if (transcriptMode.value === 'srt') { await submitSrtJob(false, reviewed); return }
  if (!Number.isInteger(maxTextCalls.value) || maxTextCalls.value < 1 || maxTextCalls.value > 100) { errorMessage.value = '文本请求上限须为 1～100 的整数。'; return }
  let config: CloudAnalysisSettings
  try { config = cloudAnalysisSettings(newAnalysisConfig(visualProvider.value, maxTextCalls.value, maxOcrFrames.value), splitAsr.value) }
  catch (error) { errorMessage.value = error instanceof RangeError ? error.message : '画面取样配置无效。'; return }
  const videoId = selectedVideoId.value
  const payload = { video_id: videoId, config }
  const inputKey = JSON.stringify(payload)
  const storageKey = config.asr_strategy ? chunkedAsrReceiptKey(videoId, inputKey) : 'livecut-pending-create'
  let saved: unknown
  try { saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null') } catch { /* discard invalid browser state */ }
  const existing = matchingAnalysisReceipt(saved, inputKey, /^[A-Za-z0-9_.:-]{1,128}$/)
  if (!allowAnalysisStart('create', inputKey, reviewed, !!existing)) return
  const setupVersion = analysisSetupVersion
  detailRecovery.cancel(); detailConnectionError.value = ''
  const version = ++selectionVersion
  pending.value = 'create'; errorMessage.value = ''; notice.value = ''
  try {
    const verifyCurrentInput = () => {
      if (stopped || version !== selectionVersion) return false
      if (setupVersion === analysisSetupVersion) return true
      notice.value = '分析前检查或输入已变化，请核对后重新创建任务。'
      return false
    }
    let raw: AnalysisJob | undefined
    if (config.asr_strategy && existing) {
      raw = await api<AnalysisJob>(`/api/jobs/submissions/${encodeURIComponent(existing.key)}`).catch(error => {
        if (error instanceof ApiError && error.status === 404 && error.code === 'JOB_SUBMISSION_NOT_FOUND') return undefined
        throw error
      })
      if (!verifyCurrentInput()) return
    } else if (config.asr_strategy) {
      const capability = await api<unknown>(CHUNKED_ASR_CAPABILITY).catch(error => {
        if (error instanceof ApiError && error.status === 404) throw new ApiError('JOB_CHUNKED_ASR_UNAVAILABLE')
        throw error
      })
      if (!verifyCurrentInput()) return
      if (!supportsChunkedAsr(capability)) throw new ApiError('JOB_CHUNKED_ASR_UNAVAILABLE')
    }
    const key = existing?.key ?? crypto.randomUUID()
    if (raw === undefined) {
      localStorage.setItem(storageKey, JSON.stringify({ input: inputKey, key }))
      raw = await post<AnalysisJob>('/api/jobs', payload, { 'Idempotency-Key': key })
    }
    if (stopped) return
    const job = parseAnalysisSnapshot(raw, raw.id)
    if (!cloudAnalysisResponseMatches(job, videoId, config)) throw new ApiError('INVALID_SERVER_RESPONSE')
    if (!config.asr_strategy || matchingAnalysisReceipt(JSON.parse(localStorage.getItem(storageKey) ?? 'null'), inputKey)?.key === key)
      localStorage.removeItem(storageKey)
    if (version === selectionVersion && selectedVideoId.value === videoId && !editorsDirty.value && !editorsPending.value) {
      await loadDetail(job.id, false, true)
      notice.value = existing && config.asr_strategy ? '已核对分段转写任务。' : '任务已创建。计算 Worker 在线后会自动领取。'
    } else notice.value = '任务已创建。当前选择和审核内容保持不变，可在任务列表中打开。'
    await refresh()
  } catch (error) { showError(error) }
  finally { pending.value = '' }
}
function readResumeRoughCutReceipt(source: WaitingRoughCutSource) {
  const stored = localStorage.getItem(resumeRoughCutStorageKey(source.jobId))
  if (!stored) return null
  try { return parseResumeRoughCutReceipt(JSON.parse(stored), source) } catch { return null }
}
function syncResumeRoughCutReceipt() {
  const source = waitingRoughCutScope.value
  let receipt: ResumeRoughCutReceipt | null = null
  try { if (source) receipt = readResumeRoughCutReceipt(source) } catch { /* Require storage before submitting. */ }
  pendingResumeRoughCut.value = receipt
  if (receipt?.key !== absentResumeRoughCutKey.value) absentResumeRoughCutKey.value = ''
}
async function recoverWithRoughCut(operation: 'create' | 'check' | 'replay', reviewed?: AnalysisStartReview) {
  const source = selectedJob.value, scope = waitingRoughCutScope.value
  if (!source || !scope || stopped || !fullWorkbench.value || !online.value || activeTab.value !== 'task'
    || document.hidden || pending.value || editorsDirty.value || editorsPending.value) return
  syncResumeRoughCutReceipt()
  const original = pendingResumeRoughCut.value
  const reservation = recoverableReservation.value
  const budget = recoveryBudget.value
  if (operation === 'create') {
    if (original || !reservation || !canResumeFromAsr.value) return
    if (!Number.isInteger(budget) || budget < 1 || budget > 100) {
      errorMessage.value = '新文本请求上限须为 1～100 的整数。'; return
    }
    if (!allowAnalysisStart('resume-rough-cut', JSON.stringify({ reservation, budget }), reviewed)) return
  } else if (!original || operation === 'replay' && absentResumeRoughCutKey.value !== original.key) return

  const key = resumeRoughCutStorageKey(source.id)
  const version = ++selectionVersion
  const current = () => !stopped && selectionVersion === version && activeTab.value === 'task'
    && selectedJob.value?.id === source.id && waitingRoughCutScope.value?.videoHash === scope.videoHash
    && !editorsDirty.value && !editorsPending.value
  const withReceiptLock = <T,>(change: () => T) => navigator.locks ? navigator.locks.request(key, change) : change()
  detailRecovery.cancel(); detailConnectionError.value = ''
  pending.value = 'resume-rough-cut'; errorMessage.value = ''; notice.value = ''; absentResumeRoughCutKey.value = ''
  try {
    const accepted = await withReceiptLock(async () => {
      if (!current() || document.hidden) return
      const stored = readResumeRoughCutReceipt(scope)
      let receipt = original
      if (receipt) {
        if (JSON.stringify(stored) !== JSON.stringify(receipt)) { syncResumeRoughCutReceipt(); return }
      } else {
        if (stored) { syncResumeRoughCutReceipt(); throw new ApiError('RESUME_ROUGH_CUT_RECEIPT_PENDING') }
        if (!reservation || recoverableReservation.value?.id !== reservation.id) return
        receipt = resumeRoughCutReceipt(scope, reservation, budget, crypto.randomUUID())
        localStorage.setItem(key, JSON.stringify(receipt))
      }
      syncResumeRoughCutReceipt()
      const exact = () => JSON.stringify(readResumeRoughCutReceipt(scope)) === JSON.stringify(receipt)
      if (!exact()) throw new SnapshotError()
      const receiptPath = `/api/jobs/submissions/${receipt.key}`
      let raw: unknown
      if (operation !== 'create') {
        raw = await api<unknown>(receiptPath).catch(error => {
          if (error instanceof ApiError && error.status === 404 && error.code === 'JOB_SUBMISSION_NOT_FOUND') return null
          throw error
        })
        if (!current() || document.hidden) return
        // Absence permits a retry with this key. A timed-out write may still commit.
        if (raw === null && operation === 'check') { absentResumeRoughCutKey.value = receipt.key; return }
      }
      if (raw === undefined || raw === null) {
        if (!exact()) return
        try {
          raw = await post<unknown>(`/api/jobs/${source.id}/resume-from-asr/with-rough-cut`,
            resumeRoughCutBody(receipt), { 'Idempotency-Key': receipt.key })
        } catch (error) {
          const missingRoute = error instanceof ApiError && error.status === 404
            && ['HTTP_404', 'RESOURCE_NOT_FOUND'].includes(error.code)
          const rejected = error instanceof ApiError && (error.status === 400 && error.code === 'INVALID_RESUME_ROUGH_CUT'
            || error.status === 409 && ['DEFERRED_ROUGH_CUT_NOT_WAITING', 'DEFERRED_ROUGH_CUT_SCOPE_CHANGED',
              'PREPARATION_NOT_READY', 'PREPARATION_SOURCE_INVALID'].includes(error.code))
          if ((missingRoute || rejected) && operation === 'create' && exact()) localStorage.removeItem(key)
          if (current()) syncResumeRoughCutReceipt()
          if (missingRoute) throw new ApiError(operation === 'create' ? 'RESUME_ROUGH_CUT_UNAVAILABLE' : 'RESUME_ROUGH_CUT_REPLAY_UNAVAILABLE')
          throw error
        }
      }
      if (!current() || document.hidden) return
      const job = latestSnapshot(parseResumedRoughCutAnalysis(raw, source, receipt))
      const cutResult = await api<unknown>(`${receiptPath}/rough-cut`)
      if (!current() || document.hidden || !exact()) return
      const cut = verifyResumedRoughCutReservation(cutResult, job, receipt)
      // Keep the new analysis in task details even when it is already ready.
      localStorage.removeItem(key)
      syncResumeRoughCutReceipt()
      if (!jobs.value.some(known => known.id === job.id)) jobs.value.unshift(job)
      const navigation = ++requestedTab
      openingTool = true; editorEntry = null
      adoptHttpSnapshot(job)
      try { localStorage.setItem('livecut.last-video', scope.videoId) } catch { /* optional local preference */ }
      const url = new URL(location.href); url.searchParams.set('job', job.id); history.replaceState({}, '', url)
      notice.value = cut.status === 'WAITING'
        ? '已复用转写并接续原粗剪预约。新分析完成后会开始粗剪，本次重新转写为 0 次。'
        : '已核对新分析与粗剪预约。可在任务详情查看当前状态。'
      await nextTick()
      if (navigation === requestedTab) {
        openingTool = false
        if (!document.hidden && document.activeElement === document.body) document.getElementById('workbench-tab-task')?.focus()
      }
      return true
    })
    if (accepted) await refresh()
  } catch (error) {
    if (current()) showError(error)
  } finally { if (!stopped && version === selectionVersion) pending.value = '' }
}
async function resumeFromAsr(reviewed?: AnalysisStartReview) {
  if (stopped || !fullWorkbench.value || !online.value || activeTab.value !== 'task') return
  const source = selectedJob.value
  if (!source || pending.value) return
  syncResumeRoughCutReceipt()
  if (pendingResumeRoughCut.value) { showError(new ApiError('RESUME_ROUGH_CUT_RECEIPT_PENDING')); return }
  if (editorsPending.value) { errorMessage.value = '审核、剪辑方案或对话正在提交，请稍后再重新分析。'; return }
  if (editorsDirty.value) { errorMessage.value = '审核、剪辑方案或对话有未提交内容，请先保存或在相应区域放弃修改。'; return }
  if (!canResumeFromAsr.value) { errorMessage.value = '当前任务无法复用转写，请刷新任务状态。'; return }
  const budget = recoveryBudget.value
  if (!Number.isInteger(budget) || budget < 1 || budget > 100) { errorMessage.value = '新文本请求上限须为 1～100 的整数。'; return }
  const storageKey = `livecut-analysis-resume-${source.id}-${budget}`
  let saved: unknown = pendingResumes.get(storageKey)
  if (!saved) { try { saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null') } catch { /* Only valid receipts are reused. */ } }
  const input = analysisResumeInput(source.id, budget)
  const existing = matchingAnalysisReceipt(saved, input)
  if (!allowAnalysisStart('resume', input, reviewed, !!existing)) return
  const receipt = analysisResumeReceipt(saved, source.id, budget, () => crypto.randomUUID())
  pendingResumes.set(storageKey, receipt)
  try { localStorage.setItem(storageKey, JSON.stringify(receipt)) } catch { /* Keep the mounted-view receipt when storage is unavailable. */ }
  detailRecovery.cancel(); detailConnectionError.value = ''
  const version = ++selectionVersion
  pending.value = 'resume'; errorMessage.value = ''; notice.value = ''
  try {
    const raw = await post<unknown>(`/api/jobs/${source.id}/resume-from-asr`, { max_text_calls: budget }, { 'Idempotency-Key': receipt.key })
    if (stopped || version !== selectionVersion || selectedJob.value?.id !== source.id) return
    const job = parseResumedAnalysisSnapshot(raw, source, budget)
    const existing = jobs.value.findIndex(item => item.id === job.id)
    const accepted = newestAnalysisSnapshot(existing >= 0 ? jobs.value[existing] : undefined, job)
    pendingResumes.delete(storageKey)
    try {
      const current = JSON.parse(localStorage.getItem(storageKey) ?? 'null')
      if (current?.key === receipt.key) localStorage.removeItem(storageKey)
    } catch { /* A valid accepted job remains available even without local storage. */ }
    if (existing >= 0) jobs.value[existing] = accepted
    else jobs.value.unshift(accepted)
    // Editors may have changed while the POST was in flight; never discard their drafts.
    if (!editorsDirty.value && !editorsPending.value) {
      adoptHttpSnapshot(accepted)
      const url = new URL(location.href); url.searchParams.set('job', job.id); history.replaceState({}, '', url)
      const preparation = source.config?.transcript_source === SRT_TRANSCRIPT_SOURCE ? '媒体准备与已有字幕' : '音频与转写'
      notice.value = `已创建新分析，文本请求上限 ${budget} 次。将复用${preparation}，ASR 调用为 0 次。原任务与调用记录保留。`
    } else notice.value = '新分析已创建。当前审核或剪辑草稿保持不变，可保存后从任务列表打开新分析。'
    await refresh()
  } catch (error) { if (!stopped && version === selectionVersion && selectedJob.value?.id === source.id) showError(error) }
  finally { if (!stopped && version === selectionVersion) pending.value = '' }
}
async function action(kind: 'cancel' | 'retry') {
  if (!fullWorkbench.value) return
  if (!selectedJob.value || pending.value) return
  syncResumeRoughCutReceipt()
  if (pendingResumeRoughCut.value) { showError(new ApiError('RESUME_ROUGH_CUT_RECEIPT_PENDING')); return }
  if (kind === 'retry' && !selectedJob.value.actions?.can_retry) {
    errorMessage.value = ['ATTEMPTS_EXHAUSTED', 'TEXT_RECOVERY_EXHAUSTED'].includes(selectedJob.value.actions?.retry_block_reason ?? '')
      ? retryExplanation.value : '任务当前不可重试，请刷新状态。'
    return
  }
  if (kind === 'cancel' && !selectedJob.value.actions?.can_cancel) {
    errorMessage.value = '任务当前不可取消，请刷新状态。'; return
  }
  const jobId = selectedJob.value.id, version = selectionVersion
  pending.value = kind; errorMessage.value = ''; notice.value = ''
  try {
    const result = await post<AnalysisJob>(`/api/jobs/${jobId}/${kind}`)
    if (stopped || selectedJob.value?.id !== jobId || version !== selectionVersion || result.id !== jobId) return
    adoptHttpSnapshot(parseAnalysisSnapshot(result, jobId))
    notice.value = kind === 'cancel' ? '任务已取消，旧执行结果将被拒绝。' : '已请求重试。'; await refresh()
  } catch (error) { if (!stopped && selectedJob.value?.id === jobId && version === selectionVersion) showError(error) }
  finally { pending.value = '' }
}
async function checkWorkbenchMode() {
  let demo = false
  const timeout = window.setTimeout(() => workbenchModeRequest.abort(), 2500)
  try {
    const mode = await api<{ demo?: unknown }>('/api/workbench-mode', { signal: workbenchModeRequest.signal })
    demo = !Array.isArray(mode) && Object.keys(mode).length === 1 && Object.hasOwn(mode, 'demo') && mode.demo === true
  } catch { /* Optional marker. Legacy or unavailable servers retain the ordinary workbench. */ }
  finally { window.clearTimeout(timeout); if (!stopped) demoMode.value = demo }
}
onMounted(async () => {
  void checkWorkbenchMode()
  window.addEventListener('storage', videoStorageChanged)
  document.addEventListener('visibilitychange', syncLocalWhisperProbe)
  document.addEventListener('visibilitychange', stopFollowingCut)
  compactQuery.addEventListener('change', updateCompactLayout)
  const id = new URL(location.href).searchParams.get('job'), initialVersion = selectionVersion
  await refresh()
  if (!stopped && selectionVersion === initialVersion && id && /^[0-9a-f-]{36}$/i.test(id)) await loadDetail(id)
  if (!stopped) timer = window.setInterval(() => { if (!document.hidden) { void refresh(); probeLocalWhisper(); checkQuickCut() } }, 15000)
})
onUnmounted(() => { stopped = true; workbenchModeRequest.abort(); localWhisperProbe?.abort(); localWhisperProbe = null
  quickProbe?.abort(); quickProbe = null
  cancelSampleRead(); cancelImportedSubtitleRead(); window.removeEventListener('storage', videoStorageChanged)
  document.removeEventListener('visibilitychange', syncLocalWhisperProbe)
  document.removeEventListener('visibilitychange', stopFollowingCut)
  compactQuery.removeEventListener('change', updateCompactLayout); detailRecovery.cancel(); selectionVersion++; window.clearInterval(timer); taskStream.dispose() })
</script>

<template>
  <div class="workbench-shell" :class="{ 'sidebar-collapsed': sidebarCollapsed }" @keydown.esc="closeTasks">
    <button v-if="mobileTasksOpen" class="task-backdrop" aria-label="关闭任务列表" @click="closeTasks"></button>
    <aside id="workbench-tasks" class="workbench-sidebar" :class="{ open: mobileTasksOpen }" :role="compactLayout && mobileTasksOpen ? 'dialog' : undefined" :aria-modal="compactLayout && mobileTasksOpen ? true : undefined" aria-label="视频与分析任务" @keydown="taskDrawerKey">
      <a class="brand" href="/" aria-label="LiveCut AI 首页" @click.prevent="selectVideo(); closeTasks()">
        <span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" fill="currentColor"><path d="M4 5h8v17h9l-4 5H4zM16 5h12l-4 5h-8zm0 8h8l-4 5h-4z"/></svg></span>
        <strong>LiveCut <span>AI</span></strong>
      </a>
      <button id="workbench-task-close" class="mobile-sidebar-close" aria-label="收起任务列表" @click="closeTasks">×</button>
      <div class="library-scroll">
      <div class="sidebar-heading"><h2>素材库</h2><span class="bin-count">{{ videos.length }}</span></div>
      <div v-if="fullWorkbench" class="bin-actions"><button class="secondary" :disabled="!!pending" @click="chooseUpload">＋ 上传视频</button><button class="secondary" :disabled="!!pending" @click="chooseSourceImport">链接导入</button></div>
      <button v-if="fullWorkbench && videos.length" type="button" class="text-button bin-sample-action"
        :disabled="sampleLoading || !canImportSample" @click="importWorkbenchSample">
        {{ sampleLoading ? '正在读取样片…' : existingSample ? '选用内置样片' : '导入样片与字幕' }}
      </button>
      <div v-if="videos.length" class="asset-bin">
        <button v-for="video in libraryVideos" :key="video.id" class="asset-card" :class="{ chosen: currentVideo?.id === video.id }" :disabled="!!pending" :aria-label="'选用素材 ' + videoName(video.id)" @click="pickAsset(video)">
          <span class="asset-preview"><img v-if="covers.get(video.content_url)" :src="covers.get(video.content_url)" alt=""><svg v-else viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m10 9 5 3-5 3z"/></svg></span>
          <span class="asset-label"><strong :title="videoName(video.id)">{{ videoName(video.id) }}</strong><small>MP4 · {{ (video.size_bytes / 1024 / 1024).toFixed(1) }} MB</small></span>
        </button>
        <button v-if="videos.length > 4" class="text-button" :aria-expanded="libraryExpanded" @click="libraryExpanded = !libraryExpanded">{{ libraryExpanded ? '收起素材' : '查看全部 ' + videos.length + ' 个素材' }}</button>
      </div>
      <button class="history-expand" aria-controls="workbench-history" :aria-expanded="historyExpanded" @click="historyExpanded = !historyExpanded"><strong>分析记录</strong><small>{{ activeCount ? activeCount + ' 个进行中' : jobs.length + ' 次' }}</small><span aria-hidden="true">{{ historyExpanded ? '▾' : '▸' }}</span></button>
      <div v-show="historyExpanded" id="workbench-history">
      <div class="sidebar-heading"><span class="history-meta">历史任务</span><button class="text-button" :disabled="loading" aria-label="刷新任务列表" @click="refresh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M20 10a8 8 0 1 0 .1 3M20 4v6h-6"/></svg></button></div>
      <button class="text-button sidebar-create" :disabled="!!pending" @click="openNewAnalysis()">＋ 新建分析</button>
      <div v-if="activeCount || reviewCount" class="sidebar-counts"><span v-if="activeCount">分析中 {{ activeCount }}</span><span v-if="reviewCount">待审核 {{ reviewCount }}</span></div>
      <div class="task-scope" role="group" aria-label="任务列表范围"><button :aria-pressed="taskListScope === 'recent'" @click="taskListScope = 'recent'">最近视频</button><button :aria-pressed="taskListScope === 'all'" @click="taskListScope = 'all'">全部分析 <span v-if="jobs.length">{{ jobs.length }}</span></button></div>
      <div class="sidebar-filters"><label class="search sidebar-search"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg><input id="task-search" v-model="query" placeholder="搜索视频或任务" aria-label="搜索任务"></label>
      <select v-model="filter" class="sidebar-filter" aria-label="筛选任务状态"><option value="ALL">全部状态</option><option value="RUNNING">正在分析</option><option value="QUEUED">等待执行</option><option value="REVIEW_READY">待人工审核</option><option value="FAILED">执行失败</option><option value="CANCELLED">已取消</option></select>
      </div><p class="task-list-caption">{{ query.trim() ? '搜索覆盖全部历史分析' : taskListScope === 'recent' ? '每个视频只显示最近一次分析' : '保留每一次分析与处理结果' }}</p>
      <div v-if="loading" class="sidebar-empty">正在读取任务…</div>
      <div v-else-if="!visibleJobs.length" class="sidebar-empty">{{ jobs.length ? '没有匹配的任务' : '暂无分析任务' }}
        <button v-if="query || filter !== 'ALL'" class="text-button" @click="query = ''; filter = 'ALL'">清除筛选</button></div>
      <div v-else class="task-list" aria-label="分析任务列表"><button v-for="job in visibleJobs" :key="job.id" class="task-row" :class="{ active: selectedJob?.id === job.id }" :aria-current="selectedJob?.id === job.id ? 'true' : undefined" :disabled="!!pending" @click="openTask(job.id)"><span class="video-tile" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M8 5v14l11-7Z"/></svg></span><span class="task-info"><strong :title="videoSearchText(job.video_id)">{{ videoName(job.video_id) }}</strong><span>第 {{ job.generation }} 次分析 · {{ date(job.created_at) }}</span><span class="task-row-bottom"><span class="status" :class="job.status.toLowerCase()">{{ names[job.status] ?? job.status }}</span><small>#{{ job.id.slice(0, 8) }}</small></span></span></button></div>
      </div></div><div class="sidebar-footer"><span>本地工作区</span><span>{{ videos.length }} 个视频素材</span></div>
    </aside>
    <main class="workbench-main" :inert="compactLayout && mobileTasksOpen ? true : undefined">
      <div class="workspace-toolbar">
      <header class="workbench-header">
        <button id="workbench-task-toggle" class="mobile-task-toggle secondary" :aria-label="taskListExpanded ? '收起任务列表' : '打开任务列表'" :title="taskListExpanded ? '收起任务列表' : '打开任务列表'" :aria-expanded="taskListExpanded" aria-controls="workbench-tasks" @click="toggleTasks"><svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M13 9h4M13 13h4"/></svg><span>任务列表</span></button>
        <span class="header-divider" aria-hidden="true"></span>
        <div class="current-video"><VideoAliasEditor v-if="currentVideo" :key="currentVideo.id" :original="currentVideo.original_filename" :alias="videoAliases.names.get(currentVideo.id) || ''" :temporary="videoAliases.temporary.has(currentVideo.id)" @save="videoAliases.save(currentVideo.id, $event)" /><h1 v-else>{{ selectedJob ? videoName(selectedJob.video_id) : '剪辑工作台' }}</h1><div class="current-video-meta"><p v-if="selectedJob">第 {{ selectedJob.generation }} 次分析<span v-if="!resultsAvailable" class="header-stage-progress">{{ completeCount }}/{{ selectedJob.stages.length }} 阶段完成</span></p><div class="header-state"><span v-if="selectedJob" class="status" :class="selectedJob.status.toLowerCase()">{{ resultsAvailable ? '解析完成' : names[selectedJob.status] ?? selectedJob.status }}</span><span class="connection"><i :class="{ online }"></i>{{ online ? '服务已连接' : '服务未连接' }}</span></div></div></div>
      </header>
      <div class="workspace-tabs" role="tablist" aria-label="视频工作区" @keydown="tabKey">
        <button id="workbench-tab-clips" role="tab" aria-controls="workbench-pane-clips" :aria-selected="activeTab === 'clips'" :tabindex="activeTab === 'clips' ? 0 : -1" :disabled="!topicToolsAvailable" @click="setTab('clips')"><svg class="workspace-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="m8.5 7.5 12 13m-12-4 12-13"/></svg>按需剪辑<span v-if="intentEditor?.dirty" class="draft-dot" aria-label="有未提交修改"></span></button>
        <button v-if="fullWorkbench" id="workbench-tab-agent" role="tab" aria-controls="workbench-pane-agent" :aria-selected="activeTab === 'agent'" :tabindex="activeTab === 'agent' ? 0 : -1" :disabled="!topicToolsAvailable" @click="setTab('agent')"><svg class="workspace-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 3V6a2 2 0 0 1 2-2Z"/><path d="M7 9h10M7 13h6"/></svg>视频对话<span v-if="agentEditor?.dirty" class="draft-dot" aria-label="有未提交输入"></span></button>
        <button id="workbench-tab-transcript" role="tab" aria-controls="workbench-pane-transcript" :aria-selected="activeTab === 'transcript'" :tabindex="activeTab === 'transcript' ? 0 : -1" :disabled="!topicToolsAvailable" @click="setTab('transcript')"><svg class="workspace-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5M7 9h7M7 12h5"/></svg>原句搜索</button>
        <button id="workbench-tab-topics" role="tab" aria-controls="workbench-pane-topics" :aria-selected="activeTab === 'topics'" :tabindex="activeTab === 'topics' ? 0 : -1" :disabled="!toolsAvailable" @click="setTab('topics')"><svg class="workspace-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 4v16M15 4v16"/></svg>{{ toolsAvailable && !topicToolsAvailable ? '片段审核' : selectedJob?.config?.topic_strategy === TRANSCRIPT_INDEX ? '原句分段' : '话题切分' }}<span v-if="reviewEditor?.dirty" class="draft-dot" aria-label="有未保存修改"></span></button>
        <button id="workbench-tab-task" role="tab" aria-controls="workbench-pane-task" :aria-selected="activeTab === 'task'" :tabindex="activeTab === 'task' ? 0 : -1" @click="setTab('task')"><svg class="workspace-tab-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M5 4h14v16H5zM8 8h8M8 12h8M8 16h5"/></svg>{{ selectedJob ? '任务详情' : currentVideo ? '素材工作区' : '导入素材' }}</button>
      </div>
      <div v-if="fullWorkbench" id="workbench-material-actions" class="workspace-material-actions" role="group" aria-label="视频素材操作"><button class="header-upload secondary" aria-label="上传视频" title="上传视频" :disabled="!!pending" @click="chooseUpload"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M5 15v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4"/></svg><span class="header-upload-label">上传视频</span><span class="header-upload-short">上传</span></button></div>
      </div>
      <div class="workspace-messages">
        <div v-if="errorMessage || connectionError" class="message error" role="alert"><span>{{ errorMessage || connectionError }}</span><button aria-label="关闭错误提示" @click="dismissErrors">×</button></div>
        <div v-if="sampleError" class="message error" role="alert"><span>{{ sampleError }}</span><button aria-label="关闭样片错误提示" @click="sampleError = ''">×</button></div>
        <div v-if="notice" class="message notice" role="status"><span>{{ notice }}</span><button aria-label="关闭操作提示" @click="notice = ''">×</button></div>
        <p v-if="sampleLoading" class="message notice" role="status">正在读取并核对内置样片。也可改选自己的视频。</p>
      </div>
      <div class="upload-host" :class="{ 'has-video': !!currentVideo }">
        <section v-if="demoMode" class="workbench-demo-guide" aria-labelledby="workbench-demo-title">
          <div><h2 id="workbench-demo-title">免密钥演示</h2><p>用内置合成视频和预置候选试剪，可导出真实 MP4。</p></div>
          <button id="demo-open-review" type="button" class="secondary" :disabled="!topicToolsAvailable || !!pending" @click="setTab('clips', 'review')">查看示例剪辑</button>
          <ol><li>回看候选，勾选要保留的目标</li><li>保存方案，再确认所选目标</li><li>生成独立 MP4，完成后下载</li></ol>
        </section>
        <template v-else-if="fullWorkbench">
          <UploadPanel ref="uploadPanel" :compact="!!currentVideo" :can-start="canStartUpload" @busy="uploadBusy" @started="uploadStarted" @complete="uploaded" />
          <SourceImportPanel ref="sourceImportPanel" toggle-target="#workbench-material-actions" :can-start="canStartSourceImport" :video-titles="importVideoTitles" @busy="sourceImportBusy" @started="uploadStarted" @complete="uploaded" />
        </template>
      </div>
      <div class="workbench-content">
        <div v-if="activeEditor && !editorOpened(activeEditor)" class="editor-load-state" :role="editorLoadErrors[activeEditor] ? 'alert' : 'status'">
          <template v-if="editorLoadErrors[activeEditor]">
            <p>编辑工具加载失败。</p>
            <div><button type="button" class="secondary" @click="openVisibleEditor">重试加载</button>
              <button v-if="!editorsDirty && !editorsPending && !pending" type="button" class="text-button" @click="reloadWorkbench">重新加载工作台</button></div>
          </template>
          <p v-else>正在加载编辑工具…</p>
        </div>
        <div v-if="fullWorkbench" id="workbench-pane-agent" v-show="activeTab === 'agent'" class="workbench-pane conversation-pane" role="tabpanel" aria-labelledby="workbench-tab-agent">
          <component :is="editorComponents.agent" v-if="selectedJob && currentVideo && topicMode && editorOpened('agent')" :key="`agent-${selectedJob.id}`" ref="agentEditor" :active="activeTab === 'agent'" :job-id="selectedJob.id" :video-id="currentVideo.id" :video-hash="currentVideo.content_hash" :video-url="currentVideo.content_url" :clip-target-busy="!!intentEditor?.dirty || !!intentEditor?.pending" @clip-instruction="useAgentClipInstruction" @clip-anchor="useAgentClipAnchor" />
        </div>
        <div id="workbench-pane-transcript" v-show="activeTab === 'transcript'" class="workbench-pane" role="tabpanel" aria-labelledby="workbench-tab-transcript">
          <component :is="editorComponents.transcript" v-if="selectedJob && currentVideo && topicMode && editorOpened('transcript')" :key="`transcript-${selectedJob.id}`" ref="transcriptEditor" :active="activeTab === 'transcript'" :job-id="selectedJob.id" :video-id="currentVideo.id" :generation="selectedJob.generation" :video-hash="currentVideo.content_hash" :video-url="currentVideo.content_url" :video-name="currentVideo.original_filename" />
        </div>
        <div id="workbench-pane-topics" v-show="activeTab === 'topics'" class="workbench-pane" :class="{ 'topic-workspace-pane': topicMode }" role="tabpanel" aria-labelledby="workbench-tab-topics">
          <component :is="editorComponents.topics" v-if="selectedJob && currentVideo && topicMode && editorOpened('topics')" :key="`topics-${selectedJob.id}`" ref="reviewEditor" :active="activeTab === 'topics'" :job-id="selectedJob.id" :video-url="currentVideo.content_url" />
          <component :is="editorComponents.products" v-else-if="selectedJob && currentVideo && !topicMode && editorOpened('products')" :key="`products-${selectedJob.id}`" ref="reviewEditor" :active="activeTab === 'topics'" :job-id="selectedJob.id" :video-url="currentVideo.content_url" />
        </div>
        <div id="workbench-pane-clips" v-show="activeTab === 'clips'" class="workbench-pane intent-workspace-pane" role="tabpanel" aria-labelledby="workbench-tab-clips">
          <component :is="editorComponents.clips" v-if="selectedJob && currentVideo && topicMode && editorOpened('clips')" :key="`intent-${selectedJob.id}`" ref="intentEditor" :video-name="currentVideo.original_filename" :playheads="sourcePlayheads" @select-range="setTab('transcript', 'range')" :active="activeTab === 'clips'" :job-id="selectedJob.id" :video-url="currentVideo.content_url" :video-id="currentVideo.id" :video-hash="currentVideo.content_hash" :allow-ai-requests="fullWorkbench" :sample-rough-cut="sampleRoughCutAvailable" />
        </div>
        <div id="workbench-pane-task" v-show="activeTab === 'task'" class="workbench-pane task-pane" role="tabpanel" aria-labelledby="workbench-tab-task"><SourceStudio v-if="currentVideo || selectedJob || videos.length" ref="taskStudio" :video="currentVideo" :active="activeTab === 'task'" :setup-first="!selectedJob" :playheads="sourcePlayheads" @cover="rememberCover">
          <template v-if="fullWorkbench && currentVideo && !selectedJob && !newRunSettings" #reservation>
            <DeferredRoughCutShortcut :key="`${currentVideo.id}:${currentVideo.content_hash}`"
              :video-id="currentVideo.id" :video-hash="currentVideo.content_hash" :active="activeTab === 'task' && online"
              :disabled="!!pending || editorsDirty || editorsPending" @open="openAssetRoughCut" />
          </template>
          <template v-if="fullWorkbench && topicToolsAvailable && !newRunSettings" #start>
            <EditStartPanel :disabled="!!pending || (!!waitingBriefPanel?.scheduledClipId && !online)" :sample-rough-cut="sampleRoughCutAvailable"
              :prepared-rough-cut="!!waitingBriefPanel?.canContinue" :scheduled-rough-cut="!!waitingBriefPanel?.scheduledClipId"
              :awaiting-scheduled-clip="!!waitingBriefPanel?.awaitingScheduledClip"
              @prepared-rough-cut="waitingBriefPanel?.continueRoughCut()" @scheduled-rough-cut="waitingBriefPanel?.openScheduled()"
              @sample-rough-cut="setTab('clips', 'sample-rough-cut')"
              @rough-cut="setTab('clips', 'rough-cut')" @describe="setTab('clips', 'compose')" @range="setTab('transcript', 'range')" @resume="setTab('clips')" />
          </template>
          <section class="panel setup-panel">
            <div v-if="selectedJob || videos.length" class="panel-heading"><h2>{{ selectedJob ? '任务详情' : editingSetup ? '开始剪辑' : '素材属性' }}</h2><span v-if="selectedJob" class="subtle-number">{{ streamLabels[streamMode] }} · #{{ selectedJob.id.slice(0, 8) }}</span></div>
            <div class="setup-body">
                <component :is="editingSetup ? 'details' : 'div'" :class="{ 'source-picker': editingSetup }">
                  <summary v-if="editingSetup">更换素材与查看属性</summary>
                  <label class="field-label" for="source-video">视频来源</label><select id="source-video" v-model="selectedVideoId" :disabled="!!pending" @change="selectVideo"><option value="" disabled>选择视频素材</option><option v-for="video in videos" :key="video.id" :value="video.id">{{ videoSearchName(video.original_filename, videoAliases.names.get(video.id)) }}</option></select>
                  <dl v-if="currentVideo && !selectedJob" class="asset-facts"><dt>文件大小</dt><dd>{{ (currentVideo.size_bytes / 1024 / 1024).toFixed(1) }} MB</dd><dt>入库时间</dt><dd>{{ date(currentVideo.created_at) }}</dd></dl>
                </component>
              <template v-if="selectedJob">
                <p v-if="selectedJob.config?.topic_strategy === TRANSCRIPT_INDEX" class="help">快速粗剪使用全片原句索引。需要章节摘要时，可复用本次转写重新分析。</p>
                <p class="help" aria-label="画面取证策略">{{ samplingLabel(selectedJob.config) }}</p>
                <p v-if="splitAsrJob" class="help">分段转写 · 每段最长 15 分钟 · 共 {{ CHUNKED_ASR_MAX_SUBMISSIONS }} 次提交额度，含重试</p>
                <p v-if="localWhisperJob" class="help">本地 Whisper 转写 · 由 Worker 处理音频 · 云端 ASR 0 次</p>
                <p v-if="selectedJob.resumed_from_job_id" class="help">本次分析继续自任务 #{{ selectedJob.resumed_from_job_id.slice(0, 8) }}。将复用已完成的{{ srtAnalysisJob ? '媒体准备与已有字幕' : '音频与转写' }}。文本分析与预算独立，ASR 调用为 0 次。</p>
                <div class="detail-status"><span class="status" :class="selectedJob.status.toLowerCase()">{{ names[selectedJob.status] ?? selectedJob.status }}</span><span>{{ completeCount }} / {{ selectedJob.stages.length }} 阶段完成</span></div>
                <progress v-if="selectedJob.stages.length" class="stage-progress" :value="completeCount" :max="selectedJob.stages.length" aria-label="分析阶段完成进度"></progress>
                <WaitingRoughCutBriefPanel v-if="waitingRoughCutScope" ref="waitingBriefPanel"
                  :key="`${waitingRoughCutScope.jobId}:${waitingRoughCutScope.videoId}:${waitingRoughCutScope.generation}:${waitingRoughCutScope.videoHash}`"
                  :source="waitingRoughCutScope" :status="selectedJob.status" :blocked="!!pending || !!pendingResumeRoughCut"
                  :active="activeTab === 'task'" :online="online"
                  @continue="brief => setTab('clips', brief)" @open-scheduled="clipRequestId => setTab('clips', { clipRequestId })" />
                <button v-if="resultsAvailable && !topicMode" class="primary create-button" @click="setTab(topicMode ? 'clips' : 'topics')">打开片段审核 →</button>
                <ol class="stages">
                  <li v-for="(stage, index) in orderedStages" :key="stage.id" :class="stage.status.toLowerCase()">
                    <span class="step">{{ stage.status === 'SUCCEEDED' ? '✓' : index + 1 }}</span>
                    <div>
                      <b>{{ stageLabel(stage.stage_type) }}</b>
                      <small>{{ names[stage.status] ?? stage.status }}<template v-if="stage.attempt"> · 第 {{ stage.attempt }} 次执行</template></small>
                      <template v-if="stage.asr_chunk_progress">
                        <small role="status">{{ localWhisperJob ? '已校验保存' : '已保存' }} {{ stage.asr_chunk_progress.completed_chunks }} / {{ stage.asr_chunk_progress.total_chunks }} 段转写<template v-if="stage.status === 'RUNNING' && stage.asr_chunk_progress.completed_chunks === stage.asr_chunk_progress.total_chunks"> · 等待整片转写完成</template></small>
                        <progress class="stage-progress" :value="stage.asr_chunk_progress.completed_chunks" :max="stage.asr_chunk_progress.total_chunks"
                          :aria-label="localWhisperJob ? '已校验保存的本地转写进度' : '已保存的分段转写进度'"></progress>
                      </template>
                      <template v-if="stage.topic_window_progress">
                        <small role="status">已校验 {{ stage.topic_window_progress.completed_windows }} / {{ stage.topic_window_progress.total_windows }} 个话题分析窗口<template v-if="stage.status === 'RUNNING' && stage.topic_window_progress.completed_windows === stage.topic_window_progress.total_windows"> · 正在汇总阶段结果</template></small>
                        <progress class="stage-progress" :value="stage.topic_window_progress.completed_windows" :max="stage.topic_window_progress.total_windows" aria-label="话题分析窗口进度"></progress>
                      </template>
                      <TextRequestProgress v-if="stage.stage_type === 'SEGMENT'" :progress="stage.text_progress" :terminal="['SUCCEEDED', 'FAILED', 'CANCELLED', 'SKIPPED'].includes(stage.status)" text-configuration />
                      <p v-if="stage.error_code === 'INVALID_SRT_TRANSCRIPT'" class="help">请检查这份字幕是否对应当前 MP4，且所有时间码都在原片时长内。修正后新建分析再提交。</p>
                      <FailureDiagnostic :diagnostic="stage.diagnostic" :error-code="stage.error_code" :attempt="stage.attempt"
                        :stage-type="stage.stage_type" :text-configuration="stage.stage_type === 'SEGMENT'" />
                    </div>
                  </li>
                </ol>
                <div class="budget"><span>已预留模型请求</span><b>文本 {{ selectedJob.budget.text_calls_reserved }}/{{ selectedJob.budget.max_text_calls }} <i>·</i> {{ localWhisperJob ? '云端 ASR' : 'ASR' }} {{ selectedJob.budget.asr_calls_reserved }}/{{ selectedJob.budget.max_asr_submissions }}</b><small>次数上限，不代表人民币费用</small></div>

                <template v-if="fullWorkbench">
                <p v-if="selectedJob.status === 'FAILED' && !selectedJob.actions?.can_retry" class="help" role="status">{{ retryExplanation }}</p>
                <p v-else-if="selectedJob.actions?.can_retry" class="help"><template v-if="splitAsrFailed">重试沿用本任务。已完成的分段保留，已接单且有任务 ID 的分段会继续查询；结果未确认的分段不会重复提交。额度还够时，每个经服务商确认失败的分段最多补提交一次。</template><template v-else-if="localWhisperSavedOnFailure">重试时会先核对已保存的分段，校验通过后只转写剩余部分。云端 ASR 调用仍为 0 次。</template><template v-else>重试仅恢复失败阶段，每阶段最多执行 {{ selectedJob.actions.max_attempts }} 次；模型请求仍受本任务原预算限制。</template></p>
                <div v-if="selectedJob.actions?.can_resume_from_asr || pendingResumeRoughCut" class="analysis-recovery">
                  <div v-if="pendingResumeRoughCut" role="status">
                    <b>重新分析与粗剪预约提交待核对</b>
                    <p class="help">原要求：{{ pendingResumeRoughCut.instruction }}</p>
                    <p class="help">新分析上限 {{ pendingResumeRoughCut.max_text_calls }} 次 · 粗剪上限 {{ pendingResumeRoughCut.rough_cut_max_text_calls }} 次</p>
                    <div class="actions">
                      <button id="verify-resume-rough-cut" type="button" class="secondary" :disabled="!!pending || !online || editorsDirty || editorsPending" @click="recoverWithRoughCut('check')">{{ pending === 'resume-rough-cut' ? '正在核对…' : '核对原提交' }}</button>
                      <button v-if="absentResumeRoughCutKey === pendingResumeRoughCut.key" id="retry-resume-rough-cut" type="button" class="primary"
                        :disabled="!!pending || !online || editorsDirty || editorsPending" @click="recoverWithRoughCut('replay')">按原要求重试</button>
                    </div>
                  </div>
                  <template v-else>
                    <label class="field-label" for="recovery-text-budget">新文本请求上限</label><div class="number-field"><input id="recovery-text-budget" v-model.number="recoveryBudget" type="number" min="1" max="100" step="1" :disabled="!!pending"><span>次 / 新分析</span></div>
                    <p class="help">将复用已完成的{{ srtAnalysisJob ? '媒体准备与已有字幕' : '音频与转写' }}。使用当前文本模型重新分析，按新上限计数。ASR 调用为 0 次，原任务、审核、导出与调用记录保留。</p>
                    <AnalysisReadiness v-if="online" :state="setupExecutorState" :use-ocr="resumeUsesOcr" reuse-asr />
                    <template v-if="recoverableReservation">
                      <p class="help">接续粗剪会把原预约移到新分析，保留要求和 {{ recoverableReservation.max_text_calls }} 次粗剪文本请求上限。</p>
                      <button id="analysis-resume-with-rough-cut" class="primary create-button" type="button"
                        :disabled="!canResumeFromAsr || !online || !!analysisStartReview" @click="recoverWithRoughCut('create')">复用转写并接续粗剪</button>
                    </template>
                    <button id="analysis-resume-button" :class="recoverableReservation ? 'secondary' : 'primary create-button'"
                      :disabled="!canResumeFromAsr || !online || !!analysisStartReview" @click="resumeFromAsr()">{{ pending === 'resume' ? '正在创建新分析…' : recoverableReservation ? '仅复用转写重新分析' : '复用转写重新分析' }}</button>
                  </template>
                  <AnalysisStartReviewPanel v-if="analysisStartReview?.operation === 'resume' || analysisStartReview?.operation === 'resume-rough-cut'" :review="analysisStartReview" :busy="!!pending"
                    @confirm="confirmAnalysisStart" @dismiss="dismissAnalysisStart" />
                </div>
                <p v-else-if="!subtitleRecovery && selectedJob.actions?.resume_from_asr_block_reason === 'PREPARATION_NOT_READY'" class="help">原任务的媒体准备或转写尚未完成，暂时无法复用转写重新分析。</p>
                <p v-else-if="selectedJob.actions?.resume_from_asr_block_reason === 'PREPARATION_SOURCE_INVALID'" class="help">原任务的媒体准备或转写来源校验未通过，暂时无法复用，请检查源文件与已保存产物。</p>
                <p v-if="subtitleRecovery" id="analysis-subtitle-recovery" class="help">{{ subtitleRecovery.message }}</p>
                <div class="actions"><button v-if="selectedJob.actions?.can_cancel" class="secondary" :disabled="!!pending || !!pendingResumeRoughCut" @click="action('cancel')">取消任务</button><button v-if="selectedJob.actions?.can_retry" class="secondary" :disabled="!!pending || !!pendingResumeRoughCut" @click="action('retry')">重试失败阶段</button>
                  <button v-if="subtitleRecovery" type="button" class="primary" aria-describedby="analysis-subtitle-recovery"
                    :disabled="!!pending || editorsDirty || editorsPending || !currentVideo" @click="openNewAnalysis(true)">{{ subtitleRecovery.kind === 'invalid-subtitles' ? '使用已修正字幕新建分析' : '使用已有字幕新建分析' }}</button>
                  <button v-if="subtitleRecovery?.kind !== 'no-audio'" type="button" class="text-button" :disabled="!!pending || editorsDirty || editorsPending" @click="openNewAnalysis()">新建一次分析 →</button>
                </div>
                <p v-if="!subtitleRecovery" class="help">新建分析时可选择转写来源。</p>
                </template>
              </template>
              <template v-else-if="videos.length">
                <div v-if="continuation && !topicToolsAvailable" class="continue-analysis">
                  <div><h3>{{ continuation.status === 'REVIEW_READY' ? '这段视频已经解析完成' : '这段视频正在分析' }}</h3>
                    <p>第 {{ continuation.generation }} 次分析 · {{ date(continuation.created_at) }}</p></div>
                  <button class="primary" :disabled="!!pending" @click="openTask(continuation.id)">{{ continuation.status === 'REVIEW_READY' ? '继续审核' : '查看进度' }} →</button>
                </div>
                <button v-if="fullWorkbench && continuation" class="text-button new-run-toggle" :aria-expanded="newRunSettings" aria-controls="analysis-new-settings" @click="newRunSettings = !newRunSettings">{{ newRunSettings ? '收起新分析设置' : '重新分析此视频' }}</button>
                <div v-if="fullWorkbench && (!continuation || newRunSettings || srtReceipt || localWhisperReceipt || analysisRoughCutReceipt)" id="analysis-new-settings">
                <div v-if="editingSetup" class="setup-toggle" role="group" aria-label="选择工作方式">
                  <button type="button" :aria-pressed="setupMode === 'cut'" :disabled="!!pending" @click="setupMode = 'cut'">按要求粗剪</button>
                  <button type="button" :aria-pressed="setupMode === 'analysis'" :disabled="!!pending" @click="setupMode = 'analysis'">只分析章节</button>
                </div>
                <AnalysisRoughCutSetup v-if="editingSetup && setupMode === 'cut'" :key="selectedVideoId"
                  v-model:instruction="roughCutInstruction" v-model:budget="roughCutBudget" :disabled="!!pending"
                  :sample-brief="srtReading ? undefined : sampleBriefForUpload(selectedSourceVideo, transcriptMode, selectedSrt)"
                  :submitting="pending === 'rough-cut-create'" :quick="quickStart" :chapter-budget="maxTextCalls"
                  :source="transcriptMode" :needs-subtitle="transcriptMode === 'srt' && !selectedSrt" :split="splitAsr"
                  :checking="!quickChecked" :submit-disabled="!canCreateAnalysis || !quickChecked" @submit="reserveWithAnalysis()" @subtitle="srtFileInput?.click()" />
                <p v-if="editingSetup && setupMode === 'analysis'" class="help">生成带摘要的完整章节。完成后可以问答、选句或按要求剪辑。</p>
                <AnalysisStartReviewPanel v-if="analysisStartReview?.operation === 'rough-cut'" :review="analysisStartReview" :busy="!!pending"
                  @confirm="confirmAnalysisStart" @dismiss="dismissAnalysisStart" />
                <div v-if="srtReceipt" class="analysis-srt-receipt" role="status">
                  <b>字幕分析原提交待核对</b>
                  <p class="help">原设置：文本上限 {{ srtReceipt.config.max_text_calls }} 次 · {{ 'ocr_max_frames' in srtReceipt.config ? `画面取样最多 ${srtReceipt.config.ocr_max_frames} 帧` : '使用已有字幕' }}</p>
                  <p v-if="absentSrtKey === srtReceipt.key" class="help">服务端暂未查到原记录。选择同一份字幕后，可按原设置重试。</p>
                  <p v-else class="help">先读取原提交结果。核对会保留原请求标识。</p>
                  <div class="actions">
                    <button type="button" class="secondary" :disabled="!!pending || !online" @click="reconcileSrtJob()">{{ pending === 'srt-check' ? '正在核对…' : '核对原提交' }}</button>
                    <template v-if="absentSrtKey === srtReceipt.key">
                      <button type="button" class="primary" :disabled="!!pending || !online || !canReplaySrt" @click="submitSrtJob(true)">按原设置重试</button>
                      <button type="button" class="text-button" :disabled="!!pending || !online" @click="reconcileSrtJob(true)">放弃原提交</button>
                    </template>
                  </div>
                </div>
                <div v-if="localWhisperReceipt" class="analysis-srt-receipt" role="status">
                  <b>本地 Whisper 分析原提交待核对</b>
                  <p class="help">原设置：文本上限 {{ localWhisperReceipt.config.max_text_calls }} 次 · {{ 'ocr_max_frames' in localWhisperReceipt.config ? `画面取样最多 ${localWhisperReceipt.config.ocr_max_frames} 帧` : '仅转写' }}</p>
                  <p v-if="absentLocalWhisperKey === localWhisperReceipt.key" class="help">服务端暂未查到原记录。可用原设置和提交标识重试。</p>
                  <p v-else class="help">先核对服务端是否已创建这次分析。</p>
                  <div class="actions">
                    <button type="button" class="secondary" :disabled="!!pending || !online" @click="reconcileLocalWhisperJob()">{{ pending === 'local-whisper-check' ? '正在核对…' : '核对原提交' }}</button>
                    <template v-if="absentLocalWhisperKey === localWhisperReceipt.key">
                      <button type="button" class="primary" :disabled="!!pending || !online || !localWhisperReady" @click="submitLocalWhisperJob(undefined, true)">按原设置重试</button>
                      <button type="button" class="text-button" :disabled="!!pending || !online" @click="reconcileLocalWhisperJob(true)">放弃原提交</button>
                    </template>
                  </div>
                </div>
                <div v-if="analysisRoughCutReceipt" class="analysis-srt-receipt" role="status">
                  <b>分析与粗剪预约原提交待核对</b>
                  <p class="help analysis-reservation-instruction">原要求：{{ analysisRoughCutReceipt.rough_cut.instruction }}</p>
                  <p class="help">分析最多 {{ analysisRoughCutReceipt.analysis.config.max_text_calls }} 次文本请求 · 粗剪最多 {{ analysisRoughCutReceipt.rough_cut.max_text_calls }} 次</p>
                  <p v-if="absentAnalysisRoughCutKey === analysisRoughCutReceipt.key" class="help">{{ analysisRoughCutReceipt.analysis.mode === 'srt' ? '服务端暂未查到原提交。请选择同一份字幕后重试。' : '服务端暂未查到原提交。可按原设置重试。' }}</p>
                  <div class="actions">
                    <button id="verify-analysis-rough-cut" type="button" class="secondary" :disabled="!!pending || !online" @click="reconcileAnalysisRoughCut()">{{ pending === 'rough-cut-check' ? '正在核对…' : '核对原分析与预约' }}</button>
                    <template v-if="absentAnalysisRoughCutKey === analysisRoughCutReceipt.key">
                      <button type="button" class="primary" :disabled="!!pending || !online || !canReplayAnalysisRoughCut" @click="reserveWithAnalysis(undefined, true)">按原要求重试</button>
                      <button type="button" class="text-button" :disabled="!!pending || !online" @click="reconcileAnalysisRoughCut(true)">放弃原提交</button>
                    </template>
                  </div>
                </div>
                <fieldset class="analysis-transcript-mode" :disabled="!!pending || !!srtReceipt || !!localWhisperReceipt || !!analysisRoughCutReceipt">
                  <legend>转写来源</legend>
                  <label><input v-model="transcriptMode" type="radio" name="analysis-transcript-mode" value="asr">云端转写</label>
                  <label v-if="localWhisperReady || transcriptMode === 'local' || localWhisperReceipt"><input id="analysis-local-whisper" v-model="transcriptMode" type="radio" name="analysis-transcript-mode" value="local" :disabled="!localWhisperReady" aria-describedby="analysis-local-whisper-help">本地 Whisper</label>
                  <label><input v-model="transcriptMode" type="radio" name="analysis-transcript-mode" value="srt">已有字幕</label>
                </fieldset>
                <p v-if="transcriptMode === 'local' || localWhisperReceipt" id="analysis-local-whisper-help" class="help">
                  {{ localWhisperReady
                    ? '最长 150 分钟。音频在本机转写，选段或章节分析使用已配置的文本模型。'
                    : '当前没有可执行本地 Whisper 的 Worker。' }}
                </p>
                <div v-if="transcriptMode === 'asr' && !srtReceipt && !localWhisperReceipt && !analysisRoughCutReceipt" class="analysis-srt-file">
                  <label><input v-model="splitAsr" type="checkbox" :disabled="!!pending" aria-describedby="analysis-split-asr-help"> 按 15 分钟分段转写</label>
                  <p id="analysis-split-asr-help" class="help">已完成的段可在重试时复用。分段模式最多处理 {{ CHUNKED_ASR_MAX_MINUTES }} 分钟，首轮与补交共用 {{ CHUNKED_ASR_MAX_SUBMISSIONS }} 次提交额度。</p>
                  <div v-if="asrEstimate && (asrEstimate.overLimit || asrEstimate.chunks > 1 || splitAsr)" id="analysis-asr-preview" class="analysis-asr-preview" role="status">
                    <p v-if="asrEstimate.overLimit" class="help">按浏览器读取的时长，这条原片超过分段转写的 {{ CHUNKED_ASR_MAX_MINUTES }} 分钟上限。可选用对应字幕，或核对整段转写服务支持的时长后再提交。</p>
                    <template v-else>
                      <p><strong>预计最多 {{ asrEstimate.chunks }} 段</strong> · <template v-if="asrEstimate.replacementSlots">首轮若提交 {{ asrEstimate.chunks }} 次，剩余 {{ asrEstimate.replacementSlots }} 次提交额度</template><template v-else>首轮可能用完全部提交额度</template></p>
                      <p class="help">按播放器读取的时长估算，实际以音轨为准。重试时，只有服务商确认失败且还有额度，才会补交该段。</p>
                    </template>
                  </div>
                </div>
                <div v-if="canUseSampleSubtitle" class="analysis-srt-file">
                  <p class="help">这是内置合成样片，可重新选用配套字幕，无需语音转写。分析仍需配置文本模型。</p>
                  <button type="button" class="secondary" @click="useSampleSubtitle">使用样片字幕</button>
                </div>
                <div v-if="importedSubtitle && !selectedSrt && !srtReceipt && !localWhisperReceipt" class="analysis-srt-file">
                  <button type="button" class="secondary" :disabled="!canStageImportedSubtitle || srtReading" @click="stageImportedSubtitle">使用随链接导入的字幕</button>
                  <p class="help">{{ importedSubtitle.language }} · {{ importedSubtitle.format.toUpperCase() }} · 使用后跳过语音转写。</p>
                  <p v-if="importedSubtitleRead" class="help" role="status">正在核对随链接导入的字幕…</p>
                  <p v-if="importedSubtitleFailed" class="help" role="alert">无法核对随链接导入的字幕，可以重试或选择本机字幕。</p>
                </div>
                <div v-if="transcriptMode === 'srt' || srtReceipt" class="analysis-srt-file">
                  <div class="analysis-srt-actions">
                    <button id="analysis-srt-picker" type="button" class="secondary" :disabled="!!pending"
                      aria-describedby="analysis-srt-status analysis-srt-help" @click="srtFileInput?.click()">
                      {{ srtReceipt || analysisRoughCutReceipt?.analysis.mode === 'srt' ? '重新选择原字幕' : selectedSrt ? '更换字幕文件' : '选择字幕文件' }}
                    </button>
                    <span id="analysis-srt-status" class="analysis-srt-status" role="status">
                      <template v-if="srtReading && !importedSubtitleRead">正在读取字幕…</template>
                      <template v-else-if="selectedSrt">已选 <strong>{{ selectedSrt.name }}</strong></template>
                    </span>
                  </div>
                  <input id="analysis-srt-file" ref="srtFileInput" :key="selectedVideoId" type="file" accept=".srt,.vtt,application/x-subrip,text/vtt"
                    :disabled="!!pending" hidden @change="selectSrtFile">
                  <p id="analysis-srt-help" class="help">{{ selectedSrt ? '请确认字幕时间与原片一致。' : '选择与原片时间对应的 UTF-8 SRT 或 WebVTT 文件。上限 1 MiB，时间需有序且不重叠。' }}</p>
                  <p v-if="srtError" class="help" role="alert">{{ srtError }}</p>
                </div>
                <LocalSubtitleGuide v-if="canChangeAnalysisSetup && !selectedSrt && !srtReading
                  && (!importedSubtitle || importedSubtitleFailed) && !canUseSampleSubtitle"
                  :key="selectedVideoId + ':' + selectedSourceVideo?.content_hash"
                  :original-url="`/api/videos/${encodeURIComponent(selectedVideoId)}/content?download=original`"
                  @choose-subtitles="focusSubtitlePicker" />
                <details v-if="editingSetup" class="analysis-options"><summary id="analysis-options-toggle">分析选项 <span>{{ quickStart ? '全片原句索引 · 0 次文本请求' : (visualProvider === 'ocr' ? 'OCR + ' : '') + '完整章节 · 最多 ' + maxTextCalls + ' 次' }}</span></summary>
                <label v-if="quickAvailable && setupMode === 'cut'" class="chapter-upgrade">
                  <input v-model="useChapters" type="checkbox" :disabled="!!pending || visualProvider === 'ocr'"> 粗剪前生成完整章节
                </label>
                <p v-if="quickStart" class="help">只为全片建立原句索引，省去逐段生成章节的等待。稍后可复用转写补做章节分析。</p>
                <p v-else-if="visualProvider === 'ocr' && setupMode === 'cut'" class="help">画面文字需配合完整章节分析。改用纯文本后可快速粗剪。</p>
                <label class="field-label" for="visual-provider">画面证据</label><select id="visual-provider" v-model="visualProvider" :disabled="!!pending || !!srtReceipt"><option value="ocr">本地 OCR · 识别画面文字</option><option value="none">仅使用{{ transcriptMode === 'srt' || srtReceipt ? '已有字幕' : '语音转写' }}</option></select>
                <template v-if="visualProvider === 'ocr'">
                  <label class="field-label" for="ocr-frame-budget">画面取样上限</label><div class="number-field"><input id="ocr-frame-budget" v-model.number="maxOcrFrames" type="number" min="1" max="120" step="1" :disabled="!!pending || !!srtReceipt"><span>帧 / 本次分析</span></div>
                  <p class="help">按视频时长在整段取样，用画面文字辅助内容判断。提高上限会增加本地识别耗时，也可能增加模型输入。</p>
                </template>
                <template v-if="!quickStart">
                <label class="field-label" for="text-budget">文本请求上限</label><div class="number-field"><input id="text-budget" v-model.number="maxTextCalls" type="number" min="1" max="100" step="1" :disabled="!!pending || !!srtReceipt"><span>次 / 本次分析</span></div><p class="help">每 10 分钟转写窗口通常需要 1 次文本请求，自动恢复和格式修复计入上限。默认 24 次。{{ transcriptMode !== 'asr' ? '本次云端 ASR 上限为 0 次。' : splitAsr ? `分段 ASR 最多提交 ${CHUNKED_ASR_MAX_SUBMISSIONS} 次，含重试。` : '整段 ASR 最多提交 1 次。' }}</p>
                </template>
                </details>
                <AnalysisReadiness v-if="currentVideo && online" :state="setupExecutorState"
                  :use-ocr="(analysisRoughCutReceipt?.analysis.config.visual_provider ?? srtReceipt?.config.visual_provider ?? localWhisperReceipt?.config.visual_provider ?? visualProvider) === 'ocr'" :reuse-asr="transcriptMode !== 'asr' || !!srtReceipt || !!localWhisperReceipt"
                  :can-use-subtitles="canChangeAnalysisSetup" :local-whisper="localWhisperAlternative" :can-skip-ocr="canChangeAnalysisSetup"
                  @use-subtitles="useExistingSubtitles" @use-local-whisper="useLocalWhisper" @skip-ocr="skipAnalysisOcr" />
                <button v-if="editingSetup && setupMode === 'analysis'" id="analysis-create-button" class="primary create-button" :disabled="!canCreateAnalysis" @click="createJob()">{{ pending === 'create' ? '正在创建…' : '生成完整章节' }} <span>→</span></button>
                <AnalysisStartReviewPanel v-if="analysisStartReview?.operation === 'create'" :review="analysisStartReview" :busy="!!pending"
                  @confirm="confirmAnalysisStart" @dismiss="dismissAnalysisStart" />
                <p class="footnote">提交成功后可关闭网页。请保持工作台和执行器运行。</p>
                </div>
              </template>
            </div>
          </section>
          <details class="executor-disclosure"><summary>执行服务状态</summary><ExecutorStatus :key="selectedJob?.id ?? 'workspace'" :job="selectedJob" @snapshot-state="updateExecutorState" /></details>
        </SourceStudio>
          <div v-else-if="loading" class="import-stage" role="status">正在读取素材库…</div>
          <div v-else-if="!online" class="import-stage" role="status"><div class="import-stage-body"><h1>暂时无法读取素材库</h1><button class="secondary" @click="refresh">重新连接</button></div></div>
          <section v-else-if="fullWorkbench" class="import-stage" aria-label="导入第一条素材" :class="{ hovering: dragOver }"
            @dragover.prevent="dragOver = !!$event.dataTransfer?.types.includes('Files')" @dragleave.self="dragOver = false" @drop.prevent="dropVideo">
            <div class="import-stage-body">
              <svg viewBox="0 0 48 48" aria-hidden="true"><path d="M7 15V7h10m14 0h10v8M7 33v8h10m14 0h10v-8M24 31V17m-6 6 6-6 6 6"/></svg>
              <h1>导入第一条视频</h1><p>把一个 MP4 和可选的 SRT 或 WebVTT 字幕一起拖到这里，也可粘贴视频链接。</p>
              <div><button class="primary" :disabled="!!pending" @click="chooseUpload">上传本地视频</button><button class="secondary" :disabled="!!pending" @click="chooseSourceImport">从链接导入</button></div>
              <section class="import-stage-sample" aria-label="用样片开始">
                <div><button id="workbench-import-sample" type="button" class="secondary" :disabled="sampleLoading || !canImportSample" aria-describedby="workbench-sample-help" @click="importWorkbenchSample">{{ sampleLoading ? '正在读取样片…' : '导入样片与字幕' }}</button></div>
                <p id="workbench-sample-help" class="help">用配置好的文本模型分析 25 秒合成样片，配套字幕可跳过语音转写。</p>
                <div class="import-stage-demo-links">
                  <a href="https://lshiii.github.io/LiveCut-AI/?lang=zh-CN&amp;case=short" target="_blank" rel="noopener noreferrer">在浏览器免密钥试剪</a>
                  <a href="https://lshiii.github.io/LiveCut-AI/start.html#docker-demo" target="_blank" rel="noopener noreferrer">启动本机免密钥演示</a>
                </div>
              </section>
            </div>
            <AnalysisReadiness class="first-analysis-readiness" :state="setupExecutorState" compact reuse-asr />
          </section>
          <div v-else class="import-stage" role="status">{{ demoMode ? '等待演示素材就绪…' : '正在读取工作台…' }}</div>
          <details v-if="!selectedJob && !videos.length && online" class="executor-disclosure"><summary>执行服务状态</summary><ExecutorStatus :job="null" @snapshot-state="updateExecutorState" /></details>
        </div>
      </div>
    </main>
  </div>
</template>
