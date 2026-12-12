<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { editSpans, sourceToEdit } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewState } from '../src/sequencePreview'
import { parseTopicTime, topicTime } from '../src/topics'
import { transcriptTime } from '../src/transcriptSearch'
import { downloadBlob, useMp4Export } from '../src/useMp4Export'
import { createCs50RangeSource, cs50VideoSha256, cs50VideoUrl } from './cs50RangeSource'
import { courseCutOtio, maxCourseParts, readCourseCut, validCourseCut } from './cs50Cut'
import { parseLocalOtio } from './localOtio'
import { localSrtForParts, type LocalCue } from './localCut'
import { loadCs50Transcript } from './cs50Transcript'
import LocalChatCut from './LocalChatCut.vue'
import PreviewShareFeedback from './PreviewShareFeedback.vue'
import './replay.css'

declare const __CS50_ROUGH_CUT_OTIO__: string
const courseUrl = 'https://cs50.harvard.edu/web/weeks/0/'
const licenseUrl = 'https://cs50.harvard.edu/web/license/'
const runDoc = 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/37-按需求检索与剪辑方案.md'
const exactBrief = 'Make one beginner-friendly recap in at most 2 minutes. Keep the nested list example that explains which items ul > li and ul li match, then keep the Sass success-message example that explains how it inherits shared message styles and sets its own background color. Keep the original order. Skip the Bootstrap section, the separate warning and danger examples, and the course recap.'
const copy = {
  'zh-CN': {
    language: '显示语言', back: '返回长视频实测', title: '试听这份 CS50 粗剪',
    intro: '从 CS50 官方原片连续回放两段讲解。可以改剪点、分享和导出，无需安装或配置密钥。',
    adjustedIntro: '这是从 CS50 官方原片选出的自定义剪辑。可以直接回放、继续修改，或恢复原始实测剪点。',
    invalidLink: '链接中的剪点无效，已载入原始实测选段。',
    chat: '按主题试剪这堂课', chatHint: '读取 CS50 官方英文字幕（约 214 KiB），在浏览器里从两小时课程找片段。无需密钥。',
    chatCancel: '取消读取', chatError: '未能读取或核验官方字幕。可重试，也可以继续回放和手动调整。',
    inspecting: '候选片段', srt: '导出成片字幕 SRT',
    cssTitle: '为什么蓝色规则写在后面，Hello 仍是红色？',
    cssIntro: 'Codex 从关键词附近的 57 条英文字幕中选了 4 段，合计 55.120 秒。点下方按钮可核对剪辑要求、换个问题或试剪。',
    cssNames: ['类型、类和 ID 的优先级', '给 div 设置蓝色', '用 #Foo 覆盖为红色', '交换顺序后为何仍然是红色'],
    excerpt: (n: number) => `选段 ${n}`, add: '添加选段', remove: (n: number) => `移除第 ${n} 段`,
    video: 'CS50 官方原片选段播放器', play: '回放整条粗剪', stop: '停止', mute: '静音',
    cut: '粗剪时间', source: '原片时间', parts: '实测选段', adjustedParts: '当前选段',
    request: '原始剪辑要求', exactBrief: '查看实际提交的英文要求', runDoc: '查看实测记录',
    requestSummary: '给初学者做一份两分钟内的回顾，按原片顺序讲清两种列表选择器和 Sass 成功提示，跳过 Bootstrap、警告和危险提示示例以及课程回顾。',
    names: ['直接子元素与后代选择器', 'Sass 公共样式与成功提示'],
    reasons: ['比较 ul > li 与 ul li 分别匹配哪些列表项。', '交代公共样式如何继承，以及成功提示为何是绿色。'], part: '仅回放这一段',
    original: '在 CS50 播放器回看', fallbackNote: '官方播放器链接使用向外取整的秒数，上方显示精确选段边界。', idle: '点击回放后才连接 CS50 官方原片，不需要下载整场视频。',
    loading: '正在连接或缓冲官方原片…', playing: '正在按选段顺序播放。', stopped: '已停止。可以重新播放整条或任意一段。',
    finished: '本次选段已播放完毕。', failed: '未能播放官方原片。请重试，或使用下方 CS50 播放器链接。',
    timelineFailed: '记录的时间线未通过校验。请返回实测页查看原片链接。',
    durationNote: '原始实测选段合计 113.860 秒，当时导出的 MP4 为 113.917 秒。',
    attribution: '原片来自 Brian Yu 的 CS50 Web Programming with Python and JavaScript（2020）。视频直接由 CS50 官方 CDN 提供。',
    course: '课程与来源说明', edit: '选择本机原片继续精剪', timeline: '下载已记录的 OTIO', ownVideo: '用 AI 粗剪自己的视频',
    share: '分享当前剪辑', shareLabel: '粗剪回放链接', shareManual: '复制链接，对方打开就能回放已应用的选段。', copied: '已复制回放链接。', closeShare: '关闭链接',
    repository: 'GitHub 项目',
    sample: '试剪 25 秒样片',
    refine: '在网页改剪点', inPoint: '入点', outPoint: '出点', apply: '应用剪点', reset: '恢复实测剪点',
    refineHint: '输入原片时间，例如 01:19:41.000。最多 12 段，合计不超过 3 分钟。预览、分享和导出使用已应用的剪点。',
    invalidCut: '请填写有效的入点和出点，按原片顺序排列且不重叠，合计最多 3 分钟。',
    appliedCut: '已应用剪点。可以试听或导出。',
    mp4: '导出有声 MP4', otio: '导出当前 OTIO', stopExport: '取消导出', compatibility: '此浏览器无法编码 MP4。可以导出 OTIO。',
    mp4Hint: '导出按需读取官方 360p 原片，在浏览器生成带课程署名与许可证的 MP4。',
    mp4Working: '正在读取选段并生成 MP4…', mp4Downloaded: '已生成 MP4。', mp4Canceled: '已取消 MP4 导出。',
    mp4Failed: 'MP4 导出失败。请重试，或下载 OTIO 后用本机原片继续。',
    mp4SourceError: '无法读取或校验官方原片。请重试，或下载 OTIO 后用本机原片继续。',
    progress: '已播放的粗剪时长',
  },
  en: {
    language: 'Display language', back: 'Back to the long-video test', title: 'Listen to this CS50 rough cut',
    intro: 'Play two excerpts from the official CS50 lecture. Adjust the cut, share it or export it without installing anything or entering an API key.',
    adjustedIntro: 'This cut has custom in and out points. Play it, refine it or restore the original selection.',
    invalidLink: 'The link contains invalid cut points. The original recorded selection is shown.',
    chat: 'Try a topic cut', chatHint: 'Load the official CS50 English subtitles (214 KiB) and find clips across two hours in your browser. No API key needed.',
    chatCancel: 'Cancel loading', chatError: 'Could not load or verify the official subtitles. Retry or keep playing and trimming manually.',
    inspecting: 'Candidate clip', srt: 'Export cut subtitles (SRT)',
    cssTitle: 'Why is Hello still red when the blue rule comes last?',
    cssIntro: 'Codex selected four clips totaling 55.120 seconds from 57 English cues near two keywords. Review the brief or try a different question.',
    cssNames: ['Type, class and ID specificity', 'Make the div blue', 'Override it with a red #Foo rule', 'Reverse the rules and explain why red still wins'],
    excerpt: (n: number) => `Excerpt ${n}`, add: 'Add excerpt', remove: (n: number) => `Remove excerpt ${n}`,
    video: 'Official CS50 source interval player', play: 'Play the full cut', stop: 'Stop', mute: 'Mute',
    cut: 'Cut time', source: 'Source time', parts: 'Recorded intervals', adjustedParts: 'Current intervals',
    request: 'Original editing brief', exactBrief: 'Read the exact brief', runDoc: 'Read the test record',
    requestSummary: 'Make a recap for beginners in at most two minutes. Keep the selector comparison and the Sass success message in source order. Skip Bootstrap, the separate warning and danger examples, and the course recap.',
    names: ['Direct-child and descendant selectors', 'Shared Sass styles and the success message'],
    reasons: ['Shows which list items ul > li and ul li match.', 'Explains how the success message inherits the shared styles and gets its green background.'], part: 'Play this interval',
    original: 'Review in the CS50 player', fallbackNote: 'Official player links use outward-rounded seconds; exact selected boundaries appear above.', idle: 'Playback connects to the official CS50 source only after your click. No full-video download is needed.',
    loading: 'Connecting to or buffering the official source…', playing: 'Playing the retained intervals in order.', stopped: 'Stopped. Replay the full cut or any interval.',
    finished: 'The selected playback has finished.', failed: 'The official video could not play. Retry or use the CS50 player links below.',
    timelineFailed: 'The recorded timeline could not be validated. Return to the test page for the source links.',
    durationNote: 'The original selection totaled 113.860 seconds. The MP4 exported in that test ran for 113.917 seconds.',
    attribution: 'Source: Brian Yu, CS50 Web Programming with Python and JavaScript (2020). Video streams directly from the official CS50 CDN.',
    course: 'Course and source information', edit: 'Choose the local source and refine this cut', timeline: 'Download the recorded OTIO', ownVideo: 'Use AI to cut your own video',
    share: 'Share this cut', shareLabel: 'Rough cut replay link', shareManual: 'Copy this link to share the applied cut points.', copied: 'Replay link copied.', closeShare: 'Close link',
    repository: 'View on GitHub',
    sample: 'Try editing the 25-second sample',
    refine: 'Adjust the cut in your browser', inPoint: 'In point', outPoint: 'Out point', apply: 'Apply cut points', reset: 'Restore recorded cut',
    refineHint: 'Enter source times, such as 01:19:41.000. Keep up to 12 excerpts totaling 3 minutes or less. Playback, sharing and export use the applied cut points.',
    invalidCut: 'Enter valid in and out points in source order without overlap. Keep the combined cut under or equal to 3 minutes.',
    appliedCut: 'Cut points applied. Preview or export the cut.',
    mp4: 'Export MP4 with audio', otio: 'Export current OTIO', stopExport: 'Cancel export', compatibility: 'This browser cannot encode MP4. You can export OTIO.',
    mp4Hint: 'The browser reads the required bytes from the official 360p video. The exported MP4 includes course and license credits.',
    mp4Working: 'Reading the intervals and generating MP4…', mp4Downloaded: 'MP4 generated.', mp4Canceled: 'MP4 export canceled.',
    mp4Failed: 'MP4 export failed. Retry or download OTIO and continue with the local source.',
    mp4SourceError: 'The official video could not be read or verified. Retry or download OTIO and continue with the local source.',
    progress: 'Played cut duration',
  },
}
type Locale = keyof typeof copy
type Status = 'idle' | 'loading' | 'playing' | 'stopped' | 'finished' | 'failed'
const search = new URL(location.href).searchParams
const requested = search.getAll('lang')
const locale = ref<Locale>(requested.length === 1 && requested[0] === 'zh-CN' ? 'zh-CN' : 'en')
const t = computed(() => copy[locale.value])
const landing = computed(() => locale.value === 'zh-CN' ? './start.html' : './start.en.html')
const overview = computed(() => `${landing.value}#whole-course-cut`)
const sample = computed(() => `./?lang=${locale.value}&case=short`)
const runRecord = computed(() => `${runDoc}#whole-course-bridge-run${locale.value === 'en' ? '-en' : ''}`)
const player = ref<HTMLVideoElement | null>(null), sequence = shallowRef<SequencePreviewState | null>(null)
const monitor = ref<HTMLElement | null>(null), shareButton = ref<HTMLButtonElement | null>(null)
const shareFeedback = shallowRef<{ state: 'copied' } | { state: 'manual'; focusLink: boolean } | null>(null)
const status = ref<Status>('idle'), cutMs = ref(0), sourceMs = ref(0), muted = ref(false), selectedPart = ref<number | null>(null)
const timeline = (() => { try { return parseLocalOtio(__CS50_ROUGH_CUT_OTIO__) } catch { return null } })()
const recordedParts = timeline?.parts ?? []
const valid = recordedParts.length === 2 && timeline?.source.sha256 === cs50VideoSha256 && timeline.source.filename === 'lecture0-360p.mp4'
  && validCourseCut(recordedParts, timeline.source.durationMs)
