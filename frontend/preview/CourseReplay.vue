<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { editSpans, editToSource, sourceToEdit } from '../src/editTimeline'
import { SequencePreview, type SequencePreviewPart, type SequencePreviewState } from '../src/sequencePreview'
import { parseTopicTime, topicTime } from '../src/topics'
import { transcriptTime } from '../src/transcriptSearch'
import { downloadBlob, useMp4Export } from '../src/useMp4Export'
import { createCs50RangeSource, cs50VideoSha256, cs50VideoUrl } from './cs50RangeSource'
import { courseCaptions, courseCutOtio, courseTranscript, maxCourseParts, readCourseCut, readCourseMoment, validCourseCut } from './cs50Cut'
import { assistantDoc, continuousCut, courseExample, cssCut, quickDoc, refinedCut, replayPath, replayQuery, responsiveBrief, responsiveCut, sassBrief, sassDoc, selectorBrief, speechCut } from './courseExamples'
import CourseLines from './CourseLines.vue'
import CourseJoinCompare from './CourseJoinCompare.vue'
import { courseJoins, type CourseJoin, type JoinPlayback } from './courseJoins'
import { parseLocalOtio } from './localOtio'
import type { LocalCue } from './localCut'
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
    language: '显示语言', back: '返回长视频实测', title: '试剪两小时的 CS50 课程',
    intro: '写下想保留的内容，或直接回放下方 Agent 选出的两段。课程词表支持常见中文主题和英文关键词。',
    briefLabel: '想从这堂课剪出什么？', suggest: '按要求试剪',
    remix: '换个要求试剪', hideBrief: '收起要求', localHint: '按课程词表匹配英文字幕，无需模型。确认替换后才会改变选段。',
    briefExample: '用两分钟讲清嵌套列表的选择器和 Sass 成功提示，跳过 Bootstrap。',
    adjustedIntro: '播放已选片段，或点「看选段原句」核对英文字幕。你可以继续调整剪点。',
    customTitle: 'CS50 课程选段', manualIntro: '这份手动精简版保留了选择器对比和成功提示的实现。',
    localIntro: '这组剪点与浏览器按英文字幕匹配的示例一致。点「看选段原句」可以逐句回看。',
    localResult: '字幕匹配示例', manualResult: '手动精简版', modelResult: 'Agent 实测',
    quickResult: 'Agent 初剪 · 待核对', quickPlay: '播放样片', quickTry: '换成我的视频', quickJoin: '从接点前 3 秒听',
    compareGap: '试听补回', joinA: '当前接点', joinB: '补回试听', exitJoin: '返回成片', replayJoin: '再听一次',
    compareAt: '接点', compareBoth: '对比两种剪法', skippedTime: '剪掉了',
    gapSaved: '已补回', undoGap: '撤销补回',
    overTime: (seconds: number, excess: number) => `超出原要求 ${excess} 秒（上限 ${seconds} 秒）`,
    continuous: '连续原声', refined: '人工精剪', seeRefined: '看保留操作的 59.03 秒人工版',
    compareOriginal: '对照 59.65 秒初剪', compareContinuous: '对照 68.05 秒连续原声',
    edges: (n: number) => `画面与 SRT 保留 ${n} 条不足 0.25 秒的边界残句`,
    quickTopics: 'CSS 选择器与 Sass 继承', quickRestore: '恢复这条样片',
    assistantLabel: '助手选段 · 待核对', responsiveTopics: '窗口宽度与背景色',
    speechLabel: '本机转写粗剪 · 待核对', compareSpeech: '对照本机转写的两段版', compareAssistant: '对照助手看图的三段版',
    outline: '从目录自己试剪', colorBrief: responsiveBrief,
    sourceParts: (n: number) => `${n} 个选段 · 原片时间`,
    quickPreview: '播放时从 CS50 官网读取原片和英文字幕，无需密钥。', quickCaptionError: '未能读取英文字幕，可继续播放，或点「看选段原句」重试。',
    sassSummary: '90 秒内讲清 Sass 公共样式的定义、继承和成功提示的绿色背景，跳过 Bootstrap。',
    lines: '看选段原句', hideLines: '返回选段', linesTitle: '成片原句', tryAgain: '重试读取字幕',
    fromHere: '从分享处播放', fromStart: '从头播放', positionCopied: '已复制带播放位置的链接',
    invalidMoment: '链接中的播放位置无效，将从头播放。', positionLabel: '带播放位置的剪辑链接',
    invalidLink: '链接中的剪点无效，已载入原始实测选段。',
    trial: '试剪两个主题', chat: '自定义与 AI 示例', chatHint: '点击后读取 CS50 官方英文字幕（214 KiB），在本机匹配，无需密钥。',
    reading: '正在读取并核验官方字幕…', sourceCut: '已应用的剪辑', candidateCut: '返回候选', savedCut: '工作台实测',
    seek: '拖动到成片中想看的位置，松开后播放', pause: '暂停', resume: '继续播放', paused: '已暂停。拖动进度条可以从其他位置播放。',
    appliedOnly: '上面的候选尚未应用。请先应用或收起候选，再分享或导出。', dirty: '有尚未应用的剪点。分享和导出使用已应用的时间线。',
    captions: '英文字幕', playingClip: '正在预览候选。返回后可以修改或应用选段。', delivery: '回到播放器导出 MP4',
    chatCancel: '取消读取', chatError: '未能读取或核验官方字幕。可重试，也可以继续回放和手动调整。',
    inspecting: '候选片段', replayCandidate: '重播候选', srt: '导出成片字幕 SRT',
    skipped: '已跳过的原句', replaySkipped: '重播原句', skippedHint: '这句话已被排除，回看不会更改候选。',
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
    connecting: '正在连接 CS50', buffering: '正在缓冲选段', stillWaiting: '原片加载较慢，可以先看原句或试剪短片。',
    retryHere: '从中断处重试', previewText: '选段原句', sampleHint: '另开一页试剪 25 秒样片',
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
    language: 'Display language', back: 'Back to the long-video test', title: 'Cut a two-hour CS50 lecture',
    intro: 'Describe what to keep or play the two clips the Agent picked below. The lecture glossary supports English and common Chinese topics.',
    briefLabel: 'What should the cut cover?', suggest: 'Suggest a cut',
    remix: 'Try a new brief', hideBrief: 'Hide brief', localHint: 'Match course terms in the English captions locally, without a model. Review before replacing the current cut.',
    briefExample: 'Explain the nested list selectors and the Sass success message in two minutes. Skip Bootstrap.',
    adjustedIntro: 'Play these excerpts, read the English transcript or adjust the cut points.',
    customTitle: 'CS50 lecture excerpts', manualIntro: 'This shorter manual cut keeps the selector comparison and the success message.',
    localIntro: 'These clips match a preset cut made by searching the English captions in the browser. Open the transcript to play any line.',
    localResult: 'Caption match', manualResult: 'Manual edit', modelResult: 'Agent selection',
    quickResult: 'Agent cut · Needs review', quickPlay: 'Play the cut', quickTry: 'Use my own video', quickJoin: 'Play from 3s before the join',
    compareGap: 'Preview with', joinA: 'Current join', joinB: 'With context', exitJoin: 'Back to cut', replayJoin: 'Play again',
    compareAt: 'Join at', compareBoth: 'Compare cuts', skippedTime: 'Skipped',
    gapSaved: 'Restored', undoGap: 'Undo restoration',
    overTime: (seconds: number, excess: number) => `The applied cut exceeds the ${seconds}s brief by ${excess}s`,
    continuous: 'Continuous take', refined: 'Manual edit', seeRefined: '59.03s manual edit with the file-opening step',
    compareOriginal: 'Compare the 59.65s rough cut', compareContinuous: 'Compare the 68.05s continuous take',
    edges: (n: number) => `Include ${n} clipped caption${n === 1 ? '' : 's'} under 0.25 s in playback and SRT`,
    quickTopics: 'CSS selectors and Sass inheritance', quickRestore: 'Restore this example',
    assistantLabel: 'Assistant cut · Needs review', responsiveTopics: 'Window width and color',
    speechLabel: 'Local transcript · Needs review', compareSpeech: 'Compare two clips from local ASR', compareAssistant: 'Compare three clips with frame checks',
    outline: 'Try the outline', colorBrief: 'In 60 seconds, explain why narrowing the window changes the page from red to blue. Keep the 600 and 599 pixel conditions, then show the change.',
    sourceParts: (n: number) => `${n} clips · Source times`,
    quickPreview: 'Play to stream video and English captions from CS50. No key needed.', quickCaptionError: 'Captions unavailable. Keep watching or open the transcript to retry.',
    sassSummary: 'Explain the shared Sass style, inheritance and the green success message in 90 seconds or less. Skip Bootstrap.',
    lines: 'Read transcript', hideLines: 'Back to clips', linesTitle: 'Cut transcript', tryAgain: 'Retry captions',
    fromHere: 'Play from', fromStart: 'Play from start', positionCopied: 'Copied link to',
    invalidMoment: 'This playback position is invalid. Playback will start at the beginning.', positionLabel: 'Link to this moment',
    invalidLink: 'The link contains invalid cut points. The original recorded selection is shown.',
    trial: 'Try two topics', chat: 'Custom & AI example', chatHint: 'Load the official CS50 captions (214 KiB) to match topics locally without a key.',
    reading: 'Loading and checking the official captions…', sourceCut: 'Applied cut', candidateCut: 'Back to candidates', savedCut: 'Workbench result',
    seek: 'Drag to a point in the cut and release to play', pause: 'Pause', resume: 'Resume', paused: 'Paused. Drag the playhead to start elsewhere.',
    appliedOnly: 'The suggested clips are pending. Apply or collapse them before sharing or exporting.', dirty: 'There are pending edits. Export and sharing use the applied timeline.',
    captions: 'Captions', playingClip: 'Previewing a candidate. Return to adjust or apply the selection.', delivery: 'Go to the player to export MP4',
    chatCancel: 'Cancel loading', chatError: 'Could not load or verify the official subtitles. Retry or keep playing and trimming manually.',
    inspecting: 'Candidate clip', replayCandidate: 'Replay candidate', srt: 'Export cut subtitles (SRT)',
    skipped: 'Skipped line', replaySkipped: 'Replay line', skippedHint: 'This line is excluded. Playing it does not change the selection.',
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
    connecting: 'Connecting to CS50', buffering: 'Buffering clip', stillWaiting: 'The source is slow. Read the transcript or try a short edit.',
    retryHere: 'Retry from here', previewText: 'From the transcript', sampleHint: 'Edit the 25s sample in a new tab',
    finished: 'The selected playback has finished.', failed: 'The official video could not play. Retry or use the CS50 player links below.',
    timelineFailed: 'The recorded timeline could not be validated. Return to the test page for the source links.',
    durationNote: 'The original selection totaled 113.860 seconds. The MP4 exported in that test ran for 113.917 seconds.',
    attribution: 'Source: Brian Yu, CS50 Web Programming with Python and JavaScript (2020). Video streams directly from the official CS50 CDN.',
    course: 'Course and source information', edit: 'Choose the local source and refine this cut', timeline: 'Download the recorded OTIO', ownVideo: 'Use AI to cut your own video',
    share: 'Share this cut', shareLabel: 'Rough cut replay link', shareManual: 'Copy this link to share the applied cut points.', copied: 'Replay link copied.', closeShare: 'Close link',
    repository: 'View on GitHub',
    sample: 'Try editing the 25-second sample',
    refine: 'Trim clips', inPoint: 'In point', outPoint: 'Out point', apply: 'Apply cut points', reset: 'Restore recorded cut',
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
type Status = 'idle' | 'loading' | 'playing' | 'paused' | 'stopped' | 'finished' | 'failed'
const search = replayQuery(location.href)
const requested = search.getAll('lang')
const locale = ref<Locale>(requested.length === 1 && requested[0] === 'zh-CN' ? 'zh-CN' : 'en')
const t = computed(() => copy[locale.value])
const landing = computed(() => locale.value === 'zh-CN' ? './start.html' : './start.en.html')
const overview = computed(() => `${landing.value}#whole-course-cut`)
const sample = computed(() => `./local.html?lang=${locale.value}&sample=lesson&keep=same-schema%2Cnew-schema`)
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
type Audition = { parts: readonly SequencePreviewPart[]; skipped?: boolean; compare?: JoinPlayback }
const candidate = shallowRef<Audition | null>(null)
const comparisonPlay = computed(() => candidate.value?.compare)
const auditionLabel = computed(() => comparisonPlay.value ? (comparisonPlay.value.restored ? t.value.joinB : t.value.joinA)
  : candidate.value?.skipped ? t.value.skipped : t.value.inspecting)
