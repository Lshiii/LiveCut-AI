import { parseTextProgress, type TextProgress } from './textProgress.ts'
import { parseDiagnostic, type StageDiagnostic } from './diagnostics.ts'
import type { ExportJob } from './api.ts'
import { validComponentCache, type MontageComponent } from './componentCandidates.ts'
import { parseAnswerClipSource, sameAnswerClipSource, type AnswerClipSource } from './answerClip.ts'
import { effectiveIntentSelection, manualReviewCanonical, manualReviewVerified, parseIntentManualReview, type IntentManualReview } from './intentManualReview.ts'
import { MAX_VISUAL_REVIEW_MS, parseIntentVisualComparison, parseIntentVisualReview, type IntentVisualComparison, type IntentVisualReview } from './intentVisualReview.ts'

export interface IntentUtterance { utterance_id: string; start_ms: number; end_ms: number; text: string }
export function intentDeliveryOrder<T extends Pick<ExportJob, 'approved_revision' | 'created_at' | 'id'>>(batches: readonly T[]): T[] {
  return [...batches].sort((a, b) => b.approved_revision - a.approved_revision || Date.parse(b.created_at) - Date.parse(a.created_at)
    || (b.created_at.match(/\.(\d+)/)?.[1] ?? '').padEnd(9, '0').localeCompare((a.created_at.match(/\.(\d+)/)?.[1] ?? '').padEnd(9, '0'))
    || b.id.localeCompare(a.id))
}
export interface IntentPart { start_utterance_id: string; end_utterance_id: string; start_ms: number; end_ms: number }
export interface IntentOutput {
  output_id: string; goal_id: string; title: string
  status: 'FOUND' | 'NOT_FOUND' | 'NEEDS_REVIEW'; reason: string; enabled: boolean
  parts: IntentPart[]; excluded: { utterance_id: string; reason: string }[]; evidence_utterance_ids: string[]
}
export const INDEPENDENT_REVIEW = 'independent_v1'
export const MIN_INDEPENDENT_REVIEW_CALLS = 3
export type IntentReviewMode = typeof INDEPENDENT_REVIEW
export const WHOLE_VIDEO_ROUGH_CUT = 'whole_video_rough_cut_v1'
export const WHOLE_VIDEO_VISUAL_ROUGH_CUT = 'whole_video_visual_rough_cut_v1'
export const MIN_WHOLE_VIDEO_ROUGH_CUT_CALLS = 2
export const MIN_VISUAL_ROUGH_CUT_CALLS = 3
export type IntentOutputPolicy = typeof WHOLE_VIDEO_ROUGH_CUT | typeof WHOLE_VIDEO_VISUAL_ROUGH_CUT
export function isIntentOutputPolicy(value: unknown): value is IntentOutputPolicy {
  return value === WHOLE_VIDEO_ROUGH_CUT || value === WHOLE_VIDEO_VISUAL_ROUGH_CUT
}
export function roughCutMinCalls(policy: IntentOutputPolicy): number {
  return policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT ? MIN_VISUAL_ROUGH_CUT_CALLS : MIN_WHOLE_VIDEO_ROUGH_CUT_CALLS
}
export interface IntentReviewVerdict {
  output_id: string
  status: 'SUPPORTED' | 'DISPUTED' | 'UNCHECKED'
  reason: string
  evidence_utterance_ids: string[]
}
export interface IntentIndependentReview { model_id: string; verdicts: IntentReviewVerdict[] }
export interface IntentPlan {
  component_candidates?: MontageComponent[]
  schema_version: '1.0'; request_id: string; job_id: string; video_id: string
  source_hash: string; transcript_hash: string; duration_ms: number; instruction: string
  goals: { goal_id: string; description: string }[]
  constraints: { keep_explanation_complete: boolean; exclude: string[]; max_duration_ms?: number }
  outputs: IntentOutput[]
  provenance: { text_model_id: string; prompt_version: string; retrieval_mode: string; index_hash: string;
    independent_review?: IntentIndependentReview; visual_review?: IntentVisualReview; visual_comparison?: IntentVisualComparison }
}
export interface IntentSnapshot {
  id: string; job_id: string; video_id: string; instruction: string
  resumed_from_request_id?: string
  review_mode?: IntentReviewMode
  output_policy?: IntentOutputPolicy
  status: 'QUEUED' | 'RUNNING' | 'PLAN_READY' | 'FAILED' | 'CANCELLED'; state_version: number
  created_at: string; updated_at: string
  budget: { max_text_calls: number; text_calls_reserved: number }
  stage: { id: string; stage_type: string; status: string; attempt: number; error_code: string | null; diagnostic?: StageDiagnostic; text_progress?: TextProgress }
  source: { video_sha256: string; transcript_hash: string; duration_ms: number }
  source_answer?: AnswerClipSource | null
  manual_review?: IntentManualReview | null
  revision: number; plan_hash: string | null; confirmed_revisions: number[]
  plan: IntentPlan | null; utterances: IntentUtterance[]
}
export class IntentResponseError extends Error { constructor() { super('INVALID_CLIP_RESPONSE') } }
type Row = Record<string, unknown>
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i
const identifier = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/
const hash = /^[a-f0-9]{64}$/
const stageStates = new Set(['READY', 'BLOCKED', 'RUNNING', 'RETRY_WAIT', 'SUCCEEDED', 'FAILED', 'CANCELLED', 'SKIPPED'])
const transcriptRoughCutPrompts = new Set(['rough-cut-clips-v1', 'rough-cut-clips-v2', 'rough-cut-clips-v3', 'rough-cut-clips-v4', 'rough-cut-clips-v5', 'rough-cut-clips-v6', 'rough-cut-clips-v7', 'rough-cut-clips-v8'])
const visualRoughCutPrompts = new Set(['rough-cut-visual-v1', 'rough-cut-visual-v2'])
const ordinaryPrompts = new Set(['intent-clips-v1', 'montage-clips-v1'])
function row(value: unknown): value is Row { return value !== null && typeof value === 'object' && !Array.isArray(value) }
function integer(value: unknown, min = 0): value is number { return Number.isSafeInteger(value) && (value as number) >= min }
function text(value: unknown, max: number, empty = false): value is string { return typeof value === 'string' && (empty || !!value.trim()) && [...value].length <= max }
function id(value: unknown): value is string { return typeof value === 'string' && identifier.test(value) }
function digest(value: unknown): value is string { return typeof value === 'string' && hash.test(value) }
function date(value: unknown): value is string { return typeof value === 'string' && Number.isFinite(Date.parse(value)) }
function invalid(): never { throw new IntentResponseError() }

