<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, ApiError } from './api'
import { parseAssetRoughCut, type AssetRoughCut } from './deferredRoughCut'

const props = defineProps<{ videoId: string; videoHash: string; active: boolean; disabled: boolean }>()
const emit = defineEmits<{ open: [shortcut: AssetRoughCut] }>()
const shortcut = shallowRef<AssetRoughCut | null>(null)
const error = ref(false)
let read: AbortController | undefined
let timer: ReturnType<typeof setTimeout> | undefined
let unavailable = false

const message = computed(() => {
  const current = shortcut.value
  if (!current) return ''
  if (current.request.status === 'FAILED') return '粗剪预约失败'
  if (current.analysisStatus === 'FAILED' || current.analysisStatus === 'CANCELLED') return '原视频分析需要处理'
  if (current.request.status === 'SUBMITTED') return '粗剪请求已创建'
  return current.analysisStatus === 'REVIEW_READY' ? '正在排队创建粗剪请求' : '等待视频分析完成'
})
const opensClip = computed(() => shortcut.value?.analysisStatus === 'REVIEW_READY' && shortcut.value.request.status === 'SUBMITTED')

function stopRead() {
  clearTimeout(timer)
  read?.abort()
  read = undefined
}
async function refresh() {
  if (!props.active || document.hidden || read || unavailable) return
  clearTimeout(timer)
  const operation = new AbortController()
  read = operation
  const source = { videoId: props.videoId, videoHash: props.videoHash }
  const current = () => read === operation && props.active && !document.hidden
    && source.videoId === props.videoId && source.videoHash === props.videoHash
  try {
    const raw = await api<unknown>(`/api/videos/${encodeURIComponent(source.videoId)}/deferred-rough-cut`,
      { signal: operation.signal })
    if (!current()) return
    shortcut.value = parseAssetRoughCut(raw, source)
    error.value = false
  } catch (failure) {
    if (!current()) return
    if (failure instanceof ApiError && failure.status === 404
      && (failure.code === 'HTTP_404' || failure.code === 'RESOURCE_NOT_FOUND')) unavailable = true
    else error.value = true
    shortcut.value = null
  } finally {
    if (read === operation) {
      read = undefined
      if (props.active && !document.hidden && !unavailable) {
        timer = setTimeout(() => void refresh(), shortcut.value?.request.status === 'WAITING' ? 3_000 : 15_000)
      }
    }
  }
}
function visibilityChanged() {
  if (props.active && !document.hidden) void refresh()
  else stopRead()
}
function open() {
  if (props.active && !props.disabled && !document.hidden && shortcut.value) emit('open', shortcut.value)
}
watch(() => props.active, visibilityChanged)
onMounted(() => {
  document.addEventListener('visibilitychange', visibilityChanged)
  visibilityChanged()
})
onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', visibilityChanged)
  stopRead()
})
</script>

<template>
  <section v-if="shortcut || error" id="asset-deferred-rough-cut" class="asset-deferred-rough-cut" aria-labelledby="asset-deferred-rough-cut-title">
    <h3 id="asset-deferred-rough-cut-title">粗剪预约</h3>
    <template v-if="shortcut">
      <p class="help" role="status">第 {{ shortcut.request.generation }} 次分析 · {{ message }}</p>
      <p class="reservation-brief">{{ shortcut.request.instruction }}</p>
      <button type="button" class="primary" :disabled="disabled || !active" @click="open">{{ opensClip ? '查看已预约的粗剪' : '查看这次预约的任务' }}</button>
    </template>
    <template v-else>
      <p class="help" role="status">暂时无法读取粗剪预约。</p>
      <button type="button" class="secondary" :disabled="disabled || !active" @click="refresh">重试</button>
    </template>
  </section>
</template>

<style scoped>
.asset-deferred-rough-cut { display:grid; gap:7px; margin:12px 12px 8px; padding:12px; border:1px solid var(--workspace-accent); border-radius:8px; color:var(--workspace-text); background:var(--studio-raised); min-width:0; }
h3 { margin:0; font-size:14px; font-weight:650; }
.help, .reservation-brief { margin:0; }
.reservation-brief { overflow-wrap:anywhere; white-space:pre-wrap; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3; overflow:hidden; }
button { justify-self:start; max-width:100%; min-height:36px; }
</style>