const monitorParts = computed(() => candidate.value?.parts ?? parts.value)
const monitorTotal = computed(() => candidate.value ? editSpans(monitorParts.value).at(-1)!.editEndMs : total.value)
const adjusted = computed(() => parts.value.length !== recordedParts.length || parts.value.some((part, index) =>
  part.start_ms !== recordedParts[index]?.start_ms || part.end_ms !== recordedParts[index]?.end_ms))
const cutParam = computed(() => adjusted.value
  ? parts.value.map(({ start_ms, end_ms }) => `${start_ms}-${end_ms}`).join(',') : '')
const cssExample = computed(() => cutParam.value === cssCut)
const example = computed(() => courseExample(cutParam.value))
const summary = computed(() => example.value?.[locale.value])
const sassExample = computed(() => example.value?.kind === 'model')
const speechExample = computed(() => example.value?.kind === 'speech')
const continuousExample = computed(() => example.value?.kind === 'continuous')
const refinedExample = computed(() => example.value?.kind === 'refined')
const colorExample = computed(() => example.value?.kind === 'assistant' || speechExample.value || continuousExample.value || refinedExample.value)
const comparison = computed(() => replayPath(speechExample.value ? responsiveCut : speechCut, locale.value))
const comparisonLabel = computed(() => {
  if (speechExample.value) return t.value.compareAssistant
  return continuousExample.value || refinedExample.value ? t.value.compareOriginal : t.value.compareSpeech
})
const colorRecord = computed(() => example.value?.kind !== 'assistant'
  ? quickDoc + (locale.value === 'en' ? '#video-only-en' : '#video-only')
  : assistantDoc + (locale.value === 'en' ? '#english' : ''))
