<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, ApiError, post, type ExportJob } from './api'
import FailureDiagnostic from './FailureDiagnostic.vue'
import TextRequestProgress from './TextRequestProgress.vue'
import { parseExecutorSnapshot } from './executors'
import { canPrefillClipInstruction } from './videoAgent'
import { AnswerClipError, answerClipBinding, sameAnswerClipBinding, supportsAnswerClipProtocol, verifyAnswerClipBinding, type AnswerClipBinding, type AnswerClipSelection } from './answerClip'
import { IntentCreateError, intentCreatePayload, intentCreateReceipt, intentCreateRejectedBeforeInsert, intentCreateResponseMatches, parseIntentCreatePayload, parseIntentCreateReceipt, prepareIntentCreateReceipt, type IntentCreateReceipt } from './intentCreate'
import CaptionPanel from './CaptionPanel.vue'
import VideoPackagePanel from './VideoPackagePanel.vue'
import TranscriptRangePicker from './TranscriptRangePicker.vue'
import PaperCutEditor from './PaperCutEditor.vue'
import FineCutEditor from './FineCutEditor.vue'
import SourceStudio from './SourceStudio.vue'
import type { FineCutOwner } from './fineCutProject'
import ProductReplacementPanel from './ProductReplacementPanel.vue'
import { replaceComponent, type ComponentSelection } from './componentCandidates'
import { compilePaperCut, paperCutExclusions, preparePaperCut, type PaperCutSource } from './paperCut'
import DraftBackupPanel from './DraftBackupPanel.vue'
import IntentManualReviewPanel from './IntentManualReviewPanel.vue'
import IntentVisualReviewPanel from './IntentVisualReview.vue'
import IntentPartTranscript from './IntentPartTranscript.vue'
import { effectiveIntentSelection, IntentManualReviewError, manualReviewEligible, manualReviewConfirmation, manualReviewFreshConfirmation, manualReviewSelectedIds, manualReviewVerified, verifyIntentManualReviewSnapshot } from './intentManualReview'
import { assessIntentDraft, captureIntentDraft, parseIntentDraft, restoreIntentDraft } from './intentDraft'
import { CaptionBatchError, prepareCaptionBatch } from './captions'
import { newestSnapshot, parseExportSnapshot, SnapshotError } from './snapshotStream'
import { topicTime } from './topics'
import { hasVisualRangeDeclaration, visualRangeInputLimit, visualRangeInstruction, type VisualRangeInput, type VisualRangeIssue } from './intentVisualRange'
import { intentPreviewParts } from './intentPreviewParts'
import { canCueFirstFrame, reviewEntries, type RoughCutEntry } from './roughCutReview'
import RoughCutNavigator from './RoughCutNavigator.vue'
import EditJoinTimeline from './EditJoinTimeline.vue'
import ProductFrameRanking from './ProductFrameRanking.vue'
import { editJoins, editToSource, sourceToEdit } from './editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewState } from './sequencePreview'
import { validateTranscriptRange } from './transcriptRange'
import { intentSaveRecovered } from './intentSaveRecovery'
import { IntentRefreshScheduler, intentHistoryHasActiveWork, type IntentRefreshLease } from './intentRefreshScheduler'
import { IntentHistoryError, IntentHistoryPager, cacheLegacyIntentDetails, mergeVerifiedIntentDetail, readIntentHistory, type IntentHistoryNavigation } from './intentHistory'
import { intentIsActive, intentProgressRouteMissing, intentQueueReasonCopy, intentQueueReasonLifetimeMs, parseIntentProgress, type IntentProgress } from './intentProgress'
import { workbenchSampleRoughCutBrief } from './workbenchSample'
import { WAITING_ROUGH_CUT_LIMIT } from './waitingRoughCutBrief'
import { intentCanCancel, intentCanConfirm, intentCanExport, intentCanResume, intentDeliveryOrder, intentOutputValidation, intentPayload, intentResumeReceipt,
  INDEPENDENT_REVIEW, MIN_INDEPENDENT_REVIEW_CALLS, supportsIndependentReview,
  WHOLE_VIDEO_ROUGH_CUT, WHOLE_VIDEO_VISUAL_ROUGH_CUT, supportsWholeVideoRoughCut, supportsVisualRoughCut, roughCutMinCalls,
  IntentReadScope, IntentResponseError, newestIntentSnapshot, parseIntentSnapshot, refreshIntentEvidence,
  parseResumedIntentSnapshot, type IntentOutput, type IntentOutputPolicy, type IntentResumeReceipt, type IntentSnapshot, type IntentUtterance } from './intentClips'

const props = withDefaults(defineProps<{ jobId: string; videoUrl: string; videoId?: string; videoHash?: string; videoName?: string; playheads?: Map<string, number>; active?: boolean; allowAiRequests?: boolean; sampleRoughCut?: boolean }>(), { allowAiRequests: true })
const emit = defineEmits<{ selectRange: [] }>()
const aiRequestsAllowed = computed(() => props.allowAiRequests !== false)
const instruction = ref(''), maxCalls = ref<number | string>(6)
const independentReview = ref(false), wholeVideoRoughCut = ref(false), visualRoughCut = ref(false)
const visualRange = ref<VisualRangeInput | null>(null)
const composeStudio = ref<{ sourceDuration: (id: string, url: string) => number } | null>(null)
const composeDurationMs = computed(() => composeStudio.value?.sourceDuration(props.videoId || props.jobId, props.videoUrl) ?? 0)
const submittedInstruction = computed(() => visualRoughCut.value
  ? visualRangeInstruction(instruction.value, visualRange.value, composeDurationMs.value)
  : { instruction: instruction.value, issue: null })
const typedVisualRange = computed(() => hasVisualRangeDeclaration(instruction.value))
const visualRangeIssueCopy: Record<VisualRangeIssue, string> = {
  conflict: '剪辑要求里已有画面核验范围。请保留其中一种写法，两个输入都不会被自动删除。',
  multiple: '剪辑要求里有多个不同的画面核验范围。请保留一个范围。',
  format: '请填写完整的开始和结束时间，如 89:35 或 01:29:35.500。手写范围一行须使用时:分:秒。',
  order: '结束时间须晚于开始时间。',
  durationMissing: '需要读取原片时长才能校验时段。请等待左侧原片加载。',
  outOfDuration: '结束时间超出当前原片时长。',
  tooLong: '要求和画面时段合计不能超过 2000 字符，请缩短要求。',
}
const reviewMode = computed(() => independentReview.value ? INDEPENDENT_REVIEW : undefined)
const outputPolicy = computed(() => wholeVideoRoughCut.value
  ? visualRoughCut.value ? WHOLE_VIDEO_VISUAL_ROUGH_CUT : WHOLE_VIDEO_ROUGH_CUT : undefined)
watch(wholeVideoRoughCut, enabled => { if (!enabled) { visualRoughCut.value = false; visualRange.value = null } }, { flush: 'sync' })
const history = ref(new IntentHistoryPager()), details = ref(new Map<string, IntentSnapshot>()), historyLoading = ref(false)
const historyScope = new IntentReadScope()
let historyVersion = 0, historyProbeRequested = true, historyIsProbing = false, initialHistoryChecked = false
const answerSelection = ref<AnswerClipSelection | null>(null)
const selectedId = ref(''), snapshot = ref<IntentSnapshot | null>(null), outputs = ref<IntentOutput[]>([])
const baseline = ref(''), draftRevision = ref<number | null>(null), action = ref('')
const draftBasePlanHash = ref<string | null>(null)
const draftReadResults = ref<Record<string, IntentSnapshot>>({})
let draftRestoreVersion = 0
const saveNeedsCheck = ref(false)
const error = ref(''), refreshError = ref(''), notice = ref(''), loading = ref(true)
const unreadableDetailId = ref('')
const observedProgress = shallowRef<{ id: string; value: IntentProgress } | null>(null)
const currentProgress = computed(() => observedProgress.value?.id === snapshot.value?.id ? observedProgress.value?.value : undefined)
const queueReasonFresh = ref(false)
let queueReasonExpiry: ReturnType<typeof setTimeout> | undefined
function keepQueueReasonFor(milliseconds: number) {
  if (queueReasonExpiry !== undefined) clearTimeout(queueReasonExpiry)
  queueReasonExpiry = undefined
  queueReasonFresh.value = milliseconds > 0
  if (queueReasonFresh.value) queueReasonExpiry = setTimeout(() => { queueReasonFresh.value = false }, milliseconds)
}
// Terminal progress only prompts a full read. It never enables review or mutation controls.
const waitProgress = computed(() => intentIsActive(currentProgress.value) ? currentProgress.value : snapshot.value)
const waitingForStatus = computed(() => snapshot.value?.id === unreadableDetailId.value
  && (snapshot.value.status === 'QUEUED' || snapshot.value.status === 'RUNNING'))
const publishingResult = computed(() => !!currentProgress.value && !intentIsActive(currentProgress.value) && intentIsActive(snapshot.value))
const queueReason = computed(() => queueReasonFresh.value && !waitingForStatus.value
  ? currentProgress.value?.queue_reason : undefined)
const searchHeading = computed(() => {
  if (waitingForStatus.value) return '正在重新读取执行状态'
  if (publishingResult.value) return '正在读取本次查找结果'
  switch (waitProgress.value?.status) {
    case 'FAILED': return '未能完成查找'
    case 'CANCELLED': return '本次查找已取消'
    case 'QUEUED': return '已提交，等待执行器领取'
    default: return waitProgress.value?.stage.status === 'RETRY_WAIT' ? '等待下一次重试'
      : waitProgress.value?.stage.status === 'READY' ? '等待执行器重新领取'
      : snapshot.value?.output_policy ? '正在从整段视频查找候选' : '正在查找候选片段'
  }
})
const batches = ref<ExportJob[]>([]), previewUrl = ref(''), sourcePlayer = ref<HTMLVideoElement | null>(null)
const instructionInput = ref<HTMLTextAreaElement | null>(null)
const exportPlayer = ref<HTMLVideoElement | null>(null)
const captionTarget = ref<{ exportId: string; clipId: string; contentUrl: string } | null>(null)
const captionEditor = ref<{ dirty: boolean; pending: boolean } | null>(null)
const manualReviewEditor = ref<{ open: () => boolean; dirty: boolean; pending: boolean; needsCheck: boolean; opened: boolean } | null>(null)
interface RangePickerTarget {
  paperCut?: PaperCutSource
  initialUtteranceId?: string
  token: number; requestId: string; selection: number; draftRevision: number | null; snapshotRevision: number
  planHash: string | null; videoUrl: string; videoHash: string; transcriptHash: string; durationMs: number
  outputId: string; partIndex: number; signature: string; output: IntentOutput; utterances: IntentUtterance[]
  initialField: 'start' | 'end'; initialTimeMs?: number
}
interface RangeSelection { startId: string; endId: string; preview: boolean }
const rangePickerTarget = ref<RangePickerTarget | null>(null), rangePickerFailed = ref(false)
const fineCutTarget = shallowRef<{ projectKey: string; parts: IntentOutput['parts']; videoUrl: string; timelineUrl: string;
  title: string; owner: FineCutOwner; view: 'review' | 'deliveries' } | null>(null)
const fineCutChoice = ref('')
let fineCutOpener: HTMLElement | null = null
const rangePickerEditor = ref<{ dirty: boolean; pending: boolean } | null>(null)
let rangePickerVersion = 0, rangePickerOpener: HTMLElement | null = null
const packageBusyId = ref(''), packageUrls = ref<Record<string, string>>({})
type IntentView = 'compose' | 'review' | 'deliveries'
const intentView = ref<IntentView>('compose'), historyOpen = ref(false)
const historyPanel = ref<HTMLElement | null>(null), historyToggle = ref<HTMLButtonElement | null>(null)
const previewSection = ref<HTMLElement | null>(null)
const intentPanel = ref<HTMLElement | null>(null), sourceContextOpen = ref(true)
let contextObserver: ResizeObserver | undefined
const compactContext = ref(false)
const sourceClockMs = ref<number | null>(null)
interface TimelineSeek {
  outputId: string; requestId: string; generation: number; selection: number; navigation: number
  sourceUrl: string; signature: string; sourceMs: number; editMs: number; player: HTMLVideoElement
}
const timelineSeek = shallowRef<TimelineSeek | null>(null)
let awaitingSeekMetadata = false
const scrubFrame = shallowRef<{ player: HTMLVideoElement; sourceMs: number } | null>(null)
let viewChosen = false, defaultViewRequest = '', navigationVersion = 0
const sequenceState = ref<SequencePreviewState | null>(null), preparingSequence = ref(''), sequenceFeedback = ref('')
const sequenceDescription = ref<{ id: string; title: string; partIndex?: number; joinIndex?: number; outputId: string } | null>(null)
const previewPageVisible = ref(!document.hidden)
interface PreparedSequence {
  generation: number; requestId: string; selection: number; navigation: number; sourceUrl: string
  outputId: string; signature: string; id: string; parts: SequencePreviewPart[]; player: HTMLVideoElement; startAtEditMs?: number
}
let preparedSequence: PreparedSequence | null = null, sequencePreparationVersion = 0, sequencePreparationTimer: number | undefined
const sequence = new SequencePreview((state, reason) => {
  const previous = sequenceState.value
  sequenceState.value = state
  if (reason === 'finished' && previous?.id === sequenceDescription.value?.id) {
    sequenceFeedback.value = sequenceDescription.value?.joinIndex !== undefined ? '剪点试听已结束。'
      : sequenceDescription.value?.partIndex === undefined ? '该目标的区间回看已结束。' : '本段回看已结束。'
  }
  else if (reason === 'failed') sequenceFeedback.value = '区间预览暂时未能播放。可先点击原视频播放按钮，再重试预览。'
})
const scope = new IntentReadScope()
let stopped = false, selectionVersion = 0, focusVersion = 0
const pendingCreate = ref<IntentCreateReceipt | null>(null)
const inputAnswerBinding = computed(() => answerSelection.value?.binding ?? pendingCreate.value?.source_answer ?? null)
const pendingCreatePayload = computed(() => pendingCreate.value ? parseIntentCreatePayload(JSON.parse(pendingCreate.value.input)) : null)
const visualReadinessCopy = {
  idle: '',
  checking: '正在检查服务端的视觉模型配置…',
  enabled: '服务端已配置视觉模型。任务由在线且已配置同一视觉服务的 Worker 领取。',
  disabled: '服务端尚未启用画面核验。请在 Java 和 Worker 配置同一视觉模型，Worker 还需要视觉服务地址和密钥。也可以选择仅用转写。',
  unconfirmed: '暂时无法读取服务端的视觉配置。提交时会再次检查。',
}
const visualReadiness = ref<keyof typeof visualReadinessCopy>('idle')
const showVisualReadiness = computed(() => aiRequestsAllowed.value && props.active !== false && intentView.value === 'compose'
  && wholeVideoRoughCut.value && visualRoughCut.value && !pendingCreate.value && !inputAnswerBinding.value)
watch([showVisualReadiness, () => props.jobId], async ([visible], _previous, onCleanup) => {
  visualReadiness.value = visible ? 'checking' : 'idle'
  if (!visible) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const capability = await api<unknown>('/api/clip-capabilities/visual-rough-cut', { signal: controller.signal })
    if (controller.signal.aborted) return
    visualReadiness.value = supportsVisualRoughCut(capability) ? 'enabled'
      : supportsVisualRoughCut(capability, true) ? 'disabled' : 'unconfirmed'
  } catch {
    if (!controller.signal.aborted) visualReadiness.value = 'unconfirmed'
  }
}, { flush: 'sync' })
const pendingResumes = new Map<string, IntentResumeReceipt>()
const pending = computed(() => !!action.value || !!manualReviewEditor.value?.pending)
const emptyRoughCutMode = computed(() => wholeVideoRoughCut.value && !instruction.value.length && maxCalls.value === 6
  && !visualRoughCut.value && !visualRange.value && !independentReview.value && !inputAnswerBinding.value && !pendingCreate.value)
const hasUnsubmittedInput = computed(() => aiRequestsAllowed.value && (!!instruction.value.trim() || independentReview.value || wholeVideoRoughCut.value && !emptyRoughCutMode.value
  || !!inputAnswerBinding.value || !!pendingCreate.value))
const manualReviewBlocked = computed(() => !!action.value || planDirty.value || saveNeedsCheck.value || planRevisionConflict.value || !!rangePickerTarget.value
  || !!captionTarget.value || !!captionEditor.value?.dirty || !!captionEditor.value?.pending || hasUnsubmittedInput.value)
const planDirty = computed(() => !!snapshot.value?.plan && JSON.stringify(intentPayload(outputs.value)) !== baseline.value)
const planRevisionConflict = computed(() => draftRevision.value !== null && !!snapshot.value?.plan && snapshot.value.revision > draftRevision.value
  && JSON.stringify(intentPayload(outputs.value)) !== JSON.stringify(intentPayload(snapshot.value.plan.outputs)))
const dirty = computed(() => planDirty.value || planRevisionConflict.value || saveNeedsCheck.value || hasUnsubmittedInput.value || !!rangePickerEditor.value?.dirty || !!manualReviewEditor.value?.dirty || !!manualReviewEditor.value?.needsCheck)
const backupValue = computed(() => {
  const planChanged = planDirty.value || saveNeedsCheck.value || planRevisionConflict.value || action.value === 'save'
  if (!instruction.value.length && maxCalls.value === 6 && !planChanged && !hasUnsubmittedInput.value) return null
  const receiptPayload = pendingCreate.value ? parseIntentCreatePayload(JSON.parse(pendingCreate.value.input)) : null
  return captureIntentDraft(props.jobId, receiptPayload?.instruction ?? instruction.value, receiptPayload?.max_text_calls ?? maxCalls.value, planChanged && snapshot.value?.plan ? {
    snapshot: snapshot.value, outputs: outputs.value, baseRevision: draftRevision.value,
    basePlanHash: draftBasePlanHash.value, needsCheck: saveNeedsCheck.value || planRevisionConflict.value || action.value === 'save',
  } : null, inputAnswerBinding.value, pendingCreate.value, receiptPayload ? receiptPayload.review_mode : reviewMode.value,
  receiptPayload ? receiptPayload.output_policy : outputPolicy.value, receiptPayload ? null : visualRange.value)
})
const backupBlocked = computed(() => loading.value || props.active === false || historyOpen.value || pending.value || dirty.value
  || maxCalls.value !== 6 || !!rangePickerTarget.value || !!captionTarget.value || !!captionEditor.value?.dirty || !!captionEditor.value?.pending || !!manualReviewEditor.value?.opened)
const validation = computed(() => snapshot.value?.plan
  ? intentOutputValidation(outputs.value, snapshot.value.utterances, snapshot.value.source.duration_ms, snapshot.value.plan.goals, snapshot.value.source_answer) : '')
const manualReviewProtected = computed(() => !!manualReviewEditor.value?.opened || !!manualReviewEditor.value?.needsCheck)
const createMin = computed(() => independentReview.value ? MIN_INDEPENDENT_REVIEW_CALLS
  : outputPolicy.value ? roughCutMinCalls(outputPolicy.value) : 1)
const resumeMin = computed(() => snapshot.value?.review_mode ? MIN_INDEPENDENT_REVIEW_CALLS
  : snapshot.value?.output_policy ? roughCutMinCalls(snapshot.value.output_policy) : 1)