export function supportsIndependentReview(value: unknown): boolean {
  return row(value) && Object.keys(value).length === 2
    && value.independent_review_supported === true && value.worker_protocol === 9
}

export function supportsWholeVideoRoughCut(value: unknown): boolean {
  return row(value) && Object.keys(value).length === 2
    && value.whole_video_rough_cut_supported === true && value.worker_protocol === 10
}

export function supportsVisualRoughCut(value: unknown, recoverExisting = false): boolean {
  return row(value) && Object.keys(value).length === 2
    && Object.hasOwn(value, 'visual_rough_cut_supported') && Object.hasOwn(value, 'worker_protocol')
    && (value.visual_rough_cut_supported === true || recoverExisting && value.visual_rough_cut_supported === false)
    && value.worker_protocol === 11
}

function validIndependentReview(report: unknown, plan: IntentPlan, utterances: IntentUtterance[], automatic: boolean): boolean {
  if (!row(report) || Object.keys(report).length !== 2 || !id(report.model_id) || plan.component_candidates !== undefined
    || report.model_id.toLowerCase() === plan.provenance.text_model_id.toLowerCase() || !Array.isArray(report.verdicts)
    || report.verdicts.length !== plan.outputs.length) return false
  const candidates = new Map(plan.outputs.map(output => [output.output_id, output]))
  const sourceOrder = new Map(utterances.map((utterance, index) => [utterance.utterance_id, index]))
  for (const value of report.verdicts) {
    if (!row(value) || Object.keys(value).length !== 4 || !id(value.output_id)
      || typeof value.reason !== 'string' || !value.reason.trim() || value.reason.length > 1000
      || !Array.isArray(value.evidence_utterance_ids) || value.evidence_utterance_ids.length > 12) return false
    const output = candidates.get(value.output_id)
    if (!output || (output.status === 'FOUND' && value.status !== 'SUPPORTED')
      || (value.status === 'SUPPORTED' && output.status === 'NOT_FOUND')) return false
    if (value.status === 'SUPPORTED' || value.status === 'DISPUTED') {
      if (!value.evidence_utterance_ids.length) return false
    } else if (value.status !== 'UNCHECKED' || value.evidence_utterance_ids.length) return false
    let previous = -1
    for (const evidence of value.evidence_utterance_ids) {
      const index = typeof evidence === 'string' ? sourceOrder.get(evidence) : undefined
      if (index === undefined || index <= previous || (automatic && value.status === 'SUPPORTED' && !output.parts.some(part =>
        index >= sourceOrder.get(part.start_utterance_id)! && index <= sourceOrder.get(part.end_utterance_id)!))) return false
      previous = index
    }
    candidates.delete(value.output_id)
  }
  return true
}

