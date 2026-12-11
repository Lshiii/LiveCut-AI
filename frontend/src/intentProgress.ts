import { parseDiagnostic } from './diagnostics.ts'
import { IntentResponseError, type IntentSnapshot } from './intentClips.ts'
import { parseTextProgress } from './textProgress.ts'

export type IntentProgress = Pick<IntentSnapshot, 'status' | 'state_version' | 'budget' | 'stage'>

export function intentIsActive(value: Pick<IntentSnapshot, 'status'> | null | undefined): boolean {
  return value?.status === 'QUEUED' || value?.status === 'RUNNING'
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function count(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

const progressKeys = new Set(['id', 'job_id', 'video_id', 'status', 'state_version', 'budget', 'stage'])
const stageKeys = new Set(['id', 'stage_type', 'status', 'attempt', 'error_code', 'diagnostic', 'text_progress'])
const stageStatusByRequest: Record<IntentSnapshot['status'], readonly string[]> = {
  QUEUED: ['READY'], RUNNING: ['READY', 'RUNNING', 'RETRY_WAIT'],
  PLAN_READY: ['SUCCEEDED'], FAILED: ['FAILED'], CANCELLED: ['CANCELLED'],
}

/** Only for refreshing the wait view of an already verified request. */
export function parseIntentProgress(raw: unknown, verified: IntentSnapshot, previous?: IntentProgress): IntentProgress {
  const known = previous ?? verified
  if (!intentIsActive(verified) || verified.plan !== null || !record(raw) || Object.keys(raw).some(key => !progressKeys.has(key))
    || raw.id !== verified.id || raw.job_id !== verified.job_id || raw.video_id !== verified.video_id
    || typeof raw.status !== 'string' || !Object.hasOwn(stageStatusByRequest, raw.status)
    || !count(raw.state_version) || raw.state_version < known.state_version
    || (raw.state_version === known.state_version && raw.status !== known.status)
    || !record(raw.budget) || Object.keys(raw.budget).length !== 2 || raw.budget.max_text_calls !== verified.budget.max_text_calls
    || !count(raw.budget.text_calls_reserved) || raw.budget.text_calls_reserved < known.budget.text_calls_reserved
    || raw.budget.text_calls_reserved > verified.budget.max_text_calls
    || !record(raw.stage) || Object.keys(raw.stage).some(key => !stageKeys.has(key))
    || raw.stage.id !== verified.stage.id || raw.stage.stage_type !== verified.stage.stage_type
    || typeof raw.stage.status !== 'string' || !stageStatusByRequest[raw.status as IntentSnapshot['status']].includes(raw.stage.status)
    || !count(raw.stage.attempt) || raw.stage.attempt < known.stage.attempt
    || !(raw.stage.error_code === null || typeof raw.stage.error_code === 'string' && /^[A-Z][A-Z0-9_]{0,79}$/.test(raw.stage.error_code))) {
    throw new IntentResponseError()
  }
  const stage = raw.stage
  return {
    status: raw.status as IntentSnapshot['status'],
    state_version: raw.state_version,
    budget: { max_text_calls: verified.budget.max_text_calls, text_calls_reserved: raw.budget.text_calls_reserved },
    stage: {
      id: verified.stage.id, stage_type: verified.stage.stage_type, status: raw.stage.status, attempt: raw.stage.attempt,
      error_code: raw.stage.error_code,
      diagnostic: parseDiagnostic(stage.diagnostic, raw.stage.attempt, raw.stage.error_code),
      text_progress: parseTextProgress(stage.text_progress),
    },
  }
}

/** A missing route on an older backend is distinct from a missing request. */
export function intentProgressRouteMissing(error: unknown): boolean {
  return record(error) && error.status === 404 && (error.code === 'RESOURCE_NOT_FOUND' || error.code === 'HTTP_404')
}