const quickExample = computed(() => example.value?.kind === 'quick' || colorExample.value)
const originalQuickCut = quickExample.value ? sharedParts : null
const exampleLimit = computed(() => colorExample.value ? 60_000 : quickExample.value ? 120_000 : sassExample.value ? 90_000 : null)
const limitMs = ref(exampleLimit.value)
// Only the applied edit counts. The monitor may instead show a short audition.
const overTime = computed(() => limitMs.value && total.value > limitMs.value
  ? t.value.overTime(limitMs.value / 1000, (total.value - limitMs.value) / 1000) : '')
const gapOptions = computed(() => courseJoins(parts.value, timeline?.source.durationMs ?? 0, limitMs.value))
const featuredGap = computed(() => {
  const index = summary.value?.review?.find(i => gapOptions.value.has(i))
  return index === undefined ? null : gapOptions.value.get(index)
})
const ownVideo = computed(() => `./local.html?lang=${locale.value}`)
const heading = computed(() => cssExample.value ? t.value.cssTitle : summary.value?.title
  ?? (adjusted.value ? t.value.customTitle : t.value.title))
const intro = computed(() => {
  if (cssExample.value) return t.value.cssIntro
  if (summary.value?.intro) return summary.value.intro
  if (example.value) return example.value.kind === 'manual' ? t.value.manualIntro : t.value.localIntro
  return adjusted.value ? t.value.adjustedIntro : t.value.intro
})
const cutLabel = computed(() => {
  if (speechExample.value) return t.value.speechLabel
  if (continuousExample.value) return t.value.continuous
  if (refinedExample.value) return t.value.refined
  if (colorExample.value) return t.value.assistantLabel
  if (quickExample.value) return t.value.quickResult
  if (sassExample.value) return t.value.modelResult
  if (example.value) return example.value.kind === 'manual' ? t.value.manualResult : t.value.localResult
  return adjusted.value ? t.value.sourceCut : t.value.savedCut
})
const names = computed(() => summary.value?.names ?? (cssExample.value ? t.value.cssNames : adjusted.value
  ? parts.value.map((_, i) => t.value.excerpt(i + 1)) : t.value.names))