const callBudgetValid = (minimum: number) => Number.isInteger(maxCalls.value) && Number(maxCalls.value) >= minimum && Number(maxCalls.value) <= 24
const budgetValid = computed(() => callBudgetValid(createMin.value))
const resumeBudgetValid = computed(() => callBudgetValid(resumeMin.value))
const canCreate = computed(() => aiRequestsAllowed.value && budgetValid.value && !!instruction.value.trim() && !pending.value && !pendingCreate.value
  && !submittedInstruction.value.issue && !manualReviewProtected.value && !planDirty.value && !saveNeedsCheck.value && !planRevisionConflict.value && !rangePickerTarget.value)
const canConfirm = computed(() => !manualReviewProtected.value && !saveNeedsCheck.value && !planRevisionConflict.value && !rangePickerTarget.value && !hasUnsubmittedInput.value && intentCanConfirm(snapshot.value, outputs.value, planDirty.value, pending.value))
const canExport = computed(() => !manualReviewProtected.value && !saveNeedsCheck.value && !planRevisionConflict.value && !rangePickerTarget.value && !hasUnsubmittedInput.value && intentCanExport(snapshot.value, planDirty.value, pending.value))
const canCancel = computed(() => !publishingResult.value && intentCanCancel(snapshot.value, planDirty.value, pending.value))
const canResume = computed(() => aiRequestsAllowed.value && resumeBudgetValid.value && intentCanResume(snapshot.value, dirty.value, pending.value))
const independentReport = computed(() => snapshot.value?.plan?.provenance.independent_review)
const verdictByOutput = computed(() => new Map(independentReport.value?.verdicts.map(verdict => [verdict.output_id, verdict])))
const reviewNames = { SUPPORTED: '复核支持', DISPUTED: '双模型有分歧', UNCHECKED: '未完成独立复核' }
const selectedOutputs = computed(() => snapshot.value ? effectiveIntentSelection(snapshot.value, outputs.value,
  planDirty.value || saveNeedsCheck.value || planRevisionConflict.value) : [])
const selectedCount = computed(() => selectedOutputs.value.length)
const selectedDuration = computed(() => {
  let total = 0
  for (const output of selectedOutputs.value) {
    const estimate = duration(output)
    if (estimate === null) return null
    total += estimate
  }
  return total
})
const overInitialDurationLimit = computed(() => snapshot.value?.output_policy && outputs.value.length === 1
  ? durationOverInitialLimit(outputs.value[0]!) : null)
const manuallySelected = computed(() => new Set(manualReviewSelectedIds(snapshot.value, planDirty.value || saveNeedsCheck.value || planRevisionConflict.value)))
const confirmedTimelines = computed(() => {
  const value = snapshot.value
  const urls = new Map<string, string>()
  if (!canExport.value || !value?.plan_hash) return urls
  const query = new URLSearchParams({ plan_hash: value.plan_hash, ...manualReviewConfirmation(value) })
  for (const output of effectiveIntentSelection(value, outputs.value)) {
    urls.set(output.output_id, `/api/clip-requests/${value.id}/revisions/${value.revision}/outputs/${encodeURIComponent(output.output_id)}/timeline.otio?${query}`)
  }
  return urls
})
const confirmedOutputs = computed(() => selectedOutputs.value.filter(output => confirmedTimelines.value.has(output.output_id)))
const fineCutOutput = computed(() => confirmedOutputs.value.find(output => output.output_id === fineCutChoice.value) ?? confirmedOutputs.value[0])
const unresolved = computed(() => outputs.value.filter(value => value.status !== 'FOUND').length)
const reviewableCount = computed(() => outputs.value.filter(value => value.status === 'NEEDS_REVIEW').length)
const confirmed = computed(() => !!snapshot.value && snapshot.value.confirmed_revisions.includes(snapshot.value.revision))
const completedClips = computed(() => batches.value.reduce((count, batch) => count + batch.clips.filter(clip => clip.status === 'SUCCEEDED').length, 0))
const deliveryBatches = computed(() => intentDeliveryOrder(batches.value))
const hasActiveRefreshWork = computed(() => intentHistoryHasActiveWork(history.value, snapshot.value, batches.value))
const refreshScheduler = new IntentRefreshScheduler({ refresh: refreshNow, hasActiveWork: () => hasActiveRefreshWork.value })
function syncRefreshLifecycle() { refreshScheduler.update({ active: props.active !== false, visible: previewPageVisible.value,
  blocked: pending.value || !!captionEditor.value?.pending }) }
function windowFocused() {
  const supersedeLegacyRead = history.value.protocol === 'legacy' && historyLoading.value && !historyIsProbing
  historyProbeRequested = true; syncRefreshLifecycle()
  if (supersedeLegacyRead) { cancelHistoryRead(); void refreshScheduler.restart() }
  else void refreshScheduler.refresh()
}
const singleCut = computed(() => snapshot.value?.output_policy && outputs.value.length === 1 ? outputs.value[0] : undefined)
const playableCut = computed(() => singleCut.value && partsForPreview(singleCut.value) ? singleCut.value : undefined)
const cutEntries = computed(() => playableCut.value && snapshot.value ? reviewEntries(playableCut.value, snapshot.value.utterances) : [])
const removedIntro = shallowRef<{
  output: IntentOutput; before: IntentOutput; after: string
} | null>(null)
const undoableIntro = computed(() => {
  const edit = removedIntro.value
  return !!edit && edit.output === playableCut.value && edit.after === JSON.stringify(intentPayload([edit.output]))
})
watch([selectedId, draftRevision, () => snapshot.value?.revision, () => snapshot.value?.plan_hash, () => props.videoUrl],
  () => { removedIntro.value = null }, { flush: 'sync' })
watch(undoableIntro, valid => { if (!valid) removedIntro.value = null })
const needsSingleReview = computed(() => !!singleCut.value && singleCut.value.status === 'NEEDS_REVIEW')
const hasCurrentMovie = computed(() => !!singleCut.value && confirmed.value && batches.value.some(batch =>
  batch.approved_revision === snapshot.value?.revision && batch.clips.length === 1 && batch.clips[0]?.status === 'SUCCEEDED'))
const canReviewSingle = computed(() => !!singleCut.value && !!snapshot.value && manualReviewEligible(singleCut.value, snapshot.value))
const canSelectSingle = computed(() => singleCut.value?.status === 'FOUND' && !singleCut.value.enabled
  && snapshot.value?.status === 'PLAN_READY' && !manualReviewProtected.value && !rangePickerTarget.value
  && !saveNeedsCheck.value && !planRevisionConflict.value && !pending.value && !validation.value && !hasUnsubmittedInput.value)
function selectSingleAndSave() {
  const cut = singleCut.value
  if (!cut || !canSelectSingle.value || planDirty.value || !mediaActive('review') || document.hidden) return
  cut.enabled = true
  void save()
}
const primaryAction = computed(() => {
  if (saveNeedsCheck.value || planRevisionConflict.value)
    return { label: action.value === 'check-save' ? '正在核对…' : '核对保存结果',
      enabled: !manualReviewEditor.value?.opened && !rangePickerTarget.value && !pending.value, run: checkSavedPlan }
  if (planDirty.value)
    return { label: action.value === 'save' ? '正在保存…' : '保存方案',
      enabled: !manualReviewProtected.value && !rangePickerTarget.value && !pending.value && !validation.value, run: save }
  if (needsSingleReview.value && (!selectedCount.value || manualReviewEditor.value?.needsCheck))
    return { label: manualReviewEditor.value?.needsCheck ? '核对原人工选用结果' : '人工核对与选用',
      enabled: !pending.value && (!!manualReviewEditor.value?.needsCheck || canReviewSingle.value && !manualReviewBlocked.value), run: openManualReview }
  if (singleCut.value?.status === 'FOUND' && !selectedCount.value)
    return { label: '选用并保存', enabled: canSelectSingle.value, run: selectSingleAndSave }
  if (hasCurrentMovie.value)
    return { label: '查看成片', enabled: !pending.value && !manualReviewProtected.value && !rangePickerTarget.value, run: () => setView('deliveries') }
  if (confirmed.value)
    return { label: action.value === 'export' ? '正在创建…' : '生成独立 MP4', enabled: canExport.value, run: exportPlan }
  return { label: action.value === 'confirm' ? '正在确认…' : '确认所选目标', enabled: canConfirm.value, run: confirm }
})
const reviewHint = computed(() => {
  if (planRevisionConflict.value) return '草稿基于旧版本，请先核对。'
  if (saveNeedsCheck.value) return '上次保存结果待核对。'
  if (planDirty.value) return needsSingleReview.value ? '保存修改后，请重新人工核对。' : '本页有修改，保存后可确认所选目标。'
  if (pendingCreate.value) return '有一笔新要求待核对。'
  if (hasUnsubmittedInput.value) return '剪辑要求页有待处理的输入。'
  if (manualReviewEditor.value?.needsCheck) return '请先核对原人工选用结果。'
  if (!selectedCount.value && needsSingleReview.value) return canReviewSingle.value
    ? '请先回看草稿，再人工核对与选用。' : '当前缺少可选用的依据，请核对原句或调整要求。'
  if (singleCut.value?.status === 'NOT_FOUND') return '未找到可用片段。请修改要求重新查找。'
  if (!selectedCount.value) return singleCut.value ? '保存之后还需确认，才会开放导出。' : '请勾选要导出的目标。'
  if (hasCurrentMovie.value) return `r${snapshot.value?.revision} 成片已完成，可预览、下载或校对字幕。`
  return confirmed.value ? `r${snapshot.value?.revision} 已确认。可继续精剪或下载 OTIO，MP4 使用已确认区间。`
    : '确认后可生成 MP4 或下载剪辑时间线。'
})
function reviseBrief() {
  const value = snapshot.value
  if (!value || value.output_policy !== WHOLE_VIDEO_ROUGH_CUT || !mediaActive('review') || document.hidden) return
  if (!openNewComposer(true, value.instruction, value.budget.max_text_calls)) return
  maxCalls.value = value.budget.max_text_calls
  notice.value = '已带入本次要求和请求上限。提交会新建一版粗剪，旧稿仍在历史请求中。'
}
const sequenceOptions = computed(() => new Map(outputs.value.map(output => [output.output_id, {
  all: snapshot.value ? intentPreviewParts(output, snapshot.value.utterances, snapshot.value.source.duration_ms) : null,
  parts: output.parts.map((_, index) => snapshot.value ? intentPreviewParts(output, snapshot.value.utterances, snapshot.value.source.duration_ms, index) : null),
}])))
const outputPartsSignature = computed(() => JSON.stringify(outputs.value.map(output => ({ id: output.output_id, status: output.status, parts: output.parts }))))
const rangePickerStale = computed(() => rangePickerFailed.value || saveNeedsCheck.value || planRevisionConflict.value
  || pending.value || manualReviewProtected.value || !!rangePickerTarget.value && !rangeContextCurrent(rangePickerTarget.value))
const rangePickerCloseHandler = computed(() => {
  const token = rangePickerTarget.value?.token
  return () => { if (rangePickerTarget.value?.token === token) closeRangePicker() }
})
const rangePickerApplyHandler = computed(() => {
  const token = rangePickerTarget.value?.token
  return (value: RangeSelection) => { if (token !== undefined) applyRangeSelection(token, value) }
})
const names: Record<string, string> = { QUEUED: '等待执行', RUNNING: '正在查找', PLAN_READY: '候选已生成', FAILED: '执行失败', CANCELLED: '已取消',
  FOUND: '已找到证据', NOT_FOUND: '未找到', NEEDS_REVIEW: '需进一步核对', READY: '等待领取', BLOCKED: '等待前序',
  RETRY_WAIT: '等待重试', SUCCEEDED: '已完成', PARTIAL_FAILED: '部分失败', SKIPPED: '已跳过' }
defineExpose({ dirty: computed(() => dirty.value || !!captionEditor.value?.dirty), pending: computed(() => pending.value || !!captionEditor.value?.pending), prefillInstruction, prefillAnswerClip, openComposer, openRoughCutComposer, openSampleRoughCutComposer, openPreparedRoughCutComposer, openReview, openScheduledRequest })
function openComposer(): boolean { return openNewComposer(false) }
function openRoughCutComposer(): boolean { return openNewComposer(true) }
function openSampleRoughCutComposer(): boolean {
  return props.sampleRoughCut === true && openNewComposer(true, workbenchSampleRoughCutBrief)
}
function openPreparedRoughCutComposer(value: string): boolean {
  if (!value.trim() || value.length > WAITING_ROUGH_CUT_LIMIT || !openNewComposer(true, value)) return false
  notice.value = '已带入暂存的粗剪要求。可以继续修改，核对后点击“生成粗剪方案”。'
  return true
}
function openReview(): boolean {
  if (!snapshot.value || props.active === false) return false
  setView('review', false)
  return true
}
function openNewComposer(roughCut: boolean, presetInstruction = '', reuseBudget?: number): boolean {
  if (!aiRequestsAllowed.value) return false
  if (stopped || props.active === false || !canChangeRequest()) return false
  if (instruction.value.length || (maxCalls.value !== 6 && maxCalls.value !== reuseBudget)) {
    error.value = '本页有未提交的要求或预算设置，已保留原内容。请先提交或放弃，再切换剪辑方式。'
    return false
  }
  if (!readCreateReceipt(true) || pendingCreate.value) {
    error.value = '原提交结果尚未核对，已保留原请求。请先核对原提交，再切换剪辑方式。'
    return false
  }
  wholeVideoRoughCut.value = roughCut
  visualRoughCut.value = false
  instruction.value = presetInstruction
  error.value = ''
  notice.value = presetInstruction ? '已填入样片要求。可以修改，核对后点击“生成粗剪方案”。'
    : roughCut ? '已选择整片粗剪。填写要求后点击“生成粗剪方案”；需要核对颜色或画面动作时可选 Agent 按需看图。'
    : '已选择按需求找片段。填写要求后点击“查找片段”。'
  closeHistory(false)
  setView('compose')
  void nextTick(() => {
    const input = instructionInput.value
    if (!input || !mediaActive('compose')) return
    input.focus()
    if (presetInstruction && instruction.value === presetInstruction) {
      input.setSelectionRange(0, 0)
      input.scrollTop = 0
    }
  })
  return true
}
function prefillInstruction(value: string): boolean {
  if (!aiRequestsAllowed.value) return false
  if (!canPrefillClipInstruction(value, dirty.value || !!captionEditor.value?.dirty, pending.value || !!captionEditor.value?.pending)) return false
  closeRangePicker(false)
  if (emptyRoughCutMode.value) wholeVideoRoughCut.value = false
  instruction.value = value.trim(); answerSelection.value = null; error.value = ''; notice.value = '已填入视频助手的建议。请核对要求，再点击查找片段。'
  closeHistory(false); setView('compose')
  const version = ++focusVersion
  void nextTick(() => { if (!stopped && props.active !== false && intentView.value === 'compose' && version === focusVersion) instructionInput.value?.focus() })
  return true
}
function bindingMatchesCurrent(binding: AnswerClipBinding) {
  return binding.job_id === props.jobId && !!props.videoId && binding.video_id === props.videoId && !!props.videoHash && binding.source_hash === props.videoHash
}
function prefillAnswerClip(value: AnswerClipSelection): boolean {
  if (!bindingMatchesCurrent(value.binding) || !canPrefillClipInstruction(value.instruction, dirty.value || !!captionEditor.value?.dirty, pending.value || !!captionEditor.value?.pending)) return false
  if (!prefillInstruction(value.instruction)) return false
  answerSelection.value = { instruction: value.instruction, question: value.question, binding: answerClipBinding(value.binding), citations: value.citations.map(citation => ({ ...citation })) }
  notice.value = '已保留所选原句与回答来源；它们共同组成一个目标。请核对后手动查找，尚未提交。'
  return true
}
function removeAnswerAnchor() { if (!pending.value && !pendingCreate.value) { answerSelection.value = null; notice.value = '已明确移除原句锚定，文字要求保留；下次查找按普通要求执行。' } }
function discardInput() {
  if (pending.value || pendingCreate.value) return
  instruction.value = ''; maxCalls.value = 6; independentReview.value = false; wholeVideoRoughCut.value = false; visualRange.value = null; answerSelection.value = null
}
function submitShortcut(event: KeyboardEvent) {
  if (event.key !== 'Enter' || !event.ctrlKey && !event.metaKey || event.isComposing || event.repeat) return
  event.preventDefault()
  if (canCreate.value) void create()
}
function useInstructionTemplate(combine: boolean) {
  if (instruction.value.length || inputAnswerBinding.value || manualReviewProtected.value || pending.value) return
  const value = combine ? '把【主题一】和【主题二】的讲解剪成一条视频，保留前提和结论。'
    : '把【主题一】和【主题二】分别剪成独立视频，跳过重复的举例。'
  instruction.value = value
  void nextTick(() => {
    if (intentView.value !== 'compose' || props.active === false || instruction.value !== value) return
    instructionInput.value?.focus()
    instructionInput.value?.setSelectionRange(value.indexOf('【'), value.indexOf('】') + 1)
  })
}
function jumpToOutput(event: Event) {
  const select = event.currentTarget as HTMLSelectElement
  const target = document.getElementById(`intent-output-${props.jobId}-${select.value}`)
  if (target && intentPanel.value?.contains(target)) {
    target.focus({ preventScroll: true })
    target.scrollIntoView({ block: 'start' })
  }
  select.value = ''
}
function readCreateReceipt(protectInput = false): boolean {
  try {
    const saved = parseIntentCreateReceipt(JSON.parse(localStorage.getItem(`livecut-intent-create-${props.jobId}`) ?? 'null'))
    if (saved && protectInput) {
      const candidate = submittedInstruction.value
      if (candidate.issue) return false
      try { intentCreateReceipt(saved, intentCreatePayload(candidate.instruction, Number(maxCalls.value), inputAnswerBinding.value, reviewMode.value, outputPolicy.value), () => { throw new Error('No replacement key') }, inputAnswerBinding.value) }
      catch { return false } // Preserve this page's different draft and the other page's UNKNOWN receipt.
    }
    if (saved) pendingCreate.value = saved
  } catch { /* Invalid stored input is never replayed. */ }
  return true
}