/** Evidence is mapped from source order, never by lexicographic ID order. */
export function intentPartIds(part: IntentPart, utterances: IntentUtterance[]): string[] {
  const first = utterances.findIndex(value => value.utterance_id === part.start_utterance_id)
  const last = utterances.findIndex(value => value.utterance_id === part.end_utterance_id)
  return first >= 0 && last >= first ? utterances.slice(first, last + 1).map(value => value.utterance_id) : []
}
export function intentOutputValidation(outputs: IntentOutput[], utterances: IntentUtterance[], duration: number,
  goals?: IntentPlan['goals'], sourceAnswer?: AnswerClipSource | null): string {
  if (!outputs.length || outputs.length > 6) return '方案应包含 1～6 个剪辑目标。'
  if (sourceAnswer && outputs.length !== 1) return '所选原句共同组成一个剪辑目标，不能拆成多个目标。'
  const outputIds = new Set<string>(), goalIds = new Set<string>()
  const source = new Map(utterances.map((value, index) => [value.utterance_id, { value, index }]))
  for (const output of outputs) {
    if (!id(output.output_id) || outputIds.has(output.output_id) || !id(output.goal_id) || goalIds.has(output.goal_id)) return '目标标识重复或无效，请重新读取方案。'
    outputIds.add(output.output_id); goalIds.add(output.goal_id)
    if (!text(output.title, 120) || !text(output.reason, 1000)) return '每个目标需填写标题（最多 120 字），说明最多 1000 字。'
    if (!['FOUND', 'NOT_FOUND', 'NEEDS_REVIEW'].includes(output.status) || typeof output.enabled !== 'boolean'
      || (output.enabled && output.status !== 'FOUND')) return '只有已找到证据的目标可以勾选导出。'
    if (!Array.isArray(output.parts) || output.parts.length > 12 || !Array.isArray(output.excluded) || output.excluded.length > 100 || !Array.isArray(output.evidence_utterance_ids) || output.evidence_utterance_ids.length > 200) return '片段或证据格式无效。'
    if ((output.status === 'FOUND' && (!output.parts.length || !output.evidence_utterance_ids.length))
      || (output.status === 'NOT_FOUND' && output.parts.length)) return '已找到的目标需保留片段和证据；未找到目标不能含有成片区间。'
    const kept = new Set<string>(); let previous = -1
    for (const part of output.parts) {
      const start = source.get(part.start_utterance_id), end = source.get(part.end_utterance_id)
      if (!start || !end || start.index > end.index || start.index <= previous) return '请选择有效且按原视频顺序排列、不重复的起止语句。'
      if (!integer(part.start_ms) || !integer(part.end_ms, part.start_ms + 1) || part.end_ms > duration
        || part.start_ms !== start.value.start_ms || part.end_ms !== end.value.end_ms) return '时间须对应所选原句，请重新选择起止语句。'
      previous = end.index
      for (const value of utterances.slice(start.index, end.index + 1)) kept.add(value.utterance_id)
    }
    if (new Set(output.evidence_utterance_ids).size !== output.evidence_utterance_ids.length
      || output.evidence_utterance_ids.some((value, index, all) => !id(value) || !kept.has(value) || (index > 0 && source.get(value)!.index <= source.get(all[index - 1]!)!.index))) return '证据语句必须按顺序包含在保留片段中，且不能重复。'
    const excluded = new Set<string>()
    for (const value of output.excluded) {
      if (!id(value.utterance_id) || !source.has(value.utterance_id) || excluded.has(value.utterance_id)
        || !text(value.reason, 300) || kept.has(value.utterance_id)) return '排除语句不能同时出现在保留片段中；如需保留，请先取消排除。'
      excluded.add(value.utterance_id)
    }
    if (sourceAnswer && output.parts.length && sourceAnswer.utterance_ids.some(id => !kept.has(id))) return '候选区间必须完整保留所有锚定原句；可扩展前后解释，不能删去所选句。'
    if (sourceAnswer && sourceAnswer.utterance_ids.some(id => excluded.has(id))) return '锚定原句不能被排除。'
  }
  if (goals && (goals.length !== outputs.length || goals.some(goal => !goalIds.has(goal.goal_id)))) return '每个需求目标都应有对应结果，包括未找到的目标。'
  return ''
}

