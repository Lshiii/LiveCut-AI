<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import CutScrubber from '../src/CutScrubber.vue'
import { editSpans, editToSource, sourceToEdit } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewState } from '../src/sequencePreview'
import { topicTime } from '../src/topics'
import { localOtio } from './demoOtio'
import { LocalSrtError, localCaptionTimeMs, localCutParts, localCutSrt, maxSrtBytes, parseLocalSrt, type LocalCue } from './localCut'
import './preview.css'
import './local-cut.css'

const copy = {
  'zh-CN': {
    local: '本地剪辑', title: '试剪自己的视频', language: '显示语言', back: '返回演示样例',
    intro: '选择本机的 MP4 和 UTF-8 SRT 字幕，勾选想保留的原句，然后预览剪辑并下载时间线。',
    privacy: '文件只在当前网页中读取。刷新后需要重新选择。',
    files: '本地素材', mp4: 'MP4 视频', srt: 'SRT 字幕', choose: '选择文件', replace: '更换文件',
    noVideo: '选择可在浏览器播放的 MP4。', noSrt: 'UTF-8 编码，最大 1 MiB。',
    loadingVideo: '正在读取视频信息…', loadingSrt: '正在读取字幕…',
    invalidVideo: '请选择 MP4 视频。', unreadableVideo: '浏览器无法读取这个 MP4，请选择另一个视频。',
    SRT_WRONG_TYPE: '请选择 .srt 字幕文件。', SRT_READ_ERROR: '字幕无法读取，请确认文件使用 UTF-8 编码。',
    SRT_TOO_LARGE: 'SRT 字幕不能超过 1 MiB。', SRT_EMPTY: 'SRT 文件中没有字幕条目。',
    SRT_TOO_MANY_CUES: 'SRT 字幕不能超过 3,000 条。',
    badCue: (block: number) => `第 ${block} 个字幕条目的格式或时间不正确。`,
    monitor: '视频监看', chooseVideo: '选择 MP4 后可以预览原片。', source: '原片', cut: '成片',
    playSource: '播放原片', pauseSource: '暂停原片', sourcePosition: '原片播放位置',
    playCut: '预览成片', pauseCut: '暂停成片', failedPlayback: '暂时无法播放，请调整播放位置后重试。',
    showSubtitles: '显示字幕',
    transcript: '原片字幕', search: '搜索字幕', noMatches: '没有匹配的字幕。',
    chooseSrt: '选择 SRT 后可以按字幕定位和选段。', needVideo: '选择 MP4 后可以定位和保留字幕。',
    count: (kept: number, total: number) => `保留 ${kept} / ${total} 条`,
    outside: (n: number) => `${n} 条字幕的起点在视频结尾之后，无法保留。`,
    clipped: (n: number) => `${n} 条字幕跨过视频结尾，剪辑会在视频结尾处截断。`,
    outsideCue: '超出视频范围', clippedCue: '保留到视频结尾',
    keep: '保留', keepCue: (id: number) => `保留第 ${id} 条字幕`,
    previous: '上一页', next: '下一页', page: (at: number, total: number) => `第 ${at} / ${total} 页`,
    timeline: '成片时间轴', selectCues: '勾选字幕后，时间轴会显示保留的区间。',
    previewLimit: '每轮最多连续预览 12 段。暂停在分组边界后，再次点「预览成片」可继续。',
    more: '这组预览结束。再次点「预览成片」可继续。', finished: '成片预览结束。',
    audio: '保留音频', download: '下载 OTIO', defaultTimeline: '本地剪辑时间线',
    downloadSrt: '下载成片 SRT', srtHandoff: '成片 SRT 使用剪辑后的时间轴。',
    handoff: '将时间线与原 MP4 放在同一目录，在支持 OpenTimelineIO 的剪辑器中打开。如需重新链接，选择原 MP4。',
    downloaded: '已发起 OTIO 下载。', failedDownload: '时间线生成失败，请核对原片名称和所选区间。',
    downloadedSrt: '已发起成片 SRT 下载。', failedSrtDownload: '成片 SRT 生成失败，请检查所选字幕。',
  },
  en: {
    local: 'Local editing', title: 'Cut your own video', language: 'Display language', back: 'Back to sample',
    intro: 'Choose an MP4 and UTF-8 SRT from your device. Keep the subtitle intervals you want, preview the cut, and download an editable timeline.',
    privacy: 'Files stay in this tab. Choose them again after a reload.',
    files: 'Local media', mp4: 'MP4 video', srt: 'SRT subtitles', choose: 'Choose file', replace: 'Replace file',
    noVideo: 'Choose an MP4 your browser can play.', noSrt: 'UTF-8 encoded, up to 1 MiB.',
    loadingVideo: 'Reading video information…', loadingSrt: 'Reading subtitles…',
    invalidVideo: 'Choose an MP4 video.', unreadableVideo: 'Your browser could not read this MP4. Choose another video.',
    SRT_WRONG_TYPE: 'Choose an .srt subtitle file.', SRT_READ_ERROR: 'The subtitles could not be read. Check that the file is encoded in UTF-8.',
    SRT_TOO_LARGE: 'The SRT file must be 1 MiB or smaller.', SRT_EMPTY: 'The SRT file has no subtitle cues.',
    SRT_TOO_MANY_CUES: 'The SRT file must contain at most 3,000 subtitle cues.',
    badCue: (block: number) => `Subtitle block ${block} has an invalid format or time range.`,
    monitor: 'Video monitor', chooseVideo: 'Choose an MP4 to preview it here.', source: 'Source', cut: 'Cut',
    playSource: 'Play source', pauseSource: 'Pause source', sourcePosition: 'Source playback position',
    playCut: 'Preview cut', pauseCut: 'Pause cut', failedPlayback: 'Playback failed. Seek to another position and try again.',
    showSubtitles: 'Show subtitles',
    transcript: 'Source subtitles', search: 'Search subtitles', noMatches: 'No matching subtitles.',
    chooseSrt: 'Choose an SRT to seek and select by subtitle.', needVideo: 'Choose an MP4 to seek and keep subtitles.',
    count: (kept: number, total: number) => `Kept ${kept} of ${total}`,
    outside: (n: number) => `Subtitles starting at or after the video ends: ${n}. These cannot be kept.`,
    clipped: (n: number) => `Subtitles spanning the end of the video: ${n}. Their cuts end with the video.`,
    outsideCue: 'Outside the video', clippedCue: 'Kept up to the video end',
    keep: 'Keep', keepCue: (id: number) => `Keep subtitle ${id}`,
    previous: 'Previous page', next: 'Next page', page: (at: number, total: number) => `Page ${at} of ${total}`,
    timeline: 'Cut timeline', selectCues: 'Keep a subtitle to add its interval to the timeline.',
    previewLimit: 'Preview plays up to 12 segments at a time. Select Preview cut again at a group boundary to continue.',
    more: 'This preview group ended. Select Preview cut again to continue.', finished: 'Cut preview finished.',
    audio: 'Keep audio', download: 'Download OTIO', defaultTimeline: 'Local cut timeline',
    downloadSrt: 'Download cut SRT', srtHandoff: 'The cut SRT follows the edited timeline.',
    handoff: 'Put the timeline beside the original MP4 and open it in an editor that supports OpenTimelineIO. Relink the MP4 if prompted.',
    downloaded: 'OTIO download requested.', failedDownload: 'The timeline could not be generated. Check the source filename and selected intervals.',
    downloadedSrt: 'Cut SRT download requested.', failedSrtDownload: 'The cut SRT could not be generated. Check the selected subtitles.',
  },
}

