import type { AnalysisJob } from './api'
import { newestSnapshot, parseAnalysisSnapshot, SnapshotError } from './snapshotStream.ts'
import { SRT_TRANSCRIPT_SOURCE } from './srtAnalysis.ts'
import { CHUNKED_ASR_STRATEGY } from './chunkedAsr.ts'
import { LOCAL_WHISPER_STRATEGY } from './localWhisper.ts'

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i
function validBudget(value: number) { return Number.isSafeInteger(value) && value >= 1 && value <= 100 }
export interface AnalysisResumeReceipt { input: string; key: string }

export function matchingAnalysisReceipt(saved: unknown, input: string, keyPattern: RegExp = uuid): AnalysisResumeReceipt | null {
  if (saved === null || typeof saved !== 'object' || Array.isArray(saved)) return null
  const value = saved as Record<string, unknown>
  return value.input === input && typeof value.key === 'string' && keyPattern.test(value.key) ? { input, key: value.key } : null
}

export function analysisResumeInput(sourceId: string, maxTextCalls: number): string {
  return JSON.stringify({ source_job_id: sourceId, max_text_calls: maxTextCalls })
}

/** An unknown POST outcome must retry with the same source, budget and key. */
export function analysisResumeReceipt(saved: unknown, sourceId: string, maxTextCalls: number, newKey: () => string): AnalysisResumeReceipt {
  if (!uuid.test(sourceId) || !validBudget(maxTextCalls)) throw new SnapshotError()
  const input = analysisResumeInput(sourceId, maxTextCalls)
  const existing = matchingAnalysisReceipt(saved, input)
  if (existing) return existing
  const key = newKey()
  if (!uuid.test(key)) throw new SnapshotError()
  return { input, key }
}

export function analysisCanResume(source: AnalysisJob | null, dirty: boolean, pending: boolean): boolean {
  return source?.actions?.can_resume_from_asr === true && !dirty && !pending
}

/** The server may already have advanced this new job before its POST response arrives. */
export function parseResumedAnalysisSnapshot(raw: unknown, source: AnalysisJob, maxTextCalls: number): AnalysisJob {
  if (raw === null || typeof raw !== 'object' || !('id' in raw) || typeof raw.id !== 'string' || !validBudget(maxTextCalls)) throw new SnapshotError()
  const value = parseAnalysisSnapshot(raw, raw.id)
  if (value.id === source.id || value.video_id !== source.video_id || value.resumed_from_job_id !== source.id
    || value.generation <= source.generation || value.config?.analysis_mode !== 'topics'
    || value.config?.transcript_source !== source.config?.transcript_source || value.config?.subtitle_sha256 !== source.config?.subtitle_sha256
    || value.config?.asr_strategy !== undefined
    || value.budget.max_text_calls !== maxTextCalls || value.budget.max_asr_submissions !== 0
    || value.budget.asr_calls_reserved !== 0) throw new SnapshotError()
  return value
}

/** Same-job updates cannot change the immutable source or accounting contract. */
export function newestAnalysisSnapshot(known: AnalysisJob | null | undefined, incoming: AnalysisJob): AnalysisJob {
  if (known?.id === incoming.id && (known.video_id !== incoming.video_id || known.generation !== incoming.generation
    || known.resumed_from_job_id !== incoming.resumed_from_job_id || known.budget.max_text_calls !== incoming.budget.max_text_calls
    || known.config?.transcript_source !== incoming.config?.transcript_source || known.config?.subtitle_sha256 !== incoming.config?.subtitle_sha256
    || known.config?.asr_strategy !== incoming.config?.asr_strategy
    || known.budget.max_asr_submissions !== incoming.budget.max_asr_submissions)) throw new SnapshotError()
  return newestSnapshot(known, incoming)
}

const unverifiedAsrCodes = new Set(['UNKNOWN_OUTCOME', 'ASR_TASK_STATUS_UNKNOWN', 'CALL_STATE_UNCERTAIN',
  'MODEL_CALL_REQUIRES_RECOVERY', 'INVALID_MODEL_RECOVERY_STATE', 'MODEL_RESPONSE_PERSISTENCE_FAILED',
  'MODEL_RESPONSE_ALREADY_EXISTS', 'MODEL_DISPATCH_NOT_GRANTED'])