const sharedParts = valid && timeline ? readCourseCut(search, timeline.source.durationMs) : null
const invalidLink = ref(search.has('cut') && !sharedParts)
const parts = shallowRef<readonly SequencePreviewPart[]>(sharedParts ?? recordedParts)
const spans = computed(() => editSpans(parts.value))
const total = computed(() => spans.value.at(-1)?.editEndMs ?? 0)
const candidate = shallowRef<SequencePreviewPart | null>(null)
const monitorTotal = computed(() => candidate.value ? candidate.value.end_ms - candidate.value.start_ms : total.value)
const adjusted = computed(() => parts.value.length !== recordedParts.length || parts.value.some((part, index) =>
  part.start_ms !== recordedParts[index]?.start_ms || part.end_ms !== recordedParts[index]?.end_ms))
const cutParam = computed(() => adjusted.value
  ? parts.value.map(({ start_ms, end_ms }) => `${start_ms}-${end_ms}`).join(',') : '')
const cssExample = computed(() => cutParam.value === '4518980-4524510,4533930-4548320,4553270-4561670,4570580-4597380')
const heading = computed(() => cssExample.value ? t.value.cssTitle : t.value.title)
const intro = computed(() => cssExample.value ? t.value.cssIntro : adjusted.value ? t.value.adjustedIntro : t.value.intro)
const shareUrl = computed(() => {
  const url = new URL(location.href)
  url.search = new URLSearchParams({ lang: locale.value }).toString()
  if (cutParam.value) url.searchParams.set('cut', cutParam.value)
  url.hash = ''
  return url.href
})
const localEditor = computed(() => {
  const params = new URLSearchParams({ lang: locale.value, timeline: 'cs50' })
  if (cutParam.value) params.set('cut', cutParam.value)
  return './local.html?' + params
})
const editing = ref(false)
const editPanel = ref<HTMLElement | null>(null)
const fields = ref(timeFields(parts.value))
const cues = shallowRef<readonly LocalCue[] | null>(null)
const subtitlesLoading = shallowRef<AbortController | null>(null)
const subtitlesFailed = ref(false)
const beforeChat = shallowRef<{ parts: readonly SequencePreviewPart[]; draft: ReturnType<typeof timeFields> } | null>(null)
watch(fields, () => { beforeChat.value = null }, { deep: true, flush: 'sync' })
const srt = computed(() => cues.value ? localSrtForParts(cues.value, parts.value) : '')
const editStatus = ref<'invalidCut' | 'appliedCut' | null>(null)
const mp4 = useMp4Export()
const exportBusy = computed(() => mp4.progress.value !== null)
const exportMessage = computed(() => {
  if (exportBusy.value && !mp4.stopping.value) return t.value.mp4Working
  const feedback = mp4.feedback.value
  if (!feedback) return ''
  if (feedback.key === 'mp4Downloaded') return t.value.mp4Downloaded
  if (feedback.key === 'mp4Canceled') return t.value.mp4Canceled
  return feedback.key === 'mp4SourceError' ? t.value.mp4SourceError : t.value.mp4Failed
})
const showCover = computed(() => status.value === 'idle' || status.value === 'stopped' || status.value === 'failed')
let attempt = 0, stopped = false, timer: ReturnType<typeof setTimeout> | undefined
let shareAttempt = 0
let waiting: { token: number; parts: readonly SequencePreviewPart[] } | null = null
let rangeBase = 0, rangeEnd = 0
const preview = new SequencePreview((value, reason) => {
  sequence.value = value
  if (value) cutMs.value = rangeBase + value.played_ms
  else if (reason === 'finished') { cutMs.value = rangeEnd; status.value = 'finished'; clearTimeout(timer) }
  else if (reason === 'failed') { status.value = 'failed'; clearTimeout(timer) }
  else if (reason === 'cancelled' && status.value !== 'failed') status.value = 'stopped'
})
watch(shareUrl, url => {
  shareAttempt++
  shareFeedback.value = null
  document.documentElement.lang = locale.value
  document.title = `${heading.value} · LiveCut AI`
  history.replaceState(null, '', url)
}, { immediate: true })
function fallback(part: SequencePreviewPart) {
  return `https://video.cs50.io/zFZrkCIc2Oc?screen=HbCJtscq-U8&start=${Math.floor(part.start_ms / 1000)}&end=${Math.ceil(part.end_ms / 1000)}`
}
function timeFields(intervals: readonly SequencePreviewPart[]) {
  return intervals.map(({ start_ms, end_ms }) => ({ start: transcriptTime(start_ms, true), end: transcriptTime(end_ms, true) }))
}
function openEditing() {
  editing.value = true
  void nextTick(() => {
    editPanel.value?.focus({ preventScroll: true })
    editPanel.value?.scrollIntoView({ block: 'nearest' })
  })
}
function changeFields(removeIndex?: number) {
  if (exportBusy.value) return
  const entries = fields.value
  if (removeIndex === undefined) {
    if (entries.length >= maxCourseParts) return
    entries.push({ start: '', end: '' })
  } else {
    if (entries.length === 1 || !entries[removeIndex]) return
    entries.splice(removeIndex, 1)
  }
  editStatus.value = null
  const focus = Math.min(removeIndex ?? entries.length - 1, entries.length - 1)
  void nextTick(() => editPanel.value?.querySelector<HTMLInputElement>(`#course-replay-in-${focus}`)?.focus())
}
function dismissPreview() {
  stop(true)
  candidate.value = null
  status.value = 'idle'
  selectedPart.value = null
  cutMs.value = sourceMs.value = 0
}
function setParts(next: readonly SequencePreviewPart[]) {
  dismissPreview()
  parts.value = next
  invalidLink.value = false
  fields.value = timeFields(next)
  editStatus.value = 'appliedCut'
  mp4.cancel()
}
function applyCut() {
  if (!timeline || exportBusy.value) return
  const next = fields.value.map(({ start, end }) => ({
    start_ms: parseTopicTime(start) ?? -1,
    end_ms: parseTopicTime(end) ?? -1,
  }))
  if (!validCourseCut(next, timeline.source.durationMs)) {
    editStatus.value = 'invalidCut'
    return
  }
  setParts(next)
}
function resetCut() { if (!exportBusy.value) setParts(recordedParts) }
async function loadSubtitles() {
  if (subtitlesLoading.value) {
    subtitlesLoading.value.abort()
    subtitlesLoading.value = null
    return
  }
  if (stopped || !valid || cues.value) return
  const controller = new AbortController()
  subtitlesFailed.value = false
  subtitlesLoading.value = controller
  try {
    const verified = await loadCs50Transcript(controller.signal)
    if (!controller.signal.aborted) cues.value = verified
  } catch {
    if (!controller.signal.aborted) subtitlesFailed.value = true
  } finally {
    if (subtitlesLoading.value === controller) subtitlesLoading.value = null
  }
}
function applyChatCut(_source: number, previous: readonly SequencePreviewPart[], next: readonly SequencePreviewPart[]) {
  if (!timeline || !cues.value || previous !== parts.value || exportBusy.value || !validCourseCut(next, timeline.source.durationMs)) return
  const draft = fields.value
  setParts(next.map(({ start_ms, end_ms }) => ({ start_ms, end_ms })))
  beforeChat.value = { parts: previous, draft }
  editing.value = true
}
function undoChatCut() {
  const previous = beforeChat.value
  if (!previous || exportBusy.value) return
  setParts(previous.parts)
  fields.value = previous.draft
  editStatus.value = null
}
function exportSrt() {
  if (!srt.value || exportBusy.value) return
  downloadBlob(new Blob([srt.value], { type: 'application/x-subrip;charset=utf-8' }), 'cs50-cut.srt')
}
function exportOtio() {
  if (!valid || !timeline) return
  const json = courseCutOtio(timeline, parts.value)
  downloadBlob(new Blob([json], { type: 'application/json;charset=utf-8' }), 'cs50-refined-cut.otio')
}
function exportMp4() {
  if (!valid || exportBusy.value) return
  void mp4.start({
    source: createCs50RangeSource(), parts: parts.value, includeAudio: true, filename: 'cs50-web-cut.mp4',
    metadata: {
      title: 'CS50 Web Week 0 — edited excerpts',
      artist: 'Brian Yu',
      comment: `Trimmed and joined using LiveCut AI. Source: ${courseUrl} · CC BY-NC-SA 4.0: ${licenseUrl}`,
    },
  })
}
function releaseSource() {
  const video = player.value
  if (video) { video.pause(); video.removeAttribute('src'); video.load() }
}
function stop(release = false) {
  attempt++; waiting = null; clearTimeout(timer); preview.cancel(); player.value?.pause()
  if (status.value !== 'failed') status.value = 'stopped'
  if (release) releaseSource()
}
function fail() { stop(true); status.value = 'failed' }
function armTimeout() {
  clearTimeout(timer)
  const token = attempt
  timer = setTimeout(() => { if (!stopped && token === attempt && status.value === 'loading') fail() }, 40_000)
}
function begin(token: number, selected: readonly SequencePreviewPart[]) {
  const video = player.value
  if (stopped || token !== attempt || document.hidden || !video) return
  waiting = null
  void preview.start(video, { id: `cs50-${token}`, parts: selected, parkInsideEnd: true }).then(result => {
    if (!stopped && token === attempt && result === 'failed') fail()
  })
}
function play(partIndex: number | null = null, inspect: SequencePreviewPart | null = null) {
  const video = player.value
  if (!valid || stopped || document.hidden || !video || partIndex !== null && !spans.value[partIndex]) return
  stop()
  const token = ++attempt
  selectedPart.value = partIndex
  candidate.value = inspect
  const selected = inspect ? [inspect] : partIndex === null ? parts.value : [parts.value[partIndex]!]
  rangeBase = partIndex === null ? 0 : spans.value[partIndex]!.editStartMs
  rangeEnd = partIndex === null ? monitorTotal.value : spans.value[partIndex]!.editEndMs
  cutMs.value = rangeBase; sourceMs.value = selected[0]!.start_ms
  status.value = 'loading'; video.muted = muted.value; armTimeout()
  if (video.readyState >= 1 && video.getAttribute('src') === cs50VideoUrl) begin(token, selected)
  else {
    waiting = { token, parts: selected }
    video.preload = 'metadata'; video.src = cs50VideoUrl; video.load()
    // Prime playback inside the click's user activation. Metadata arrives before decoded media;
    // its handler seeks to the retained start before playback can show the opening of the course.
    void video.play().catch(() => { if (!stopped && token === attempt && waiting) fail() })
  }
}
function inspectClip(start_ms: number, end_ms: number) {
  playInterval(null, { start_ms, end_ms })
}
function playInterval(index: number | null, inspect: SequencePreviewPart | null = null) {
  if (!valid || document.hidden || stopped || !player.value) return
  play(index, inspect)
  const panel = monitor.value
  const screen = player.value.getBoundingClientRect()
  if (panel && (screen.top < 0 || screen.bottom > window.innerHeight)) {
    panel.focus({ preventScroll: true })
    panel.scrollIntoView({ block: 'start' })
  }
}
async function copyShareLink() {
  const token = ++shareAttempt
  const focus = document.activeElement
  shareFeedback.value = null
  try {
    await navigator.clipboard.writeText(shareUrl.value)
    if (token === shareAttempt) shareFeedback.value = { state: 'copied' }
  } catch {
    if (token === shareAttempt) {
      shareFeedback.value = { state: 'manual', focusLink: document.activeElement === focus || document.activeElement === shareButton.value }
    }
  }
}
function closeShare() {
  shareAttempt++
  shareFeedback.value = null
  shareButton.value?.focus({ preventScroll: true })
}
function onMedia(event: Event) {
  const video = player.value
  if (!video || event.target !== video || stopped) return
  if (video.getAttribute('src') !== cs50VideoUrl) { if (event.type === 'playing') video.pause(); return }
  if (event.type === 'loadedmetadata') {
    if (video.readyState < 1) return
    if (!timeline || !Number.isFinite(video.duration) || Math.abs(video.duration * 1000 - timeline.source.durationMs) > 100) { fail(); return }
    const pending = waiting
    if (pending) begin(pending.token, pending.parts)
  } else if (event.type === 'error') { if (video.getAttribute('src')) fail() }
  else if (event.type === 'playing') {
    if (!sequence.value) { video.pause(); return }
    clearTimeout(timer); status.value = 'playing'; preview.timeUpdate(video)
  } else if (event.type === 'seeking') preview.seeking(video)
  else if (event.type === 'seeked') preview.seeked(video)
  else if (event.type === 'pause') preview.pause(video)
  else if (event.type === 'ended') preview.ended(video)
  else if (event.type === 'ratechange') preview.rateChange(video)
  else if (event.type === 'waiting' && sequence.value) { status.value = 'loading'; armTimeout() }
  else preview.timeUpdate(video)
  const milliseconds = Math.floor(video.currentTime * 1000)
  if (!waiting && Number.isSafeInteger(milliseconds) && sourceToEdit(candidate.value ? [candidate.value] : parts.value, milliseconds) !== null) sourceMs.value = milliseconds
}
function toggleMute() { muted.value = !muted.value; if (player.value) player.value.muted = muted.value }
function hidden() { if (document.hidden) stop(true) }
onMounted(() => document.addEventListener('visibilitychange', hidden))
onBeforeUnmount(() => {
  stopped = true; shareAttempt++; subtitlesLoading.value?.abort(); stop(true)
  document.removeEventListener('visibilitychange', hidden)
})
</script>

