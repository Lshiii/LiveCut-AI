<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { sha256 } from 'hash-wasm'
import type { VideoAsset } from './api'
import { hashFileInWorker } from './fileHash'
import { readUploadSubtitle, uploadSelection } from './pairedUpload'
import type { AnalysisSrt } from './srtAnalysis'
import { formatUploadLimit, ResumableUploader, uploadErrorText, validateUploadFile, type UploadState } from './upload'

const props = defineProps<{ canStart: () => boolean }>()
const emit = defineEmits<{ busy: [value: boolean]; started: []; complete: [video: VideoAsset, subtitle?: AnalysisSrt] }>()
const input = ref<HTMLInputElement | null>(null), localError = ref('')
const completedDismissed = ref(false)
const readingSubtitle = ref(false), subtitleName = ref('')
const view = ref<UploadState>({ phase: 'idle', filename: '', size: 0, hashedBytes: 0, snapshot: null, resumedParts: 0, retryAttempt: 0, error: '', storageAvailable: true, maxVideoBytes: null })
let stopped = false, runVersion = 0
let subtitles = new WeakMap<File, AnalysisSrt>()
let hashed: { file: File; hash: string; subtitle: AnalysisSrt | undefined } | null = null
let storage: Storage | null = null
try { storage = window.localStorage } catch { /* This page can still pause; refreshing may lose its receipt. */ }
const uploader = new ResumableUploader(value => {
  if (stopped) return
  view.value = value
  if (value.phase !== 'completed') completedDismissed.value = false
}, { storage, hashFile: async (file, signal, progress) => {
  hashed = null
  subtitleName.value = subtitles.get(file)?.name ?? ''
  const hash = await hashFileInWorker(file, signal, progress)
  if (!stopped && !signal.aborted) hashed = { file, hash, subtitle: subtitles.get(file) }
  return hash
}, hashPart: async blob => sha256(new Uint8Array(await blob.arrayBuffer())) })
const labels: Record<string, string> = { idle: '选择视频', preflight: '核对上传上限', hashing: '校验文件', checking: '核对续传', uploading: '上传分片', merging: '后台合并', paused: '已暂停', completed: '上传完成', error: '上传未完成', discarding: '清理上传' }
const busy = computed(() => readingSubtitle.value || ['preflight', 'hashing', 'checking', 'uploading', 'merging', 'discarding'].includes(view.value.phase))
watch(busy, value => emit('busy', value), { flush: 'sync' })
const canContinue = computed(() => ['paused', 'error'].includes(view.value.phase) && uploader.canResume && view.value.snapshot?.status !== 'FAILED')
const percent = computed(() => Math.min(100, Math.round((view.value.snapshot?.received_bytes ?? view.value.hashedBytes) / Math.max(1, view.value.size) * 100)))
function bytes(value: number) { return value < 1024 * 1024 ? `${(value / 1024).toFixed(1)} KiB` : `${(value / 1024 / 1024).toFixed(1)} MiB` }
function chooseFile() { if (!busy.value && props.canStart()) input.value?.click() }
defineExpose({ chooseFile, uploadFiles: run })
async function run(files?: readonly File[]) {
  if (busy.value || !props.canStart() || stopped) return
  const version = ++runVersion
  localError.value = ''
  try {
    const selected = files ? uploadSelection(files) : null
    emit('started')
    if (selected) {
      readingSubtitle.value = !!selected.subtitle
      const subtitle = selected.subtitle ? await readUploadSubtitle(selected.subtitle) : null
      if (stopped || version !== runVersion || !props.canStart()) return
      if (subtitle) subtitles.set(selected.video, subtitle)
      else subtitles.delete(selected.video)
    }
    const uploading = selected ? uploader.start(selected.video) : uploader.resume()
    readingSubtitle.value = false
    const video = await uploading
    if (stopped || version !== runVersion || !video) return
    const bound = hashed as { file: File; hash: string; subtitle: AnalysisSrt | undefined } | null
    const subtitle = bound && bound.hash === video.content_hash && bound.file.size === video.size_bytes
      && validateUploadFile(bound.file) === video.original_filename ? bound.subtitle : undefined
    emit('complete', video, subtitle)
  } catch (error) {
    if (!stopped && version === runVersion) localError.value = error instanceof Error && !('code' in error)
      ? error.message : uploadErrorText(error, view.value.maxVideoBytes)
  } finally { if (!stopped && version === runVersion) readingSubtitle.value = false }
}
function change(event: Event) {
  const element = event.target as HTMLInputElement, files = Array.from(element.files ?? [])
  element.value = ''
  if (files.length) void run(files)
}
function resume() { void run() }
function dismissCompleted() { if (view.value.phase === 'completed') completedDismissed.value = true }
async function discard() {
  if (stopped || busy.value || !props.canStart()) return
  localError.value = ''
  runVersion++
  try {
    await uploader.discard()
    if (!stopped && !uploader.canResume) { subtitles = new WeakMap(); hashed = null; subtitleName.value = '' }
  } catch (error) { if (!stopped) localError.value = uploadErrorText(error, view.value.maxVideoBytes) }
}
onMounted(() => { void uploader.checkLimit() })
onBeforeUnmount(() => { stopped = true; runVersion++; subtitles = new WeakMap(); hashed = null; uploader.destroy() })
</script>