export function analysisSubtitleRecovery(job: AnalysisJob | null) {
  if (job?.status !== 'FAILED') return null
  const failedAsr = job.stages.find(stage => stage.stage_type === 'ASR' && stage.status === 'FAILED')
  if (job.config?.transcript_source === SRT_TRANSCRIPT_SOURCE) {
    return failedAsr?.error_code === 'INVALID_SRT_TRANSCRIPT'
      ? { kind: 'invalid-subtitles', message: '字幕未通过原片时间校验。选择修正后的字幕可用同一原片新建分析，ASR 调用为 0 次。' }
      : null
  }
  if (job.stages.some(stage => (stage.stage_type === 'MEDIA' || stage.stage_type === 'ASR')
    && stage.status === 'FAILED' && stage.error_code === 'NO_AUDIO')) {
    return { kind: 'no-audio', message: '原片没有音轨。选择与原片时间对应的字幕可新建分析，ASR 调用为 0 次。' }
  }
  if (!failedAsr) return null

  const code = failedAsr.error_code ?? ''
  if (job.config?.asr_strategy === LOCAL_WHISPER_STRATEGY) {
    const localMessages: Record<string, string> = {
      LOCAL_ASR_RUNTIME_UNAVAILABLE: 'Worker 无法验明本地 Whisper 或模型文件。请检查本地模型配置后重试。',
      LOCAL_ASR_DURATION_LIMIT: '此音轨超过本地 Whisper 的 150 分钟处理上限。',
      INVALID_LOCAL_ASR_TRANSCRIPT: '本地 Whisper 未产生通过校验的转写。',
      INVALID_LOCAL_WHISPER_RESULT: '本地 Whisper 转写未通过来源校验。',
      EMPTY_LOCAL_ASR_TRANSCRIPT: '本地 Whisper 未识别到可用的语音。',
      LOCAL_ASR_INPUT_CHANGED: '音频或本地模型已变化，未能继续本次转写。',
    }
    const detail = localMessages[code] ?? '本地 Whisper 转写未完成。'
    return { kind: 'automatic-asr', message: `${detail} 也可为同一原片选用匹配的 SRT 或 WebVTT 重新分析。` }
  }
  const chunked = job.config?.asr_strategy === CHUNKED_ASR_STRATEGY
  let message = '本次未能生成转写。'
  if (unverifiedAsrCodes.has(code)) {
    message = '原转写任务的状态尚未核实。工作台不会自动再次提交这次转写。'
  } else if (code === 'POLL_TIMEOUT' || code === 'QUERY_TIMEOUT') {
    message = '转写服务查询超时。已有任务 ID 时，恢复执行会查询原任务。'
  } else if (code === 'TASK_FAILED' || code === 'SUBTASK_FAILED' || (chunked && code === 'ASR_CHUNK_TASK_FAILED')) {
    message = chunked ? '转写服务报告至少一段失败，整片转写尚未完成。' : '转写服务报告任务失败，当前没有可复用的转写。'
  } else if (code === 'ASR_SUBMISSION_REJECTED') {
    message = '这次语音转写提交已失败，未取得可查询的任务 ID。'
  } else if (chunked && code === 'ASR_CHUNK_LIMIT_EXCEEDED') {
    message = '原片超出分段转写的 150 分钟上限。'
  } else if (chunked && code === 'ASR_REPLACEMENT_NOT_ALLOWED') {
    message = '这个分段当前无法再次提交。已完成的分段保留。'
  } else if (chunked && code === 'ASR_REPLACEMENT_BUDGET_INSUFFICIENT') {
    message = '本次提交额度需预留给尚未首次提交的分段，额度不足以补交失败分段。已完成的分段保留。'
  } else if (chunked && code === 'MODEL_BUDGET_EXHAUSTED') {
    message = '本次分段转写的提交额度已用尽。已完成的分段保留。'
  }
  return { kind: 'automatic-asr', message: `${message} 有匹配的 SRT 或 WebVTT 时，可用同一原片新建分析，ASR 调用为 0 次。原任务和调用记录保留。` }
}

export function analysisRetryExplanation(source: AnalysisJob | null): string {
  if (source?.actions?.retry_block_reason === 'TEXT_RECOVERY_EXHAUSTED') {
    return '本次文本请求的自动恢复次数或等待窗口已耗尽。可使用“复用转写重新分析”，以新的文本请求预算继续，原任务与调用记录保留。'
  }
  if (source?.actions?.retry_block_reason === 'ATTEMPTS_EXHAUSTED') {
    const limit = `失败阶段已达到 ${source.actions.max_attempts} 次执行上限。`
    if (source.actions.can_resume_from_asr) return `${limit}可使用“复用转写重新分析”，新任务使用独立的文本请求预算。`
    if (analysisSubtitleRecovery(source)) return limit
    if (source.config?.transcript_source === SRT_TRANSCRIPT_SOURCE) return `${limit}可使用已有字幕新建分析，ASR 调用为 0 次。`
    return `${limit}可新建一次分析，新任务使用独立的模型调用预算。选择自动语音转写会重新提交 ASR。`
  }
  return '当前没有可重试的失败阶段，请刷新任务状态，或新建一次分析。'
}