const reasons = computed(() => summary.value?.reasons ?? (adjusted.value ? [] : t.value.reasons))
const linkedMoment = ref(invalidLink.value ? null : readCourseMoment(search, total.value))
const invalidMoment = ref(!invalidLink.value && search.has('at') && linkedMoment.value === null)
const shareUrl = computed(() => new URL(replayPath(cutParam.value, locale.value), location.href).href)
function withMoment(at: number | null) {
  const url = new URL(shareUrl.value)
  if (at !== null) url.searchParams.set('at', String(at))
  return url.href
}
const address = computed(() => withMoment(linkedMoment.value))
const sharedAt = ref<number | null>(null)
const shareText = computed(() => sharedAt.value === null ? t.value : {
  ...t.value, copied: t.value.positionCopied + ' ' + topicTime(sharedAt.value), shareLabel: t.value.positionLabel,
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
type CaptionUse = 'trial' | 'chat' | 'lines' | 'brief' | 'watch' | 'outline'
const readingFor = ref<CaptionUse | null>(null)
const chatMode = ref<Exclude<CaptionUse, 'lines' | 'watch'> | null>(null)
const remix = ref(false)
const briefBox = ref<HTMLTextAreaElement | null>(null)
function toggleRemix() {
  if (exportBusy.value || subtitlesLoading.value) return
  remix.value = !remix.value
  if (remix.value) void nextTick(() => briefBox.value?.focus({ preventScroll: true }))
}
const inputBrief = ref<string | null>(null)
// Only accept a named, local example. Free-form input stays off the URL.
const selectorTrial = !search.has('cut') && !search.has('at') && search.getAll('try').length === 1 && search.get('try') === 'selectors'
const typedBrief = computed({
  get: () => inputBrief.value ?? (selectorTrial || quickExample.value ? selectorBrief[locale.value] : t.value.briefExample),
  set: (text: string) => { inputBrief.value = text },
})
const submittedBrief = ref('')
const linesOpen = ref(false)
const linesPanel = ref<HTMLElement | null>(null)
const transcript = computed(() => courseTranscript(cues.value ?? [], parts.value))
const includeEdges = ref(false)
const captions = computed(() => courseCaptions(transcript.value, includeEdges.value))
const previewCaptions = computed(() => candidate.value
  ? courseCaptions(courseTranscript(cues.value ?? [], candidate.value.parts), includeEdges.value)
  : captions.value)
const lineButton = ref<HTMLButtonElement | null>(null)
const visibleLines = computed(() => linesOpen.value && !!cues.value && !candidate.value)
const lineToggleLabel = computed(() => {
  if (visibleLines.value) return t.value.hideLines
  if (readingFor.value === 'lines') {
    if (subtitlesLoading.value) return t.value.chatCancel
    if (subtitlesFailed.value) return t.value.tryAgain
  }
  return t.value.lines
})
const pendingSelection = ref(false)
const chatPanel = ref<HTMLElement | null>(null)
// Even a link containing exactly the recorded ranges is an explicit user edit.
const freshCourse = ref(!search.has('cut'))
const pendingFields = computed(() => fields.value.length !== parts.value.length || fields.value.some((field, i) =>
  parseTopicTime(field.start) !== parts.value[i]!.start_ms || parseTopicTime(field.end) !== parts.value[i]!.end_ms))
type ChatUndo = { parts: readonly SequencePreviewPart[]; draft: ReturnType<typeof timeFields>; limit: number | null; at: number | null }
const beforeChat = shallowRef<ChatUndo | null>(null)
type GapUndo = { row: CourseJoin; at: number | null; chat: ChatUndo | null; previous: GapUndo | null }
const gapUndo = shallowRef<GapUndo | null>(null)
watch(fields, () => { beforeChat.value = null; freshCourse.value = false }, { deep: true, flush: 'sync' })
const srt = computed(() => captions.value.srt)
const editStatus = ref<'invalidCut' | 'appliedCut' | null>(null)
const mp4 = useMp4Export()
const exportBusy = computed(() => mp4.progress.value !== null)
const deliveryReady = computed(() => (!subtitlesLoading.value || readingFor.value === 'watch') && !candidate.value && !pendingSelection.value && !exportBusy.value)
const exportMessage = computed(() => {
  if (exportBusy.value && !mp4.stopping.value) return t.value.mp4Working
  const feedback = mp4.feedback.value
  if (!feedback) return ''
  if (feedback.key === 'mp4Downloaded') return t.value.mp4Downloaded
  if (feedback.key === 'mp4Canceled') return t.value.mp4Canceled
  return feedback.key === 'mp4SourceError' ? t.value.mp4SourceError : t.value.mp4Failed
})
const showCover = computed(() => status.value === 'idle' || status.value === 'stopped' || status.value === 'failed')
const captionsOn = ref(true)
const activeCaption = computed(() => {
  if (!captionsOn.value || !cues.value || (status.value !== 'playing' && status.value !== 'paused')) return ''
  const clock = cutMs.value
  return previewCaptions.value.shown.filter(c => c.editMs <= clock && c.untilMs > clock).map(c => c.text).join(' ')
})
const dragging = ref<number | null>(null)
const previewPosition = computed(() => dragging.value ?? (status.value === 'idle' ? linkedMoment.value : null))
const cursor = computed(() => previewPosition.value ?? cutMs.value)
const cursorSource = computed(() => previewPosition.value === null ? sourceMs.value
  : editToSource(monitorParts.value, previewPosition.value)?.sourceMs ?? sourceMs.value)
const transcriptPosition = computed(() => previewPosition.value ?? (showCover.value ? null : cutMs.value))
const cursorLabel = computed(() => topicTime(cursor.value) + ' / ' + topicTime(monitorTotal.value))
const busyPlaying = computed(() => status.value === 'playing' || status.value === 'loading')
const slow = ref(false), connecting = ref(false)
const waitingPoint = computed(() => editToSource(monitorParts.value, cutMs.value))
const waitingPart = computed(() => monitorParts.value[waitingPoint.value?.partIndex ?? 0])
const waitingName = computed(() => candidate.value ? auditionLabel.value : names.value[waitingPoint.value?.partIndex ?? 0])
const waitingLine = computed(() => {
  const part = waitingPart.value, point = waitingPoint.value
  if (status.value !== 'loading' || !part || !point || !captionsOn.value || !cues.value) return ''
  const end = cutMs.value + part.end_ms - point.sourceMs
  return previewCaptions.value.shown.find(cue => cue.untilMs > cutMs.value && cue.editMs < end)?.text ?? ''
})
const playLabel = computed(() => {
  if (status.value === 'failed') return t.value.retryHere
  if (status.value === 'loading') return connecting.value ? t.value.connecting : t.value.buffering
  if (comparisonPlay.value) return t.value.replayJoin
  if (candidate.value) return candidate.value.skipped ? t.value.replaySkipped : t.value.replayCandidate
  if (linkedMoment.value !== null) return t.value.fromHere + ' ' + topicTime(linkedMoment.value)
  return quickExample.value && showCover.value ? t.value.quickPlay : t.value.play
})
let attempt = 0, stopped = false, timer: ReturnType<typeof setTimeout> | undefined
let slowTimer: ReturnType<typeof setTimeout> | undefined
let shareAttempt = 0
let waiting: { token: number; parts: readonly SequencePreviewPart[]; offset: number } | null = null
let rangeBase = 0, rangeEnd = 0
const preview = new SequencePreview((value, reason) => {
  sequence.value = value
  if (value) {
    cutMs.value = rangeBase + value.played_ms
    sourceMs.value = editToSource(monitorParts.value, cutMs.value)?.sourceMs ?? sourceMs.value
  }
  else {
    clearWait()
    if (reason === 'finished') { cutMs.value = rangeEnd; status.value = 'finished' }
    else if (reason === 'failed') status.value = 'failed'
    else if (reason === 'cancelled' && status.value !== 'failed') status.value = 'stopped'
  }
})
function resetShare() {
  shareAttempt++
  shareFeedback.value = null
  sharedAt.value = null
}
watch(address, url => {
  resetShare()
  document.documentElement.lang = locale.value
  document.title = `${heading.value} · LiveCut AI`
  history.replaceState(null, '', url)
}, { immediate: true })
watch([candidate, pendingSelection, linesOpen], resetShare)
watch(pendingSelection, pending => {
  if (pending && comparisonPlay.value) dismissPreview()
})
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
  gapUndo.value = null
  linkedMoment.value = null
  invalidMoment.value = false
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
function resetCut() {
  if (exportBusy.value) return
  setParts(originalQuickCut ?? recordedParts)
  limitMs.value = exampleLimit.value
}
function showCandidates() {
  chatPanel.value?.focus({ preventScroll: true })
  chatPanel.value?.scrollIntoView({ block: 'start' })
}
function revealLines() {
  const panel = linesPanel.value
  if (!panel || !visibleLines.value) return
  panel.focus({ preventScroll: true })
  const top = panel.getBoundingClientRect().top
  if (top > window.innerHeight * 0.6) {
    const videoTop = player.value?.getBoundingClientRect().top ?? top
    window.scrollBy({ top: Math.max(0, Math.min(videoTop - 8, top - window.innerHeight * 0.48)) })
  }
}
async function loadSubtitles(mode: CaptionUse) {
  if (subtitlesLoading.value) {
    subtitlesLoading.value.abort()
    subtitlesLoading.value = null
    return
  }
  if (stopped || !valid || exportBusy.value) return
  if (mode === 'brief') {
    const text = typedBrief.value.trim()
    if (!text || text.length > 2000) return
    submittedBrief.value = text
  }
  if (mode === 'outline') {
    const current = remix.value && quickExample.value ? typedBrief.value.trim() : ''
    submittedBrief.value = current || (colorExample.value ? t.value.colorBrief : t.value.briefExample)
  }
  readingFor.value = mode
  const controller = new AbortController()
  const focus = document.activeElement
  const selection = parts.value
  subtitlesFailed.value = false
  subtitlesLoading.value = controller
  try {
    const verified = cues.value ?? await loadCs50Transcript(controller.signal)
    if (!controller.signal.aborted && !stopped) {
      const reveal = !document.hidden && document.activeElement === focus && selection === parts.value
      cues.value = verified
      if (mode === 'watch') return
      if (comparisonPlay.value) dismissPreview()
      if (mode === 'lines') {
        linesOpen.value = true
        if (reveal) void nextTick(revealLines)
      } else {
        linesOpen.value = false
        chatMode.value = mode
        if (reveal && (mode === 'trial' || mode === 'brief' || mode === 'outline')) void nextTick(showCandidates)
      }
    }
  } catch {
    if (!controller.signal.aborted) subtitlesFailed.value = true
  } finally {
    if (subtitlesLoading.value === controller) subtitlesLoading.value = null
  }
}
function applyChatCut(_source: number, previous: readonly SequencePreviewPart[], next: readonly SequencePreviewPart[], seconds: number) {
  if (!timeline || !cues.value || previous !== parts.value || exportBusy.value || !validCourseCut(next, timeline.source.durationMs)) return
  const undo = { parts: previous, draft: fields.value, limit: limitMs.value, at: linkedMoment.value }
  setParts(next.map(({ start_ms, end_ms }) => ({ start_ms, end_ms })))
  limitMs.value = seconds * 1000
  beforeChat.value = undo
  editing.value = true
  if (chatMode.value === 'trial' || chatMode.value === 'brief') void nextTick(() => {
    if (beforeChat.value && !document.hidden) chatPanel.value?.scrollIntoView({ block: 'start' })
  })
}
function undoChatCut() {
  const previous = beforeChat.value
  if (!previous || exportBusy.value) return
  setParts(previous.parts)
  fields.value = previous.draft
  limitMs.value = previous.limit
  linkedMoment.value = previous.at
  editStatus.value = null
}
function exportSrt() {
  if (!srt.value || !deliveryReady.value) return
  downloadBlob(new Blob([srt.value], { type: 'application/x-subrip;charset=utf-8' }), 'cs50-cut.srt')
}
function exportOtio() {
  if (!valid || !timeline || !deliveryReady.value) return
  const json = courseCutOtio(timeline, parts.value)
  downloadBlob(new Blob([json], { type: 'application/json;charset=utf-8' }), 'cs50-refined-cut.otio')
}
function exportMp4() {
  if (!valid || !mp4.supported || !deliveryReady.value) return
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
  dragging.value = null
  attempt++; waiting = null; clearWait(); preview.cancel(); player.value?.pause()
  if (status.value !== 'failed') status.value = 'stopped'
  if (release) releaseSource()
}
function fail() { stop(true); status.value = 'failed' }
function clearWait() {
  clearTimeout(timer)
  clearTimeout(slowTimer)
  slow.value = false
  connecting.value = false
}
function armTimeout() {
  clearWait()
  const token = attempt
  slowTimer = setTimeout(() => {
    if (!stopped && token === attempt && status.value === 'loading') slow.value = true
  }, 4500)
  timer = setTimeout(() => { if (!stopped && token === attempt && status.value === 'loading') fail() }, 40_000)
}
function begin(token: number, selected: readonly SequencePreviewPart[], offset: number) {
  const video = player.value
  if (stopped || token !== attempt || document.hidden || !video) return
  waiting = null
  connecting.value = false
  void preview.start(video, { id: `cs50-${token}`, parts: selected, startAtEditMs: offset, parkInsideEnd: true }).then(result => {
    if (!stopped && token === attempt && result === 'failed') fail()
  })
}
function play(partIndex: number | null = null, inspect: Audition | null = null, offset = 0) {
  const video = player.value
  if (!valid || stopped || document.hidden || !video || partIndex !== null && !spans.value[partIndex]) return
  const selected = inspect ? inspect.parts : partIndex === null ? parts.value : [parts.value[partIndex]!]
  const target = editToSource(selected, offset)
  if (!target || offset >= editSpans(selected).at(-1)!.editEndMs) return
  stop()
  const token = ++attempt
  selectedPart.value = partIndex
  candidate.value = inspect
  rangeBase = partIndex === null ? 0 : spans.value[partIndex]!.editStartMs
  rangeEnd = partIndex === null ? monitorTotal.value : spans.value[partIndex]!.editEndMs
  cutMs.value = rangeBase + offset; sourceMs.value = target.sourceMs
  status.value = 'loading'; video.muted = muted.value; armTimeout()
  // The sample promises captions on play. Never delay or restart video to fetch them.
  if (quickExample.value && !cues.value && !subtitlesLoading.value && !subtitlesFailed.value) void loadSubtitles('watch')
  if (video.readyState >= 1 && video.getAttribute('src') === cs50VideoUrl) begin(token, selected, offset)
  else {
    connecting.value = true
    waiting = { token, parts: selected, offset }
    video.preload = 'metadata'; video.src = cs50VideoUrl; video.load()
    // Prime playback inside the click's user activation. Metadata arrives before decoded media;
    // its handler seeks to the retained start before playback can show the opening of the course.
    void video.play().catch(() => { if (!stopped && token === attempt && waiting) fail() })
  }
}
function replayFromCursor() {
  if (status.value !== 'paused' && status.value !== 'failed') return
  play(selectedPart.value, candidate.value, Math.max(0, Math.min(rangeEnd - 1, cutMs.value) - rangeBase))
}
function togglePause() {
  if (status.value === 'playing') {
    // Pause the bounded sequence, keeping the current frame and the playback scope.
    const position = Math.floor((player.value?.currentTime ?? 0) * 1000)
    const at = sourceToEdit(monitorParts.value, position)
    if (at !== null && at >= rangeBase && at < rangeEnd) {
      cutMs.value = at
      sourceMs.value = position
    }
    stop()
    status.value = 'paused'
  } else if (status.value === 'paused') {
    replayFromCursor()
  }
}
function drag(event: Event) {
  const value = (event.target as HTMLInputElement).valueAsNumber
  if (Number.isSafeInteger(value) && value >= 0 && value <= monitorTotal.value) dragging.value = value
}
function seek() {
  const value = dragging.value
  dragging.value = null
  if (value === null) return
  // The extent is exclusive. Seeking an applied cut follows its remaining
  // intervals. A candidate audition must never escape the suggested range.
  play(null, candidate.value, Math.min(value, monitorTotal.value - 1))
}
function returnToCandidates() {
  dismissPreview()
  showCandidates()
}
function showPlayer() {
  if (candidate.value) dismissPreview()
  monitor.value?.focus({ preventScroll: true })
  monitor.value?.scrollIntoView({ block: 'start' })
}
function inspectClip(start_ms: number, end_ms: number, skipped = false) {
  playInterval(null, { parts: [{ start_ms, end_ms }], skipped })
}
function listenGap(index: number, restored = true) {
  const row = gapOptions.value.get(index)
  if (!row || exportBusy.value || pendingSelection.value) return
  playInterval(null, { parts: restored ? row.restored : row.current, compare: { join: row, restored } })
  void nextTick(() => {
    if (comparisonPlay.value?.join !== row || document.hidden) return
    const panel = monitor.value
    if (panel && panel.getBoundingClientRect().top < 0) panel.scrollIntoView({ block: 'start' })
  })
}
function restoreGap(row: CourseJoin) {
  if (stopped || comparisonPlay.value?.join !== row || row.base !== parts.value || !row.canApply
    || pendingFields.value || pendingSelection.value || exportBusy.value) return
  const previous = { row, at: linkedMoment.value, chat: beforeChat.value, previous: gapUndo.value }
  setParts(row.next)
  gapUndo.value = previous
  void nextTick(() => monitor.value?.focus({ preventScroll: true }))
}
function undoGap() {
  const undo = gapUndo.value
  if (!undo || undo.row.next !== parts.value || pendingFields.value || pendingSelection.value || exportBusy.value) return
  setParts(undo.row.base)
  gapUndo.value = undo.previous
  beforeChat.value = undo.chat
  linkedMoment.value = undo.at
  void nextTick(() => monitor.value?.focus({ preventScroll: true }))
}
function playInterval(index: number | null, inspect: Audition | null = null, offset = 0) {
  if (!valid || document.hidden || stopped || !player.value) return
  play(index, inspect, offset)
  const panel = monitor.value
  const screen = player.value.getBoundingClientRect()
  if (panel && (screen.top < 0 || screen.bottom > window.innerHeight)) {
    panel.focus({ preventScroll: true })
    panel.scrollIntoView({ block: 'start' })
  }
}
async function copyShareLink(at: number | null = null) {
  if (pendingSelection.value || candidate.value || (at !== null && (!Number.isSafeInteger(at) || at < 0 || at >= total.value))) return
  const token = ++shareAttempt
  const focus = document.activeElement
  shareFeedback.value = null
  sharedAt.value = at
  try {
    await navigator.clipboard.writeText(withMoment(at))
    if (token === shareAttempt) shareFeedback.value = { state: 'copied' }
  } catch {
    // Clipboard access can throw before Vue mounts the manual link field.
    await nextTick()
    if (token === shareAttempt) {
      shareFeedback.value = { state: 'manual', focusLink: document.activeElement === focus || document.activeElement === shareButton.value }
    }
  }
}
function closeShare() {
  const button = sharedAt.value === null ? shareButton.value : linesPanel.value?.querySelector<HTMLButtonElement>(
    '[data-share-ms="' + sharedAt.value + '"]')
  resetShare()
  button?.focus({ preventScroll: true })
}
function toggleLines() {
  if (linesOpen.value) {
    linesOpen.value = false
    lineButton.value?.focus({ preventScroll: true })
    return
  }
  return loadSubtitles('lines')
}
function onMedia(event: Event) {
  const video = player.value
  if (!video || event.target !== video || stopped) return
  if (video.getAttribute('src') !== cs50VideoUrl) { if (event.type === 'playing') video.pause(); return }
  if (event.type === 'loadedmetadata') {
    if (video.readyState < 1) return
    if (!timeline || !Number.isFinite(video.duration) || Math.abs(video.duration * 1000 - timeline.source.durationMs) > 100) { fail(); return }
    const pending = waiting
    if (pending) begin(pending.token, pending.parts, pending.offset)
  } else if (event.type === 'error') { if (video.getAttribute('src')) fail() }
  else if (event.type === 'playing') {
    if (!sequence.value) { video.pause(); return }
    clearWait(); status.value = 'playing'; preview.timeUpdate(video)
  } else if (event.type === 'seeking') preview.seeking(video)
  else if (event.type === 'seeked') preview.seeked(video)
  else if (event.type === 'pause') preview.pause(video)
  else if (event.type === 'ended') preview.ended(video)
  else if (event.type === 'ratechange') preview.rateChange(video)
  else if (event.type === 'waiting' && sequence.value && status.value !== 'loading') { status.value = 'loading'; armTimeout() }
  else preview.timeUpdate(video)
  const milliseconds = Math.floor(video.currentTime * 1000)
  if (!waiting && Number.isSafeInteger(milliseconds) && sourceToEdit(monitorParts.value, milliseconds) !== null) sourceMs.value = milliseconds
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
  <div class="course-replay" :class="{ 'quick-replay': quickExample }">
    <header class="replay-header">
      <a class="replay-brand" :href="landing">LiveCut AI</a>
      <div class="replay-header-actions">
        <a v-if="quickExample" class="replay-own" :href="ownVideo">{{ t.quickTry }}</a>
        <a class="replay-github" href="https://github.com/Lshiii/LiveCut-AI" :aria-label="t.repository">GitHub</a>
        <div class="replay-languages" role="group" :aria-label="t.language">
          <button type="button" lang="zh-CN" :aria-pressed="locale === 'zh-CN'" @click="locale = 'zh-CN'">中文</button>
          <button type="button" lang="en" :aria-pressed="locale === 'en'" @click="locale = 'en'">English</button>
        </div>
      </div>
    </header>
    <main>
      <h1>{{ heading }}</h1><p class="replay-intro">{{ intro }}</p>
      <p v-if="valid && invalidLink" role="alert">{{ t.invalidLink }}</p>
      <p v-else-if="valid && invalidMoment" role="alert">{{ t.invalidMoment }}</p>
      <div v-if="valid" ref="chatPanel" class="course-topic-panel" tabindex="-1">
        <div v-if="!chatMode" class="course-chat-intro">
          <form v-if="(!adjusted && linkedMoment === null) || (quickExample && remix)" class="course-brief" @submit.prevent="loadSubtitles('brief')">
            <textarea id="course-brief" ref="briefBox" v-model="typedBrief" :aria-label="t.briefLabel" :placeholder="t.briefExample"
              rows="2" maxlength="2000" required autocomplete="off" spellcheck="false" :readonly="!!subtitlesLoading"
              @keydown.ctrl.enter.prevent="!subtitlesLoading && loadSubtitles('brief')"
              @keydown.meta.enter.prevent="!subtitlesLoading && loadSubtitles('brief')"></textarea>
            <button id="course-brief-submit" class="replay-primary" type="submit"
              :disabled="exportBusy || !typedBrief.trim() || (!!subtitlesLoading && readingFor !== 'brief')">{{ subtitlesLoading && readingFor === 'brief' ? t.chatCancel : t.suggest }}</button>
          </form>
          <button v-if="!cssExample && !quickExample" id="course-topic-start" type="button" :class="{ 'replay-primary': adjusted || linkedMoment !== null }"
            :disabled="exportBusy" :aria-disabled="!!subtitlesLoading" @click="!subtitlesLoading && loadSubtitles('trial')">{{ t.trial }}</button>
          <button v-if="quickExample" id="course-remix" type="button" :aria-expanded="remix"
            :disabled="exportBusy || !!subtitlesLoading" @click="toggleRemix">{{ remix ? t.hideBrief : t.remix }}</button>
          <button v-if="quickExample" id="course-outline" type="button" :disabled="exportBusy || (!!subtitlesLoading && readingFor !== 'outline')"
            @click="loadSubtitles('outline')">{{ subtitlesLoading && readingFor === 'outline' ? t.chatCancel : t.outline }}</button>
          <button v-else id="course-chat-load" type="button" :disabled="exportBusy || (!!subtitlesLoading && readingFor !== 'trial' && readingFor !== 'chat')" @click="loadSubtitles('chat')">{{ subtitlesLoading && (readingFor === 'chat' || readingFor === 'trial') ? t.chatCancel : t.chat }}</button>
          <button id="course-lines-open" ref="lineButton" type="button" aria-controls="course-intervals" :aria-expanded="visibleLines"
            :disabled="exportBusy || (!!subtitlesLoading && readingFor !== 'lines')" @click="toggleLines">{{ lineToggleLabel }}</button>
          <p v-if="subtitlesFailed" role="alert">{{ readingFor === 'watch' ? t.quickCaptionError : t.chatError }}</p>
          <p v-else-if="quickExample && remix && !subtitlesLoading" role="status">{{ t.localHint }}</p>
          <p v-else-if="!cues" role="status">{{ subtitlesLoading ? t.reading : quickExample ? t.quickPreview : t.chatHint }}</p>
        </div>
        <LocalChatCut v-else-if="cues" :source="0" sample="course" :locale="locale" :duration-ms="timeline!.source.durationMs"
          :cues="cues" :ranges="parts" :busy="exportBusy" :can-undo="!!beforeChat"
          :initial-brief="chatMode === 'brief' || chatMode === 'outline' ? submittedBrief : undefined"
          :start-with-topics="chatMode === 'trial' || chatMode === 'brief'" :start-with-outline="chatMode === 'outline'" :fresh-course="freshCourse"
          @pending-selection="pendingSelection = $event"
          @apply="applyChatCut" @undo="undoChatCut" @seek="inspectClip" @dismiss-preview="candidate && !comparisonPlay && dismissPreview()" />
      </div>
      <p v-if="!valid" role="alert">{{ t.timelineFailed }}</p>
      <div v-else class="replay-layout">
        <section ref="monitor" class="replay-monitor" tabindex="-1" :aria-label="t.video" :data-cover="showCover">
          <div class="replay-delivery">
            <div v-if="candidate" class="replay-delivery-row">
              <strong>{{ auditionLabel }} · {{ topicTime(monitorTotal) }}</strong>
              <button v-if="comparisonPlay" id="course-join-back" type="button" @click="dismissPreview">{{ t.exitJoin }}</button>
              <button v-else id="course-replay-back" type="button" @click="returnToCandidates">{{ t.candidateCut }}</button>
            </div>
            <div v-else class="replay-delivery-row">
              <strong>{{ cutLabel }} · {{ topicTime(total) }}</strong>
              <div v-if="!pendingSelection">
                <button id="course-replay-share" ref="shareButton" type="button" @click="copyShareLink()">{{ t.share }}</button>
                <button v-if="mp4.supported" id="course-replay-mp4" type="button" class="replay-primary"
                  :disabled="!deliveryReady" :aria-describedby="overTime ? 'course-cut-over' : undefined" @click="exportMp4">{{ t.mp4 }}</button>
                <button v-else type="button" class="replay-primary" :disabled="!deliveryReady" @click="exportOtio">{{ t.otio }}</button>
              </div>
            </div>
            <CourseJoinCompare v-if="comparisonPlay" :playback="comparisonPlay" :locale="locale"
              :busy="exportBusy || pendingSelection" :dirty="pendingFields"
              @listen="listenGap($event.index, $event.restored)" @confirm="restoreGap" />
            <p v-else-if="candidate">{{ candidate.skipped ? t.skippedHint : t.playingClip }}</p>
            <p v-else-if="pendingSelection" id="course-replay-pending">{{ t.appliedOnly }}</p>
            <p v-else-if="pendingFields">{{ t.dirty }}</p>
            <div v-else-if="gapUndo" class="course-gap-undo" role="status">
              <span>{{ t.gapSaved }} {{ gapUndo.row.added / 1000 }} s</span>
              <button id="course-join-undo" type="button" :disabled="exportBusy" @click="undoGap">{{ t.undoGap }}</button>
            </div>
            <p v-if="overTime && !candidate" id="course-cut-over" role="status">
              <strong>{{ overTime }}</strong>
              <a v-if="continuousExample" :href="replayPath(refinedCut, locale)" target="_blank" rel="noopener noreferrer">{{ t.seeRefined }} ↗</a>
            </p>
            <div v-if="exportBusy" class="replay-delivery-row replay-export-progress">
              <progress max="100" :value="mp4.progress.value ?? 0" :aria-label="t.mp4Working"></progress>
              <b>{{ mp4.progress.value }}%</b>
              <button type="button" :disabled="mp4.stopping.value" @click="mp4.cancel()">{{ t.stopExport }}</button>
            </div>
            <p v-if="exportMessage" id="course-replay-export-status" :role="mp4.feedback.value?.error ? 'alert' : 'status'">{{ exportMessage }}</p>
            <div v-if="!candidate && !pendingSelection && sharedAt === null" class="replay-share-feedback">
              <PreviewShareFeedback id="course-replay-share-url" :url="shareUrl" :result="shareFeedback" :copy="t" @close="closeShare" />
            </div>
          </div>
          <div class="replay-screen">
            <video id="course-replay-video" ref="player" preload="none" playsinline :aria-label="t.video"
              @loadedmetadata="onMedia" @loadeddata="onMedia" @playing="onMedia" @timeupdate="onMedia"
              @seeking="onMedia" @seeked="onMedia" @pause="onMedia" @ended="onMedia" @ratechange="onMedia" @waiting="onMedia" @error="onMedia" />
            <div v-if="showCover && quickExample && !candidate" class="quick-poster" aria-hidden="true">
              <span>CS50 WEB <i>/</i> HTML &amp; CSS</span>
              <b>{{ colorExample ? t.responsiveTopics : t.quickTopics }}</b>
              <div v-if="colorExample" class="responsive-rules">
                <code>min-width: 600px</code><code>max-width: 599px</code>
              </div>
              <div v-else><code>ul <em>&gt;</em> li</code><code>ul li</code><code><em>@extend</em> %message</code></div>
            </div>
            <div v-else-if="showCover" class="replay-placeholder" aria-hidden="true">
              <strong>CS50 Web <small>/ Week 0</small></strong>
              <span>{{ transcriptTime(timeline!.source.durationMs, true) }} → {{ topicTime(monitorTotal) }}</span>
            </div>
            <div v-else-if="activeCaption" id="course-replay-caption" lang="en">{{ activeCaption }}</div>
            <div v-if="status === 'loading'" id="course-buffer" class="replay-buffer">
              <span>{{ connecting ? t.connecting : t.buffering }} · {{ transcriptTime(waitingPoint?.sourceMs ?? sourceMs, true) }}</span>
              <strong>{{ waitingName }}</strong>
              <p v-if="waitingLine" id="course-buffer-line" :aria-label="t.previewText" lang="en">{{ waitingLine }}</p>
              <div v-if="slow" class="replay-slow" id="course-slow">
                <button v-if="!candidate && cues && !visibleLines && !exportBusy" type="button" @click="toggleLines">{{ t.lines }}</button>
                <a :href="sample" target="_blank" rel="noopener noreferrer">{{ t.sampleHint }} ↗</a>
              </div>
            </div>
            <div v-if="showCover && !candidate" class="replay-cover-track" aria-hidden="true">
              <span v-for="(part, i) in spans" :key="part.start_ms"
                :style="{ flexGrow: part.editEndMs - part.editStartMs }">{{ String(i + 1).padStart(2, '0') }}</span>
            </div>
          </div>
          <button id="course-replay-play" type="button" class="replay-primary replay-cta" :disabled="status === 'loading'"
            @click="status === 'failed' ? replayFromCursor() : play(null, candidate, candidate ? 0 : linkedMoment ?? 0)">
            <span v-if="showCover" aria-hidden="true">▶</span> {{ playLabel }}
          </button>
          <div class="replay-clocks">
            <span>{{ candidate ? auditionLabel : t.cut }} <b id="course-replay-cut-time">{{ topicTime(cursor) }}</b> / {{ topicTime(monitorTotal) }}</span>
            <span>{{ t.source }} <b id="course-replay-source-time">{{ status === 'idle' && previewPosition === null ? '—' : transcriptTime(cursorSource, true) }}</b></span>
          </div>
          <div class="replay-track">
            <progress :max="monitorTotal" :value="cursor" :aria-label="candidate ? auditionLabel : t.progress" />
            <div v-if="!candidate" class="replay-dividers" aria-hidden="true">
              <i v-for="part in spans" :key="part.start_ms" :style="{ flexGrow: part.editEndMs - part.editStartMs }"></i>
            </div>
            <input id="course-replay-seek" type="range" min="0" :max="monitorTotal" step="1" :value="cursor"
              :aria-label="t.seek" :aria-valuetext="cursorLabel" :title="t.seek"
              @input="drag" @change="seek" @pointercancel="dragging = null" @blur="dragging = null">
          </div>
          <div class="replay-controls">
            <button v-if="!candidate && linkedMoment !== null && linkedMoment > 0" id="course-replay-start" type="button" @click="play()">{{ t.fromStart }}</button>
            <button v-if="status === 'playing' || status === 'paused'" id="course-replay-pause" type="button"
              @click="togglePause">{{ status === 'paused' ? t.resume : t.pause }}</button>
            <button v-show="busyPlaying || status === 'paused'" id="course-replay-stop" type="button" @click="stop(true)">{{ t.stop }}</button>
            <button type="button" :aria-pressed="muted" @click="toggleMute">{{ t.mute }}</button>
            <button v-if="cues" id="course-caption-toggle" type="button" :aria-pressed="captionsOn" @click="captionsOn = !captionsOn">{{ t.captions }}</button>
            <button v-if="chatMode && !candidate" id="course-lines-open" ref="lineButton" type="button"
              :aria-expanded="visibleLines" aria-controls="course-intervals" @click="toggleLines">{{ visibleLines ? t.hideLines : t.lines }}</button>
            <button id="course-replay-edit" type="button" :aria-expanded="editing" aria-controls="course-replay-editor"
              @click="openEditing">{{ t.refine }}</button>
          </div>
          <p id="course-replay-status" role="status" aria-live="polite" :data-status="status">{{ slow ? t.stillWaiting : t[status] }}</p>
          <div v-if="featuredGap && !candidate && !pendingSelection" class="course-featured-gap">
            <span>{{ t.compareAt }} {{ topicTime(featuredGap.at) }} · {{ t.skippedTime }} {{ featuredGap.added / 1000 }} s</span>
            <button id="course-join-start" type="button" aria-controls="course-replay-video" :disabled="exportBusy"
              @click="listenGap(featuredGap.index)">{{ t.compareBoth }}</button>
          </div>
          <div v-if="status === 'failed'" class="replay-fallback">
            <button v-if="!candidate && !linkedMoment" id="course-replay-restart" type="button" @click="play()">{{ t.fromStart }}</button>
            <a v-if="waitingPart" :href="fallback(waitingPart)" target="_blank" rel="noopener noreferrer">{{ t.original }}</a>
            <a :href="sample" target="_blank" rel="noopener noreferrer">{{ t.sample }} ↗</a>
          </div>
        </section>
        <section id="course-intervals" ref="linesPanel" class="replay-intervals" tabindex="-1" aria-labelledby="replay-intervals-heading">
          <template v-if="visibleLines">
            <div class="replay-lines-heading">
              <h2 id="replay-intervals-heading">{{ t.linesTitle }}</h2>
              <button type="button" @click="toggleLines">{{ t.hideLines }}</button>
            </div>
            <CourseLines :groups="transcript" :names="names" :locale="locale" :cursor="transcriptPosition"
              :include-edges="includeEdges"
              :can-share="!pendingSelection" :can-export="deliveryReady && !!srt"
              @play="playInterval(null, null, $event)" @share="copyShareLink" @save="exportSrt">
              <label v-if="captions.edges" class="course-caption-edges">
                <input id="course-lines-edges" v-model="includeEdges" type="checkbox">
                {{ t.edges(captions.edges) }}
              </label>
              <div v-if="!pendingSelection && sharedAt !== null" class="replay-share-feedback">
                <PreviewShareFeedback id="course-line-share-url" :url="withMoment(sharedAt)" :result="shareFeedback" :copy="shareText" @close="closeShare" />
              </div>
            </CourseLines>
          </template>
          <template v-else>
            <div v-if="colorExample" class="replay-brief">
              <h2>{{ t.request }}</h2>
              <p>{{ t.colorBrief }}</p>
              <div class="color-links">
                <a :href="colorRecord">{{ t.runDoc }}</a>
                <a :href="comparison" target="_blank" rel="noopener noreferrer">{{ comparisonLabel }}</a>
                <a v-if="speechExample" :href="replayPath(refinedCut, locale)" target="_blank" rel="noopener noreferrer">{{ t.seeRefined }} ↗</a>
                <a v-if="refinedExample" :href="replayPath(continuousCut, locale)" target="_blank" rel="noopener noreferrer">{{ t.compareContinuous }} ↗</a>
              </div>
            </div>
            <div v-else-if="!adjusted || sassExample || quickExample" class="replay-brief">
              <h2>{{ t.request }}</h2>
              <p>{{ sassExample ? t.sassSummary : t.requestSummary }}</p>
              <details>
                <summary>{{ t.exactBrief }}</summary>
                <p lang="en">{{ sassExample ? sassBrief : exactBrief }}</p>
              </details>
              <a :href="quickExample ? quickDoc + (locale === 'en' ? '#english' : '') : sassExample ? sassDoc : runRecord">{{ t.runDoc }}</a>
            </div>
            <h2 id="replay-intervals-heading">{{ quickExample ? t.sourceParts(parts.length) : adjusted ? t.adjustedParts : t.parts }}</h2>
            <ol :class="{ 'replay-many': quickExample || parts.length > 3 }">
              <li v-for="(part, index) in parts" :key="part.start_ms" :class="{ 'replay-selected': sequence && !candidate && (selectedPart === index || selectedPart === null && sequence.part_index === index) }">
                <h3><span v-if="quickExample" class="quick-number">{{ String(index + 1).padStart(2, '0') }}</span>{{ names[index] }}</h3>
                <p class="replay-timecode">{{ transcriptTime(part.start_ms, true) }}–{{ transcriptTime(part.end_ms, true) }}</p>
                <p v-if="reasons[index]" class="replay-reason">{{ reasons[index] }}</p>
                <button v-if="summary?.review?.includes(index)" type="button" class="quick-join"
                  aria-controls="course-replay-video" :data-review-join="index"
                  @click="playInterval(null, null, Math.max(0, spans[index]!.editStartMs - 3000))">{{ t.quickJoin }}</button>
                <button v-if="!pendingSelection && gapOptions.has(index)" class="course-compare-gap" type="button"
                  :data-compare-gap="index" aria-controls="course-replay-video" :disabled="exportBusy || pendingSelection"
                  @click="listenGap(index)">{{ t.compareGap }} {{ gapOptions.get(index)!.added / 1000 }} s</button>
                <button type="button" aria-controls="course-replay-video" :data-replay-part="index" :aria-pressed="selectedPart === index && !!sequence" @click="playInterval(index)">{{ t.part }}</button>
                <a :href="fallback(part)" target="_blank" rel="noopener noreferrer">{{ t.original }}</a>
              </li>
            </ol>
            <p class="replay-note">{{ t.fallbackNote }}</p>
          </template>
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
            <button id="course-replay-reset" type="button" :disabled="exportBusy" @click="resetCut">{{ originalQuickCut ? t.quickRestore : t.reset }}</button>
            <button v-if="mp4.supported && !pendingSelection" type="button" @click="showPlayer">{{ t.delivery }}</button>
            <button type="button" :disabled="!deliveryReady" @click="exportOtio">{{ t.otio }}</button>
            <button v-if="cues" id="course-replay-srt" type="button" :disabled="!deliveryReady || !srt" @click="exportSrt">{{ t.srt }}</button>
          </div>
          <label v-if="captions.edges" class="course-caption-edges">
            <input id="course-editor-edges" v-model="includeEdges" type="checkbox">
            {{ t.edges(captions.edges) }}
          </label>
          <p v-if="editStatus" :role="editStatus === 'invalidCut' ? 'alert' : 'status'">{{ t[editStatus] }}</p>
        </form>
        <p>{{ mp4.supported ? t.mp4Hint : t.compatibility }}</p>
      </section>
      <p v-if="!adjusted" class="replay-note">{{ t.durationNote }}</p>
      <p class="replay-note">{{ t.attribution }} <a :href="courseUrl" target="_blank" rel="noopener noreferrer">{{ t.course }}</a> · <a :href="licenseUrl" target="_blank" rel="noopener noreferrer">CC BY-NC-SA 4.0</a></p>
      <nav class="replay-next" :aria-label="t.back">
        <a :href="overview">{{ t.back }}</a>
        <a :href="localEditor">{{ t.edit }}</a>
        <button v-if="originalQuickCut || quickExample" type="button" :disabled="!deliveryReady" @click="exportOtio">{{ t.otio }}</button>
        <a v-else href="./sample/cs50-rough-cut.otio" download="cs50-rough-cut.otio">{{ t.timeline }}</a>
        <a :href="sample">{{ t.sample }}</a>
        <a :href="`${landing}#own-video-ai`">{{ t.ownVideo }}</a>
      </nav>
    </main>
  </div>
</template>