type Locale = keyof typeof copy
type SrtIssue = { code: LocalSrtError['code'] | 'SRT_WRONG_TYPE' | 'SRT_READ_ERROR'; block?: number }
type Media = { filename: string; url: string }
type Subtitles = { filename: string; cues: readonly LocalCue[] }
type MonitorMode = 'source' | 'cut'
const requestedLocale = new URL(location.href).searchParams.get('lang')
const locale = ref<Locale>(requestedLocale === 'en' || requestedLocale === 'zh-CN'
  ? requestedLocale : /^zh(?:-|$)/i.test(navigator.language) ? 'zh-CN' : 'en')
const t = computed(() => copy[locale.value])
const sampleUrl = computed(() => './?' + new URLSearchParams({ lang: locale.value, case: 'short' }))
const media = shallowRef<Media | null>(null)
const subtitles = shallowRef<Subtitles | null>(null)
const srtIssue = shallowRef<SrtIssue | null>(null)
const srtMessage = computed(() => {
  const issue = srtIssue.value
  if (!issue) return ''
  return issue.code === 'SRT_INVALID_CUE' ? t.value.badCue(issue.block ?? 1) : t.value[issue.code]
})
const videoIssue = ref<'invalidVideo' | 'unreadableVideo' | null>(null)
const readingSrt = ref(false)
let fileRead = 0

