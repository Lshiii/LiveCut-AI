import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, ApiError, post } from './api'
import { deferredRoughCutInput, parseDeferredRoughCut, parseDeferredRoughCutList,
  parseDeferredRoughCutReceipt, type DeferredRoughCut, type DeferredRoughCutReceipt } from './deferredRoughCut'
import type { WaitingRoughCutSource } from './waitingRoughCutBrief'

const rejectedBeforeInsert = new Set(['INVALID_DEFERRED_ROUGH_CUT', 'INVALID_CLIP_REQUEST', 'INVALID_ARGUMENT', 'INVALID_JSON', 'DEFERRED_ROUGH_CUT_ACTIVE',
  'DEFERRED_ROUGH_CUT_SCOPE_CHANGED', 'DEFERRED_ROUGH_CUT_ANALYSIS_UNAVAILABLE', 'DEFERRED_ROUGH_CUT_IDEMPOTENCY_CONFLICT', 'JOB_NOT_FOUND'])
const readFailure = '暂时无法读取粗剪预约，页面会重试。'
const cancelUnconfirmed = '取消结果待核对，正在读取预约的当前状态。'

/** Tracks the server reservation. Only the explicit arm and cancel handlers can write. */
export function useDeferredRoughCut(source: WaitingRoughCutSource, enabled: () => boolean) {
  const path = `/api/jobs/${source.jobId}/deferred-rough-cut`
  const storageKey = `livecut-deferred-rough-cut-${source.jobId}`
  const request = shallowRef<DeferredRoughCut | null>(null)
  const error = ref(''), pending = ref(false), checking = ref(true), unavailable = ref(false), reconcile = ref(false)
  let receipt: DeferredRoughCutReceipt | null = null
  let stopped = false, mounted = false
  let read: AbortController | undefined, timer: ReturnType<typeof setTimeout> | undefined
  const visible = () => mounted && !stopped && enabled() && !document.hidden

  function loadReceipt() {
    try {
      const entry = sessionStorage.getItem(storageKey)
      return entry ? parseDeferredRoughCutReceipt(JSON.parse(entry), source) : null
    } catch { return null }
  }
  function storeReceipt(value: DeferredRoughCutReceipt) {
    receipt = value; reconcile.value = true
    try { sessionStorage.setItem(storageKey, JSON.stringify(value)) } catch { /* The same tab can still reconcile on this mount. */ }
  }
  function finishReceipt(value: DeferredRoughCutReceipt) {
    if (receipt?.key === value.key) { receipt = null; reconcile.value = false }
    try { if (loadReceipt()?.key === value.key) sessionStorage.removeItem(storageKey) } catch { /* An exact replay is still safe. */ }
  }
  function abortRead() {
    clearTimeout(timer); timer = undefined
    read?.abort(); read = undefined
  }
  function schedule(wait: number) {
    clearTimeout(timer)
    if (visible() && !unavailable.value && !pending.value) timer = setTimeout(() => { void refresh() }, wait)
  }
  async function refresh() {
    if (!visible() || pending.value || read || unavailable.value) return
    clearTimeout(timer)
    const attempt = new AbortController()
    read = attempt
    let retry = 15_000
    try {
      const value = await api<unknown>(path, { signal: attempt.signal })
      if (read !== attempt || !visible()) return
      request.value = parseDeferredRoughCutList(value, source)
      if (error.value === readFailure) error.value = ''
      if (error.value === cancelUnconfirmed) {
        error.value = request.value?.status === 'WAITING' ? '预约仍在等待，可以再次取消。' : ''
      }
      if (request.value?.status === 'WAITING') retry = 3_000
    } catch (failure) {
      if (read !== attempt || !visible()) return
      if (failure instanceof ApiError && failure.status === 404 && ['RESOURCE_NOT_FOUND', 'HTTP_404'].includes(failure.code)) {
        unavailable.value = true
      } else if (!reconcile.value) {
        if (error.value !== cancelUnconfirmed) error.value = readFailure
        retry = 3_000
      }
    } finally {
      if (read === attempt) {
        read = undefined; checking.value = false
        schedule(retry)
      }
    }
  }

  async function arm(instruction?: string, maxTextCalls?: number) {
    if (!visible() || pending.value || unavailable.value) return
    let original = receipt ?? loadReceipt()
    if (original && (instruction !== undefined || maxTextCalls !== undefined)) {
      // A retry must use the exact earlier submission.
      reconcile.value = true
      return
    }
    if (!original) {
      if (instruction === undefined || maxTextCalls === undefined) return
      try { original = { key: crypto.randomUUID(), input: deferredRoughCutInput(instruction, maxTextCalls, source) } }
      catch { error.value = '请填写剪辑要求，并将请求上限设为 2 到 24 之间的整数。'; return }
    }
    pending.value = true; error.value = ''; abortRead()
    storeReceipt(original)
    try {
      const value = parseDeferredRoughCut(await post<unknown>(path, original.input, { 'Idempotency-Key': original.key }), source)
      if (value.instruction !== original.input.instruction || value.max_text_calls !== original.input.max_text_calls) {
        throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
      }
      finishReceipt(original)
      if (!stopped) request.value = value
    } catch (failure) {
      if (failure instanceof ApiError && rejectedBeforeInsert.has(failure.code) && [400, 404, 409].includes(failure.status ?? 0)) {
        finishReceipt(original)
        if (!stopped) error.value = failure.code === 'DEFERRED_ROUGH_CUT_ACTIVE' ? '此分析已有预约，正在核对现有状态。'
          : '无法登记预约。请核对当前视频、分析和粗剪要求。'
      } else if (!stopped) error.value = '提交结果待核对，可按原要求重试预约。'
    } finally {
      if (!stopped) { pending.value = false; void refresh() }
    }
  }

  async function cancel() {
    const accepted = request.value
    if (!visible() || pending.value || reconcile.value || accepted?.status !== 'WAITING') return
    pending.value = true; error.value = ''; abortRead()
    try {
      const result = parseDeferredRoughCut(await post<unknown>(`${path}/${accepted.id}/cancel`), source)
      if (result.id !== accepted.id || result.status !== 'CANCELLED'
        || result.instruction !== accepted.instruction || result.max_text_calls !== accepted.max_text_calls) {
        throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
      }
      if (!stopped) request.value = result
    } catch {
      if (!stopped) error.value = cancelUnconfirmed
    } finally {
      if (!stopped) { pending.value = false; void refresh() }
    }
  }

  function visibilityChanged() {
    if (visible()) void refresh()
    else abortRead()
  }
  watch(enabled, visibilityChanged, { flush: 'sync' })
  onMounted(() => {
    mounted = true; receipt = loadReceipt(); reconcile.value = !!receipt
    document.addEventListener('visibilitychange', visibilityChanged)
    visibilityChanged()
  })
  onBeforeUnmount(() => {
    stopped = true; abortRead()
    document.removeEventListener('visibilitychange', visibilityChanged)
  })
  return { request, pending, checking, unavailable, error, reconcile, refresh, arm, cancel }
}