<template>
  <input ref="input" class="visually-hidden" type="file" accept=".mp4,.srt,.vtt,video/mp4,application/x-subrip,text/vtt" multiple :disabled="busy"
    aria-label="上传 MP4 视频" aria-describedby="upload-files-help" @change="change">
  <p id="upload-files-help" class="upload-hint">可一次选择一个 MP4 和一份 SRT 或 WebVTT 字幕，也可只选视频。字幕会先在本机校验，上传后仍需点击创建分析。</p>
  <p v-if="readingSubtitle" class="upload-hint" role="status">正在校验配套字幕…</p>
  <p v-if="view.phase === 'idle' && !localError && view.maxVideoBytes !== null" class="upload-hint">
    <template v-if="view.maxVideoBytes === 0">当前配置不接受新的视频上传。</template>
    <template v-else>新上传单个 MP4 上限 {{ formatUploadLimit(view.maxVideoBytes) }}。</template>
    重新选择同一原文件可续传。
  </p>
  <p v-if="localError" class="message error" role="alert">{{ localError }}</p>
  <section v-if="view.phase === 'completed' && !completedDismissed" class="upload-completed" role="status" aria-label="视频上传完成">
    <span class="upload-completed-label">✓ 视频已保存</span>
    <strong :title="view.filename">{{ view.filename }}</strong>
    <button class="text-button" @click="chooseFile">上传其他视频</button>
    <button class="upload-completed-close" aria-label="关闭上传完成提示" title="关闭提示" @click="dismissCompleted">×</button>
  </section>
  <section v-else-if="view.phase !== 'idle' && view.phase !== 'completed'" class="panel upload-panel" aria-label="视频上传进度">
    <div class="upload-panel-top"><div class="upload-file"><span class="eyebrow">VIDEO UPLOAD</span><h2>{{ view.filename }}</h2></div><span class="status" :class="view.phase === 'error' ? 'failed' : 'running'">{{ labels[view.phase] }}</span></div>
    <div class="upload-meter"><progress :value="percent" max="100" :aria-label="view.snapshot ? '已确认上传进度' : '文件校验进度'"></progress><b>{{ percent }}%</b></div>
    <div class="upload-facts"><span>{{ view.snapshot ? '服务端已确认' : '文件已校验' }} {{ bytes(view.snapshot?.received_bytes ?? view.hashedBytes) }} / {{ bytes(view.size) }}</span><span v-if="view.snapshot">{{ view.snapshot.received_parts.length }} / {{ view.snapshot.total_parts }} 个分片</span></div>
    <p v-if="view.phase === 'preflight'" class="upload-description" role="status">正在核对单文件上传上限。</p>
    <p v-else-if="view.phase === 'hashing'" class="upload-description">先核对原文件内容，避免把不同视频续接在同一份上传中。</p>
    <p v-else-if="view.phase === 'checking'" class="upload-description">正在查询已保存进度。网络异常时会保留续传记录。</p>
    <p v-else-if="view.phase === 'merging'" class="upload-description" role="status">分片已收齐，服务器正在校验并合并。完成后才可创建分析任务。</p>
    <p v-else-if="view.phase === 'paused' && view.snapshot?.status === 'MERGING'" class="upload-description">已暂停等待；服务器仍会继续合并。点击继续可查询完成结果。</p>
    <p v-else-if="view.phase === 'paused'" class="upload-description">上传已暂停，已确认进度保留。继续时会重新核对原文件和服务端记录。</p>
    <p v-if="view.resumedParts > 0" class="upload-description">已恢复 {{ view.resumedParts }} 个确认分片，本次只补传缺片。</p>
    <p v-if="view.retryAttempt" class="upload-description" role="status">本轮曾触发请求重试，每个请求最多重试 3 次。</p>
    <p v-if="!view.storageAvailable" class="upload-description upload-warning">浏览器未允许保存续传记录。本页仍可暂停和继续，刷新后可能需要重新上传。</p>
    <p v-if="view.error" class="upload-failure" role="alert">{{ view.error }}</p>
    <p v-if="subtitleName" class="upload-description">配套字幕：{{ subtitleName }}。仅在本页保留，暂停后可继续。刷新后请重新选择视频和字幕。</p>
    <div v-if="!readingSubtitle" class="upload-controls">
      <button v-if="busy && view.phase !== 'discarding'" class="secondary" @click="uploader.pause()">{{ view.phase === 'merging' ? '稍后查看' : '暂停上传' }}</button>
      <button v-if="canContinue" class="primary" @click="resume">{{ view.snapshot?.status === 'MERGING' ? '查询合并结果' : '继续上传' }}</button>
      <button v-if="!busy" class="secondary" @click="chooseFile">重新选择文件</button>
      <button v-if="!busy" class="text-button" @click="discard">放弃本次上传</button>
    </div>
  </section>
</template>

<style scoped>
.upload-completed { display: flex; align-items: center; gap: 10px; min-width: 0; margin-bottom: 12px; padding: 8px 12px; border: 1px solid var(--workspace-border); border-radius: 7px; background: var(--workspace-accent-soft); color: var(--workspace-accent); font-size: 13px; line-height: 20px; }
.upload-completed-label { flex: none; white-space: nowrap; }
.upload-completed strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; font-weight: 500; }
.upload-completed > button { flex: none; }
.upload-completed .text-button { color: var(--workspace-accent); font-size: 12px; }
.upload-completed-close { display: inline-flex; justify-content: center; align-items: center; width: 28px; height: 28px; padding: 0; background: none; border-radius: 4px; color: var(--workspace-muted); font-size: 20px; }
.upload-completed-close:hover { background: var(--workspace-accent-soft); }
@media (max-width: 420px) {
  .upload-completed { gap: 6px; padding-inline: 8px; font-size: 12px; }
  .upload-completed strong { font-size: 12px; }
}
</style>