const player = ref<HTMLVideoElement | null>(null)
const durationMs = ref(0), sourceMs = ref(0), sourceAspect = ref(0)
const captionMs = ref(0)
const monitorMode = ref<MonitorMode>('source')
const showSubtitles = ref(false)
let captionFrame: number | null = null
const sourcePlaying = ref(false)
const sequence = shallowRef<SequencePreviewState | null>(null)
const playbackIssue = ref(false)
const previewStatus = ref<'more' | 'finished' | null>(null)
const exportStatus = ref<'downloaded' | 'failedDownload' | 'downloadedSrt' | 'failedSrtDownload' | null>(null)
const includeAudio = ref(true)
let playAttempt = 0
let editStart = 0, editEnd = 0
const finishedAt = ref<number | null>(null)
const ready = computed(() => durationMs.value > 0)

const cues = computed(() => subtitles.value?.cues ?? [])
const kept = shallowRef<ReadonlySet<number>>(new Set())
const parts = computed(() => localCutParts(cues.value, kept.value, durationMs.value))
const spans = computed(() => editSpans(parts.value))
const total = computed(() => spans.value.at(-1)?.editEndMs ?? 0)
const positionMs = computed(() => finishedAt.value ?? (sequence.value
  ? Math.min(total.value, editStart + sequence.value.played_ms)
  : sourceToEdit(parts.value, sourceMs.value)))
const outsideCount = computed(() => ready.value ? cues.value.filter(cue => cue.start_ms >= durationMs.value).length : 0)
const clippedCount = computed(() => ready.value
  ? cues.value.filter(cue => cue.start_ms < durationMs.value && cue.end_ms > durationMs.value).length : 0)
const currentCues = computed<readonly LocalCue[]>((previous = []) => {
  const at = captionMs.value
  const current = ready.value && at < durationMs.value ? cues.value.filter(cue =>
    cue.start_ms <= at && at < cue.end_ms && (monitorMode.value === 'source' || kept.value.has(cue.id))) : []
  return current.length === previous.length && current.every((cue, index) => cue === previous[index]) ? previous : current
})
const activeCue = computed(() => currentCues.value[0]?.id)
const query = ref(''), page = ref(0)
const cueList = ref<HTMLOListElement | null>(null)
const pageSize = 12
const matched = computed(() => {
  const word = query.value.trim().toLowerCase()
  return word ? cues.value.filter(cue => cue.text.toLowerCase().includes(word)) : cues.value
})
const pageCount = computed(() => Math.max(1, Math.ceil(matched.value.length / pageSize)))
const shownCues = computed(() => matched.value.slice(page.value * pageSize, (page.value + 1) * pageSize))
watch(query, () => { page.value = 0 })
watch([query, page], () => { if (cueList.value) cueList.value.scrollTop = 0 }, { flush: 'post' })

const preview = new SequencePreview((state, reason) => {
  sequence.value = state
  if (!state && player.value) player.value.muted = false
  if (reason === 'finished') {
    finishedAt.value = editEnd
    previewStatus.value = editEnd < total.value ? 'more' : 'finished'
  } else if (reason === 'failed') playbackIssue.value = true
})
watch(includeAudio, value => {
  if (sequence.value && player.value) player.value.muted = !value
  exportStatus.value = null
})
watch(showSubtitles, value => {
  if (value) scheduleCaptionFrame()
  else cancelCaptionFrame()
})
watch(locale, lang => {
  document.documentElement.lang = lang
  document.title = 'LiveCut AI · ' + copy[lang].local
}, { immediate: true })