function message(value: unknown) {
  const code = value instanceof ApiError || value instanceof IntentCreateError || value instanceof IntentManualReviewError ? value.code : value instanceof IntentHistoryError ? 'INVALID_CLIP_HISTORY_RESPONSE' : value instanceof AnswerClipError ? 'INVALID_ANSWER_SOURCE' : value instanceof IntentResponseError || value instanceof SnapshotError ? 'INVALID_CLIP_RESPONSE' : 'CLIENT_ERROR'
  const messages: Record<string, string> = {
    NETWORK_UNAVAILABLE: '无法连接服务，本页输入和方案修改仍然保留。',
    REQUEST_TIMEOUT: '请求超时。创建或继续查找可再次点击，系统会复用同一个请求标识；其余操作请先重新读取核对服务端状态。',
    CLIP_PLAN_REVISION_CONFLICT: '此方案已有新版本。本页修改仍保留，请核对后再决定是否放弃并重新读取。',
    CLIP_REQUEST_NOT_READY: '候选尚未生成，请等待执行完成。',
    CLIP_PLAN_NOT_CONFIRMED: '请先保存并确认当前方案版本，再导出。',
    CLIP_EMPTY_SELECTION: '请至少勾选一个已找到证据的目标。',
    INVALID_CLIP_PLAN: '标题、原句区间或证据不符合要求，请检查后再保存。',
    CLIP_PLAN_SOURCE_INVALID: '原自动方案校验未通过，请核对来源或重新查找片段。当前修改仍然保留。',
    INVALID_CLIP_RESPONSE: '返回的剪辑方案不完整、来源不匹配或版本过期，已保留本页内容。',
    INVALID_CLIP_MANUAL_REVIEW_RESPONSE: '人工核对证明的来源、方案或摘要校验未通过，未授予确认或导出权限。',
    CLIP_MANUAL_REVIEW_MISMATCH: '人工核对摘要与当前修订不符，请重新读取核对，当前修改仍保留。',
    CLIP_MANUAL_REVIEW_INVALID: '服务端人工核对证明无效，请重新读取核对，当前修改仍保留。',
    CLIP_PLAN_CONFIRMATION_CONFLICT: '当前版本已有不同的确认记录，请重新读取核对。',
    INVALID_CLIP_HISTORY_RESPONSE: '历史列表格式、来源或分页顺序不符合约定，已保留上次有效历史及当前草稿。',
    INVALID_CLIP_HISTORY_CURSOR: '历史分页标识已失效。当前内容保留，可点击“回到最新”重新读取。',
    INVALID_CLIP_HISTORY_LIMIT: '历史分页大小不符合服务要求，当前内容保留。',
    MODEL_BUDGET_EXHAUSTED: '本次请求的模型次数已用尽，请查看执行原因，调整要求后另建请求。',
    CLIP_REQUEST_NOT_CANCELLABLE: '当前请求已不在等待或执行状态，无法取消。请核对自动更新后的结果。',
    CLIP_REQUEST_NOT_RESUMABLE: '只有失败或已取消的请求可以继续查找。原请求记录保持不变。',
    CLIP_RESUME_SOURCE_CHANGED: '原视频或转写来源已变化，无法复用本次请求。请重新核对来源。',
    IDEMPOTENCY_CONFLICT: '这次操作的请求标识与内容不一致，已保留本页内容，请重新读取核对。',
    INVALID_CLIP_REQUEST: '剪辑要求或文本请求上限无效，请检查后再操作。',
    CLIP_SUBMISSION_UNKNOWN: '原提交结果尚未核对。请使用原请求核对，不能更换锚定、要求或请求标识。',
    CLIP_SUBMISSION_OTHER_PAGE: '准备期间另一个页面留下了不同的待核对请求。已停止本次提交，本页要求和所选原句仍保留；请先在原页面核对，未覆盖其请求标识。',
    CLIP_RECEIPT_STORAGE_UNAVAILABLE: '暂时无法核对本机请求标识，本次没有提交。请恢复浏览器存储访问后重试，本页要求与所选原句仍保留。',
    INVALID_ANSWER_SOURCE: '所选原句或回答标识无效，请重新选择原回答中的视频引用。',
    ANSWER_SOURCE_UNAVAILABLE: '原回答或视频来源当前不匹配，未建立新的剪辑请求。请核对原回答。',
    ANSWER_SOURCE_INVALID: '原回答的冻结来源或引用校验未通过，已有字幕和方案保持不变。',
    ANCHOR_CLIP_UNAVAILABLE: '当前服务尚未确认支持原句锚定剪辑，请检查后端版本或 API 代理后重试。锚定与原请求标识保留，未提交为普通文字请求。',
    CLIP_REVIEW_UNAVAILABLE: '当前服务无法使用独立复核模型。剪辑要求已保留，请检查复核模型配置。',
    CLIP_REVIEW_WORKER_OFFLINE: '没有支持双模型复核的剪辑执行器在线。要求已保留，启动新版执行器后可重试。',
    CLIP_ROUGH_CUT_UNAVAILABLE: '当前后端未提供整片粗剪。要求已保留，更新后端后可重试。',
    CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE: '当前服务未启用整片粗剪的画面核验。要求已保留，可检查 Java 和 Worker 的视觉服务配置，或选择仅用转写后再提交。',
    CLIP_SCREEN_SOURCE_INVALID: '已有的画面文字来源核验失败。要求已保留，可改用转写，或检查该分析的 OCR 产物后再提交。',
  }
  return messages[code] ?? `剪辑操作未完成：${code}`
}
function fail(value: unknown) { error.value = message(value) }
function editorActive() { return props.active !== false }
async function requireAnchorProtocol(jobId: string) {
  const raw = await api<unknown>(`/api/executors?job_id=${jobId}`)
  try { if (!supportsAnswerClipProtocol(raw)) throw new Error('missing-anchor-queue') }
  catch { throw new ApiError('ANCHOR_CLIP_UNAVAILABLE') }
}
async function requireClipWorkerFeature(jobId: string, policy?: IntentOutputPolicy, recoverExisting = false) {
  const feature = policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT
    ? { path: 'visual-rough-cut', supported: supportsVisualRoughCut, unavailable: 'CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE' }
    : policy === WHOLE_VIDEO_ROUGH_CUT
    ? { path: 'whole-video-rough-cut', supported: supportsWholeVideoRoughCut,
        unavailable: 'CLIP_ROUGH_CUT_UNAVAILABLE' }
    : { path: 'independent-review', supported: supportsIndependentReview,
        unavailable: 'CLIP_REVIEW_UNAVAILABLE' }
  try {
    const capability = await api<unknown>(`/api/clip-capabilities/${feature.path}`)
    if (!feature.supported(capability, recoverExisting)) throw new ApiError(feature.unavailable)
    // The frozen protocol lets rough-cut requests queue safely before a compatible worker comes online.
    if (policy) return
    const workers = await api<unknown>(`/api/executors?required_worker_protocol=9&job_id=${encodeURIComponent(jobId)}`)
    let online = false
    try { online = parseExecutorSnapshot(workers).stages.some(stage => stage.stage_type === 'SEGMENT' && stage.online_workers > 0) }
    catch { throw new ApiError('CLIP_REVIEW_WORKER_OFFLINE') }
    if (!online) throw new ApiError('CLIP_REVIEW_WORKER_OFFLINE')
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 404) throw error
    throw new ApiError(feature.unavailable)
  }
}
function requireCurrentSource(value: IntentSnapshot) {
  if (value.output_policy && (props.videoId && props.videoId !== value.video_id
    || props.videoHash && props.videoHash !== value.source.video_sha256)) throw new IntentResponseError()
}
function upsert(value: IntentSnapshot) {
  requireCurrentSource(value)
  if (value.manual_review && !manualReviewVerified(value)) throw new IntentManualReviewError()
  const latest = mergeVerifiedIntentDetail(details.value.get(value.id), value, props.jobId, value.id)
  details.value = new Map(details.value).set(latest.id, latest)
  history.value.observeDetail(latest)
  return latest
}
function accept(value: IntentSnapshot, force = false) {
  const protectedDraft = planDirty.value || saveNeedsCheck.value || planRevisionConflict.value
  const known = snapshot.value?.id === value.id ? snapshot.value : null
  const latest = newestIntentSnapshot(known, upsert(value))
  if (selectedId.value !== value.id) return
  if (force && latest.revision > value.revision) throw new ApiError('CLIP_PLAN_REVISION_CONFLICT')
  const recovered = !force && protectedDraft && (!pending.value || action.value === 'check-save') && intentSaveRecovered(known, latest, outputs.value, draftRevision.value)
  snapshot.value = latest
  if (observedProgress.value?.id === latest.id && latest.state_version >= observedProgress.value.value.state_version) observedProgress.value = null
  unreadableDetailId.value = ''
  if (force || recovered || (!protectedDraft && !pending.value)) {
    outputs.value = latest.plan ? intentPayload(latest.plan.outputs).outputs : []
    baseline.value = JSON.stringify(intentPayload(outputs.value)); draftRevision.value = latest.revision
    draftBasePlanHash.value = latest.plan_hash
  }
  if (force || recovered) saveNeedsCheck.value = false
  if (recovered) { error.value = ''; notice.value = `已核对服务端 r${latest.revision} 与本页方案一致，无需重复保存。` }
}
function openManualReview() {
  if (manualReviewBlocked.value && !manualReviewEditor.value?.needsCheck || pending.value) return
  pauseMedia(); closeHistory(false); manualReviewEditor.value?.open()
}
function adoptManualReview(value: IntentSnapshot) {
  if (stopped || value.id !== selectedId.value || value.job_id !== props.jobId || props.active === false || document.hidden) return
  try { accept(newestIntentSnapshot(snapshot.value, upsert(value)), !planDirty.value && !saveNeedsCheck.value && !planRevisionConflict.value) } catch (value) { fail(value) }
}
function canChangeRequest() {
  if (fineCutTarget.value) { error.value = '请先关闭人工精剪，再切换请求。'; return false }
  if (manualReviewEditor.value?.opened || manualReviewEditor.value?.dirty || manualReviewEditor.value?.needsCheck) { error.value = '请先关闭人工核对窗口，或核对原人工选用结果，再切换请求。'; return false }
  if (captionEditor.value?.dirty || captionEditor.value?.pending) { error.value = '请先保存或放弃字幕修改，等待提交完成后再切换剪辑请求。'; return false }
  if (rangePickerTarget.value) { error.value = '请先应用或取消当前原句选择，再切换剪辑请求。'; return false }
  if (pending.value) { error.value = '当前操作正在提交，请稍后切换请求。'; return false }
  if (saveNeedsCheck.value) { error.value = '请先核对上次保存结果，再切换剪辑请求。'; return false }
  if (dirty.value) { error.value = '本页有尚未提交的输入或方案修改，请先提交、保存或放弃本页修改。'; return false }
  return true
}
async function selectRequest(id: string) {
  closeHistory()
  if (id === selectedId.value || !canChangeRequest()) return
  pauseMedia(); defaultViewRequest = id; viewChosen = false; intentView.value = 'review'
  scope.invalidate(); selectionVersion++; selectedId.value = id; snapshot.value = null; outputs.value = []
  baseline.value = ''; draftRevision.value = null; draftBasePlanHash.value = null; batches.value = []; previewUrl.value = ''; error.value = ''; notice.value = ''
  // A history summary (or an older cached detail) cannot authorize this selection.
  await refreshScheduler.restart()
}
function openScheduledRequest(id: string) {
  if (!editorActive() || document.hidden) return
  if (selectedId.value === id && snapshot.value?.id === id) { openReview(); return }
  void selectRequest(id)
}
function cancelHistoryRead() { historyVersion++; historyScope.invalidate(); historyLoading.value = false; historyIsProbing = false }
let progressRouteAvailable = true, forceDetailRefresh = false
function refresh() {
  historyProbeRequested = true; forceDetailRefresh = true; progressRouteAvailable = true
  keepQueueReasonFor(0)
  cancelHistoryRead()
  return refreshScheduler.restart()
}
async function refreshHistory(navigation: IntentHistoryNavigation = 'refresh', parent?: AbortSignal): Promise<boolean> {
  if (stopped || props.active === false || document.hidden || pending.value || navigation === 'refresh' && historyLoading.value) return false
  if (navigation !== 'refresh') { historyScope.invalidate(); historyVersion++ }
  const version = historyVersion, jobId = props.jobId, read = historyScope.begin(parent), requestedCursor = history.value.cursorFor(navigation)
  const current = () => !stopped && props.active !== false && !document.hidden && !pending.value && version === historyVersion && jobId === props.jobId && read.current()
  const probe = navigation === 'latest' || historyProbeRequested
  historyProbeRequested = false; historyIsProbing = probe || history.value.protocol !== 'legacy'; historyLoading.value = true
  try {
    const result = await readIntentHistory({ pager: history.value, jobId, cursor: requestedCursor, probe, current,
      fetch: path => api<unknown>(path, { signal: read.signal }) })
    if (!result || !current()) return false
    if (result.kind === 'modern') history.value.acceptModern(result.page, navigation, requestedCursor)
    else {
      // The compatibility endpoint really contains complete snapshots. Validate
      // the entire merge before caching any item; summaries never take this path.
      const verified = await Promise.all(result.details.map(value => verifyIntentManualReviewSnapshot(value)))
      if (!current()) return false
      details.value = cacheLegacyIntentDetails(details.value, verified, jobId)
      history.value.acceptLegacy(result.rows, navigation)
    }
    const selected = snapshot.value
    if (selected?.job_id === jobId && selected.id === selectedId.value) history.value.observeDetail(selected)
    return true
  } catch (value) { if (current()) throw value; return false }
  finally { read.release(); if (!stopped && version === historyVersion) { historyLoading.value = false; historyIsProbing = false } }
}
async function navigateHistory(navigation: 'older' | 'newer' | 'latest') {
  if (stopped || pending.value || historyLoading.value || props.active === false || document.hidden) return
  if (navigation === 'older' && !history.value.canOlder || navigation === 'newer' && !history.value.canNewer) return
  initialHistoryChecked = true
  if (history.value.view === 'legacy' && navigation !== 'latest') { history.value.stepLegacy(navigation); return }
  try { if (await refreshHistory(navigation)) refreshError.value = '' }
  catch (value) { if (!stopped && editorActive()) refreshError.value = message(value) }
}
async function refreshNow(lease: IntentRefreshLease) {
  // Mutations invalidate older reads; do not start a new list read during their POST.
  // Otherwise an exports response captured before creation can erase the new batch.
  if (stopped || pending.value || props.active === false || document.hidden) return
  const read = scope.begin(lease.signal), jobId = props.jobId
  const current = () => read.current() && lease.current() && jobId === props.jobId
  const forceDetail = forceDetailRefresh
  forceDetailRefresh = false
  let readingDetail = ''
  // The initial page can choose a request. Later list reads should not delay its status or candidate.
  const historyRead = refreshHistory('refresh', read.signal)
    .then(updated => ({ updated, failure: null }), failure => ({ updated: false, failure }))
  try {
    if (!initialHistoryChecked && !selectedId.value) {
      const historyResult = await historyRead
      if (!current()) return
      if (historyResult.updated) {
        initialHistoryChecked = true
        if (!selectedId.value && !dirty.value && history.value.items[0]) {
          selectedId.value = history.value.items[0].id; defaultViewRequest = selectedId.value
        }
      }
    }
    const requestId = selectedId.value
    if (requestId) {
      readingDetail = requestId
      const stillSelected = () => current() && selectedId.value === requestId
      const path = `/api/clip-requests/${requestId}`, known = snapshot.value
      const progress = currentProgress.value
      let stillWaiting = false
      if (!forceDetail && progressRouteAvailable && known?.id === requestId && known.plan === null
        && intentIsActive(known) && !publishingResult.value) {
        try {
          const started = performance.now()
          const raw = await api<unknown>(`${path}/progress?include_queue_reason=true`, { signal: read.signal })
          if (!stillSelected()) return
          const latest = parseIntentProgress(raw, known, progress)
          observedProgress.value = { id: requestId, value: latest }
          keepQueueReasonFor(latest.queue_reason ? started + intentQueueReasonLifetimeMs - performance.now() : 0)
          stillWaiting = intentIsActive(latest)
          unreadableDetailId.value = ''
        } catch (error) {
          if (!stillSelected()) return
          keepQueueReasonFor(0)
          if (!intentProgressRouteMissing(error)) throw error
          progressRouteAvailable = false
        }
      }
      if (!stillWaiting) {
        const detail = await api<unknown>(path, { signal: read.signal })
        if (!stillSelected()) return
        const verified = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(detail, jobId, requestId))
        if (!stillSelected()) return
        const observed = currentProgress.value
        if (observed && (verified.state_version < observed.state_version
          || verified.state_version === observed.state_version && verified.status !== observed.status
          || !intentIsActive(observed) && verified.status !== observed.status)) throw new IntentResponseError()
        accept(verified)
      }
      readingDetail = ''
      if (snapshot.value?.status === 'PLAN_READY') {
        const exported = await api<{ items: unknown[] }>(`${path}/exports`, { signal: read.signal })
        if (!stillSelected()) return
        if (!Array.isArray(exported.items)) throw new IntentResponseError()
        const incoming = exported.items.map(value => {
          if (!value || typeof value !== 'object' || !('id' in value) || typeof value.id !== 'string') throw new IntentResponseError()
          return parseExportSnapshot(value, value.id, jobId)
        })
        batches.value = incoming.map(value => newestSnapshot(batches.value.find(known => known.id === value.id), value))
      }
      if (defaultViewRequest === requestId) {
        defaultViewRequest = ''
        if (!viewChosen && !dirty.value) intentView.value = batches.value.length ? 'deliveries' : 'review'
      }
    }
    const historyResult = await historyRead
    if (!current()) return
    if (historyResult.updated) initialHistoryChecked = true
    if (historyResult.failure) throw historyResult.failure
    refreshError.value = ''
  } catch (value) {
    if (current()) {
      if (readingDetail === selectedId.value && readingDetail) unreadableDetailId.value = readingDetail
      refreshError.value = message(value)
      throw value
    }
  }
  finally { read.release(); if (lease.current()) loading.value = false }
}
function validOperation(requestId: string, version: number) { return !stopped && selectedId.value === requestId && version === selectionVersion }
async function create(reconcile = false) {
  if (!aiRequestsAllowed.value) return
  if (pending.value || manualReviewEditor.value?.opened || !reconcile && manualReviewProtected.value || rangePickerTarget.value || props.active === false) return
  if (saveNeedsCheck.value || planRevisionConflict.value || planDirty.value) { error.value = '请先核对、保存或放弃当前方案修改，再创建其他请求。'; return }
  const candidate = submittedInstruction.value
  if (!reconcile && candidate.issue) return
  if (!pendingCreate.value && !readCreateReceipt(true)) { error.value = '另一个页面有不同的未核对提交。本页新要求保留，请先在原页面核对，不能替换原请求标识。'; return }
  if (pendingCreate.value && !reconcile) { error.value = '原提交结果尚未核对，请使用“核对原提交”，原要求和锚定不会自动替换。'; return }
  if (reconcile && !pendingCreate.value) return
  const jobId = props.jobId, original = pendingCreate.value
  let payload, binding: AnswerClipBinding | null
  try {
    payload = reconcile && original ? parseIntentCreatePayload(JSON.parse(original.input))
      : intentCreatePayload(candidate.instruction, Number(maxCalls.value), inputAnswerBinding.value, reviewMode.value, outputPolicy.value)
    if (!payload) throw new IntentCreateError('INVALID_CLIP_REQUEST')
    binding = reconcile ? original?.source_answer ?? null : inputAnswerBinding.value
    if (!reconcile && (typeof maxCalls.value !== 'number' || binding && !bindingMatchesCurrent(binding))) throw new IntentCreateError('INVALID_CLIP_REQUEST')
  } catch (value) { fail(value); return }
  action.value = 'create'; error.value = ''; notice.value = ''; scope.invalidate()
  const version = ++selectionVersion, navigation = navigationVersion, storageKey = `livecut-intent-create-${jobId}`
  let receipt: IntentCreateReceipt | null = null
  try {
    if (payload.output_policy || (payload.review_mode && !reconcile)) {
      // A rough-cut replay still needs a server that understands the frozen policy. It can recover while workers are offline.
      await requireClipWorkerFeature(jobId, payload.output_policy, reconcile)
      if (stopped || version !== selectionVersion || jobId !== props.jobId || !editorActive()) return
    }
    if (binding) { await requireAnchorProtocol(jobId); if (stopped || version !== selectionVersion || jobId !== props.jobId || !editorActive()) return }
    // New anchored requests recheck the VIDEO answer. An existing UNKNOWN receipt
    // instead replays its exact key/body and verifies the returned frozen source.
    if (binding && !reconcile) {
      const rawTurn = await api<unknown>(`/api/agent-turns/${binding.turn_id}`)
      const verified = await verifyAnswerClipBinding(binding, rawTurn)
      if (stopped || version !== selectionVersion || jobId !== props.jobId || !editorActive()) return
      answerSelection.value = { ...verified, instruction: payload.instruction }
    }
    // No await between this final storage read, key allocation, and our write.
    // Async capability/answer reads must never authorize overwriting a later tab's receipt.
    receipt = prepareIntentCreateReceipt(() => localStorage.getItem(storageKey), original, payload, () => crypto.randomUUID(), binding)
    pendingCreate.value = receipt
    try { localStorage.setItem(storageKey, JSON.stringify(receipt)) } catch { /* Retain the same mounted receipt if storage fails. */ }
    const raw = await api<unknown>(`/api/jobs/${jobId}/clip-requests`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': receipt.key }, body: receipt.input })
    if (stopped || version !== selectionVersion || jobId !== props.jobId) return
    const value = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, jobId))
    if (stopped || version !== selectionVersion || jobId !== props.jobId || !editorActive() || document.hidden) return
    if (!intentCreateResponseMatches(value, payload, binding)) throw new IntentResponseError()
    requireCurrentSource(value)
    selectedId.value = value.id; snapshot.value = null; outputs.value = []; batches.value = []; previewUrl.value = ''
    accept(value, true); defaultViewRequest = ''
    instruction.value = ''; independentReview.value = false; wholeVideoRoughCut.value = false; visualRange.value = null; answerSelection.value = null
    if (navigation === navigationVersion && intentView.value === 'compose') setView('review', false)
    pendingCreate.value = null
    try { const current = parseIntentCreateReceipt(JSON.parse(localStorage.getItem(storageKey) ?? 'null')); if (current?.key === receipt.key && current.input === receipt.input) localStorage.removeItem(storageKey) } catch { /* Accepted state remains visible. */ }
    notice.value = payload.output_policy ? (value.plan ? '原粗剪请求及方案已核对。'
      : payload.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT ? '请求已保存。需要画面证据时，执行器会核验短片段。'
        : '请求已保存，执行器会根据要求从整段视频生成一条粗剪方案。')
      : payload.review_mode ? (value.plan ? '原请求及复核结果已核对。' : '请求已保存，将由另一个模型独立复核候选和原句。')
      : binding ? '锚定剪辑请求已核对保存，所选原句与回答来源已冻结。请等待候选并人工核对。' : '请求已保存，执行服务会查找符合要求的片段。原话题草稿保持独立。'
  } catch (value) {
    if (!stopped && version === selectionVersion) {
      fail(value)
      if (receipt && value instanceof ApiError && intentCreateRejectedBeforeInsert(value.code)) {
        if (pendingCreate.value?.key === receipt.key && pendingCreate.value.input === receipt.input) {
          if (reconcile && payload.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT) {
            instruction.value = payload.instruction; maxCalls.value = payload.max_text_calls
            wholeVideoRoughCut.value = true; visualRoughCut.value = true; visualRange.value = null
          }
          pendingCreate.value = null
        }
        try { const current = parseIntentCreateReceipt(JSON.parse(localStorage.getItem(storageKey) ?? 'null')); if (current?.key === receipt.key && current.input === receipt.input) localStorage.removeItem(storageKey) } catch { /* Do not remove another page's receipt. */ }
      }
    }
  } finally { if (!stopped && version === selectionVersion) action.value = '' }
}
async function cancelRequest() {
  if (!canCancel.value || !snapshot.value) return
  const id = selectedId.value, version = selectionVersion
  action.value = 'cancel'; error.value = ''; notice.value = ''; scope.invalidate()
  try {
    const raw = await post<unknown>(`/api/clip-requests/${id}/cancel`, {})
    if (!validOperation(id, version)) return
    const value = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, props.jobId, id))
    if (!validOperation(id, version) || !editorActive() || document.hidden) return
    if (value.status !== 'CANCELLED') throw new IntentResponseError()
    accept(value)
    notice.value = '已取消后续处理，原视频、已完成转写和调用记录仍保留。已发出的模型请求可能仍由服务方处理。'
  } catch (value) { if (validOperation(id, version)) fail(value) }
  finally { if (validOperation(id, version)) action.value = '' }
}
async function resumeRequest() {
  if (!aiRequestsAllowed.value) return
  const source = snapshot.value
  if (!source || !canChangeRequest() || !intentCanResume(source, dirty.value, pending.value)) return
  if (!resumeBudgetValid.value) { error.value = `模型请求上限须为 ${resumeMin.value}～24 的整数。`; return }
  const jobId = props.jobId, id = source.id, budget = Number(maxCalls.value)
  const storageKey = `livecut-intent-resume-${id}-${budget}`
  let saved: unknown = pendingResumes.get(storageKey)
  if (!saved) { try { saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null') } catch { /* Only valid receipts are reused. */ } }
  const receipt = intentResumeReceipt(saved, id, budget, () => crypto.randomUUID())
  pendingResumes.set(storageKey, receipt)
  try { localStorage.setItem(storageKey, JSON.stringify(receipt)) } catch { /* Keep the mounted-view receipt if storage is unavailable. */ }
  action.value = 'resume'; error.value = ''; notice.value = ''; scope.invalidate()
  const version = ++selectionVersion, navigation = navigationVersion
  try {
    if (source.output_policy) {
      await requireClipWorkerFeature(jobId, source.output_policy)
      if (!validOperation(id, version) || props.jobId !== jobId || !editorActive() || document.hidden) return
    }
    if (source.source_answer) { await requireAnchorProtocol(jobId); if (!validOperation(id, version) || props.jobId !== jobId || props.active === false) return }
    const raw = await post<unknown>(`/api/clip-requests/${id}/resume`, { max_text_calls: budget }, { 'Idempotency-Key': receipt.key })
    if (!validOperation(id, version) || props.jobId !== jobId) return
    const value = await verifyIntentManualReviewSnapshot(parseResumedIntentSnapshot(raw, source, budget))
    if (!validOperation(id, version) || props.jobId !== jobId || !editorActive() || document.hidden) return
    requireCurrentSource(value)
    selectedId.value = value.id; snapshot.value = null; outputs.value = []; batches.value = []; previewUrl.value = ''
    accept(value, true)
    defaultViewRequest = ''
    if (navigation === navigationVersion) setView('review', false)
    pendingResumes.delete(storageKey)
    try {
      const current = JSON.parse(localStorage.getItem(storageKey) ?? 'null')
      if (current?.key === receipt.key) localStorage.removeItem(storageKey)
    } catch { /* The accepted new request remains visible. */ }
    notice.value = '已复用原转写，新建一次文本分析。新请求按设置的次数上限执行，旧请求和调用记录仍保留。'
  } catch (value) { if (validOperation(id, version) && props.jobId === jobId) fail(value) }
  finally { if (!stopped && version === selectionVersion) action.value = '' }
}
async function save() {
  if (!snapshot.value?.plan || pending.value || manualReviewProtected.value || rangePickerTarget.value || saveNeedsCheck.value || planRevisionConflict.value || !planDirty.value || validation.value || draftRevision.value === null) return
  const id = selectedId.value, version = selectionVersion, revision = draftRevision.value
  const body = { base_revision: revision, ...intentPayload(outputs.value) }
  action.value = 'save'; error.value = ''; notice.value = ''; scope.invalidate()
  try {
    const raw = await api<unknown>(`/api/clip-requests/${id}/plan`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    if (!validOperation(id, version)) return
    const value = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, props.jobId, id))
    if (!validOperation(id, version) || !editorActive() || document.hidden) return
    if (value.manual_review) throw new IntentResponseError()
    accept(value, true)
    notice.value = `方案 r${value.revision} 已保存，请核对所选目标后确认。`
  } catch (value) {
    if (validOperation(id, version)) {
      fail(value)
      // Error bodies can hide the HTTP status; require a fresh read after any
      // unsuccessful acknowledgement instead of guessing whether it committed.
      saveNeedsCheck.value = true
    }
  }
  finally { if (validOperation(id, version)) action.value = '' }
}
async function checkSavedPlan() {
  if (!snapshot.value?.plan || pending.value || manualReviewEditor.value?.opened || rangePickerTarget.value) return
  const id = selectedId.value, version = selectionVersion
  action.value = 'check-save'; error.value = ''; notice.value = ''; scope.invalidate()
  try {
    const raw = await api<unknown>(`/api/clip-requests/${id}`)
    if (!validOperation(id, version)) return
    const value = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, props.jobId, id))
    if (!validOperation(id, version) || !editorActive() || document.hidden) return
    accept(value)
    saveNeedsCheck.value = false
    if (planRevisionConflict.value) notice.value = '服务端内容与本页草稿不同。本地修改仍保留，未使用新版本覆盖或重新保存。'
    else if (planDirty.value) notice.value = `服务端当前为 r${snapshot.value!.revision}，本页修改仍待保存。可稍后再核对，或重新保存。`
    else if (!notice.value) notice.value = `已核对服务端 r${snapshot.value!.revision}。`
  } catch (value) { if (validOperation(id, version)) { saveNeedsCheck.value = true; fail(value) } }
  finally { if (validOperation(id, version)) action.value = '' }
}
async function confirm() {
  if (!canConfirm.value || !snapshot.value) return
  const id = selectedId.value, version = selectionVersion, revision = snapshot.value.revision, planHash = snapshot.value.plan_hash
  action.value = 'confirm'; error.value = ''; notice.value = ''; scope.invalidate()
  try {
    const source = await freshManualActionSnapshot(snapshot.value, id, version)
    if (!source) return
    const raw = await post<unknown>(`/api/clip-requests/${id}/confirm`, { revision, plan_hash: planHash, ...manualReviewConfirmation(source) })
    if (!validOperation(id, version)) return
    const value = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, props.jobId, id))
    if (!validOperation(id, version) || !editorActive() || document.hidden) return
    accept(value, true)
    notice.value = `方案 r${revision} 已确认。可继续人工精剪，下载时间线，或直接生成 MP4。`
  } catch (value) { if (validOperation(id, version)) fail(value) }
  finally { if (validOperation(id, version)) action.value = '' }
}
async function exportPlan() {
  if (!canExport.value || !snapshot.value) return
  const id = selectedId.value, version = selectionVersion, navigation = navigationVersion, revision = snapshot.value.revision, planHash = snapshot.value.plan_hash
  action.value = 'export'; error.value = ''; notice.value = ''; scope.invalidate()
  try {
    const source = await freshManualActionSnapshot(snapshot.value, id, version)
    if (!source) return
    const raw = await post<unknown>(`/api/clip-requests/${id}/exports`, { revision, plan_hash: planHash, ...manualReviewConfirmation(source), profile: 'h264-aac-v1' })
    if (!validOperation(id, version)) return
    if (!raw || typeof raw !== 'object' || !('id' in raw) || typeof raw.id !== 'string') throw new IntentResponseError()
    const value = parseExportSnapshot(raw, raw.id, props.jobId)
    const known = batches.value.findIndex(batch => batch.id === value.id)
    if (known < 0) batches.value.unshift(value)
    else batches.value[known] = newestSnapshot(batches.value[known], value)
    if (navigation === navigationVersion && intentView.value === 'review') setView('deliveries', false)
    notice.value = '导出任务已创建。每个已选目标生成一个文件，多段内容按原视频顺序拼接。'
  } catch (value) { if (validOperation(id, version)) fail(value) }
  finally { if (validOperation(id, version)) action.value = '' }
}
async function freshManualActionSnapshot(expected: IntentSnapshot, id: string, version: number): Promise<IntentSnapshot | null> {
  if (!expected.manual_review) return expected
  const raw = await api<unknown>(`/api/clip-requests/${id}`)
  if (!validOperation(id, version) || !editorActive() || document.hidden) return null
  const latest = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(raw, props.jobId, id))
  if (!validOperation(id, version) || !editorActive() || document.hidden) return null
  try { manualReviewFreshConfirmation(expected, latest) } catch (value) { accept(latest); throw value }
  return latest
}
function discard() {
  if (pending.value || manualReviewEditor.value?.opened) return
  try {
    const latest = snapshot.value ? newestIntentSnapshot(snapshot.value, details.value.get(snapshot.value.id) ?? snapshot.value) : null
    if (latest) accept(latest, true)
    closeRangePicker(false)
    error.value = ''; notice.value = '方案修改已放弃；剪辑要求页中的新要求保持不变。'
  } catch (value) { fail(value) }
}
function assessBackup(raw: unknown) {
  const draft = parseIntentDraft(raw, props.jobId), id = draft?.plan?.request_id
  let server: IntentSnapshot | null = null
  if (id) {
    try {
      for (const candidate of [draftReadResults.value[id], details.value.get(id), snapshot.value?.id === id ? snapshot.value : null]) {
        if (candidate) server = newestIntentSnapshot(server, candidate)
      }
    } catch { return { title: '需要人工核对的剪辑备份', description: '已读取的来源信息不一致，当前内容未改变。', compatible: false, reason: '请下载保留后人工核对，不能覆盖当前方案。' } }
  }
  return assessIntentDraft(raw, props.jobId, server)
}
function editorDraftSignature() {
  return JSON.stringify({ selected: selectedId.value, instruction: instruction.value, max_calls: maxCalls.value,
    review_mode: reviewMode.value, output_policy: outputPolicy.value, visual_range: visualRange.value,
    revision: draftRevision.value, base_hash: draftBasePlanHash.value, outputs: intentPayload(outputs.value),
    source_answer: inputAnswerBinding.value, create_receipt: pendingCreate.value,
    needs_check: saveNeedsCheck.value, conflict: planRevisionConflict.value })
}
async function restoreBackup(raw: unknown) {
  if (backupBlocked.value) { error.value = '请先保存或放弃当前修改，关闭原句选择和字幕窗口，再恢复备份。'; return }
  const requested = parseIntentDraft(raw, props.jobId)
  if (!requested) { error.value = '这份备份无法恢复，原记录仍可下载保留。'; return }
  const jobId = props.jobId, selection = selectionVersion, navigation = navigationVersion
  const before = editorDraftSignature(), operation = ++draftRestoreVersion
  action.value = 'restore-draft'; error.value = ''; notice.value = ''; scope.invalidate()
  const current = () => !stopped && operation === draftRestoreVersion && props.jobId === jobId
    && selectionVersion === selection && navigationVersion === navigation && props.active !== false && !historyOpen.value
    && editorDraftSignature() === before && !dirty.value && maxCalls.value === 6 && !rangePickerTarget.value && !captionTarget.value
    && !captionEditor.value?.dirty && !captionEditor.value?.pending && action.value === 'restore-draft'
  try {
    let server: IntentSnapshot | null = null
    const verifiedAnswers: AnswerClipSelection[] = []
    for (const binding of [requested.source_answer, requested.plan?.source_answer]) {
      if (!binding || verifiedAnswers.some(value => sameAnswerClipBinding(value.binding, binding))) continue
      if (!bindingMatchesCurrent(binding)) { error.value = '锚定回答与当前视频来源不一致，只能下载备份保留。'; return }
      const rawTurn = await api<unknown>(`/api/agent-turns/${binding.turn_id}`)
      const verified = await verifyAnswerClipBinding(binding, rawTurn)
      if (!current()) return
      verifiedAnswers.push(verified)
    }
    if (requested.plan) {
      const id = requested.plan.request_id
      const response = await api<unknown>(`/api/clip-requests/${id}`)
      if (!current()) return
      const fresh = await verifyIntentManualReviewSnapshot(parseIntentSnapshot(response, jobId, id))
      if (!current()) return
      requireCurrentSource(fresh)
      draftReadResults.value = { ...draftReadResults.value, [id]: fresh }
      server = mergeVerifiedIntentDetail(details.value.get(id), fresh, jobId, id)
      details.value = new Map(details.value).set(id, server)
      draftReadResults.value = { ...draftReadResults.value, [id]: server }
    }
    const result = restoreIntentDraft(requested, jobId, server, verifiedAnswers)
    if (!current()) return
    if (!result.ok) { error.value = result.reason; return }
    if (result.draft.create_receipt) {
      const stored = parseIntentCreateReceipt(JSON.parse(localStorage.getItem(`livecut-intent-create-${jobId}`) ?? 'null'))
      if (stored && (stored.key !== result.draft.create_receipt.key || stored.input !== result.draft.create_receipt.input)) { error.value = '另一个页面有不同的未核对请求，不能覆盖其标识。请先核对原提交。'; return }
    }
    pauseMedia(); closeHistory(false)
    if (result.draft.plan && server && result.outputs) {
      scope.invalidate(); selectionVersion++; selectedId.value = server.id
      batches.value = []; previewUrl.value = ''; snapshot.value = null; outputs.value = []
      baseline.value = ''; draftRevision.value = null; draftBasePlanHash.value = null
      accept(server, true)
      outputs.value = result.outputs
      draftRevision.value = result.draft.plan.base_revision; draftBasePlanHash.value = result.draft.plan.base_plan_hash
      saveNeedsCheck.value = result.draft.plan.needs_check
      defaultViewRequest = ''; setView('review')
    } else setView('compose')
    instruction.value = result.draft.instruction; maxCalls.value = result.draft.max_calls; independentReview.value = !!result.draft.review_mode
    wholeVideoRoughCut.value = !!result.draft.output_policy
    visualRoughCut.value = result.draft.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT
    visualRange.value = result.draft.visual_range ?? null
    answerSelection.value = result.draft.source_answer ? verifiedAnswers.find(value => sameAnswerClipBinding(value.binding, result.draft.source_answer)) ?? null : null
    pendingCreate.value = result.draft.create_receipt ?? null
    if (pendingCreate.value) { try { localStorage.setItem(`livecut-intent-create-${jobId}`, JSON.stringify(pendingCreate.value)) } catch { /* In-memory UNKNOWN receipt still blocks replacement. */ } }
    notice.value = result.draft.plan?.needs_check
      ? '已恢复本机草稿，上次保存结果仍需核对。请先核对保存结果，再决定保存、确认或生成成片。'
      : '已恢复本机草稿，尚未提交。请核对要求与方案，再手动查找、保存和确认；不会自动生成成片。'
  } catch (value) { if (current()) fail(value) }
  finally { if (!stopped && operation === draftRestoreVersion) action.value = '' }
}
function addPart(output: IntentOutput) {
  if (pending.value || manualReviewProtected.value || output.parts.length >= 12) return
  output.parts.push({ start_utterance_id: '', end_utterance_id: '', start_ms: -1, end_ms: -1 })
}
function removePart(output: IntentOutput, index: number) { if (pending.value || manualReviewProtected.value) return; output.parts.splice(index, 1); refreshIntentEvidence(output, snapshot.value?.utterances ?? []) }
function removeIntro(entry: RoughCutEntry) {
  const output = playableCut.value
  if (!output || !canAdjustRange(output) || cutEntries.value[entry.index] !== entry || !entry.intro || output.parts.length <= 1) return
  stopSequencePreview()
  const before = intentPayload([output]).outputs[0]!
  removePart(output, entry.index)
  removedIntro.value = { output, before, after: JSON.stringify(intentPayload([output])) }
}
function undoIntroRemoval() {
  const edit = removedIntro.value
  if (!edit || !undoableIntro.value || !canAdjustRange(edit.output)) return
  stopSequencePreview()
  removedIntro.value = null
  edit.output.parts = edit.before.parts
  edit.output.evidence_utterance_ids = edit.before.evidence_utterance_ids
}
function unexclude(output: IntentOutput, index: number) { if (!pending.value && !manualReviewProtected.value) output.excluded.splice(index, 1) }
const sourceLines = computed(() => new Map(snapshot.value?.utterances.map(cue => [cue.utterance_id, cue])))
function sourceText(id: string) { return sourceLines.value.get(id)?.text ?? '原句不可用' }
function sourceTime(id: string) { return sourceLines.value.get(id)?.start_ms ?? -1 }
function rangeSignature(output: IntentOutput) { return JSON.stringify({ id: output.output_id, status: output.status, parts: output.parts, excluded: output.excluded }) }
function rangeContextCurrent(target: RangePickerTarget) {
  const value = snapshot.value, output = outputs.value.find(output => output.output_id === target.outputId)
  return validOperation(target.requestId, target.selection) && !!value?.plan && value.id === target.requestId
    && draftRevision.value === target.draftRevision && value.revision === target.snapshotRevision && value.plan_hash === target.planHash
    && props.videoUrl === target.videoUrl && value.source.video_sha256 === target.videoHash
    && value.source.transcript_hash === target.transcriptHash && value.source.duration_ms === target.durationMs
    && !!output?.parts[target.partIndex] && (target.paperCut ? JSON.stringify(intentPayload([output])) : rangeSignature(output)) === target.signature
}
function canAdjustRange(output: IntentOutput) {
  return !!snapshot.value?.plan && !pending.value && !manualReviewProtected.value && !rangePickerTarget.value
    && !saveNeedsCheck.value && !planRevisionConflict.value && mediaActive('review') && output.status !== 'NOT_FOUND'
}
function openRangePicker(output: IntentOutput, partIndex: number, initialField: 'start' | 'end', event: Event,
  paperCut?: PaperCutSource, initialUtteranceId?: string) {
  const value = snapshot.value
  const part = output.parts[partIndex]
  if (!value?.plan || !part || !canAdjustRange(output) || document.hidden) return
  const boundaryId = initialField === 'start' ? part.start_utterance_id : part.end_utterance_id
  const initialTimeMs = !boundaryId && sourcePlayer.value && sourcePlayer.value.currentTime > 0 ? sourcePlayer.value.currentTime * 1000 : undefined
  pauseMedia(); error.value = ''; rangePickerFailed.value = false
  rangePickerOpener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  rangePickerTarget.value = {
    token: ++rangePickerVersion, requestId: selectedId.value, selection: selectionVersion,
    draftRevision: draftRevision.value, snapshotRevision: value.revision, planHash: value.plan_hash,
    videoUrl: props.videoUrl, videoHash: value.source.video_sha256, transcriptHash: value.source.transcript_hash, durationMs: value.source.duration_ms,
    outputId: output.output_id, partIndex, paperCut, signature: paperCut ? JSON.stringify(intentPayload([output])) : rangeSignature(output), output: intentPayload([output]).outputs[0]!,
    utterances: paperCut ? [] : value.utterances.map(utterance => ({ ...utterance })), initialField, initialTimeMs, initialUtteranceId,
  }
}
function openPaperCut(output: IntentOutput, event: Event, initialUtteranceId?: string) {
  const value = snapshot.value
  if (!value?.plan || output.status !== 'FOUND' || !canAdjustRange(output) || document.hidden) return
  try {
    const source = preparePaperCut(output, value.utterances, value.source.duration_ms, value.source_answer?.utterance_ids)
    const cue = initialUtteranceId ? source.rows.find(row => row.utterance.utterance_id === initialUtteranceId) : undefined
    if (initialUtteranceId && !cue) return
    openRangePicker(output, cue?.partIndex ?? 0, 'start', event, source, initialUtteranceId)
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '请先核对候选区间。' }
}
function applyPaperCut(token: number, removedIds: ReadonlySet<string>, protectRemoved: boolean) {
  const target = rangePickerTarget.value
  if (!target?.paperCut || target.token !== token || !removedIds.size || !mediaActive('review', true) || document.hidden
    || pending.value || manualReviewProtected.value || saveNeedsCheck.value || planRevisionConflict.value) return
  if (!rangeContextCurrent(target)) { rangePickerFailed.value = true; return }
  const output = outputs.value.find(item => item.output_id === target.outputId)!
  const value = snapshot.value!
  try {
    const { parts, evidenceIds } = compilePaperCut(target.paperCut, removedIds)
    const excluded = protectRemoved ? paperCutExclusions(output.excluded, target.paperCut, removedIds) : output.excluded
    const revised = { ...output, parts, excluded, evidence_utterance_ids: evidenceIds }
    const warning = intentOutputValidation([revised], value.utterances, value.source.duration_ms, undefined, value.source_answer)
    if (warning) throw new Error(warning)
    outputs.value = outputs.value.map(item => item.output_id === revised.output_id ? revised : item)
    closeRangePicker()
    notice.value = protectRemoved ? `已应用 ${parts.length} 个保留区间并标记 ${removedIds.size} 条排除原句，请核对并保存。`
      : `已将 ${parts.length} 个保留区间应用到本页草稿，请核对并保存。`
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '粗剪草稿无效。' }
}
function closeRangePicker(restoreFocus = true) {
  const opener = rangePickerOpener, version = ++rangePickerVersion
  rangePickerTarget.value = null; rangePickerOpener = null; rangePickerFailed.value = false
  if (restoreFocus) void nextTick(() => {
    if (version === rangePickerVersion && !rangePickerTarget.value && !document.hidden && mediaActive('review') && opener?.isConnected) opener.focus()
  })
}
async function applyRangeSelection(token: number, selection: RangeSelection) {
  const target = rangePickerTarget.value
  if (!target || target.token !== token || document.hidden || !mediaActive('review', true) || rangePickerStale.value) return
  if (!rangeContextCurrent(target)) { rangePickerFailed.value = true; return }
  const output = outputs.value.find(output => output.output_id === target.outputId)!
  const result = validateTranscriptRange(output, target.partIndex, selection.startId, selection.endId, snapshot.value!.utterances, target.durationMs, snapshot.value!.source_answer?.utterance_ids)
  if (!result.part || result.error) { error.value = result.error; return }
  const previous = output.parts[target.partIndex]!, part = result.part
  const changed = previous.start_utterance_id !== part.start_utterance_id || previous.end_utterance_id !== part.end_utterance_id
    || previous.start_ms !== part.start_ms || previous.end_ms !== part.end_ms
  pauseMedia()
  if (changed) { output.parts.splice(target.partIndex, 1, part); refreshIntentEvidence(output, snapshot.value!.utterances) }
  const signature = rangeSignature(output), navigation = navigationVersion
  closeRangePicker(!selection.preview)
  notice.value = changed ? '区间已应用到本页草稿。核对后请保存方案，再确认生成。' : '所选区间未变化。'
  if (!selection.preview) return
  await nextTick()
  const current = outputs.value.find(output => output.output_id === target.outputId)
  if (validOperation(target.requestId, target.selection) && navigationVersion === navigation && !rangePickerTarget.value
    && props.videoUrl === target.videoUrl && snapshot.value?.revision === target.snapshotRevision && draftRevision.value === target.draftRevision
    && snapshot.value?.source.video_sha256 === target.videoHash && snapshot.value?.source.transcript_hash === target.transcriptHash
    && snapshot.value?.source.duration_ms === target.durationMs && mediaActive('review') && current && rangeSignature(current) === signature) await previewSequence(current, target.partIndex)
}
function openFineCut(output: IntentOutput, event: Event) {
  const current = snapshot.value, url = confirmedTimelines.value.get(output.output_id)
  const saved = current?.plan?.outputs.find(item => item.output_id === output.output_id)
  const view = intentView.value
  if (view === 'compose' || !current?.plan_hash || !saved || !url || !partsForPreview(output) || !mediaActive(view) || document.hidden || !canExport.value) return
  pauseMedia()
  fineCutOpener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  fineCutTarget.value = {
    projectKey: JSON.stringify([props.jobId, current.video_id, current.source.video_sha256, current.id, saved.output_id,
      current.revision, current.plan_hash, current.manual_review?.review_hash ?? null]),
    owner: { requestId: current.id, videoId: current.video_id, sourceHash: current.source.video_sha256, transcriptHash: current.source.transcript_hash,
      revision: current.revision, planHash: current.plan_hash, outputId: saved.output_id, goalId: saved.goal_id,
      durationMs: current.source.duration_ms, evidenceIds: [...saved.evidence_utterance_ids],
      ...(current.manual_review ? { manualReviewHash: current.manual_review.review_hash } : {}) },
    title: saved.title, parts: saved.parts.map(part => ({ ...part })), videoUrl: props.videoUrl, timelineUrl: url, view,
  }
}
function closeFineCut(restoreFocus = true) {
  const opener = fineCutOpener, view = fineCutTarget.value?.view
  fineCutTarget.value = null; fineCutOpener = null
  if (restoreFocus && view) void nextTick(() => { if (!fineCutTarget.value && mediaActive(view) && opener?.isConnected) opener.focus() })
}
function sequenceId(output: IntentOutput, partIndex?: number) { return partIndex === undefined ? `goal:${output.output_id}` : `part:${output.output_id}:${partIndex}` }
function auditionActive(id: string) { return sequenceState.value?.id === id || preparingSequence.value === id }
function sequenceSelected(output: IntentOutput, partIndex?: number) { return auditionActive(sequenceId(output, partIndex)) }
function cursorPreviewId(output: IntentOutput) { return `cursor:${output.output_id}` }
function partsForPreview(output: IntentOutput, partIndex?: number) {
  const options = sequenceOptions.value.get(output.output_id)
  return partIndex === undefined ? options?.all ?? null : options?.parts[partIndex] ?? null
}
function canPreviewSequence(output: IntentOutput, partIndex?: number) { return previewPageVisible.value && !document.hidden && !pending.value && !!partsForPreview(output, partIndex) && mediaActive('review') }
function stopSequencePreview(feedback = '') {
  timelineSeek.value = null; awaitingSeekMetadata = false; scrubFrame.value = null
  preparedSequence = null; preparingSequence.value = ''; sequencePreparationVersion++
  window.clearTimeout(sequencePreparationTimer); sequencePreparationTimer = undefined
  sequence.cancel(); sequenceFeedback.value = feedback
}
function previewSignature(output: IntentOutput) { return JSON.stringify({ id: output.output_id, status: output.status, parts: output.parts }) }
function preparationCurrent(value: PreparedSequence) {
  const output = outputs.value.find(output => output.output_id === value.outputId)
  return preparedSequence === value && value.generation === sequencePreparationVersion
    && validOperation(value.requestId, value.selection) && navigationVersion === value.navigation
    && props.videoUrl === value.sourceUrl && sourcePlayer.value === value.player && sourceContextOpen.value && previewPageVisible.value && !document.hidden
    && mediaActive('review') && !pending.value && !!output && previewSignature(output) === value.signature
}
async function startPreparedSequence(value: PreparedSequence) {
  await nextTick()
  if (preparedSequence !== value) return
  if (!preparationCurrent(value)) { stopSequencePreview(); return }
  if (value.player.readyState < 1) return
  preparedSequence = null; preparingSequence.value = ''
  window.clearTimeout(sequencePreparationTimer); sequencePreparationTimer = undefined
  if (compactContext.value) value.player.scrollIntoView({ block: 'nearest' })
  const result = await sequence.start(value.player, { id: value.id, parts: value.parts, startAtEditMs: value.startAtEditMs })
  if (result === 'failed' && sequencePreparationVersion === value.generation) sequenceFeedback.value = '区间预览暂时未能播放。可先点击原视频播放按钮，再重试预览。'
}
async function previewSequence(output: IntentOutput, partIndex?: number) {
  if (sequenceSelected(output, partIndex)) { stopSequencePreview('区间预览已停止。'); return }
  const parts = partsForPreview(output, partIndex)
  if (!canPreviewSequence(output, partIndex) || !parts) return
  await beginAudition(output, { id: sequenceId(output, partIndex), title: output.title, partIndex, outputId: output.output_id }, parts)
}
function previewContext(entry: RoughCutEntry) {
  const output = playableCut.value
  if (!output || !entry.listen || cutEntries.value[entry.index] !== entry || !canPreviewSequence(output)) return
  const id = `context:${entry.index}`
  if (auditionActive(id)) { stopSequencePreview(); return }
  // Source-only context can include explicit exclusions. It never edits the cut.
  void beginAudition(output, { id, title: `原片前文 · 第 ${entry.index + 1} 段（未加回草稿）`, outputId: output.output_id }, [entry.listen])
}
function previewFromCursor(output: IntentOutput) {
  const id = cursorPreviewId(output)
  if (auditionActive(id)) { stopSequencePreview('区间预览已停止。'); return }
  const parts = partsForPreview(output), position = timelinePosition(output), total = duration(output)
  if (!canPreviewSequence(output) || !parts || position === null || total === null || position >= total) return
  void beginAudition(output, { id, title: output.title, outputId: output.output_id }, parts, position)
}
function activeJoin(output: IntentOutput) {
  const detail = sequenceDescription.value
  if (detail?.outputId === output.output_id && (detail.id === preparingSequence.value || detail.id === sequenceState.value?.id)) return detail.joinIndex
}
function previewJoin(output: IntentOutput, index: number) {
  if (activeJoin(output) === index) { stopSequencePreview(); return }
  const join = editJoins(partsForPreview(output) ?? [])[index]
  if (!join || !canPreviewSequence(output)) return
  void beginAudition(output, { id: `join:${output.output_id}:${index}`, title: `${output.title} · 剪点 ${index + 1}`, joinIndex: index, outputId: output.output_id }, join.audition)
}
function useComponentChoice(output: IntentOutput, pick: ComponentSelection, preview = false) {
  const current = snapshot.value
  if (!current?.plan || !mediaActive('review') || pending.value || document.hidden || manualReviewProtected.value
    || saveNeedsCheck.value || planRevisionConflict.value || draftRevision.value !== current.revision
    || draftBasePlanHash.value !== current.plan_hash || current.revision !== pick.revision || current.plan_hash !== pick.hash
    || current.id !== pick.request || !outputs.value.includes(output)) return
  const group = current.plan.component_candidates?.find(g => g.component_id === pick.component)
  const choice = group?.choices[pick.choice]
  if (!group || !choice) return
  if (preview) {
    const id = `choice:${output.output_id}:${group.component_id}:${pick.choice}`
    if (auditionActive(id)) { stopSequencePreview(); return }
    void beginAudition(output, { id, outputId: output.output_id, title: group.title }, choice.parts)
    return
  }
  const replacement = replaceComponent(current, output, pick)
  if (!replacement) return
  stopSequencePreview()
  outputs.value = outputs.value.map(o => o.output_id === output.output_id ? replacement : o)
  notice.value = `已将「${group.title}」替换到本页草稿。核对后可保存并确认导出。`
}
async function beginAudition(output: IntentOutput, detail: NonNullable<typeof sequenceDescription.value>,
  parts: SequencePreviewPart[], startAtEditMs?: number) {
  const player = sourcePlayer.value
  if (!player) return
  leaveInitialFrame()
  stopSequencePreview(); sourceContextOpen.value = true
  const id = detail.id
  sequenceDescription.value = detail
  preparingSequence.value = id
  const prepared: PreparedSequence = {
    generation: sequencePreparationVersion, requestId: selectedId.value, selection: selectionVersion,
    navigation: navigationVersion, sourceUrl: props.videoUrl, outputId: output.output_id,
    signature: previewSignature(output), id, parts: parts.map(part => ({ ...part })), player, startAtEditMs,
  }
  preparedSequence = prepared
  sequencePreparationTimer = window.setTimeout(() => {
    if (preparedSequence === prepared) stopSequencePreview('原视频还未准备好。请确认原视频可播放后，再试一次区间预览。')
  }, 15000)
  await startPreparedSequence(prepared)
}
function timelinePosition(output: IntentOutput) {
  const seek = timelineSeek.value
  if (seek?.outputId === output.output_id && (awaitingSeekMetadata || sourceClockMs.value === seek.sourceMs)) return seek.editMs
  const parts = partsForPreview(output)
  return parts && sourceClockMs.value !== null ? sourceToEdit(parts, sourceClockMs.value) : null
}
function readSourceClock(event: Event) {
  const player = event.currentTarget as HTMLVideoElement
  if (player !== sourcePlayer.value || !mediaActive('review') || document.hidden || player.readyState < 1) return
  const actual = Math.round(player.currentTime * 1000)
  if (!Number.isSafeInteger(actual) || actual < 0) return
  sourceClockMs.value = actual
  const seek = timelineSeek.value
  if (compactContext.value && seek?.player === player && !awaitingSeekMetadata && !player.seeking && player.readyState >= 2) {
    const parts = sequenceOptions.value.get(seek.outputId)?.all
    if (parts && sourceToEdit(parts, actual) !== null) scrubFrame.value = { player, sourceMs: actual }
    else { timelineSeek.value = null; scrubFrame.value = null }
  }
}
function applyTimelineSeek(seek: TimelineSeek) {
  const output = outputs.value.find(row => row.output_id === seek.outputId)
  if (timelineSeek.value !== seek || sequencePreparationVersion !== seek.generation
    || !validOperation(seek.requestId, seek.selection) || seek.navigation !== navigationVersion
    || props.videoUrl !== seek.sourceUrl || sourcePlayer.value !== seek.player
    || !output || !canPreviewSequence(output) || previewSignature(output) !== seek.signature) return
  if (seek.player.readyState < 1) return
  awaitingSeekMetadata = false
  window.clearTimeout(sequencePreparationTimer); sequencePreparationTimer = undefined
  try {
    seek.player.pause()
    seek.player.currentTime = seek.sourceMs / 1000
    sourceClockMs.value = seek.sourceMs
    if (compactContext.value && !seek.player.seeking && seek.player.readyState >= 2) scrubFrame.value = { player: seek.player, sourceMs: seek.sourceMs }
  } catch { stopSequencePreview('暂时无法定位画面，请等待原视频加载后重试。') }
}
function scrubTo(output: IntentOutput, editMs: number) {
  const player = sourcePlayer.value, parts = partsForPreview(output)
  if (!player || !parts || !canPreviewSequence(output)) return
  const point = editToSource(parts, editMs)
  if (!point) return
  leaveInitialFrame()
  stopSequencePreview()
  player.pause()
  if (!compactContext.value) sourceContextOpen.value = true
  const seek = { player, sourceMs: point.sourceMs, editMs, outputId: output.output_id, sourceUrl: props.videoUrl,
    requestId: selectedId.value, selection: selectionVersion, generation: sequencePreparationVersion,
    navigation: navigationVersion, signature: previewSignature(output) }
  awaitingSeekMetadata = true
  timelineSeek.value = seek
  if (player.readyState < 1) sequencePreparationTimer = window.setTimeout(() => {
    if (timelineSeek.value === seek && awaitingSeekMetadata) stopSequencePreview('原视频尚未加载，暂时无法定位。')
  }, 15000)
  applyTimelineSeek(seek)
}
// Offer a still on first entry. Reuse the guarded seek instead of starting
// playback. Never move a user's cursor on a poll, save, or late metadata event.
const initializedPlayers = new WeakSet<HTMLVideoElement>()
const sourceAspect = ref<number | undefined>()
const firstFrameReady = ref<HTMLVideoElement | null>(null)
function leaveInitialFrame() {
  if (sourcePlayer.value) initializedPlayers.add(sourcePlayer.value)
}
watch(sourcePlayer, () => { firstFrameReady.value = null; sourceAspect.value = undefined }, { flush: 'sync' })
watch([firstFrameReady, playableCut, intentView, pending, sourceContextOpen, () => props.active], () => {
  const player = firstFrameReady.value, output = playableCut.value
  if (!player || !output || player !== sourcePlayer.value || initializedPlayers.has(player)
    || !sourceContextOpen.value || !canPreviewSequence(output)) return
  initializedPlayers.add(player)
  if (!canCueFirstFrame(player) || sequenceState.value || preparedSequence || timelineSeek.value
    || planDirty.value || saveNeedsCheck.value || planRevisionConflict.value || compactContext.value) return
  scrubTo(output, 0)
}, { flush: 'post' })
function sourceMetadata(event: Event) {
  const media = event.currentTarget as HTMLVideoElement
  if (media === sourcePlayer.value) {
    if (media.videoWidth && media.videoHeight) sourceAspect.value = media.videoWidth / media.videoHeight
    firstFrameReady.value = media
  }
  if (awaitingSeekMetadata && timelineSeek.value?.player === event.currentTarget) applyTimelineSeek(timelineSeek.value)
  readSourceClock(event)
  if (preparedSequence?.player === event.currentTarget) void startPreparedSequence(preparedSequence)
}
function sourceSequenceTime(event: Event) { readSourceClock(event); sequence.timeUpdate(event.currentTarget as HTMLVideoElement) }
function sourceSeeked(event: Event) { readSourceClock(event); sequence.seeked(event.currentTarget as HTMLVideoElement) }
function sourceSequenceSeeking(event: Event) {
  if (event.currentTarget === sourcePlayer.value) leaveInitialFrame()
  if (preparedSequence?.player === event.currentTarget) stopSequencePreview()
  sequence.seeking(event.currentTarget as HTMLVideoElement)
}
function sourceSequenceError(event: Event) {
  if (event.currentTarget === sourcePlayer.value && sourcePlayer.value?.error) stopSequencePreview('原视频暂时无法播放。方案修改仍保留，可以稍后重试。')
}
function updatePreviewVisibility() {
  previewPageVisible.value = !document.hidden
  if (!previewPageVisible.value) leaveInitialFrame()
  if (!previewPageVisible.value && (preparedSequence || sequenceState.value || timelineSeek.value)) stopSequencePreview()
}
async function locate(id: string) {
  await locateTime(sourceTime(id))
}
async function locateTime(start: number) {
  leaveInitialFrame()
  stopSequencePreview()
  if (!Number.isSafeInteger(start) || start < 0 || !snapshot.value || start >= snapshot.value.source.duration_ms || !mediaActive('review')) return
  const requestId = selectedId.value, version = selectionVersion, navigation = navigationVersion, generation = sequencePreparationVersion
  sourceContextOpen.value = true
  await nextTick()
  if (!sourcePlayer.value || !validOperation(requestId, version) || navigation !== navigationVersion
    || generation !== sequencePreparationVersion || !mediaActive('review') || document.hidden) return
  sourcePlayer.value.pause()
  try {
    sourcePlayer.value.currentTime = start / 1000
    if (compactContext.value) sourcePlayer.value.scrollIntoView({ block: 'nearest' })
  }
  catch { error.value = '暂时无法定位原句，请等待视频加载后重试。' }
}
function goal(output: IntentOutput) { return snapshot.value?.plan?.goals.find(value => value.goal_id === output.goal_id)?.description ?? output.title }
function duration(output: IntentOutput): number | null {
  const parts = partsForPreview(output)
  return parts ? parts.reduce((sum, part) => sum + part.end_ms - part.start_ms, 0) : null
}
function durationOverInitialLimit(output: IntentOutput): number | null {
  const limit = snapshot.value?.plan?.constraints.max_duration_ms
  const estimate = duration(output)
  return typeof limit === 'number' && Number.isSafeInteger(limit) && limit > 0 && estimate !== null && estimate > limit
    ? estimate - limit : null
}
function date(value: string) { return new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) }
function unload(event: BeforeUnloadEvent) { if (dirty.value || pending.value) { event.preventDefault(); event.returnValue = '' } }
function pauseMedia() { stopSequencePreview(); sourcePlayer.value?.pause(); exportPlayer.value?.pause() }
function mediaActive(view: IntentView, allowRangePicker = false) { return props.active !== false && !stopped && !fineCutTarget.value && !manualReviewEditor.value?.opened && (allowRangePicker || !rangePickerTarget.value) && !(captionTarget.value && intentView.value === 'deliveries') && !historyOpen.value && intentView.value === view }
function guardPlayback(event: Event) {
  const player = event.currentTarget as HTMLVideoElement
  if (player === sourcePlayer.value) leaveInitialFrame()
  if (!(player === sourcePlayer.value && sourceContextOpen.value && mediaActive('review')) && !(player === exportPlayer.value && mediaActive('deliveries'))) player.pause()
}
function setView(view: IntentView, userInitiated = true) {
  if (view === 'compose' && !aiRequestsAllowed.value) return
  if (view !== 'compose' && !snapshot.value) return
  if (preparedSequence) stopSequencePreview()
  if (userInitiated) { viewChosen = true; navigationVersion++ }
  intentView.value = view
  if (!userInitiated) {
    const id = selectedId.value, version = selectionVersion, navigation = navigationVersion
    void nextTick(() => {
      if (validOperation(id, version) && props.active !== false && !historyOpen.value && navigation === navigationVersion && intentView.value === view) document.getElementById(`intent-view-${props.jobId}-${view}`)?.focus()
    })
  }
}
function viewKey(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  const views: IntentView[] = aiRequestsAllowed.value ? ['compose'] : []
  if (snapshot.value) views.push('review', 'deliveries')
  if (!views.length) return
  event.preventDefault()
  const index = views.indexOf(intentView.value)
  const next = event.key === 'Home' ? views[0]! : event.key === 'End' ? views.at(-1)! : views[(index + (event.key === 'ArrowRight' ? 1 : -1) + views.length) % views.length]!
  setView(next)
  void nextTick(() => document.getElementById(`intent-view-${props.jobId}-${next}`)?.focus())
}
function closeHistory(restoreFocus = true) {
  if (!historyOpen.value) return
  historyOpen.value = false
  if (restoreFocus && props.active !== false) void nextTick(() => historyToggle.value?.focus())
}
function toggleHistory() {
  if (historyOpen.value) { closeHistory(); return }
  pauseMedia(); historyOpen.value = true
  void nextTick(() => historyPanel.value?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus())
}
function historyKey(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const buttons = [...(historyPanel.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])]
  if (event.shiftKey && document.activeElement === buttons[0]) { event.preventDefault(); buttons.at(-1)?.focus() }
  else if (!event.shiftKey && document.activeElement === buttons.at(-1)) { event.preventDefault(); buttons[0]?.focus() }
}
function showExportPreview(url: string) {
  if (!mediaActive('deliveries') || !url) return
  exportPlayer.value?.pause(); previewUrl.value = url
  const requestId = selectedId.value, version = selectionVersion
  void nextTick(() => { if (validOperation(requestId, version) && mediaActive('deliveries') && previewUrl.value === url) previewSection.value?.scrollIntoView({ block: 'nearest' }) })
}
function openCaptions(batch: ExportJob, clip: ExportJob['clips'][number]) {
  if (pending.value || captionEditor.value?.pending || clip.status !== 'SUCCEEDED' || !clip.content_url) return
  if (captionEditor.value?.dirty) { error.value = '字幕有未保存修改，请先保存或放弃字幕修改。'; return }
  pauseMedia(); captionTarget.value = { exportId: batch.id, clipId: clip.id, contentUrl: clip.content_url }
}
async function downloadBatchPackage(batch: ExportJob) {
  if (packageBusyId.value) return
  const id = selectedId.value, version = selectionVersion
  packageBusyId.value = batch.id; error.value = ''
  try {
    const prepared = await prepareCaptionBatch(batch, url => api<unknown>(url))
    if (!validOperation(id, version)) return
    packageUrls.value[batch.id] = prepared.url; notice.value = `已核对 ${prepared.items.length} 个成片的确认字幕版本。点击“下载本批素材包”后，服务端将校验文件并打包。`
  } catch (value) {
    if (validOperation(id, version)) {
      if (value instanceof CaptionBatchError) error.value = value.code === 'BATCH_INCOMPLETE' ? `本批有 ${value.clips.length} 个片段尚未完成，不能整批打包。请先处理失败或未完成项。` : `有 ${value.clips.length} 个成片${value.code === 'CAPTIONS_MISSING' ? '尚未校对字幕' : '字幕尚未确认'}：${value.clips.slice(0, 3).join('、')}。请逐片校对并确认后再打包。`
      else fail(value)
    }
  } finally { if (packageBusyId.value === batch.id) packageBusyId.value = '' }
}
watch(intentView, () => { focusVersion++; pauseMedia() }, { flush: 'sync' })
watch(sourceContextOpen, open => { if (!open) { stopSequencePreview(); sourcePlayer.value?.pause() } }, { flush: 'sync' })
watch(outputPartsSignature, () => { stopSequencePreview() }, { flush: 'sync' })
watch(() => props.videoUrl, () => { pauseMedia() }, { flush: 'sync' })
watch([selectedId, () => props.videoUrl, () => props.jobId], () => { observedProgress.value = null; keepQueueReasonFor(0); sourceClockMs.value = null; fineCutChoice.value = ''; stopSequencePreview(); closeFineCut(false) }, { flush: 'sync' })
watch([() => snapshot.value?.revision, () => snapshot.value?.plan_hash], () => {
  if (timelineSeek.value || preparedSequence?.startAtEditMs !== undefined || sequenceState.value?.id.startsWith('cursor:')) stopSequencePreview()
}, { flush: 'sync' })
watch(pending, value => { if (value) stopSequencePreview() }, { flush: 'sync' })
watch(() => props.active, value => { if (value === false) { focusVersion++; leaveInitialFrame(); closeHistory(false); pauseMedia() } }, { flush: 'sync' })
watch([() => props.active, previewPageVisible, pending, () => !!captionEditor.value?.pending], syncRefreshLifecycle, { flush: 'sync' })
watch([() => props.active, previewPageVisible, pending], ([active, visible, writing]) => {
  if (active === false || !visible || writing) {
    keepQueueReasonFor(0)
    cancelHistoryRead()
  }
}, { flush: 'sync' })
watch(hasActiveRefreshWork, () => refreshScheduler.reschedule(), { flush: 'sync' })
onMounted(() => {
  readCreateReceipt(); window.addEventListener('beforeunload', unload); window.addEventListener('focus', windowFocused)
  document.addEventListener('visibilitychange', updatePreviewVisibility); updatePreviewVisibility(); syncRefreshLifecycle()
  contextObserver = new ResizeObserver(entries => {
    const width = entries[0]?.contentRect.width
    if (stopped || !width) return
    const compact = width <= 760
    if (compact !== compactContext.value) { compactContext.value = compact; sourceContextOpen.value = !compact }
  })
  if (intentPanel.value) contextObserver.observe(intentPanel.value)
})
onBeforeUnmount(() => { stopped = true; keepQueueReasonFor(0); historyVersion++; historyScope.dispose(); refreshScheduler.dispose(); selectionVersion++; focusVersion++; closeRangePicker(false); pauseMedia(); contextObserver?.disconnect(); scope.dispose(); window.removeEventListener('beforeunload', unload); window.removeEventListener('focus', windowFocused); document.removeEventListener('visibilitychange', updatePreviewVisibility) })
</script>