export function parseIntentSnapshot(raw: unknown, jobId: string, requestId?: string): IntentSnapshot {
  if (!row(raw) || typeof raw.id !== 'string' || !uuid.test(raw.id) || (requestId !== undefined && raw.id !== requestId)
    || raw.job_id !== jobId || !uuid.test(jobId) || typeof raw.video_id !== 'string' || !uuid.test(raw.video_id)
    || !text(raw.instruction, 2000) || !['QUEUED', 'RUNNING', 'PLAN_READY', 'FAILED', 'CANCELLED'].includes(raw.status as string)
    || !integer(raw.state_version) || !date(raw.created_at) || !date(raw.updated_at)
    || !row(raw.budget) || !integer(raw.budget.max_text_calls, 1) || !integer(raw.budget.text_calls_reserved)
    || raw.budget.text_calls_reserved > raw.budget.max_text_calls
    || (raw.review_mode !== undefined && (raw.review_mode !== INDEPENDENT_REVIEW || raw.budget.max_text_calls < MIN_INDEPENDENT_REVIEW_CALLS))
    || (raw.output_policy != null && (!isIntentOutputPolicy(raw.output_policy) || raw.review_mode
      || raw.budget.max_text_calls < roughCutMinCalls(raw.output_policy)))
    || !row(raw.stage) || typeof raw.stage.id !== 'string' || !uuid.test(raw.stage.id)
    || !['SEGMENT', 'ANCHOR_CLIP', 'VISUAL_ROUGH_CUT'].includes(raw.stage.stage_type as string)
    || !stageStates.has(raw.stage.status as string) || !integer(raw.stage.attempt)
    || !(raw.stage.error_code === null || (typeof raw.stage.error_code === 'string' && /^[A-Z][A-Z0-9_]{0,79}$/.test(raw.stage.error_code)))
    || !row(raw.source) || !digest(raw.source.video_sha256) || !digest(raw.source.transcript_hash) || !integer(raw.source.duration_ms, 1)
    || !integer(raw.revision) || !(raw.plan_hash === null || digest(raw.plan_hash))
    || !Array.isArray(raw.confirmed_revisions) || raw.confirmed_revisions.some(value => !integer(value) || value > (raw.revision as number))
    || new Set(raw.confirmed_revisions).size !== raw.confirmed_revisions.length || !Array.isArray(raw.utterances)
    || !(raw.resumed_from_request_id === undefined || raw.resumed_from_request_id === null
      || (typeof raw.resumed_from_request_id === 'string' && uuid.test(raw.resumed_from_request_id) && raw.resumed_from_request_id !== raw.id))) invalid()
  let sourceAnswer: AnswerClipSource | null = null
  try { if (raw.source_answer !== undefined && raw.source_answer !== null) sourceAnswer = parseAnswerClipSource(raw.source_answer, jobId, raw.video_id, raw.source as unknown as { video_sha256: string; transcript_hash: string; duration_ms: number }) }
  catch { invalid() }
  const wholeVideo = isIntentOutputPolicy(raw.output_policy)
  const visualRoughCut = raw.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT
  if ((raw.stage.stage_type === 'ANCHOR_CLIP') !== !!sourceAnswer || (sourceAnswer && (raw.review_mode || wholeVideo))
    || (raw.stage.stage_type === 'VISUAL_ROUGH_CUT') !== visualRoughCut) invalid()
  const ids = new Set<string>(); let end = 0
  for (const value of raw.utterances) {
    if (!row(value) || !id(value.utterance_id) || ids.has(value.utterance_id) || !text(value.text, 20000)
      || !integer(value.start_ms) || !integer(value.end_ms, value.start_ms + 1) || value.start_ms < end || value.end_ms > raw.source.duration_ms) invalid()
    ids.add(value.utterance_id); end = value.end_ms
  }
  if (sourceAnswer && raw.utterances.length) {
    const byId = new Map((raw.utterances as unknown as IntentUtterance[]).map((value, index) => [value.utterance_id, { value, index }]))
    let prior = -1, units = 0
    for (const id of sourceAnswer.context_utterance_ids) {
      const item = byId.get(id)
      if (!item || item.index <= prior) invalid()
      prior = item.index; units += item.value.text.length
    }
    if (units > 12000 || sourceAnswer.citations.some(citation => { const item = byId.get(citation.utterance_id)?.value; return !item || item.text !== citation.text || item.start_ms !== citation.start_ms || item.end_ms !== citation.end_ms })) invalid()
  }
  if (raw.plan === null) {
    if (raw.status === 'PLAN_READY' || raw.plan_hash !== null || raw.revision !== 0 || raw.confirmed_revisions.length) invalid()
  } else {
    const plan = raw.plan
    if (!row(plan) || plan.schema_version !== '1.0' || plan.request_id !== raw.id || plan.job_id !== jobId || plan.video_id !== raw.video_id
      || plan.source_hash !== raw.source.video_sha256 || plan.transcript_hash !== raw.source.transcript_hash
      || plan.duration_ms !== raw.source.duration_ms || plan.instruction !== raw.instruction || raw.plan_hash === null
      || !Array.isArray(plan.goals) || !plan.goals.length || plan.goals.length > 6
      || !row(plan.constraints) || typeof plan.constraints.keep_explanation_complete !== 'boolean'
      || !Array.isArray(plan.constraints.exclude) || plan.constraints.exclude.length > 8 || new Set(plan.constraints.exclude).size !== plan.constraints.exclude.length || plan.constraints.exclude.some(value => !text(value, 120))
      || (plan.constraints.max_duration_ms !== undefined && (!wholeVideo || !integer(plan.constraints.max_duration_ms, 1) || plan.constraints.max_duration_ms > 1800000))
      || !row(plan.provenance) || !text(plan.provenance.text_model_id, 200) || !text(plan.provenance.prompt_version, 200)
      || (sourceAnswer ? plan.provenance.prompt_version !== (sourceAnswer.schema_version === '1.1' ? 'anchor-clips-v2' : 'anchor-clips-v1') || plan.provenance.retrieval_mode !== 'anchor_context'
        : !(visualRoughCut ? visualRoughCutPrompts : wholeVideo ? transcriptRoughCutPrompts : ordinaryPrompts).has(plan.provenance.prompt_version)
          || !['bm25', 'bm25_dense_rrf'].includes(plan.provenance.retrieval_mode as string))
      || ((wholeVideo || plan.provenance.prompt_version === 'montage-clips-v1') && plan.goals.length !== 1)
      || !digest(plan.provenance.index_hash) || !Array.isArray(plan.outputs)) invalid()
    const goals = new Set<string>()
    for (const goal of plan.goals) {
      if (!row(goal) || !id(goal.goal_id) || goal.goal_id.length > 64 || goals.has(goal.goal_id) || !text(goal.description, 300)) invalid()
      goals.add(goal.goal_id)
    }
    for (const output of plan.outputs) {
      if (!row(output) || !Array.isArray(output.parts) || output.parts.some(value => !row(value)) || !Array.isArray(output.excluded) || output.excluded.some(value => !row(value))) invalid()
    }
    const outputs = plan.outputs as unknown as IntentOutput[], utterances = raw.utterances as unknown as IntentUtterance[]
    if (intentOutputValidation(outputs, utterances, raw.source.duration_ms, plan.goals as IntentPlan['goals'], sourceAnswer)) invalid()
    const cap = plan.constraints.max_duration_ms
    if (wholeVideo && raw.revision === 0 && typeof cap === 'number'
      && outputs[0]!.parts.reduce((duration, part) => duration + part.end_ms - part.start_ms, 0) > cap) invalid()
    if (visualRoughCut) {
      let review: IntentVisualReview, comparison: IntentVisualComparison | undefined
      try {
        if (Object.hasOwn(plan.provenance, 'visual_comparison')) {
          comparison = parseIntentVisualComparison(plan.provenance.visual_comparison, plan.provenance.visual_review, raw.source.duration_ms)
          review = comparison.selected === 'ALTERNATIVE' ? comparison.alternative : comparison.primary
        } else review = parseIntentVisualReview(plan.provenance.visual_review, raw.source.duration_ms)
      } catch { invalid() }
      for (const observation of comparison ? [comparison.primary, comparison.alternative] : [review]) {
        if (!observation.candidate) continue
        const { start_ms, end_ms } = observation.candidate
        if (utterances.some(value => value.start_ms === start_ms) && utterances.some(value => value.end_ms === end_ms)) continue
        if (comparison || !utterances.some(value => value.end_ms - value.start_ms > MAX_VISUAL_REVIEW_MS
          && value.start_ms <= start_ms && end_ms <= value.end_ms)) invalid()
        // Later edits keep the initial report even if its inspected material was trimmed away.
        if (raw.revision === 0 && observation.frames.length
          && !outputs[0]!.parts.some(part => part.start_ms <= start_ms && end_ms <= part.end_ms)) invalid()
      }
      if (raw.revision === 0 && outputs[0]!.status === 'FOUND'
        && ['MISMATCH', 'INSUFFICIENT', 'UNAVAILABLE'].includes(review.status)) invalid()
    } else if (plan.provenance.visual_review !== undefined || Object.hasOwn(plan.provenance, 'visual_comparison')) invalid()
    if (raw.review_mode === INDEPENDENT_REVIEW
      ? !validIndependentReview(plan.provenance.independent_review, plan as unknown as IntentPlan, utterances, raw.revision === 0)
      : plan.provenance.independent_review !== undefined) invalid()
    if (!validComponentCache(plan as unknown as IntentPlan, utterances, raw.revision === 0)) invalid()
  }
  const { text_progress: rawProgress, diagnostic: rawDiagnostic, ...stage } = raw.stage
  const progress = parseTextProgress(rawProgress)
  const diagnostic = parseDiagnostic(rawDiagnostic, raw.stage.attempt, raw.stage.error_code as string | null)
  const { resumed_from_request_id: resumedFrom, output_policy: outputPolicy, ...value } = raw
  let manualReview: IntentManualReview | null = null
  try { if (raw.manual_review !== undefined && raw.manual_review !== null) manualReview = parseIntentManualReview(raw.manual_review, raw as unknown as IntentSnapshot, raw as unknown as IntentSnapshot) }
  catch { invalid() }
  if (Object.hasOwn(raw, 'manual_review') && raw.manual_review === undefined || manualReview && raw.status !== 'PLAN_READY') invalid()
  return { ...value, source_answer: sourceAnswer, ...(Object.hasOwn(raw, 'manual_review') ? { manual_review: manualReview } : {}), ...(typeof resumedFrom === 'string' ? { resumed_from_request_id: resumedFrom } : {}),
    ...(isIntentOutputPolicy(outputPolicy) ? { output_policy: outputPolicy } : {}),
    stage: { ...stage, ...(progress ? { text_progress: progress } : {}), ...(diagnostic ? { diagnostic } : {}) } } as unknown as IntentSnapshot
}