function selectLocale(lang: Locale) {
  if (locale.value === lang) return
  const url = new URL(location.href)
  url.searchParams.set('lang', lang)
  history.replaceState(null, '', url)
  locale.value = lang
}
function selectedFile(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.item(0)
  input.value = ''
  return file
}
function stopPlayback() {
  cancelCaptionFrame()
  playAttempt++
  preview.cancel()
  player.value?.pause()
  sourcePlaying.value = false
  finishedAt.value = null
  previewStatus.value = null
}
function removeVideo() {
  stopPlayback()
  if (player.value) {
    player.value.removeAttribute('src')
    player.value.load()
  }
  if (media.value) URL.revokeObjectURL(media.value.url)
  media.value = null
  durationMs.value = sourceMs.value = sourceAspect.value = captionMs.value = 0
  monitorMode.value = 'source'
  kept.value = new Set()
  playbackIssue.value = false
  exportStatus.value = null
}
function chooseVideo(event: Event) {
  const file = selectedFile(event)
  if (!file) return
  videoIssue.value = null
  if (!file.size || !/\.mp4$/i.test(file.name)) {
    videoIssue.value = 'invalidVideo'
    return
  }
  try {
    const url = URL.createObjectURL(file)
    removeVideo()
    media.value = { filename: file.name, url }
  } catch { videoIssue.value = 'unreadableVideo' }
}
async function chooseSrt(event: Event) {
  const file = selectedFile(event)
  if (!file) return
  const read = ++fileRead
  srtIssue.value = null
  readingSrt.value = false
  if (!/\.srt$/i.test(file.name)) {
    srtIssue.value = { code: 'SRT_WRONG_TYPE' }
    return
  }
  if (file.size > maxSrtBytes) {
    srtIssue.value = { code: 'SRT_TOO_LARGE' }
    return
  }
  readingSrt.value = true
  try {
    const buffer = await file.arrayBuffer()
    if (read !== fileRead) return
    const text = new TextDecoder('utf-8', { fatal: true }).decode(buffer)
    const parsed = parseLocalSrt(text)
    stopPlayback()
    subtitles.value = { filename: file.name, cues: parsed }
    showSubtitles.value = true
    monitorMode.value = 'source'
    kept.value = new Set()
    query.value = ''
    page.value = 0
    playbackIssue.value = false
    exportStatus.value = null
  } catch (error) {
    if (read === fileRead) srtIssue.value = error instanceof LocalSrtError ? error : { code: 'SRT_READ_ERROR' }
  } finally {
    if (read === fileRead) readingSrt.value = false
  }
}
function currentMedia(event: Event) {
  const video = player.value
  return video && video === event.currentTarget && media.value && video.getAttribute('src') === media.value.url
    ? video : null
}
function videoMetadata(event: Event) {
  const video = currentMedia(event)
  if (!video) return
  const ms = Math.floor(video.duration * 1000)
  if (!Number.isSafeInteger(ms) || ms <= 0 || !video.videoHeight || !video.videoWidth) {
    videoFailed(event)
    return
  }
  durationMs.value = ms
  sourceAspect.value = video.videoWidth / video.videoHeight
  readPosition(video)
}
function videoFailed(event: Event) {
  if (!currentMedia(event)) return
  removeVideo()
  videoIssue.value = 'unreadableVideo'
}
function readPosition(video: HTMLVideoElement) {
  sourceMs.value = Math.max(0, Math.min(durationMs.value, Math.round(video.currentTime * 1000)))
  readCaptionPosition(video)
  sourcePlaying.value = !video.paused && !video.ended
}
function readCaptionPosition(video: HTMLVideoElement) {
  captionMs.value = localCaptionTimeMs(video.currentTime)
}
function captionTick() {
  captionFrame = null
  const video = player.value
  if (!video || !showSubtitles.value || video.paused || video.ended) return
  readCaptionPosition(video)
  scheduleCaptionFrame()
}
function scheduleCaptionFrame() {
  const video = player.value
  if (captionFrame === null && showSubtitles.value && video && !video.paused && !video.ended) {
    captionFrame = window.requestAnimationFrame(captionTick)
  }
}
function cancelCaptionFrame() {
  if (captionFrame !== null) window.cancelAnimationFrame(captionFrame)
  captionFrame = null
}
function onMedia(event: Event) {
  const video = currentMedia(event)
  if (!video) return
  switch (event.type) {
    case 'seeking': preview.seeking(video); break
    case 'seeked': preview.seeked(video); break
    case 'pause': preview.pause(video); break
    case 'ended': preview.ended(video); break
    default: preview.timeUpdate(video)
  }
  readPosition(video)
  scheduleCaptionFrame()
}
function seekSource(ms: number, mode: MonitorMode = 'source') {
  const video = player.value
  if (!video || !ready.value) return
  stopPlayback()
  monitorMode.value = mode
  playbackIssue.value = false
  try {
    video.currentTime = Math.max(0, Math.min(durationMs.value, ms)) / 1000
    readPosition(video)
  } catch { playbackIssue.value = true }
}
function seekCut(ms: number) {
  const position = editToSource(parts.value, ms)
  if (!position) return
  seekSource(position.sourceMs, 'cut')
  if (!playbackIssue.value && ms === total.value) finishedAt.value = ms
}
function seekCue(cue: LocalCue) {
  seekSource(cue.start_ms)
  player.value?.scrollIntoView({ block: 'nearest' })
}
async function playSource() {
  const video = player.value
  if (!video || !ready.value) return
  if (sourcePlaying.value && !sequence.value) { stopPlayback(); return }
  stopPlayback()
  monitorMode.value = 'source'
  video.muted = false
  playbackIssue.value = false
  const attempt = playAttempt
  try {
    if (video.ended || sourceMs.value >= durationMs.value) video.currentTime = 0
    await video.play()
  } catch {
    if (attempt === playAttempt) playbackIssue.value = true
  }
}
function playCut() {
  const video = player.value
  if (!video || !ready.value || !total.value) return
  if (sequence.value) { stopPlayback(); return }
  const start = positionMs.value !== null && positionMs.value < total.value ? positionMs.value : 0
  const position = editToSource(parts.value, start)
  if (!position) return
  const group = parts.value.slice(position.partIndex, position.partIndex + 12)
  playAttempt++
  editStart = start
  editEnd = spans.value[position.partIndex + group.length - 1]!.editEndMs
  monitorMode.value = 'cut'
  finishedAt.value = null
  previewStatus.value = null
  playbackIssue.value = false
  video.muted = !includeAudio.value
  void preview.start(video, { id: 'local-cut', parkInsideEnd: true, parts: [
    { start_ms: position.sourceMs, end_ms: group[0]!.end_ms }, ...group.slice(1),
  ] })
}
function toggleCue(cue: LocalCue, event: Event) {
  if (!ready.value || cue.start_ms >= durationMs.value) return
  const enabled = (event.currentTarget as HTMLInputElement).checked
  const next = new Set(kept.value)
  if (enabled) next.add(cue.id)
  else next.delete(cue.id)
  stopPlayback()
  kept.value = next
  exportStatus.value = null
}
function downloadFile(text: string, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  try { link.click() } finally { link.remove() }
}
function downloadOtio() {
  if (!media.value || !total.value) return
  try {
    const { filename } = media.value
    const title = filename.slice(0, -4).trim() || t.value.defaultTimeline
    const json = localOtio(parts.value, title, { filename, durationMs: durationMs.value, includeAudio: includeAudio.value })
    downloadFile(json, 'livecut-timeline.otio', 'application/json;charset=utf-8')
    exportStatus.value = 'downloaded'
  } catch { exportStatus.value = 'failedDownload' }
}
function downloadSrt() {
  if (!total.value) return
  try {
    const srt = localCutSrt(cues.value, kept.value, durationMs.value)
    if (!srt) {
      exportStatus.value = 'failedSrtDownload'
      return
    }
    downloadFile(srt, 'livecut-subtitles.srt', 'application/x-subrip;charset=utf-8')
    exportStatus.value = 'downloadedSrt'
  } catch { exportStatus.value = 'failedSrtDownload' }
}
onBeforeUnmount(() => {
  fileRead++
  removeVideo()
})
</script>