<template>
  <section ref="intentPanel" class="panel intent-panel" aria-label="按需求找片段" @keydown.esc="closeHistory()">
    <div class="intent-surface" :inert="historyOpen || manualReviewEditor?.opened || fineCutTarget ? true : undefined">
      <header class="intent-toolbar"><h2>按需剪辑 <span v-if="waitProgress" class="status">{{ waitingForStatus ? '状态待更新' : publishingResult ? '读取结果' : names[waitProgress.status] }}</span></h2>
      <nav class="intent-view-tabs" role="tablist" aria-label="按需剪辑流程" @keydown="viewKey">
        <button v-if="aiRequestsAllowed" :id="`intent-view-${jobId}-compose`" role="tab" :aria-controls="`intent-page-${jobId}-compose`" :aria-selected="intentView === 'compose'" :tabindex="intentView === 'compose' ? 0 : -1" @click="setView('compose')">剪辑要求<span v-if="hasUnsubmittedInput" class="draft-dot" aria-label="有未提交要求"></span></button>
        <button :id="`intent-view-${jobId}-review`" role="tab" :aria-controls="`intent-page-${jobId}-review`" :aria-selected="intentView === 'review'" :tabindex="intentView === 'review' ? 0 : -1" :disabled="!snapshot" @click="setView('review')">核对方案<span v-if="planDirty" class="draft-dot" aria-label="有未保存修改"></span></button>
        <button :id="`intent-view-${jobId}-deliveries`" role="tab" :aria-controls="`intent-page-${jobId}-deliveries`" :aria-selected="intentView === 'deliveries'" :tabindex="intentView === 'deliveries' ? 0 : -1" :disabled="!snapshot" @click="setView('deliveries')">成片与字幕<span v-if="batches.length" class="intent-view-count">{{ completedClips }}</span></button>
      </nav>
      <div class="intent-toolbar-actions"><button ref="historyToggle" class="secondary" :aria-expanded="historyOpen" :aria-controls="`intent-history-${jobId}`" @click="toggleHistory">历史请求<span v-if="history.loaded"> · 第 {{ history.pageNumber }} 页</span></button><button class="text-button" :disabled="pending" @click="refresh">刷新</button></div></header>
      <div class="intent-feedback"><div v-if="error" class="message error" role="alert"><span>{{ error }}</span><button aria-label="关闭剪辑错误" @click="error = ''">×</button></div><p v-if="planRevisionConflict" class="intent-warning" role="status">服务端已更新为 r{{ snapshot?.revision }}，与当前基于 r{{ draftRevision }} 的草稿不同。请先核对保存结果；本地修改仍保留。</p><p v-else-if="saveNeedsCheck" class="intent-warning" role="status">上次保存结果尚未确认。请先核对服务端，当前修改仍保留。</p><p v-if="refreshError" class="intent-warning" role="status">{{ refreshError }} 后台状态会继续刷新，当前修改不受影响。</p><p v-if="notice" class="intent-notice" role="status">{{ notice }}</p></div>
      <DraftBackupPanel kind="intent" :document-id="jobId" :value="backupValue" :blocked="backupBlocked" :assess="assessBackup" @restore="restoreBackup" />
      <div class="intent-views">
        <div v-if="aiRequestsAllowed" v-show="intentView === 'compose'" :id="`intent-page-${jobId}-compose`" class="intent-compose-view studio-compose" role="tabpanel" :aria-labelledby="`intent-view-${jobId}-compose`">
          <SourceStudio :key="JSON.stringify([videoId || jobId, videoUrl])" ref="composeStudio" compose :playheads="playheads" :video="{ id: videoId || jobId, content_url: videoUrl, original_filename: videoName || '原视频' }"
            :active="active !== false && intentView === 'compose' && !historyOpen && !manualReviewEditor?.opened">
          <div class="studio-brief">
          <div class="intent-compose-title"><h3>剪辑要求</h3><p>描述要保留的内容，或<button type="button" class="text-button switch-to-range" @click="emit('selectRange')">自己按原句选段</button>。</p></div>
          <div v-if="pendingCreate" class="intent-anchor-receipt" role="status"><strong>原提交结果待核对</strong><p>原要求：{{ pendingCreatePayload?.instruction }}</p><p>原预算上限 {{ pendingCreatePayload?.max_text_calls }} 次 · {{ pendingCreatePayload?.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT ? '整片粗剪和画面核验' : pendingCreatePayload?.output_policy ? '整片粗剪' : pendingCreatePayload?.review_mode ? '双模型复核' : pendingCreate.source_answer ? `锚定回答 #${pendingCreate.source_answer.turn_id.slice(0, 8)} · ${pendingCreate.source_answer.utterance_ids.length} 条原句` : '普通文字要求' }}</p><button class="secondary" :disabled="pending || active === false || planDirty || saveNeedsCheck || planRevisionConflict" @click="create(true)">核对原提交</button></div>
          <details v-if="inputAnswerBinding" class="intent-answer-anchor" :open="inputAnswerBinding.utterance_ids.length <= 3"><summary>围绕所选原句剪辑 · 1 个目标 · {{ inputAnswerBinding.utterance_ids.length }} 句</summary><p>来自视频回答 #{{ inputAnswerBinding.turn_id.slice(0, 8) }}<template v-if="answerSelection"> · {{ answerSelection.question }}</template></p><p>这些原句位于视频中的具体位置，将共同组成一个片段。可补充前后解释，所选句会完整保留。初始候选仅核对这些原句及相邻上下文，不代表全文检索。</p><blockquote v-for="citation in answerSelection?.citations ?? []" :key="citation.utterance_id"><strong>原视频 {{ topicTime(citation.start_ms) }} → {{ topicTime(citation.end_ms) }}</strong><p>{{ citation.text }}</p></blockquote><p v-if="!answerSelection">原句标识：{{ inputAnswerBinding.utterance_ids.join('、') }}。核对原提交后显示冻结引用。</p><button class="text-button" :disabled="pending || !!pendingCreate || manualReviewProtected" @click="removeAnswerAnchor">取消绑定，保留文字要求</button></details>
          <div class="intent-compose">
            <div v-if="!inputAnswerBinding && !pendingCreate" class="intent-rough-cut-option">
              <label class="intent-review-toggle">
                <input v-model="wholeVideoRoughCut" type="checkbox" aria-label="整片粗剪（生成一条成片）"
                  :aria-describedby="`intent-rough-cut-help-${jobId}`" :disabled="pending || manualReviewProtected || independentReview">
                <span><strong>整片粗剪（生成一条成片）</strong><small :id="`intent-rough-cut-help-${jobId}`">
                  {{ independentReview ? '取消双模型复核后可选。' : '从整段视频的转写里找内容，按原片顺序拼成一条。可在要求里写时长上限。' }}
                </small></span>
              </label>
              <fieldset v-if="wholeVideoRoughCut" class="intent-visual-option" :disabled="pending || manualReviewProtected">
                <legend>定位依据</legend>
                <div class="intent-visual-modes">
                  <label class="intent-review-toggle"><input v-model="visualRoughCut" type="radio" :name="`intent-visual-mode-${jobId}`" :value="false"><strong>仅用转写</strong></label>
                  <label class="intent-review-toggle"><input v-model="visualRoughCut" type="radio" :name="`intent-visual-mode-${jobId}`" :value="true"
                    :aria-describedby="`intent-visual-rough-cut-help-${jobId}`"><strong>Agent 按需看图</strong></label>
                </div>
                <p :id="`intent-visual-rough-cut-help-${jobId}`">要求涉及画面里的颜色、动作或界面状态时，推荐按需看图。</p>
                <template v-if="visualRoughCut">
                  <p>Agent 先用转写和章节定位，需要画面证据时才在本地取帧。最多 1 次视觉请求，核验最多 2 个各不超过 15 秒的原片区间，合计发送最多 4 张截图。总模型额度至少为 3 次。</p>
                  <p>如果原分析已有「本地 OCR」结果，Agent 也可以用课件标题、界面文字或代码标识定位候选。</p>
                  <p v-if="visualReadinessCopy[visualReadiness]" role="status">{{ visualReadinessCopy[visualReadiness] }}</p>
                  <label class="intent-review-toggle intent-visual-range-toggle">
                    <input type="checkbox" :checked="visualRange !== null" :disabled="typedVisualRange && !visualRange"
                      :aria-describedby="`intent-visual-range-help-${jobId}`"
                      @change="visualRange = ($event.target as HTMLInputElement).checked ? { start: '', end: '' } : null">
                    <strong>限定画面时段</strong>
                  </label>
                  <p :id="`intent-visual-range-help-${jobId}`">{{ typedVisualRange ? '保留要求里已有的手写画面范围。' : '可选。已知大致位置时，只在这个原片时段找画面证据。若字幕没定位到候选，2 分钟以内的时段可补充短段。' }}</p>
                  <div v-if="visualRange" class="intent-visual-range-fields">
                    <label>开始时间<input v-model="visualRange.start" type="text" inputmode="text" autocomplete="off" placeholder="89:35" :maxlength="visualRangeInputLimit"
                      :aria-describedby="`intent-visual-clock-help-${jobId}`" :aria-invalid="!!submittedInstruction.issue && submittedInstruction.issue !== 'durationMissing'"></label>
                    <label>结束时间<input v-model="visualRange.end" type="text" inputmode="text" autocomplete="off" placeholder="01:29:55.500" :maxlength="visualRangeInputLimit"
                      :aria-describedby="`intent-visual-clock-help-${jobId}`" :aria-invalid="!!submittedInstruction.issue && submittedInstruction.issue !== 'durationMissing'"></label>
                  </div>
                  <p v-if="visualRange" :id="`intent-visual-clock-help-${jobId}`">支持分:秒或时:分:秒.毫秒。<template v-if="composeDurationMs">原片时长 {{ topicTime(composeDurationMs) }}。</template></p>
                  <p v-if="submittedInstruction.issue" class="intent-validation" role="status">{{ visualRangeIssueCopy[submittedInstruction.issue] }}</p>
                </template>
                <p v-else-if="visualRange">时段设置已保留。使用转写提交时，时段设置不参与定位。</p>
              </fieldset>
            </div>
            <label :for="`intent-instruction-${jobId}`">剪辑要求</label>
            <textarea :id="`intent-instruction-${jobId}`" ref="instructionInput" v-model="instruction"
              :disabled="pending || !!pendingCreate || manualReviewProtected" maxlength="2000" rows="4"
              aria-keyshortcuts="Control+Enter Meta+Enter" :placeholder="visualRoughCut ? '例如：保留展示缓存流程图的讲解，不超过 3 分钟。'
                : wholeVideoRoughCut ? '例如：保留主要结论和最有用的例子，跳过寒暄，不超过 3 分钟。'
                  : '例如：把向量召回和重排的讲解剪成一条视频，保留两者的区别，跳过开场。'"
              @keydown="submitShortcut"></textarea>
            <div class="intent-compose-tools">
              <button v-if="sampleRoughCut && !instruction.length && !inputAnswerBinding && !pendingCreate" type="button" class="secondary"
                :disabled="pending || manualReviewProtected" @click="openSampleRoughCutComposer">用样片要求试跑</button>
              <div v-if="!instruction.length && !inputAnswerBinding && !pendingCreate && !wholeVideoRoughCut" class="intent-templates">
                <span>从模板开始</span><button class="secondary" :disabled="pending || manualReviewProtected" @click="useInstructionTemplate(true)">拼成一条</button>
                <button class="secondary" :disabled="pending || manualReviewProtected" @click="useInstructionTemplate(false)">分别成片</button>
              </div>
              <span class="intent-counter" :class="{ 'intent-limit': instruction.length === 2000 }">{{ instruction.length }} / 2000 字符</span>
            </div>
            <div v-if="!inputAnswerBinding && !pendingCreate && !wholeVideoRoughCut" class="intent-review-option">
              <label class="intent-review-toggle">
                <input v-model="independentReview" type="checkbox" :disabled="pending || manualReviewProtected">
                <span><strong>双模型复核</strong><small>让另一个模型检查候选和原句。共用文本请求上限，至少需要 {{ MIN_INDEPENDENT_REVIEW_CALLS }} 次额度。</small></span>
              </label>
            </div>
            <div class="intent-create-row">
              <details class="intent-run-settings"><summary>模型请求上限 · {{ maxCalls || '待填写' }} 次</summary>
                <label>{{ visualRoughCut ? '允许的模型调用次数（含视觉）' : '允许的文本调用次数' }}<input v-model.number="maxCalls" type="number" :min="createMin" max="24" step="1" :aria-invalid="!budgetValid"
                  :disabled="pending || !!pendingCreate || manualReviewProtected" aria-label="剪辑模型请求上限"></label>
                <p>可填 {{ createMin }} 到 24，包含自动重试。查找会复用已有转写。<template v-if="visualRoughCut">画面核验计入同一上限。</template></p>
              </details>
              <button class="primary" :disabled="!canCreate" title="Ctrl / ⌘ + Enter" @click="create()">{{ action === 'create' ? '正在创建…' : wholeVideoRoughCut ? '生成粗剪方案' : '查找片段' }}</button>
            </div>
            <p v-if="!budgetValid" class="intent-validation" role="status">模型请求上限须为 {{ createMin }} 到 24 之间的整数。</p>
          </div>
          <p v-if="saveNeedsCheck || planRevisionConflict" class="intent-draft-hint">当前方案的保存结果需要核对，新要求仍保留。<button class="text-button" @click="setView('review')">回到核对方案 →</button></p>
          <p v-else-if="planDirty" class="intent-draft-hint">当前方案有未保存修改。新要求会保留，先回到核对方案保存或放弃修改，再查找。<button class="text-button" @click="setView('review')">回到核对方案 →</button></p>
          <div v-if="hasUnsubmittedInput || instruction.length || maxCalls !== 6" class="intent-compose-actions"><button class="text-button" :disabled="pending || !!pendingCreate" @click="discardInput">放弃新要求及设置</button></div>
          </div></SourceStudio>
        </div>
        <div v-show="intentView === 'review'" :id="`intent-page-${jobId}-review`" class="intent-review-view" role="tabpanel" :aria-labelledby="`intent-view-${jobId}-review`">
          <div v-if="snapshot" class="intent-review-layout" :class="{ 'rough-review': singleCut }">
            <aside class="intent-context" aria-label="剪辑原视频与执行信息">
              <h3 class="intent-reference-title">{{ playableCut ? '样片监看' : '原视频回看' }}
                <span v-if="playableCut && sourceClockMs !== null">原片 {{ topicTime(sourceClockMs) }}</span>
              </h3>
              <details class="intent-source-details" :open="sourceContextOpen" @toggle="sourceContextOpen = ($event.target as HTMLDetailsElement).open"><summary>回看原视频 <span>{{ sourceContextOpen ? '收起' : '展开' }}</span></summary>
              <video ref="sourcePlayer" :key="`${selectedId}:${videoUrl}`" :src="videoUrl" controls preload="metadata" playsinline class="intent-source" @pointerdown="leaveInitialFrame" @keydown="leaveInitialFrame" @play="guardPlayback" @loadedmetadata="sourceMetadata" @loadeddata="readSourceClock" @timeupdate="sourceSequenceTime" @playing="sourceSequenceTime" @seeking="sourceSequenceSeeking" @seeked="sourceSeeked" @pause="sequence.pause($event.currentTarget as HTMLVideoElement)" @ended="sequence.ended($event.currentTarget as HTMLVideoElement)" @ratechange="sequence.rateChange($event.currentTarget as HTMLVideoElement)" @error="sourceSequenceError"></video>
              <div v-if="preparingSequence || sequenceState" class="intent-sequence-preview"><div class="intent-sequence-heading"><strong>{{ sequenceDescription?.title }}</strong><button class="text-button" @click="stopSequencePreview('区间预览已停止。')">停止预览</button></div><p role="status">{{ preparingSequence ? '正在准备原视频…' : sequenceDescription?.partIndex !== undefined ? `正在回看保留第 ${sequenceDescription.partIndex + 1} 段` : `正在回看第 ${(sequenceState?.part_index ?? 0) + 1} / ${sequenceState?.part_count ?? 1} 段` }}</p><template v-if="sequenceState"><progress :value="sequenceState.played_ms" :max="sequenceState.total_ms" aria-label="目标区间预览进度" :aria-valuetext="`${topicTime(sequenceState.played_ms)} / ${topicTime(sequenceState.total_ms)}`"></progress><span class="intent-sequence-time">{{ topicTime(sequenceState.played_ms) }} / {{ topicTime(sequenceState.total_ms) }} · 当前 {{ topicTime(sequenceState.start_ms) }} → {{ topicTime(sequenceState.end_ms) }}</span></template><small>浏览器按原视频区间回看，正式拼接以导出文件为准。</small></div>
              <p v-if="sequenceFeedback" class="intent-sequence-feedback" role="status">{{ sequenceFeedback }}</p>
              <p class="help">{{ playableCut ? '播放器控件播放原片。点「连播样片」按草稿顺序回看。' : '点击候选原句可定位回看，多段内容按所列顺序拼接。' }}</p>
              <details v-if="!snapshot.plan || !snapshot.output_policy" class="intent-original-details"><summary>本次剪辑要求</summary><p class="intent-original">{{ snapshot.instruction }}</p></details>
              </details>
              <RoughCutNavigator v-if="playableCut && cutEntries.length && !compactContext"
                :entries="cutEntries" :position="timelinePosition(playableCut)" :disabled="!canPreviewSequence(playableCut)"
                :editable="canAdjustRange(playableCut)" :audition="sequenceState?.id || preparingSequence"
                :undoable="undoableIntro" @remove="removeIntro" @undo="undoIntroRemoval"
                @jump="scrubTo(playableCut, $event.offset)" @context="previewContext"
                @adjust="(index, field, event) => openRangePicker(playableCut!, index, field, event)" />
              <details v-if="snapshot.source_answer" :key="snapshot.id" class="intent-answer-anchor intent-source-citations">
                <summary>已绑定的回答原句 · {{ snapshot.source_answer.citations.length }} 句</summary>
                <p>{{ snapshot.source_answer.question }}</p>
                <blockquote v-for="citation in snapshot.source_answer.citations" :key="citation.utterance_id"><strong>原视频 {{ topicTime(citation.start_ms) }} → {{ topicTime(citation.end_ms) }}</strong><p>{{ citation.text }}</p></blockquote>
                <p>调整区间时须完整保留这些原句。</p>
              </details>
            </aside>
            <div class="intent-output-list">
              <div v-if="snapshot.plan && (!singleCut || planDirty || saveNeedsCheck || planRevisionConflict)" class="intent-subheading intent-candidate-bar"><h3 v-if="snapshot.output_policy">整片粗剪 <span>1 条成片方案</span></h3><h3 v-else>候选目标 <span>{{ outputs.length }} 个</span></h3>
                <div class="intent-candidate-tools">
                  <select v-if="outputs.length > 1" :key="snapshot.id" aria-label="跳到剪辑目标" @change="jumpToOutput">
                    <option value="">跳到目标…</option><option v-for="(output, i) in outputs" :key="output.output_id" :value="output.output_id">{{ i + 1 }} · {{ output.title.trim() || goal(output) }}</option>
                  </select>
                  <button v-if="planDirty || saveNeedsCheck || planRevisionConflict" class="text-button" :disabled="pending" @click="discard">放弃方案修改</button>
                </div>
              </div>
              <section v-if="!snapshot.plan" class="intent-search-state" aria-label="片段查找进度">
                <h3 aria-live="polite">{{ searchHeading }}</h3>
                <p v-if="queueReason" class="intent-queue-hint" :data-reason="queueReason" role="status">{{ intentQueueReasonCopy[queueReason] }}</p>
                <p class="intent-current-instruction">{{ snapshot.instruction }}</p>
                <p class="help">{{ waitingForStatus ? '暂时无法取得最新状态。页面会自动重读，也可以手动刷新。'
                  : ['FAILED', 'CANCELLED'].includes(snapshot.status) ? snapshot.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT
                    ? '继续查找会复用原转写。需要核验画面时，视觉调用计入新的模型请求上限。'
                    : '继续查找会复用原转写，按新上限发起一次文本分析。'
                  : publishingResult ? '读取完整结果后即可核对原句和时间范围。'
                    : '候选生成后会自动出现在这里。你也可以稍后从历史请求打开。' }}</p>
                <div class="intent-search-meta"><span>{{ snapshot.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT ? '模型请求已预留' : '文本请求已预留' }} <b>{{ (waitProgress ?? snapshot).budget.text_calls_reserved }} / {{ snapshot.budget.max_text_calls }}</b></span><span v-if="snapshot.output_policy">整片粗剪</span><span v-if="snapshot.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT">按需核验画面</span><span v-if="snapshot.review_mode">双模型复核</span><span v-if="snapshot.resumed_from_request_id">继续自 #{{ snapshot.resumed_from_request_id.slice(0, 8) }}</span></div>
                <TextRequestProgress v-if="!waitingForStatus && !publishingResult && (waitProgress ?? snapshot).stage.status !== 'READY'" :progress="(waitProgress ?? snapshot).stage.text_progress" :terminal="['FAILED', 'CANCELLED'].includes(snapshot.status)" :text-configuration="snapshot.stage.stage_type === 'SEGMENT' && !snapshot.review_mode" />
                <p v-if="snapshot.status === 'FAILED' && ['AGENT_SCREEN_SOURCE_INVALID', 'CLIP_SCREEN_SOURCE_INVALID'].includes(snapshot.stage.error_code ?? '')" class="intent-validation" role="status">已有画面文字文件缺失或来源不一致。可检查 OCR 产物，也可以用「仅用转写」新建粗剪。</p>
                <FailureDiagnostic v-else-if="snapshot.status !== 'CANCELLED' && !waitingForStatus && !publishingResult" :diagnostic="(waitProgress ?? snapshot).stage.diagnostic" :error-code="(waitProgress ?? snapshot).stage.error_code" :attempt="(waitProgress ?? snapshot).stage.attempt" :text-configuration="snapshot.stage.stage_type === 'SEGMENT' && !snapshot.review_mode" />
                <div v-if="['QUEUED', 'RUNNING'].includes(snapshot.status)" class="intent-search-actions">
                  <button class="secondary" :disabled="!canCancel" @click="cancelRequest">{{ action === 'cancel' ? '正在取消…' : '取消本次查找' }}</button>
                </div>
                <div v-else-if="aiRequestsAllowed && ['FAILED', 'CANCELLED'].includes(snapshot.status)" class="intent-search-actions">
                  <label class="intent-resume-budget">新请求上限<input v-model.number="maxCalls" type="number" :min="resumeMin" max="24" :aria-invalid="!resumeBudgetValid" :disabled="pending || !!pendingCreate || manualReviewProtected" aria-label="继续查找模型请求上限">次</label>
                  <button class="primary" :disabled="!canResume" @click="resumeRequest">{{ action === 'resume' ? '正在继续…' : '继续查找' }}</button>
                  <button v-if="instruction.trim()" class="text-button" @click="setView('compose')">先处理未提交的新要求</button>
                  <p v-if="!resumeBudgetValid" class="intent-validation" role="status">请输入 {{ resumeMin }} 到 24 之间的整数。</p>
                </div>
              </section>
              <template v-else>
          <p v-if="unresolved && !singleCut" class="intent-warning">{{ reviewableCount }} 个目标待人工核对，{{ unresolved - reviewableCount }} 个未找到可用片段。</p>
          <p v-if="independentReport" class="intent-review-models">
            <b>{{ snapshot.revision || planDirty ? '初始候选的双模型复核' : '双模型复核' }}</b>
            <span>候选 {{ snapshot.plan.provenance.text_model_id }} · 复核 {{ independentReport.model_id }}</span>
          </p>
          <div v-if="(!singleCut && reviewableCount) || snapshot.manual_review || (manualReviewEditor?.needsCheck && !needsSingleReview)" class="intent-recovery-actions"><button class="secondary" :disabled="manualReviewBlocked && !manualReviewEditor?.needsCheck || pending" @click="openManualReview">{{ manualReviewEditor?.needsCheck ? '核对原人工选用结果' : '批量人工核对与选用' }}</button><p v-if="snapshot.manual_review" class="help">r{{ snapshot.revision }} 已人工选用 {{ snapshot.manual_review.outputs.length }} 个待复核目标。</p><p v-if="manualReviewEditor?.needsCheck" class="intent-warning" role="status">人工选用的保存结果待核对，核对后可继续确认或导出。</p><p v-else-if="snapshot.manual_review && planDirty" class="intent-warning" role="status">本页方案已修改，保存后需重新人工核对。</p></div>
          <article v-for="(output, index) in outputs" :id="`intent-output-${jobId}-${output.output_id}`" :key="output.output_id" class="intent-output" tabindex="-1" :aria-label="`目标 ${index + 1}，${output.title.trim() || goal(output)}`">
            <div class="intent-output-heading"><label><input v-if="output.status === 'FOUND'" v-model="output.enabled" type="checkbox" :disabled="pending || manualReviewProtected" :aria-label="`选择剪辑目标 ${output.title.trim() || goal(output)}`">{{ output.title.trim() || goal(output) }}</label>
              <span class="intent-output-status" :data-status="output.status">{{ names[output.status] }}</span>
            </div>
            <p v-if="output.parts.length || snapshot.plan.constraints.max_duration_ms" class="intent-output-meta">
              <template v-if="output.parts.length">{{ output.parts.length }} 段 · {{ duration(output) === null ? '时长待核对' : `预计 ${topicTime(duration(output)!)}` }}<span v-if="manuallySelected.has(output.output_id)"> · 人工已选用</span></template>
              <span v-if="snapshot.plan.constraints.max_duration_ms">{{ output.parts.length ? ' · ' : '' }}初稿时长上限 {{ topicTime(snapshot.plan.constraints.max_duration_ms) }}</span>
            </p>
            <div v-if="output.parts.length || snapshot.output_policy === WHOLE_VIDEO_ROUGH_CUT" class="intent-edit-tools">
              <button v-if="snapshot.output_policy && output.parts.length" type="button" class="primary"
                :disabled="!canPreviewSequence(output)" @click="previewSequence(output)"><svg width="15" height="15" viewBox="0 0 18 18" aria-hidden="true" fill="currentColor"><path :d="sequenceSelected(output) ? 'M4 4h10v10H4z' : 'M4 2l12 7-12 7z'"/></svg>{{ sequenceSelected(output) ? '停止预览' : '连播样片' }}</button>
              <button v-if="output.status === 'FOUND'" class="secondary" :class="{ 'intent-edit-main': !snapshot.output_policy }" :disabled="pending || manualReviewProtected || saveNeedsCheck || planRevisionConflict" @click="openPaperCut(output, $event)">逐句粗剪</button>
              <button v-if="aiRequestsAllowed && snapshot.output_policy === WHOLE_VIDEO_ROUGH_CUT"
                type="button" class="secondary" :disabled="pending || dirty || manualReviewProtected || !!rangePickerTarget"
                @click="reviseBrief">修改要求再剪</button>
              <button v-if="!snapshot.output_policy" class="secondary" :disabled="!canPreviewSequence(output)" :aria-label="`${sequenceSelected(output) ? '停止预览' : '预览'}目标 ${index + 1} 全部区间`" @click="previewSequence(output)">{{ sequenceSelected(output) ? '停止预览' : '预览全部区间' }}</button>
            </div>
            <p v-if="playableCut && output.status === 'NEEDS_REVIEW'" class="intent-warning cut-review-warning" role="status">{{ output.reason }}</p>
            <template v-for="verdict in [verdictByOutput.get(output.output_id)]" :key="output.output_id">
              <details v-if="verdict" class="intent-independent-verdict" :data-verdict="verdict.status">
                <summary>{{ reviewNames[verdict.status] }}<small v-if="snapshot.revision || planDirty"> · 初始候选</small></summary>
                <p>{{ verdict.reason }}</p>
                <div v-if="verdict.evidence_utterance_ids.length" class="intent-verdict-evidence">
                  <button v-for="id in verdict.evidence_utterance_ids" :key="id" type="button" class="text-button" @click="locate(id)"><span>{{ topicTime(sourceTime(id)) }}</span>{{ sourceText(id) }}</button>
                </div>
              </details>
            </template>
            <div v-if="snapshot.plan.provenance.visual_review" class="intent-search-meta"><span>模型请求已预留 <b>{{ snapshot.budget.text_calls_reserved }} / {{ snapshot.budget.max_text_calls }}</b></span></div>
            <IntentVisualReviewPanel v-if="snapshot.plan.provenance.visual_review" :key="snapshot.id"
              :review="snapshot.plan.provenance.visual_review" :request-id="snapshot.id"
              :comparison="snapshot.plan.provenance.visual_comparison"
              :active="mediaActive('review') && !pending" @locate="locateTime" />
            <EditJoinTimeline :key="`${snapshot.id}:${snapshot.revision}:${output.output_id}`" :parts="partsForPreview(output) ?? []"
              :filmstrip="!!playableCut && mediaActive('review')" :source-aspect="sourceAspect"
              :video-url="videoUrl" :disabled="!canPreviewSequence(output)" :active-join="activeJoin(output)" :can-adjust="canAdjustRange(output)"
              :position-ms="timelinePosition(output)" :show-frame="compactContext && timelineSeek?.outputId === output.output_id"
              :cursor-playing="auditionActive(cursorPreviewId(output))" @play-cursor="previewFromCursor(output)"
              :frame="timelineSeek?.outputId === output.output_id ? scrubFrame : null" @scrub="scrubTo(output, $event)"
              @adjust-boundary="(index, field, event) => openRangePicker(output, index, field, event)"
              @audition="previewJoin(output, $event)" @stop="stopSequencePreview()" @seek="locateTime" />
            <RoughCutNavigator v-if="compactContext && playableCut && cutEntries.length"
              :entries="cutEntries" :position="timelinePosition(output)" :disabled="!canPreviewSequence(output)"
              :editable="canAdjustRange(output)" :audition="sequenceState?.id || preparingSequence"
              :undoable="undoableIntro" @remove="removeIntro" @undo="undoIntroRemoval"
              @jump="scrubTo(output, $event.offset)" @context="previewContext"
              @adjust="(index, field, event) => openRangePicker(output, index, field, event)" />
            <details class="intent-reason-details" :open="!playableCut && output.status !== 'FOUND'">
              <summary>{{ snapshot.output_policy ? '剪辑要求与选段说明' : output.title.trim() !== goal(output) ? '完整要求与选段说明' : '选段说明' }}</summary>
              <p v-if="snapshot.output_policy || output.title.trim() !== goal(output)" class="intent-original">{{ snapshot.output_policy ? snapshot.instruction : goal(output) }}</p>
              <div v-if="snapshot.output_policy && snapshot.plan.constraints.exclude.length" class="intent-exclusion-requirements">
                <strong>方案识别的排除要求</strong>
                <ul><li v-for="item in snapshot.plan.constraints.exclude" :key="item">{{ item }}</li></ul>
              </div>
              <p v-if="!playableCut || output.status !== 'NEEDS_REVIEW'" class="intent-reason">{{ output.reason }}</p>
            </details>
            <details v-if="output.evidence_utterance_ids.length" class="intent-evidence"><summary>依据原句 {{ output.evidence_utterance_ids.length }} 条</summary><button v-for="id in output.evidence_utterance_ids" :key="id" @click="locate(id)"><span>{{ topicTime(sourceTime(id)) }}</span>{{ sourceText(id) }}</button></details>
            <details v-if="output.excluded.length" class="intent-excluded"><summary>已标记排除的原句 {{ output.excluded.length }} 条</summary><div v-for="(excluded, excludeIndex) in output.excluded" :key="excluded.utterance_id"><button class="text-button" @click="locate(excluded.utterance_id)">{{ topicTime(sourceTime(excluded.utterance_id)) }} {{ sourceText(excluded.utterance_id) }}</button><small>{{ excluded.reason }}</small><button class="text-button" :disabled="pending || manualReviewProtected" @click="unexclude(output, excludeIndex)">取消排除</button></div></details>
            <p v-else-if="snapshot.output_policy && snapshot.plan.constraints.exclude.length && output.parts.length" class="help">方案没有标记排除的原句。请核对保留区间是否符合排除要求。</p>
            <div v-if="confirmedTimelines.has(output.output_id)" class="intent-fine-delivery">
              <strong>已确认版本 r{{ snapshot.revision }}</strong>
              <div class="intent-edit-tools"><button class="secondary intent-edit-main" @click="openFineCut(output, $event)">人工精剪</button>
                <a class="secondary" :href="confirmedTimelines.get(output.output_id)" download>下载已确认时间线 (.otio)</a></div>
              <small>在工作台微调，或把时间线与原视频一起带入外部剪辑器。</small>
            </div>
            <div v-for="(part, partIndex) in output.parts" :key="partIndex" class="intent-part">
              <div class="intent-part-label"><b>保留第 {{ partIndex + 1 }} 段</b><div class="intent-part-actions"><button class="text-button" :disabled="!canPreviewSequence(output, partIndex)" :aria-label="`${sequenceSelected(output, partIndex) ? '停止预览' : '预览'}目标 ${index + 1} 第 ${partIndex + 1} 段`" @click="previewSequence(output, partIndex)">{{ sequenceSelected(output, partIndex) ? '停止本段' : '预览本段' }}</button><button class="text-button" :disabled="pending" @click="locate(part.start_utterance_id)">定位原视频 ↗</button></div></div>
              <div class="intent-boundaries"><button class="intent-boundary-button" :disabled="pending || manualReviewProtected || output.status === 'NOT_FOUND'" :aria-label="`调整目标 ${index + 1} 第 ${partIndex + 1} 段起始原句`" @click="openRangePicker(output, partIndex, 'start', $event)"><span>开始 <strong>{{ part.start_ms >= 0 ? topicTime(part.start_ms) : '未选择' }}</strong><small>调整 ↗</small></span><p>{{ part.start_utterance_id ? sourceText(part.start_utterance_id) : '选择要保留的第一句' }}</p></button><button class="intent-boundary-button" :disabled="pending || manualReviewProtected || output.status === 'NOT_FOUND'" :aria-label="`调整目标 ${index + 1} 第 ${partIndex + 1} 段结束原句`" @click="openRangePicker(output, partIndex, 'end', $event)"><span>结束 <strong>{{ part.end_ms >= 0 ? topicTime(part.end_ms) : '未选择' }}</strong><small>调整 ↗</small></span><p>{{ part.end_utterance_id ? sourceText(part.end_utterance_id) : '选择要保留的最后一句' }}</p></button></div>
              <button class="text-button intent-remove" :disabled="pending || manualReviewProtected" @click="removePart(output, partIndex)">移除此段</button>
              <IntentPartTranscript v-if="snapshot.output_policy" :key="JSON.stringify([snapshot.id, part.start_utterance_id, part.end_utterance_id])"
                :part="part" :utterances="snapshot.utterances" :disabled="pending || !mediaActive('review')"
                :can-edit="output.status === 'FOUND'" :edit-disabled="!canAdjustRange(output)" @seek="locateTime"
                @edit="(utteranceId, event) => openPaperCut(output, event, utteranceId)" />
            </div>
            <button v-if="output.status !== 'NOT_FOUND' && output.parts.length < 12" class="text-button" :disabled="pending || manualReviewProtected" @click="addPart(output)">＋ 增加保留区间</button>
            <label class="intent-title-label">成片标题<input v-model="output.title" maxlength="120" :disabled="pending || manualReviewProtected" :aria-label="`剪辑标题 ${index + 1}`"></label>
            <ProductReplacementPanel v-if="snapshot.plan?.component_candidates && output.status === 'FOUND'"
              :key="`${snapshot.id}:${snapshot.revision}:${snapshot.plan_hash}:${output.output_id}`"
              :snapshot="snapshot" :output="output" :active="mediaActive('review')"
              :disabled="pending || manualReviewProtected || saveNeedsCheck || planRevisionConflict || !!rangePickerTarget"
              @apply="useComponentChoice(output, $event)" @preview="useComponentChoice(output, $event, true)" @seek="locateTime($event)" />
            <ProductFrameRanking v-if="snapshot.video_id === props.videoId && snapshot.source.video_sha256 === props.videoHash && partsForPreview(output)"
              :snapshot="snapshot" :active="canPreviewSequence(output)"
              :candidates="output.parts.map((part, i) => ({ id: output.output_id + ':' + i, parts: [part], text: sourceText(part.start_utterance_id) }))"
              @seek="locateTime" />
          </article>
              </template>
            </div>
          </div>
          <p v-else class="intent-empty">{{ loading ? '正在读取剪辑请求…' : '先描述剪辑要求，或打开一条历史请求。' }}</p>
        </div>
        <div v-show="intentView === 'deliveries'" :id="`intent-page-${jobId}-deliveries`" class="intent-delivery-view" role="tabpanel" :aria-labelledby="`intent-view-${jobId}-deliveries`">
          <div class="intent-delivery-heading"><h3>成片与字幕 <span>{{ completedClips }} 个成片完成 · {{ batches.length }} 个批次</span></h3><p class="help">这里展示本次请求已经冻结的成片。修改新方案不会改变已有文件。</p><p v-if="dirty" class="intent-draft-hint">其他页面的未提交要求与方案修改仍保留；下载只包含已确认版本。</p></div>
          <section v-if="previewUrl" ref="previewSection" class="intent-preview" aria-label="剪辑成片预览"><div class="intent-subheading"><h3>成片预览</h3><button class="text-button" @click="exportPlayer?.pause(); previewUrl = ''">收起预览</button></div><video ref="exportPlayer" :key="previewUrl" :src="previewUrl" controls preload="metadata" playsinline class="intent-source" @play="guardPlayback"></video></section>
          <div v-if="batches.length" class="intent-exports">
            <article v-for="batch in deliveryBatches" :key="batch.id" class="intent-batch" :aria-label="`导出批次 · r${batch.approved_revision} · ${date(batch.created_at)}`">
              <div class="intent-batch-heading"><strong>{{ batch.approved_revision === snapshot?.revision ? '当前确认版本' : '确认版本' }} r{{ batch.approved_revision }}</strong>
                <span>{{ names[batch.status] ?? batch.status }} · {{ date(batch.created_at) }}</span>
              </div>
              <div v-for="clip in batch.clips" :key="clip.id" class="intent-export-clip">
                <strong>{{ clip.title ?? '剪辑视频' }}</strong><span>{{ names[clip.status] ?? clip.status }}</span>
                <FailureDiagnostic :diagnostic="clip.diagnostic" :error-code="clip.error_code" :attempt="clip.attempt" />
                <div class="actions">
                  <template v-if="clip.status === 'SUCCEEDED'">
                    <button class="text-button" @click="showExportPreview(clip.content_url ?? '')">预览成片</button>
                    <button class="text-button" :disabled="pending" @click="openCaptions(batch, clip)">校对字幕</button>
                    <a class="secondary intent-download" :href="clip.download_url ?? undefined" download target="_blank" rel="noopener">下载 MP4</a>
                  </template>
                  <a v-if="batch.clip_request_id === selectedId" class="text-button" :href="`/api/exports/${batch.id}/clips/${clip.id}/timeline.otio`" download>下载剪辑时间线 (.otio)</a>
                </div>
              </div>
              <details class="intent-batch-files"><summary>本批打包下载</summary>
                <VideoPackagePanel :batch="batch" :source-key="`${jobId}:${selectedId}`" :active="mediaActive('deliveries')" :busy="pending || !!captionEditor?.pending" />
                <div class="caption-batch-actions">
                  <button class="secondary" :disabled="!!packageBusyId || pending" @click="downloadBatchPackage(batch)">{{ packageBusyId === batch.id ? '正在核对字幕版本…' : '核对并准备素材包' }}</button>
                  <a v-if="packageUrls[batch.id]" class="text-button" :href="packageUrls[batch.id]" download target="_blank" rel="noopener">下载本批素材包</a>
                  <small>本批成片全部完成、字幕全部确认后，可打包 MP4 和字幕。</small>
                </div>
              </details>
            </article>
          </div>
          <div v-else class="intent-empty"><p>还没有生成成片。先核对并确认所选目标，再生成 MP4。</p><button class="secondary" @click="setView('review')">回到核对方案</button></div>
        </div>
      </div>
      <footer v-if="snapshot?.plan" v-show="intentView === 'review' || (intentView === 'deliveries' && fineCutOutput)" class="intent-save-row">
        <p v-if="validation" class="intent-validation" role="status">{{ validation }}</p>
        <p v-if="intentView === 'review' && overInitialDurationLimit !== null" class="intent-warning intent-duration-warning" role="status">当前区间比初稿时长上限长 {{ topicTime(overInitialDurationLimit) }}。确认前请核对成片要求。</p>
        <div class="intent-save-controls"><div class="intent-selection-summary">
          <strong v-if="singleCut && !selectedCount">{{ singleCut.status === 'NOT_FOUND' ? '缺少片段' : needsSingleReview ? '草稿待核对' : '草稿待选用' }}</strong>
          <strong v-else>已选 {{ selectedCount }} / {{ outputs.length }} 个目标<span v-if="selectedCount"> · {{ selectedDuration === null ? '时长待核对' : `合计 ${topicTime(selectedDuration)}` }}</span></strong>
          <small>{{ reviewHint }}</small>
        </div><div class="actions">
          <button v-if="!planDirty && hasUnsubmittedInput" class="text-button" :disabled="pending" @click="setView('compose')">处理剪辑要求</button>
          <select v-if="confirmedOutputs.length > 1" :value="fineCutOutput?.output_id" aria-label="选择要精剪的目标" @change="fineCutChoice = ($event.target as HTMLSelectElement).value">
            <option v-for="output in confirmedOutputs" :key="output.output_id" :value="output.output_id">{{ output.title || goal(output) }}</option>
          </select>
          <button v-if="fineCutOutput" class="secondary" @click="openFineCut(fineCutOutput, $event)">精剪所选目标</button>
          <button v-if="intentView === 'review' && singleCut?.status !== 'NOT_FOUND'" class="primary" :disabled="!primaryAction.enabled" @click="primaryAction.run">{{ primaryAction.label }}</button>
        </div></div>
      </footer>
    </div>
    <div v-if="historyOpen" class="intent-history-backdrop" aria-hidden="true" @click="closeHistory()"></div>
    <aside v-show="historyOpen" ref="historyPanel" :id="`intent-history-${jobId}`" class="intent-history" role="dialog" aria-modal="true" aria-label="剪辑请求列表" @keydown="historyKey">
      <div class="intent-subheading"><h3>历史请求</h3><button class="text-button" @click="closeHistory()">关闭历史请求</button></div>
      <p class="help">第 {{ history.pageNumber }} 页 · 本页 {{ history.items.length }} 条<template v-if="history.activeCount !== null"> · 本视频处理中 {{ history.activeCount }} 项</template></p>
      <p v-if="historyLoading" class="help" role="status">正在读取历史，当前方案与草稿保留…</p><p v-else-if="history.loaded && !history.items.length" class="help">本页没有剪辑请求。</p>
      <p v-if="history.protocol === 'legacy'" class="intent-history-hint">兼容列表最多读取最近 100 条，已知处理中 {{ history.legacyKnownActiveCount }} 项；不代表全量历史，分页不改变当前方案。</p>
      <p v-if="history.upgradeAvailable" class="intent-history-hint">轻量分页已可用。当前旧页保持不变，点击“回到最新”切换。</p>
      <p v-if="history.unsupportedOldPage" class="intent-history-hint">当前服务未提供这页的分页接口，旧页仍保留。可回到最新读取兼容列表。</p>
      <p v-if="selectedId && !history.items.some(item => item.id === selectedId)" class="intent-history-hint">当前请求 #{{ selectedId.slice(0, 8) }} 不在本页，当前方案和本页草稿保持不变。</p>
      <div class="intent-request-list"><button v-for="request in history.items" :key="request.id" class="intent-request" :class="{ selected: selectedId === request.id }" :aria-pressed="selectedId === request.id" :disabled="pending" @click="selectRequest(request.id)"><strong>{{ request.instruction }}</strong><span>{{ names[request.status] }} · {{ date(request.created_at) }}</span><span>r{{ request.revision }} · {{ request.source_mode === 'ANSWER_CITATIONS' ? '所选原句剪辑' : '文字要求' }} · 请求预留 {{ request.budget.text_calls_reserved }} / {{ request.budget.max_text_calls }}</span></button></div>
      <div class="intent-history-pagination" role="group" aria-label="历史分页"><button class="secondary" :disabled="pending || historyLoading || !history.canNewer" @click="navigateHistory('newer')">较新一页</button><button class="secondary" :disabled="pending || historyLoading || !history.canOlder" @click="navigateHistory('older')">更早一页</button><button class="text-button" :disabled="pending || historyLoading" @click="navigateHistory('latest')">回到最新</button></div>
    </aside>
    <CaptionPanel v-if="captionTarget" :key="`${captionTarget.exportId}:${captionTarget.clipId}`" ref="captionEditor" :export-id="captionTarget.exportId" :clip-id="captionTarget.clipId" :content-url="captionTarget.contentUrl" :active="props.active !== false && intentView === 'deliveries' && !historyOpen" @close="captionTarget = null" />
    <FineCutEditor v-if="fineCutTarget" :key="fineCutTarget.projectKey" :parts="fineCutTarget.parts" :owner="fineCutTarget.owner"
      :video-url="fineCutTarget.videoUrl" :timeline-url="fineCutTarget.timelineUrl" :project-key="fineCutTarget.projectKey" :title="fineCutTarget.title"
      :active="props.active !== false && intentView === fineCutTarget.view && !historyOpen" @close="closeFineCut()" />
    <PaperCutEditor v-if="rangePickerTarget?.paperCut && rangePickerTarget.planHash" :key="`paper-${rangePickerTarget.token}`" ref="rangePickerEditor"
      :context="{ requestId: rangePickerTarget.requestId, revision: rangePickerTarget.snapshotRevision, planHash: rangePickerTarget.planHash, outputId: rangePickerTarget.outputId }"
      :source="rangePickerTarget.paperCut" :title="rangePickerTarget.output.title" :goal="goal(rangePickerTarget.output)" :token="rangePickerTarget.token"
      :initial-utterance-id="rangePickerTarget.initialUtteranceId"
      :existing-exclusions="rangePickerTarget.output.excluded.length"
      :video-url="rangePickerTarget.videoUrl" :active="props.active !== false && intentView === 'review' && !historyOpen"
      :stale="rangePickerStale || saveNeedsCheck || planRevisionConflict || pending || manualReviewProtected" @close="rangePickerCloseHandler" @apply="applyPaperCut" />
    <TranscriptRangePicker v-else-if="rangePickerTarget" :key="rangePickerTarget.token" ref="rangePickerEditor" :video-url="rangePickerTarget.videoUrl" :output="rangePickerTarget.output" :part-index="rangePickerTarget.partIndex" :protected-ids="snapshot?.source_answer?.utterance_ids" :utterances="rangePickerTarget.utterances" :duration-ms="rangePickerTarget.durationMs" :initial-field="rangePickerTarget.initialField" :initial-time-ms="rangePickerTarget.initialTimeMs" :active="props.active !== false && intentView === 'review' && !historyOpen" :stale="rangePickerStale" @close="rangePickerCloseHandler" @apply="rangePickerApplyHandler" />
    <IntentManualReviewPanel v-if="snapshot?.plan" :key="snapshot.id" ref="manualReviewEditor" :snapshot="snapshot" :video-url="videoUrl" :active="props.active !== false && intentView === 'review' && !historyOpen" :blocked="manualReviewBlocked" @snapshot="adoptManualReview" @saved="notice = $event" />
  </section>
</template>

<style scoped src="./intent-workspace.css"></style>