/** A continued request has new accounting, but exactly the same frozen media and instruction. */
export function parseResumedIntentSnapshot(raw: unknown, source: IntentSnapshot, maxTextCalls: number): IntentSnapshot {
  const value = parseIntentSnapshot(raw, source.job_id)
  if (value.id === source.id || value.resumed_from_request_id !== source.id || value.video_id !== source.video_id
    || value.instruction !== source.instruction || value.source.video_sha256 !== source.source.video_sha256
    || value.source.transcript_hash !== source.source.transcript_hash || value.source.duration_ms !== source.source.duration_ms
    || value.budget.max_text_calls !== maxTextCalls || value.review_mode !== source.review_mode || value.output_policy !== source.output_policy
    || !sameAnswerClipSource(value.source_answer, source.source_answer)) invalid()
  return value
}

export interface IntentResumeReceipt { input: string; key: string }
export function intentResumeReceipt(saved: unknown, requestId: string, maxTextCalls: number, newKey: () => string): IntentResumeReceipt {
  if (!uuid.test(requestId) || !integer(maxTextCalls, 1) || maxTextCalls > 24) invalid()
  const input = JSON.stringify({ request_id: requestId, max_text_calls: maxTextCalls })
  if (row(saved) && saved.input === input && typeof saved.key === 'string' && uuid.test(saved.key)) return { input, key: saved.key }
  const key = newKey()
  if (!uuid.test(key)) invalid()
  return { input, key }
}