<template>
  <div class="preview-shell local-shell">
    <nav class="preview-header">
      <div class="preview-brand"><span class="preview-mark" aria-hidden="true">L</span><strong>LiveCut AI</strong><span class="preview-brand-note">{{ t.local }}</span></div>
      <div class="preview-header-actions">
        <div class="preview-languages" role="group" :aria-label="t.language">
          <button type="button" lang="zh-CN" :aria-pressed="locale === 'zh-CN'" @click="selectLocale('zh-CN')">中文</button>
          <button type="button" lang="en" :aria-pressed="locale === 'en'" @click="selectLocale('en')">English</button>
        </div>
        <a :href="sampleUrl" class="preview-link">{{ t.back }}</a>
      </div>
    </nav>

    <main class="preview-main">
      <header class="preview-intro local-intro">
        <div><h1>{{ t.title }}</h1><p class="preview-description">{{ t.intro }}</p></div>
        <p class="local-privacy">{{ t.privacy }}</p>
      </header>

      <section class="preview-panel local-files" :aria-label="t.files">
        <div class="local-file">
          <label class="local-file-label" for="local-video">{{ t.mp4 }}</label>
          <div class="local-picker">
            <span class="preview-button" aria-hidden="true">{{ media ? t.replace : t.choose }}</span>
            <input id="local-video" class="local-file-input" type="file" accept=".mp4,video/mp4"
              aria-describedby="local-video-status" @change="chooseVideo">
          </div>
          <p id="local-video-status" class="local-file-status" role="status">
            <template v-if="media"><strong>{{ media.filename }}</strong><span v-if="!ready">{{ t.loadingVideo }}</span></template>
            <template v-else>{{ t.noVideo }}</template>
          </p>
          <p v-if="videoIssue" class="local-error" role="alert">{{ t[videoIssue] }}</p>
        </div>
        <div class="local-file">
          <label class="local-file-label" for="local-subtitles">{{ t.srt }}</label>
          <div class="local-picker">
            <span class="preview-button" aria-hidden="true">{{ subtitles ? t.replace : t.choose }}</span>
            <input id="local-subtitles" class="local-file-input" type="file" accept=".srt,application/x-subrip"
              aria-describedby="local-subtitles-status" @change="chooseSrt">
          </div>
          <p id="local-subtitles-status" class="local-file-status" role="status">
            <span v-if="readingSrt">{{ t.loadingSrt }}</span>
            <strong v-else-if="subtitles">{{ subtitles.filename }}</strong>
            <template v-else>{{ t.noSrt }}</template>
          </p>
          <p v-if="srtMessage" class="local-error" role="alert">{{ srtMessage }}</p>
        </div>
      </section>

      <div class="local-workbench">
        <section class="preview-panel preview-watch" aria-labelledby="local-monitor-heading">
          <header class="preview-panel-heading"><h2 id="local-monitor-heading">{{ t.monitor }}</h2><span class="preview-current-mode">{{ t[monitorMode] }}</span></header>
          <div class="preview-monitor local-monitor">
            <video v-if="media" :key="media.url" ref="player" :src="media.url" :aria-label="t.monitor" preload="metadata" playsinline
              @loadedmetadata="videoMetadata" @error="videoFailed" @timeupdate="onMedia" @playing="onMedia"
              @seeking="onMedia" @seeked="onMedia" @pause="onMedia" @ended="onMedia" />
            <p v-else>{{ t.chooseVideo }}</p>
            <div v-if="showSubtitles && currentCues.length" class="local-captions" aria-hidden="true">
              <span v-for="cue in currentCues" :key="cue.id" class="local-caption-line">{{ cue.text }}</span>
            </div>
          </div>
          <div class="local-source-control">
            <input type="range" min="0" :max="durationMs" step="1" :value="sourceMs" :disabled="!ready"
              :aria-label="t.sourcePosition" :aria-valuetext="topicTime(sourceMs)"
              @input="seekSource(($event.target as HTMLInputElement).valueAsNumber)">
            <span class="preview-clock"><b>{{ topicTime(sourceMs) }}</b> / {{ topicTime(durationMs) }}</span>
          </div>
          <div class="preview-transport local-transport">
            <button type="button" class="preview-button preview-primary" :disabled="!ready || !total" @click="playCut">{{ sequence ? t.pauseCut : t.playCut }}</button>
            <button type="button" class="preview-button" :disabled="!ready" @click="playSource">{{ sourcePlaying && !sequence ? t.pauseSource : t.playSource }}</button>
            <label class="local-option"><input v-model="showSubtitles" type="checkbox" :disabled="!subtitles">{{ t.showSubtitles }}</label>
          </div>
          <p v-if="playbackIssue" class="local-playback-error local-error" role="alert">{{ t.failedPlayback }}</p>
        </section>

        <section class="preview-panel preview-transcript local-transcript" aria-labelledby="local-transcript-heading">
          <header class="preview-panel-heading"><h2 id="local-transcript-heading">{{ t.transcript }}</h2><span class="preview-panel-count">{{ t.count(kept.size, cues.length) }}</span></header>
          <template v-if="subtitles">
            <div class="local-transcript-tools">
              <input v-model="query" type="search" :aria-label="t.search" :placeholder="t.search">
              <p v-if="!ready" class="local-transcript-notice">{{ t.needVideo }}</p>
              <p v-if="outsideCount" class="local-transcript-notice">{{ t.outside(outsideCount) }}</p>
              <p v-if="clippedCount" class="local-transcript-notice">{{ t.clipped(clippedCount) }}</p>
            </div>
            <ol v-if="shownCues.length" ref="cueList" class="preview-lines local-lines">
              <li v-for="cue in shownCues" :key="cue.id" class="preview-line"
                :class="{ 'line-current': ready && activeCue === cue.id, 'line-kept': kept.has(cue.id) }">
                <button type="button" class="preview-line-text" :disabled="!ready || cue.start_ms >= durationMs"
                  :aria-current="ready && activeCue === cue.id ? 'true' : undefined" @click="seekCue(cue)">
                  <time>{{ topicTime(cue.start_ms) }} – {{ topicTime(cue.end_ms) }}</time><span class="local-cue-text">{{ cue.text }}</span>
                  <small v-if="ready && cue.start_ms >= durationMs">{{ t.outsideCue }}</small>
                  <small v-else-if="ready && cue.end_ms > durationMs">{{ t.clippedCue }}</small>
                </button>
                <label class="preview-keep"><input type="checkbox" :checked="kept.has(cue.id)" :aria-label="t.keepCue(cue.id)"
                  :disabled="!ready || cue.start_ms >= durationMs" @change="toggleCue(cue, $event)"><span aria-hidden="true">{{ t.keep }}</span></label>
              </li>
            </ol>
            <p v-else class="local-empty" role="status">{{ t.noMatches }}</p>
            <div v-if="pageCount > 1" class="local-pager">
              <button type="button" class="preview-button" :disabled="page === 0" @click="page--">{{ t.previous }}</button>
              <p role="status">{{ t.page(page + 1, pageCount) }}</p>
              <button type="button" class="preview-button" :disabled="page + 1 === pageCount" @click="page++">{{ t.next }}</button>
            </div>
          </template>
          <p v-else class="local-empty">{{ t.chooseSrt }}</p>
        </section>

        <section class="preview-panel preview-timeline" aria-labelledby="local-timeline-heading">
          <header class="preview-panel-heading"><h2 id="local-timeline-heading">{{ t.timeline }}</h2><span v-if="total" class="preview-panel-count">{{ topicTime(total) }}</span></header>
          <div class="preview-timeline-body">
            <CutScrubber v-if="total && media" :key="media.url" :parts="parts" :position-ms="positionMs" :locale="locale"
              :video-url="media.url" :source-aspect="sourceAspect" @seek="seekCut" />
            <p v-else class="preview-empty">{{ t.selectCues }}</p>
            <p v-if="parts.length > 12" class="local-preview-note">{{ t.previewLimit }}</p>
            <p class="local-preview-note" role="status" :class="{ 'preview-screen-reader': !previewStatus }">{{ previewStatus ? t[previewStatus] : '' }}</p>
          </div>
          <div class="preview-handoff">
            <div class="preview-handoff-copy">
              <p id="local-handoff-instructions">{{ t.handoff }}</p>
              <p id="local-srt-handoff">{{ t.srtHandoff }}</p>
              <p v-if="exportStatus" class="preview-handoff-status" :data-error="exportStatus === 'failedDownload' || exportStatus === 'failedSrtDownload'"
                role="status">{{ t[exportStatus] }}</p>
            </div>
            <div class="local-export">
              <label class="local-option"><input v-model="includeAudio" type="checkbox">{{ t.audio }}</label>
              <button type="button" class="preview-button" :disabled="!total"
                aria-describedby="local-srt-handoff" @click="downloadSrt">{{ t.downloadSrt }}</button>
              <button type="button" class="preview-button preview-primary" :disabled="!total"
                aria-describedby="local-handoff-instructions" @click="downloadOtio">{{ t.download }}</button>
            </div>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>
