import { onBeforeUnmount, onMounted, ref } from 'vue'

type Status = 'checking' | 'idle' | 'working' | 'ready' | 'waiting' | 'error' | 'unsupported'
type Failure = 'occupied' | 'partial' | 'unavailable' | 'updateFailed'
type Result = { state: Status; revision?: string; failure?: Failure }
type WorkerReply = { ready: boolean; revision: string }
type WorkerMessage = 'LIVECUT_OFFLINE_STATUS' | 'LIVECUT_OFFLINE_REPAIR'
const statusTimeoutMs = 3000
const installTimeoutMs = 35_000
const repairTimeoutMs = 35_000

function workers(registration: ServiceWorkerRegistration) {
  return [registration.installing, registration.waiting, registration.active]
    .filter((worker): worker is ServiceWorker => worker !== null)
}

function request(worker: ServiceWorker, type: WorkerMessage, signal: AbortSignal, timeout: number): Promise<WorkerReply | null> {
  if (signal.aborted) return Promise.resolve(null)
  return new Promise(resolve => {
    const channel = new MessageChannel()
    const finish = (value: WorkerReply | null) => {
      window.clearTimeout(timer)
      signal.removeEventListener('abort', abort)
      channel.port1.close()
      channel.port2.close()
      resolve(value)
    }
    const abort = () => finish(null)
    const timer = window.setTimeout(abort, timeout)
    signal.addEventListener('abort', abort, { once: true })
    channel.port1.onmessage = ({ data }: MessageEvent<Partial<WorkerReply> | null>) => {
      finish(data && typeof data.ready === 'boolean' && typeof data.revision === 'string' && /^[a-f0-9]{64}$/.test(data.revision)
        ? { ready: data.ready, revision: data.revision } : null)
    }
    try { worker.postMessage({ type }, [channel.port2]) } catch { finish(null) }
  })
}

function installing(registration: ServiceWorkerRegistration) {
  return !!registration.installing || registration.active?.state === 'activating' || (!!registration.waiting && !registration.active)
}

async function waitUntilInstalled(registration: ServiceWorkerRegistration, signal: AbortSignal) {
  const deadline = Date.now() + installTimeoutMs
  while (!signal.aborted && installing(registration)) {
    if (Date.now() >= deadline) throw new Error('Offline installation timed out.')
    await new Promise<void>(resolve => window.setTimeout(resolve, 125))
  }
}