export function intentCanCancel(snapshot: IntentSnapshot | null, unsavedPlan: boolean, pending: boolean): boolean {
  return !!snapshot && ['QUEUED', 'RUNNING'].includes(snapshot.status) && !unsavedPlan && !pending
}
export function intentCanResume(snapshot: IntentSnapshot | null, unsavedInput: boolean, pending: boolean): boolean {
  return !!snapshot && ['FAILED', 'CANCELLED'].includes(snapshot.status) && !unsavedInput && !pending
}

export function newestIntentSnapshot(known: IntentSnapshot | null | undefined, incoming: IntentSnapshot): IntentSnapshot {
  if (!known || known.id !== incoming.id) return incoming
  if (known.job_id !== incoming.job_id || known.video_id !== incoming.video_id || known.instruction !== incoming.instruction
    || known.resumed_from_request_id !== incoming.resumed_from_request_id || known.review_mode !== incoming.review_mode || known.source.duration_ms !== incoming.source.duration_ms
    || known.output_policy !== incoming.output_policy
    || known.source.video_sha256 !== incoming.source.video_sha256 || known.source.transcript_hash !== incoming.source.transcript_hash
    || !sameAnswerClipSource(known.source_answer, incoming.source_answer)) invalid()
  if (incoming.state_version < known.state_version || incoming.revision < known.revision
    || (incoming.state_version === known.state_version && incoming.status !== known.status)
    || known.confirmed_revisions.some(value => !incoming.confirmed_revisions.includes(value))) return known
  if (known.plan && incoming.output_policy
    && (!incoming.plan || known.plan.constraints.max_duration_ms !== incoming.plan.constraints.max_duration_ms)) invalid()
  if (known.plan && incoming.plan && known.plan.provenance.prompt_version !== incoming.plan.provenance.prompt_version) invalid()
  if (known.plan && incoming.output_policy === WHOLE_VIDEO_VISUAL_ROUGH_CUT
    && (manualReviewCanonical(known.plan.provenance.visual_review) !== manualReviewCanonical(incoming.plan?.provenance.visual_review)
      || manualReviewCanonical(known.plan.provenance.visual_comparison) !== manualReviewCanonical(incoming.plan?.provenance.visual_comparison))) invalid()
  const knownReview = known.plan?.provenance.independent_review, incomingReview = incoming.plan?.provenance.independent_review
  if (knownReview && (!incomingReview || knownReview.model_id !== incomingReview.model_id
    || knownReview.verdicts.length !== incomingReview.verdicts.length || knownReview.verdicts.some((verdict, index) => {
      const candidate = incomingReview.verdicts[index]!
      return verdict.output_id !== candidate.output_id || verdict.status !== candidate.status || verdict.reason !== candidate.reason
        || verdict.evidence_utterance_ids.length !== candidate.evidence_utterance_ids.length
        || verdict.evidence_utterance_ids.some((id, index) => id !== candidate.evidence_utterance_ids[index])
    }))) invalid()
  if (incoming.revision === known.revision) {
    // Both the pending request and the first published plan have revision zero.
    if (incoming.plan_hash !== known.plan_hash) {
      const firstPublication = known.revision === 0 && known.plan === null && known.plan_hash === null
        && (known.status === 'QUEUED' || known.status === 'RUNNING') && incoming.status === 'PLAN_READY'
        && incoming.plan !== null && incoming.plan_hash !== null && incoming.state_version > known.state_version
      if (!firstPublication) invalid()
    }
    // A late/old backend response must never erase or replace an observed immutable proof.
    if (known.manual_review && manualReviewCanonical(incoming.manual_review ?? null) !== manualReviewCanonical(known.manual_review)) return known
    if (Object.hasOwn(known, 'manual_review') && known.manual_review === null && incoming.manual_review) invalid()
  }
  return incoming
}
export function intentPayload(outputs: IntentOutput[]): { outputs: IntentOutput[] } {
  return { outputs: outputs.map(value => ({ output_id: value.output_id, goal_id: value.goal_id, title: value.title,
    status: value.status, reason: value.reason, enabled: value.enabled,
    parts: value.parts.map(part => ({ start_utterance_id: part.start_utterance_id, end_utterance_id: part.end_utterance_id,
      start_ms: part.start_ms, end_ms: part.end_ms })),
    excluded: value.excluded.map(item => ({ utterance_id: item.utterance_id, reason: item.reason })),
    evidence_utterance_ids: [...value.evidence_utterance_ids] })) }
}
export function intentCanConfirm(snapshot: IntentSnapshot | null, outputs: IntentOutput[], dirty: boolean, pending: boolean): boolean {
  return !!snapshot?.plan && snapshot.status === 'PLAN_READY' && !dirty && !pending
    && !intentOutputValidation(outputs, snapshot.utterances, snapshot.source.duration_ms, snapshot.plan.goals, snapshot.source_answer)
    && (!snapshot.manual_review || manualReviewVerified(snapshot) && manualReviewCanonical(outputs) === manualReviewCanonical(snapshot.plan.outputs))
    && effectiveIntentSelection(snapshot, outputs).length > 0
}
export function intentCanExport(snapshot: IntentSnapshot | null, dirty: boolean, pending: boolean): boolean {
  return !!snapshot?.plan && !dirty && !pending && snapshot.plan_hash !== null
    && snapshot.confirmed_revisions.includes(snapshot.revision) && (!snapshot.manual_review || manualReviewVerified(snapshot))
    && effectiveIntentSelection(snapshot, snapshot.plan.outputs).length > 0
}
export function editIntentBoundary(output: IntentOutput, index: number, field: 'start_utterance_id' | 'end_utterance_id', value: string, utterances: IntentUtterance[]) {
  const part = output.parts[index]
  if (!part) return
  part[field] = value
  part.start_ms = utterances.find(row => row.utterance_id === part.start_utterance_id)?.start_ms ?? -1
  part.end_ms = utterances.find(row => row.utterance_id === part.end_utterance_id)?.end_ms ?? -1
  refreshIntentEvidence(output, utterances)
}
export function refreshIntentEvidence(output: IntentOutput, utterances: IntentUtterance[]) {
  output.evidence_utterance_ids = [...new Set(output.parts.flatMap(part => intentPartIds(part, utterances)))]
}

/** Each selection owns its GETs; a stale response cannot act on a newly selected request. */
export class IntentReadScope {
  private epoch = 0
  private controllers = new Set<AbortController>()
  private stopped = false
  begin(parent?: AbortSignal): { signal: AbortSignal; current(): boolean; release(): void } {
    const controller = new AbortController(), epoch = this.epoch
    const abort = () => controller.abort()
    if (this.stopped || parent?.aborted) controller.abort()
    else parent?.addEventListener('abort', abort, { once: true })
    this.controllers.add(controller)
    return { signal: controller.signal,
      current: () => !this.stopped && epoch === this.epoch && !controller.signal.aborted,
      release: () => { parent?.removeEventListener('abort', abort); this.controllers.delete(controller) } }
  }
  invalidate() { this.epoch++; for (const controller of this.controllers) controller.abort(); this.controllers.clear() }
  dispose() { this.stopped = true; this.invalidate() }
}