<template>
  <div class="course-replay">
    <header class="replay-header">
      <a class="replay-brand" :href="overview">LiveCut AI</a>
      <div class="replay-header-actions">
        <a href="https://github.com/Lshiii/LiveCut-AI">{{ t.repository }}</a>
        <div class="replay-languages" role="group" :aria-label="t.language">
          <button type="button" lang="zh-CN" :aria-pressed="locale === 'zh-CN'" @click="locale = 'zh-CN'">中文</button>
          <button type="button" lang="en" :aria-pressed="locale === 'en'" @click="locale = 'en'">English</button>
        </div>
      </div>
    </header>
    <main>
      <h1>{{ heading }}</h1><p class="replay-intro">{{ intro }}</p>
      <p v-if="valid && invalidLink" role="alert">{{ t.invalidLink }}</p>
      <template v-if="valid">
        <div v-if="!cues" class="course-chat-intro">
          <button id="course-chat-load" type="button" @click="loadSubtitles">{{ subtitlesLoading ? t.chatCancel : t.chat }}</button>
          <p v-if="subtitlesFailed" role="alert">{{ t.chatError }}</p>
          <p v-else>{{ t.chatHint }}</p>
        </div>
        <LocalChatCut v-else :source="0" sample="course" :locale="locale" :duration-ms="timeline!.source.durationMs"
          :cues="cues" :ranges="parts" :busy="exportBusy" :can-undo="!!beforeChat"
          @apply="applyChatCut" @undo="undoChatCut" @seek="inspectClip" @dismiss-preview="candidate && dismissPreview()" />
      </template>
      <p v-if="!valid" role="alert">{{ t.timelineFailed }}</p>
      <div v-else class="replay-layout">
        <section ref="monitor" class="replay-monitor" tabindex="-1" :aria-label="t.video" :data-cover="showCover">
          <div class="replay-screen">
            <video id="course-replay-video" ref="player" preload="none" playsinline :aria-label="t.video"
              @loadedmetadata="onMedia" @loadeddata="onMedia" @playing="onMedia" @timeupdate="onMedia"
              @seeking="onMedia" @seeked="onMedia" @pause="onMedia" @ended="onMedia" @ratechange="onMedia" @waiting="onMedia" @error="onMedia" />
            <div v-if="showCover" class="replay-placeholder" aria-hidden="true">
              <strong>CS50 Web</strong>
              <span>{{ transcriptTime(timeline!.source.durationMs, true) }} → {{ topicTime(total) }}</span>
            </div>
          </div>
          <button id="course-replay-play" type="button" class="replay-primary replay-cta" @click="play()">
            <span v-if="showCover" aria-hidden="true">▶</span> {{ t.play }}
          </button>
          <div class="replay-clocks">
            <span>{{ candidate ? t.inspecting : t.cut }} <b id="course-replay-cut-time">{{ topicTime(cutMs) }}</b> / {{ topicTime(monitorTotal) }}</span>
            <span>{{ t.source }} <b id="course-replay-source-time">{{ status === 'idle' ? '—' : transcriptTime(sourceMs, true) }}</b></span>
          </div>
          <progress :max="monitorTotal" :value="cutMs" :aria-label="candidate ? t.inspecting : t.progress" />
          <div class="replay-controls">
            <button id="course-replay-stop" type="button" :disabled="status !== 'playing' && status !== 'loading'" @click="stop(true)">{{ t.stop }}</button>
            <button type="button" :aria-pressed="muted" @click="toggleMute">{{ t.mute }}</button>
            <button id="course-replay-share" ref="shareButton" type="button" @click="copyShareLink">{{ t.share }}</button>
            <button id="course-replay-edit" type="button" :aria-expanded="editing" aria-controls="course-replay-editor"
              @click="openEditing">{{ t.refine }}</button>
          </div>
          <p id="course-replay-status" role="status" aria-live="polite" :data-status="status">{{ t[status] }}</p>
          <div v-if="status === 'failed'" class="replay-fallback">
            <a v-if="selectedPart !== null" :href="fallback(parts[selectedPart]!)" target="_blank" rel="noopener noreferrer">{{ t.original }}</a>
            <a :href="sample">{{ t.sample }}</a>
          </div>
          <div class="replay-share-feedback">
            <PreviewShareFeedback id="course-replay-share-url" :url="shareUrl" :result="shareFeedback" :copy="t" @close="closeShare" />
          </div>
        </section>
        <section class="replay-intervals" aria-labelledby="replay-intervals-heading">
          <div v-if="!adjusted" class="replay-brief">
            <h2>{{ t.request }}</h2>
            <p>{{ t.requestSummary }}</p>
            <details>
              <summary>{{ t.exactBrief }}</summary>
              <p lang="en">{{ exactBrief }}</p>
            </details>
            <a :href="runRecord">{{ t.runDoc }}</a>
          </div>
          <h2 id="replay-intervals-heading">{{ adjusted ? t.adjustedParts : t.parts }}</h2>
          <ol :class="{ 'replay-many': parts.length > 3 }">
            <li v-for="(part, index) in parts" :key="part.start_ms" :class="{ 'replay-selected': sequence && !candidate && (selectedPart === index || selectedPart === null && sequence.part_index === index) }">
              <h3>{{ cssExample ? t.cssNames[index] : adjusted ? t.excerpt(index + 1) : t.names[index] }}</h3>
              <p class="replay-timecode">{{ transcriptTime(part.start_ms, true) }}–{{ transcriptTime(part.end_ms, true) }}</p>
              <p v-if="!adjusted" class="replay-reason">{{ t.reasons[index] }}</p>
              <button type="button" aria-controls="course-replay-video" :data-replay-part="index" :aria-pressed="selectedPart === index && !!sequence" @click="playInterval(index)">{{ t.part }}</button>
              <a :href="fallback(part)" target="_blank" rel="noopener noreferrer">{{ t.original }}</a>
            </li>
          </ol>
          <p class="replay-note">{{ t.fallbackNote }}</p>
        </section>
      </div>
      <section v-if="valid" v-show="editing" id="course-replay-editor" ref="editPanel" class="replay-editor"
        tabindex="-1" aria-labelledby="course-replay-editor-heading">
        <h2 id="course-replay-editor-heading">{{ t.refine }}</h2>
        <p id="course-replay-edit-hint">{{ t.refineHint }}</p>
        <form @submit.prevent="applyCut">
          <div class="replay-editor-ranges">
            <fieldset v-for="(field, index) in fields" :key="index" :disabled="exportBusy">
              <legend>{{ t.excerpt(index + 1) }}</legend>
              <label>{{ t.inPoint }} <input :id="`course-replay-in-${index}`" v-model="field.start" type="text"
                maxlength="16" aria-describedby="course-replay-edit-hint" @input="editStatus = null"></label>
              <label>{{ t.outPoint }} <input :id="`course-replay-out-${index}`" v-model="field.end" type="text"
                maxlength="16" aria-describedby="course-replay-edit-hint" @input="editStatus = null"></label>
              <button v-if="fields.length > 1" type="button" class="replay-remove" :data-remove-part="index"
                @click="changeFields(index)">{{ t.remove(index + 1) }}</button>
            </fieldset>
          </div>
          <div class="replay-editor-actions">
            <button id="course-replay-add" type="button" :disabled="exportBusy || fields.length >= maxCourseParts" @click="changeFields()">{{ t.add }}</button>
            <button id="course-replay-apply" type="submit" :disabled="exportBusy">{{ t.apply }}</button>
            <button id="course-replay-reset" type="button" :disabled="exportBusy" @click="resetCut">{{ t.reset }}</button>
            <button v-if="mp4.supported" id="course-replay-mp4" type="button" class="replay-primary"
              :disabled="exportBusy" @click="exportMp4">{{ t.mp4 }}</button>
            <button type="button" :disabled="exportBusy" @click="exportOtio">{{ t.otio }}</button>
            <button v-if="cues" id="course-replay-srt" type="button" :disabled="exportBusy || !srt" @click="exportSrt">{{ t.srt }}</button>
          </div>
          <p v-if="editStatus" :role="editStatus === 'invalidCut' ? 'alert' : 'status'">{{ t[editStatus] }}</p>
        </form>
        <p>{{ mp4.supported ? t.mp4Hint : t.compatibility }}</p>
        <div v-if="exportBusy" class="replay-editor-actions">
          <progress max="100" :value="mp4.progress.value ?? 0" :aria-label="t.mp4Working"></progress>
          <button type="button" :disabled="mp4.stopping.value" @click="mp4.cancel()">{{ t.stopExport }}</button>
        </div>
        <p v-if="exportMessage" id="course-replay-export-status" :role="mp4.feedback.value?.error ? 'alert' : 'status'">{{ exportMessage }}</p>
      </section>
      <p v-if="!adjusted" class="replay-note">{{ t.durationNote }}</p>
      <p class="replay-note">{{ t.attribution }} <a :href="courseUrl" target="_blank" rel="noopener noreferrer">{{ t.course }}</a> · <a :href="licenseUrl" target="_blank" rel="noopener noreferrer">CC BY-NC-SA 4.0</a></p>
      <nav class="replay-next" :aria-label="t.back">
        <a :href="overview">{{ t.back }}</a>
        <a :href="localEditor">{{ t.edit }}</a>
        <a href="./sample/cs50-rough-cut.otio" download="cs50-rough-cut.otio">{{ t.timeline }}</a>
        <a :href="sample">{{ t.sample }}</a>
        <a :href="`${landing}#own-video-ai`">{{ t.ownVideo }}</a>
      </nav>
    </main>
  </div>
</template>