export function useLocalOffline() {
  const production = import.meta.env.PROD
  const container = production && window.isSecureContext && 'serviceWorker' in navigator && 'MessageChannel' in window
    ? navigator.serviceWorker : undefined
  const workerUrl = new URL('./local-offline-worker.js', location.href).href
  const scope = new URL('./local.html', workerUrl).href
  const state = ref<Status>(container ? 'checking' : 'unsupported')
  const revision = ref<string | null>(null)
  const failure = ref<Failure | null>(null)
  const lowStorage = ref(false)
  const lifetime = new AbortController()
  let checkId = 0
  let action: AbortController | null = null
  let observed: ServiceWorkerRegistration | undefined
  let observedWorkers: readonly ServiceWorker[] = []

  function publish(result: Result) {
    state.value = result.state
    revision.value = result.revision ?? null
    failure.value = result.failure ?? null
  }
  async function estimateStorage() {
    try {
      const estimate = await navigator.storage?.estimate()
      const usage = estimate?.usage, quota = estimate?.quota
      if (typeof usage !== 'number' || typeof quota !== 'number' || quota <= 0 || lifetime.signal.aborted) return
      lowStorage.value = quota - usage < 4 * 1024 * 1024 || usage >= quota * .95
    } catch { /* Storage estimates are optional and never block preparation. */ }
  }
  async function findRegistration() {
    const registration = await container?.getRegistration(location.href)
    if (!registration || registration.scope !== scope) return undefined
    if (workers(registration).some(worker => worker.scriptURL !== workerUrl)) throw new Error('offline-scope-occupied')
    return registration
  }
  function changed() {
    observe(observed)
    void check()
  }
  function observe(registration: ServiceWorkerRegistration | undefined) {
    if (observed !== registration) {
      observed?.removeEventListener('updatefound', changed)
      observed = registration
      observed?.addEventListener('updatefound', changed)
    }
    const next = registration ? workers(registration) : []
    for (const worker of observedWorkers) if (!next.includes(worker)) worker.removeEventListener('statechange', changed)
    for (const worker of next) if (!observedWorkers.includes(worker)) worker.addEventListener('statechange', changed)
    observedWorkers = next
  }
  async function snapshot(registration: ServiceWorkerRegistration | undefined, signal: AbortSignal): Promise<Result> {
    if (!registration) return { state: 'idle' }
    if (registration.waiting && registration.active) return { state: 'waiting' }
    if (installing(registration)) return { state: 'working' }
    if (registration.active?.state !== 'activated') return { state: 'error', failure: 'unavailable' }
    const result = await request(registration.active, 'LIVECUT_OFFLINE_STATUS', signal, statusTimeoutMs)
    if (result?.ready) return { state: 'ready', revision: result.revision }
    return { state: 'error', failure: result ? 'partial' : 'unavailable' }
  }
  function failureFor(error: unknown): Failure {
    return error instanceof Error && error.message === 'offline-scope-occupied' ? 'occupied' : 'unavailable'
  }
  async function check() {
    if (!container || action || lifetime.signal.aborted) return
    const id = ++checkId
    try {
      const registration = await findRegistration()
      if (id !== checkId || action || lifetime.signal.aborted) return
      observe(registration)
      const result = await snapshot(registration, lifetime.signal)
      if (id === checkId && !action && !lifetime.signal.aborted) {
        if (result.state === 'ready' && result.revision === revision.value && failure.value === 'updateFailed') {
          result.failure = 'updateFailed'
        }
        publish(result)
      }
    } catch (error) {
      if (id === checkId && !action && !lifetime.signal.aborted) publish({ state: 'error', failure: failureFor(error) })
    }
  }
  async function prepare() {
    if (!container || action || ['checking', 'working', 'waiting'].includes(state.value) || failure.value === 'occupied') return
    const current = new AbortController()
    const signal = current.signal
    action = current
    checkId++
    publish({ state: 'working' })
    let registration: ServiceWorkerRegistration | undefined
    try {
      registration = await findRegistration()
      if (signal.aborted) return
      const previousActive = registration?.active
      registration = registration && workers(registration).length
        ? await registration.update()
        : await container.register(workerUrl, { scope, updateViaCache: 'none' })
      if (signal.aborted) return
      const installer = registration.installing
      observe(registration)
      await waitUntilInstalled(registration, signal)
      if (signal.aborted) return
      let result = await snapshot(registration, signal)
      if (result.failure === 'partial' && registration.active && !signal.aborted) {
        const repaired = await request(registration.active, 'LIVECUT_OFFLINE_REPAIR', signal, repairTimeoutMs)
        if (repaired?.ready) result = { state: 'ready', revision: repaired.revision }
      }
      if (result.state === 'ready' && installer?.state === 'redundant' && registration.active === previousActive) {
        result.failure = 'updateFailed'
      }
      if (!signal.aborted) publish(result)
    } catch (error) {
      if (!signal.aborted) {
        const fallback = await snapshot(registration, signal)
        if (!signal.aborted) {
          publish(fallback.state === 'ready'
            ? { ...fallback, failure: 'updateFailed' } : { state: 'error', failure: failureFor(error) })
        }
      }
    } finally {
      if (action === current) action = null
      if (!signal.aborted) void estimateStorage()
    }
  }

  onMounted(() => {
    if (!container) return
    container.addEventListener('controllerchange', changed)
    window.addEventListener('focus', check)
    void check()
    void estimateStorage()
  })
  onBeforeUnmount(() => {
    lifetime.abort()
    action?.abort()
    container?.removeEventListener('controllerchange', changed)
    window.removeEventListener('focus', check)
    observe(undefined)
  })
  return { production, state, revision, failure, lowStorage, prepare }
}
